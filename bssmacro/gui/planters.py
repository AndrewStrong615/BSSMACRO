"""The Planters page, laid out like Revolution Macro's: automatic (nectar goals
in percent, by priority) or manual (a schedule of your own), with the three
planter cycles on a timeline."""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox
from typing import TYPE_CHECKING

from .. import planting
from ..config import NECTAR_PRESETS, PlanterCycle, PlanterTrack, nectar_goals
from ..core.nectar import COLOURS
from ..planterdata import FIELD_PLANTERS, NECTAR_FIELDS, PLANTERS
from ..state import State
from ..tasks.planters import load_garden, nectar_levels
from . import theme as T
from . import widgets as W
from .pages import Page, header, nice

if TYPE_CHECKING:
    from .app import App

NECTAR_FILL = {n: "#%02X%02X%02X" % c for n, c in COLOURS.items()}
ROW_H, AXIS_H, LEFT = 40, 20, 62        # the timeline's rows, its hours, its row names
AHEAD = 48                              # hours the goals' forecast looks ahead
TABS = [("goals", "Nectar goals"), ("harvest", "Harvest"), ("fields", "Fields"),
        ("planters", "Planter fields")]


def _hours(h: float) -> str:
    return f"{h:g} h" if h >= 1 else f"{h * 60:.0f} min"


class PlantersPage(Page):
    title = "Planters"

    def __init__(self, app: App, parent: tk.Widget):
        super().__init__(app, parent)
        self.cfg = app.cfg.planters
        self.state: State | None = None         # the saved one, while the macro isn't running
        self.tab, self.span = "goals", tk.StringVar(value="12")
        self.picked = {"fields": "sunflower", "planters": ""}
        self.track: tuple[int, int] | None = None       # (cycle, place) picked in manual
        self.bars: list[tuple[tuple[int, int], tuple[int, int, int, int]]] = []
        self._redraw_id: str | None = None
        self._drag: tuple[int, int] | None = None

        scroll = W.ScrollPage(self.frame)
        scroll.pack(fill="both", expand=True)
        row, _ = header(scroll.body, "Planters", "Three planters, kept growing for the "
                        "nectars you want.")
        on = tk.BooleanVar(value=self.cfg.enabled)
        W.Toggle(row, on, lambda: self.set(enabled=on.get())).pack(side="right")
        W.label(row, "Use planters", font=T.F.bold).pack(side="right", padx=(16, 8))
        self.mode = tk.StringVar(value=self.cfg.mode)
        W.Segmented(row, self.mode, [("auto", "Automatic"), ("manual", "Manual")],
                    lambda: self.set(rebuild=True, mode=self.mode.get())).pack(side="right")

        mine = W.Card(scroll.body, padding=14)
        mine.pack(fill="x", pady=(0, 14))
        self._mine(mine)

        # The rest shows once there's a planter to plan with.
        self.rest = tk.Frame(scroll.body, bg=T.BG)
        card = W.Card(self.rest, padding=14)
        card.pack(fill="x", pady=(0, 14))
        head = tk.Frame(card, bg=T.CARD)
        head.pack(fill="x", pady=(0, 10))
        W.label(head, "Schedule", font=T.F.h2).pack(side="left")
        W.Button(head, "Clear schedule", self.clear, kind="ghost", padx=8,
                 pady=3).pack(side="right")
        self.home = W.Button(head, "", self._bring_home, padx=10, pady=3)
        self.home.pack(side="right", padx=(0, 8))
        W.Segmented(head, self.span, [(h, f"{h} h") for h in ("12", "24", "48")],
                    self.redraw).pack(side="right", padx=(0, 8))
        self.canvas = tk.Canvas(card, height=3 * ROW_H + AXIS_H, bg=T.CARD, highlightthickness=0)
        self.canvas.pack(fill="x")
        self.canvas.bind("<Configure>", lambda e: self.redraw())
        self.canvas.bind("<Button-1>", self._click)
        self.note = W.label(card, "", font=T.F.small, fg=T.MUTED, wraplength=760)
        self.note.pack(fill="x", pady=(8, 0))

        self.body = tk.Frame(self.rest, bg=T.BG)
        self.body.pack(fill="x")
        self.rebuild()

    # ------------------------------------------------------- changes
    def set(self, rebuild: bool = False, **values) -> None:
        for k, v in values.items():
            setattr(self.cfg, k, v)
        self.changed(rebuild)

    def changed(self, rebuild: bool = False) -> None:
        self.app.mark_dirty()
        if rebuild:
            self.rebuild()
        if self._redraw_id is None:             # a slider being dragged changes often
            self._redraw_id = self.frame.after(120, self.redraw)

    def refresh(self) -> None:
        self.redraw()

    def live_state(self) -> State:
        game = getattr(self.app.engine, "game", None)
        if game is not None:
            return game.state
        if self.state is None:
            self.state = State()
        return self.state

    def _bring_home(self) -> None:
        self.set(bring_home=not self.cfg.bring_home)

    def clear(self) -> None:
        if not messagebox.askyesno("Clear schedule", "Forget which planters are out and start the "
                                   "schedule from the beginning?\n\nPick up the planters that are "
                                   "still in the fields yourself."):
            return
        state = self.live_state()
        for key in ("planters", "planter tracks"):
            state.data.pop(key, None)
        state.save()
        self.redraw()

    # -------------------------------------------------- your planters
    def owned(self) -> list[str]:
        return [p for p in PLANTERS if self.cfg.allowed_planters.get(p)]

    def _mine(self, card) -> None:
        W.label(card, "Which planters do you have?", font=T.F.h2).pack(fill="x")
        self.mine_note = W.label(card, "", font=T.F.small, fg=T.MUTED, wraplength=760)
        self.mine_note.pack(fill="x", pady=(2, 8))
        grid = tk.Frame(card, bg=T.CARD)
        grid.pack(fill="x")
        for i, name in enumerate(PLANTERS):
            cell = tk.Frame(grid, bg=T.CARD, pady=4)
            cell.grid(row=i // 4, column=i % 4, sticky="w")
            grid.columnconfigure(i % 4, weight=1, uniform="planters")
            var = tk.BooleanVar(value=bool(self.cfg.allowed_planters.get(name)))
            W.Toggle(cell, var, lambda n=name, v=var: self._have(n, v.get())).pack(side="left")
            W.label(cell, nice(name)).pack(side="left", padx=(8, 0))

    def _have(self, name: str, have: bool) -> None:
        self.cfg.allowed_planters[name] = have
        self.changed(rebuild=True)

    # ------------------------------------------------------ schedule
    def redraw(self) -> None:
        if self._redraw_id is not None:
            self.frame.after_cancel(self._redraw_id)
            self._redraw_id = None
        c = self.canvas
        width = c.winfo_width()
        if width < 200:
            return
        c.delete("all")
        self.bars = []
        state, span = self.live_state(), int(self.span.get())
        per_hour = (width - LEFT - 4) / span
        for h in range(0, span + 1, span // 6):
            x = LEFT + h * per_hour
            c.create_line(x, 0, x, 3 * ROW_H, fill=T.BORDER)
            clock = time.strftime("%I:%M %p", time.localtime(time.time() + h * 3600)).lstrip("0")
            c.create_text(x, 3 * ROW_H + 4, text=clock if h else "now", font=T.F.small, fill=T.MUTED,
                          anchor="nw" if h == 0 else "ne" if h == span else "n")
        for i in range(planting.CYCLES):
            c.create_text(0, (i + 0.5) * ROW_H, text=f"Cycle {i + 1}", font=T.F.small,
                          fill=T.MUTED, anchor="w")
        self.home.configure(text="Place planters again" if self.cfg.bring_home
                            else "Bring planters home")
        if self.cfg.bring_home:
            out = [f"{nice(p.planter)} in {nice(p.field)}" for p in load_garden(state).out]
            self.note.configure(fg=T.MUTED, text=(
                "The macro harvests these now, grown or not, and places none: " + ", ".join(out)
                + ". It has to be running." if out else "No planters are out, and none are "
                "placed until you press the button again."))
            return
        here = planting.gathered(self.cfg, self.app.cfg.gather)
        wrong = planting.problems(self.cfg, here)
        if wrong:
            self.note.configure(text="\n".join(wrong), fg=T.STOP_TEXT)
            return
        garden, levels = load_garden(state), nectar_levels(state)
        at = state.data.get("planter tracks", [0] * planting.CYCLES)
        bars, course = planting.forecast(self.cfg, garden, levels, time.time(),
                                         max(span, AHEAD), at, here)
        for b in bars:
            if b.start < span:
                self._bar(b, per_hour, min(b.end, span), garden)
        for nectar, lbl in getattr(self, "goal_notes", {}).items():
            line = course.get(nectar) or [0.0]
            settled = line[len(line) // 2:]
            lbl.configure(text=f"now {levels.get(nectar, 0):.0f}% · forecast "
                               f"{sum(settled) / len(settled):.0f}%")
        if self.cfg.mode == "auto":
            text = ("A forecast: it's worked out again from your real nectar levels at every "
                    "harvest. Outlined ones are out now.")
        else:
            text = "Each cycle repeats its planters in order. Outlined ones are out now."
            lacking = {t.planter for c in self.cfg.cycles for t in c.tracks} - set(self.owned())
            if lacking:
                text += (" Skipped, because you don't have them: "
                         + ", ".join(nice(p) for p in sorted(lacking)) + ".")
        self.note.configure(text=text if self.cfg.enabled else "Planters are off. " + text,
                            fg=T.MUTED)

    def _bar(self, b: planting.Bar, per_hour: float, end: float, garden) -> None:
        c = self.canvas
        x0, x1 = LEFT + b.start * per_hour + 1, LEFT + end * per_hour - 1
        y0, y1 = b.cycle * ROW_H + 3, (b.cycle + 1) * ROW_H - 3
        out = b.start == 0 and garden.cycles[b.cycle] is not None
        c.create_rectangle(x0, y0, x1, y1, fill=NECTAR_FILL[planting.FIELD_NECTAR[b.field]],
                           outline=T.TEXT if out else T.CARD, width=2 if out else 1)
        for text, font, y in ((nice(b.field), T.F.bold, y0 + 9),
                              (nice(b.planter), T.F.small, y0 + 24)):
            while text and font.measure(text) > x1 - x0 - 8:
                text = text[:-1]
            if len(text) > 2:
                c.create_text(x0 + 5, y, text=text, font=font, fill=T.ON_HONEY, anchor="w")

    def _click(self, event) -> None:
        """In manual, a click on a cycle's row picks that cycle."""
        cycle = int(event.y // ROW_H)
        if self.cfg.mode == "manual" and cycle < planting.CYCLES \
                and self.cfg.cycles[cycle].tracks:
            self.track = (cycle, 0)
            self.rebuild()

    # ---------------------------------------------------------- body
    def rebuild(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        self.goal_notes: dict[str, tk.Label] = {}
        owned = self.owned()
        self.mine_note.configure(text="The macro only ever uses the ones you switch on." if owned
                                 else "Start here: switch on the ones you have. The macro only "
                                      "ever uses those, and plans nothing until you've chosen.")
        if not owned:
            self.rest.pack_forget()
            return
        self.rest.pack(fill="x")
        if self.picked["planters"] not in owned:
            self.picked["planters"] = owned[0]
        if self.cfg.mode == "manual":
            self._manual(self.body)
        else:
            tab = tk.StringVar(value=self.tab)

            def go() -> None:
                self.tab = tab.get()
                self.rebuild()
            bar = tk.Frame(self.body, bg=T.BG)
            bar.pack(fill="x", pady=(0, 10))
            W.Segmented(bar, tab, TABS, go).pack(side="left")
            card = W.Card(self.body, padding=16)
            card.pack(fill="x")
            {"goals": self._goals, "harvest": self._harvest,
             "fields": lambda c: self._pairs(c, "fields"),
             "planters": lambda c: self._pairs(c, "planters")}[self.tab](card)
        self.redraw()

    def _goals(self, card) -> None:
        top = tk.Frame(card, bg=T.CARD)
        top.pack(fill="x", pady=(0, 8))
        W.label(top, "How much of each nectar to keep. The top one comes first: drag the rows, or "
                "use the arrows. 0% leaves a nectar out.", fg=T.MUTED,
                wraplength=430).pack(side="left")
        for hive in ("white", "red", "blue"):
            W.Button(top, f"{hive.title()} hive", lambda h=hive: self._preset(h), padx=10,
                     pady=4).pack(side="right", padx=(6, 0))
        self.goal_rows = []
        for i, goal in enumerate(self.cfg.goals):
            row = tk.Frame(card, bg=T.CARD, pady=7, highlightthickness=1,
                           highlightbackground=T.CARD)
            row.pack(fill="x")
            self.goal_rows.append(row)
            grip = [tk.Label(row, text="⠿", font=T.F.bold, bg=T.CARD, fg=T.MUTED, cursor="fleur"),
                    W.label(row, str(i + 1), font=T.F.bold, width=2)]
            dot = W.Dot(row, NECTAR_FILL[goal.nectar], 14)
            text = tk.Frame(row, bg=T.CARD)
            name = W.label(text, nice(goal.nectar), font=T.F.bold, width=22)
            name.pack(fill="x")
            self.goal_notes[goal.nectar] = W.label(text, "", font=T.F.small, fg=T.MUTED)
            self.goal_notes[goal.nectar].pack(fill="x")
            for w in (*grip, dot, text):
                w.pack(side="left", padx=(0, 8))
            for w in (*grip, dot, text, name):
                w.bind("<Button-1>", lambda e, i=i: self._drag_start(i))
                w.bind("<B1-Motion>", self._drag_move)
                w.bind("<ButtonRelease-1>", self._drag_end)
            for text_, d in (("▼", 1), ("▲", -1)):
                W.Button(row, text_, lambda i=i, d=d: self._move(i, i + d), kind="ghost", padx=5,
                         pady=0, font=T.F.small).pack(side="right")
            var = tk.IntVar(value=goal.percent)

            def moved(g=goal, v=var) -> None:
                g.percent = v.get()
                self.changed()
            W.Slider(row, "Keep at", var, 0, 100, 5, lambda v: f"{int(v)}%",
                     moved).pack(side="right", fill="x", expand=True, padx=(8, 8))

    def _preset(self, hive: str) -> None:
        fields = NECTAR_PRESETS[hive][1]
        self.set(True, goals=nectar_goals(hive),
                 allowed_fields={f: f in fields for f in FIELD_PLANTERS})

    def _move(self, i: int, to: int) -> None:
        goals = self.cfg.goals
        if i != to and 0 <= to < len(goals):
            goals.insert(to, goals.pop(i))
            self.changed(rebuild=True)

    def _drag_start(self, i: int) -> None:
        self._drag = (i, i)
        self.goal_rows[i].configure(highlightbackground=T.HONEY)

    def _drag_move(self, event) -> None:
        if self._drag is None:
            return
        y = event.y_root
        to = sum(y > r.winfo_rooty() + r.winfo_height() for r in self.goal_rows)
        self._drag = (self._drag[0], min(to, len(self.goal_rows) - 1))
        for i, r in enumerate(self.goal_rows):
            r.configure(highlightbackground=T.HONEY if i in self._drag else T.CARD)

    def _drag_end(self, _event) -> None:
        if self._drag is not None:
            (i, to), self._drag = self._drag, None
            self.goal_rows[i].configure(highlightbackground=T.CARD)
            self._move(i, to)

    def _harvest(self, card) -> None:
        cfg = self.cfg
        W.label(card, "When to harvest", font=T.F.bold).pack(fill="x")
        how = tk.StringVar(value=cfg.harvest)
        W.Segmented(card, how, [("auto", "Automatic"), ("full", "Fully grown"),
                                ("hours", "Between set hours")],
                    lambda: self.set(rebuild=True, harvest=how.get())).pack(anchor="w", pady=(6, 4))
        W.label(card, {"auto": "Each planter grows for as long as your goals need.",
                       "full": "Every planter stays until it's fully grown: fewer trips, "
                               "slower to reach your goals.",
                       "hours": "As automatic, but never shorter or longer than this."}[cfg.harvest],
                font=T.F.small, fg=T.MUTED).pack(fill="x")

        def slider(parent, text, attr, lo, hi, step, fmt) -> None:
            var = (tk.IntVar if step == 1 else tk.DoubleVar)(value=getattr(cfg, attr))

            def moved() -> None:
                values = {attr: var.get()}
                # Three planters at most: more for one leaves fewer for the other.
                if attr == "build_nectars" and var.get() + cfg.maintain_nectars > 3:
                    values["maintain_nectars"] = 3 - var.get()
                if attr == "maintain_nectars" and var.get() + cfg.build_nectars > 3:
                    values["build_nectars"] = 3 - var.get()
                self.set(rebuild=len(values) > 1, **values)
            W.Slider(parent, text, var, lo, hi, step, fmt, moved).pack(fill="x", pady=(8, 0))
        if cfg.harvest == "hours":
            slider(card, "At least", "min_hours", 0.5, 16, 0.5, _hours)
            slider(card, "At most", "max_hours", 0.5, 16, 0.5, _hours)
        tk.Frame(card, bg=T.BORDER, height=1).pack(fill="x", pady=16)
        slider(card, "Build nectars", "build_nectars", 1, 3, 1, lambda v: f"{int(v)}")
        W.label(card, "Planters for nectars that are below their goal, highest priority first.",
                font=T.F.small, fg=T.MUTED).pack(fill="x")
        slider(card, "Maintain nectars", "maintain_nectars", 0, 2, 1, lambda v: f"{int(v)}")
        W.label(card, "Planters to top up nectars that have reached it, lowest first.",
                font=T.F.small, fg=T.MUTED).pack(fill="x")
        tk.Frame(card, bg=T.BORDER, height=1).pack(fill="x", pady=16)
        row = tk.Frame(card, bg=T.CARD)
        row.pack(fill="x")
        here = tk.BooleanVar(value=cfg.where_gathering)
        W.Toggle(row, here, lambda: self.set(where_gathering=here.get())).pack(side="left")
        W.label(row, "Plant in the field you gather in").pack(side="left", padx=(8, 0))
        W.label(card, "Bees sip from a planter in the field they're in, for much more of its "
                "nectar. That nectar is then grown only there, even if the field is off under "
                "Fields. A planter growing it in another field is harvested right away.",
                font=T.F.small, fg=T.MUTED,
                wraplength=720).pack(fill="x", pady=(2, 12))
        self._loot(card)

    def _loot(self, card) -> None:
        row = tk.Frame(card, bg=T.CARD)
        row.pack(fill="x")
        loot = tk.BooleanVar(value=self.cfg.auto_loot)
        W.Toggle(row, loot, lambda: self.set(auto_loot=loot.get())).pack(side="left")
        W.label(row, "Collect what a harvested planter drops").pack(side="left", padx=(8, 0))

    def _pairs(self, card, kind: str) -> None:
        """Fields to allow, or the player's planters; and, for the one picked, which of
        the other go with it."""
        cfg, one = self.cfg, self.picked[kind]
        groups = NECTAR_FIELDS if kind == "fields" else {"": self.owned()}
        left = tk.Frame(card, bg=T.CARD)
        left.pack(side="left", fill="y", padx=(0, 24))
        W.label(left, "Pick one of your planters to\nchoose its fields." if kind == "planters"
                else "Switch off fields to keep planters out of,\nsuch as the one you gather in.",
                font=T.F.small, fg=T.MUTED).pack(fill="x", pady=(0, 6))
        for group, names in groups.items():
            if group:
                W.caps(left, group).pack(fill="x", pady=(8, 2))
            for name in names:
                row = tk.Frame(left, bg=T.ACTIVE_BG if name == one else T.CARD, padx=6, pady=3)
                row.pack(fill="x")
                if kind == "fields":
                    var = tk.BooleanVar(value=bool(cfg.allowed_fields.get(name)))

                    def flip(n=name, v=var) -> None:
                        cfg.allowed_fields[n] = v.get()
                        self.changed()
                    W.Toggle(row, var, flip).pack(side="left")
                lbl = W.label(row, nice(name), font=T.F.bold, width=18, cursor="hand2")
                lbl.pack(side="left", padx=(8, 0))
                for w in (row, lbl):
                    w.bind("<Button-1>", lambda e, n=name: self._pick(kind, n))
        right = tk.Frame(card, bg=T.CARD)
        right.pack(side="left", fill="both", expand=True)
        W.label(right, f"Planters for {nice(one)}" if kind == "fields"
                else f"Fields for the {nice(one)} planter", font=T.F.bold).pack(fill="x")
        W.label(right, "Best first. Switch off a pair you never want." if kind == "fields"
                else "Switch off a pair you never want.", font=T.F.small,
                fg=T.MUTED).pack(fill="x", pady=(0, 6))
        owned = self.owned()
        others = [r[0] for r in FIELD_PLANTERS[one] if r[0] in owned] if kind == "fields" else list(planting.FIELD_NECTAR)
        for other in others:
            planter, field = (other, one) if kind == "fields" else (one, other)
            key = planting.pair(planter, field)
            bonus, _, full = planting.traits(planter, field)
            row = tk.Frame(right, bg=T.CARD, pady=2)
            row.pack(fill="x")
            var = tk.BooleanVar(value=key not in cfg.blocked)

            def flip_pair(k=key, v=var) -> None:
                cfg.blocked = [b for b in cfg.blocked if b != k] + ([] if v.get() else [k])
                self.changed()
            W.Toggle(row, var, flip_pair).pack(side="left")
            W.label(row, nice(other), width=18).pack(side="left", padx=(8, 0))
            W.label(row, f"nectar ×{bonus:g} · {full:g} h to grow", font=T.F.small,
                    fg=T.MUTED).pack(side="left")

    def _pick(self, kind: str, name: str) -> None:
        self.picked[kind] = name
        self.rebuild()

    # -------------------------------------------------------- manual
    def _manual(self, body) -> None:
        cfg = self.cfg
        while len(cfg.cycles) < planting.CYCLES:
            cfg.cycles.append(PlanterCycle())
        if self.track and self.track[1] >= len(cfg.cycles[self.track[0]].tracks):
            self.track = None
        card = W.Card(body, padding=16)
        card.pack(fill="x")
        for i, cycle in enumerate(cfg.cycles[:planting.CYCLES]):
            row = tk.Frame(card, bg=T.CARD, pady=5)
            row.pack(fill="x")
            W.label(row, f"Cycle {i + 1}", font=T.F.bold, width=8).pack(side="left", anchor="n",
                                                                       pady=6)
            chips = tk.Frame(row, bg=T.CARD)
            chips.pack(side="left", fill="x", expand=True)
            items: list[tuple[str, Callable, bool]] = [
                (f"{nice(t.planter)} · {nice(t.field)}\n"
                 f"{_hours(t.hours) if t.hours else 'until grown'}",
                 lambda at=(i, j): self._pick_track(at), self.track == (i, j))
                for j, t in enumerate(cycle.tracks)]
            items.append(("+ Add\nplanter", lambda i=i: self._add_track(i), False))
            for j, (text, act, on) in enumerate(items):
                b = W.Button(chips, text, act, kind="primary" if on else "secondary",
                             font=T.F.small, padx=10, pady=4)
                b.configure(justify="left")
                b.grid(row=j // 4, column=j % 4, sticky="w", padx=(0, 6), pady=(0, 6))
        if self.track:
            self._track_editor(card, *self.track)
        tk.Frame(card, bg=T.BORDER, height=1).pack(fill="x", pady=12)
        self._loot(card)

    def _pick_track(self, at: tuple[int, int]) -> None:
        self.track = at
        self.rebuild()

    def _add_track(self, i: int) -> None:
        tracks = [t for c in self.cfg.cycles for t in c.tracks]
        planters, fields = {t.planter for t in tracks}, {t.field for t in tracks}
        field = next((f for f in FIELD_PLANTERS if self.cfg.allowed_fields.get(f)
                      and f not in fields), "sunflower")
        planter = planting.best_planter(self.cfg, field, planters) or self.owned()[0]
        self.cfg.cycles[i].tracks.append(PlanterTrack(planter, field))
        self.track = (i, len(self.cfg.cycles[i].tracks) - 1)
        self.changed(rebuild=True)

    def _track_editor(self, card, i: int, j: int) -> None:
        tracks = self.cfg.cycles[i].tracks
        t = tracks[j]
        box = tk.Frame(card, bg=T.CARD2, padx=14, pady=12)
        box.pack(fill="x", pady=(8, 0))
        top = tk.Frame(box, bg=T.CARD2)
        top.pack(fill="x")

        def pick(attr: str, value) -> None:
            setattr(t, attr, value)
            self.changed(rebuild=True)
        for attr, options in (("planter", self.owned()), ("field", sorted(FIELD_PLANTERS))):
            W.label(top, attr.title(), font=T.F.small, fg=T.MUTED).pack(side="left", padx=(0, 6))
            var = tk.StringVar(value=getattr(t, attr))
            W.combo(top, var, options, width=16).pack(side="left", padx=(0, 14))
            var.trace_add("write", lambda *a, k=attr, v=var: self.frame.after_idle(
                pick, k, v.get()))

        def shift(d: int) -> None:
            if 0 <= j + d < len(tracks):
                tracks.insert(j + d, tracks.pop(j))
                self.track = (i, j + d)
                self.changed(rebuild=True)

        def remove() -> None:
            del tracks[j]
            self.track = None
            self.changed(rebuild=True)
        W.Button(top, "Remove", remove, kind="ghost", padx=6, pady=2).pack(side="right")
        W.Button(top, "Later", lambda: shift(1), kind="ghost", padx=6, pady=2).pack(side="right")
        W.Button(top, "Earlier", lambda: shift(-1), kind="ghost", padx=6, pady=2).pack(side="right")

        full = planting.traits(t.planter, t.field)[2]
        row = tk.Frame(box, bg=T.CARD2)
        row.pack(fill="x", pady=(12, 0))
        grown = tk.BooleanVar(value=not t.hours)
        W.Toggle(row, grown, lambda: pick("hours", 0.0 if grown.get() else max(0.5, round(full) / 2))
                 ).pack(side="left")
        W.label(row, f"Until it's fully grown ({full:g} h)").pack(side="left", padx=(8, 24))
        cut = tk.BooleanVar(value=t.interrupt)
        W.Toggle(row, cut, lambda: pick("interrupt", cut.get())).pack(side="left")
        W.label(row, "Stop gathering when it's due").pack(side="left", padx=(8, 0))
        if t.hours:
            var = tk.DoubleVar(value=t.hours)

            def moved() -> None:
                t.hours = var.get()
                self.changed()
            W.Slider(box, "Harvest after", var, 0.5, max(1.0, full), 0.5, _hours,
                     moved).pack(fill="x", pady=(12, 0))
