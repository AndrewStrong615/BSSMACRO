"""The pages of the settings window: Home, Gather, Log and the generic
settings pages."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import TYPE_CHECKING

from .. import constants
from ..config import Config, FieldSlot
from ..questdata import GIVERS, Quest
from . import theme as T
from . import widgets as W
from .forms import Form, ListForm, label_for

if TYPE_CHECKING:
    from .app import App


def header(parent, title: str, subtitle: str = "") -> tuple[tk.Frame, tk.Label]:
    """Page title row; returns (row, subtitle label). Buttons go on the right."""
    row = tk.Frame(parent, bg=T.BG)
    row.pack(fill="x", pady=(0, 16))
    left = tk.Frame(row, bg=T.BG)
    left.pack(side="left", fill="x", expand=True)
    W.label(left, title, font=T.F.h1).pack(fill="x")
    sub = W.label(left, subtitle, fg=T.MUTED)
    sub.pack(fill="x")
    return row, sub


def nice(name: str) -> str:
    return name.title() if name.islower() else name


# --------------------------------------------------------------------- base
class Page:
    """Something shown in the main area. ``commit`` writes widget values
    into the config; ``refresh`` runs about once a second while visible."""

    title = ""

    def __init__(self, app: App, parent: tk.Widget):
        self.app = app
        self.frame = tk.Frame(parent, bg=T.BG)

    def commit(self) -> None:
        pass

    def refresh(self) -> None:
        pass


class SettingsPage(Page):
    def __init__(self, app, parent, title: str, attr: str, subtitle: str = ""):
        super().__init__(app, parent)
        self.title = title
        scroll = W.ScrollPage(self.frame)
        scroll.pack(fill="both", expand=True)
        header(scroll.body, title, subtitle)
        value = getattr(app.cfg, attr)
        if isinstance(value, list):
            self.form = ListForm(scroll.body, app.cfg, attr)
        else:
            self.form = Form(scroll.body, value)
        self.form.frame.pack(fill="x")

    def commit(self) -> None:
        self.form.commit()


# ------------------------------------------------------------------- quests
class QuestsPage(SettingsPage):
    """The settings, under what the quest log said when it was last read."""

    def __init__(self, app, parent, *args):
        super().__init__(app, parent, *args)
        form = self.form.frame
        self.now = W.Card(form.master, padding=14)
        self.now.pack(fill="x", pady=(0, 14), before=form)
        self._shown: list[str] | None = None

    def refresh(self) -> None:
        game = getattr(self.app.engine, "game", None) if self.app.engine else None
        lines = quest_lines(game.quests if game else None)
        if lines == self._shown:
            return
        self._shown = lines
        for child in self.now.winfo_children():
            child.destroy()
        W.caps(self.now, "Your quests now").pack(fill="x", pady=(0, 6))
        for line in lines:
            W.label(self.now, line, fg=T.MUTED if line.startswith("   ") else T.TEXT).pack(fill="x")


def quest_lines(quests: dict[str, Quest] | None) -> list[str]:
    if not quests:
        return ["Switch on the givers you want below. What their quests ask shows here "
                "while the macro runs."]
    out = []
    for quest in quests.values():
        out.append(f"{nice(quest.giver.replace('_', ' '))}: {nice(quest.name)}"
                   + (" · done, handing it in" if quest.finished else ""))
        out += [f"   {'✓' if o.done else '○'}  {str(o)[:1].upper()}{str(o)[1:]}"
                for o in quest.objectives]
    return out


# --------------------------------------------------------------------- home
class HomePage(Page):
    title = "Home"

    def __init__(self, app, parent):
        super().__init__(app, parent)
        body = tk.Frame(self.frame, bg=T.BG, padx=28, pady=22)
        body.pack(fill="both", expand=True)
        row, self.subtitle = header(body, "Home")
        self.buttons = tk.Frame(row, bg=T.BG)
        self.buttons.pack(side="right")
        hk = app.cfg.hotkeys
        self.btn_start = W.Button(self.buttons, f"Start · {hk.start.upper()}", app.start,
                                  kind="primary", padx=22, pady=10)
        self.btn_pause = W.Button(self.buttons, f"Pause · {hk.pause.upper()}", app.pause,
                                  padx=18, pady=10)
        self.btn_stop = W.Button(self.buttons, f"Stop · {hk.stop.upper()}", app.stop,
                                 kind="danger", padx=18, pady=10)

        # Status card
        card = W.Card(body, padding=18)
        card.pack(fill="x")
        left = tk.Frame(card, bg=T.CARD)
        left.pack(side="left", fill="both", expand=True)
        line = tk.Frame(left, bg=T.CARD)
        line.pack(fill="x")
        self.dot = W.Dot(line)
        self.dot.pack(side="left", padx=(0, 6))
        self.state_lbl = W.label(line, "", font=T.F.bold)
        self.state_lbl.pack(side="left")
        self.task_lbl = W.label(left, "", font=T.F.big)
        self.task_lbl.pack(fill="x", pady=(6, 2))
        self.detail_lbl = W.label(left, "", fg=T.MUTED)
        self.detail_lbl.pack(fill="x")
        barrow = tk.Frame(left, bg=T.CARD)
        barrow.pack(fill="x", pady=(12, 0))
        self.bag = W.Bar(barrow, height=12)
        self.bag.pack(side="left", fill="x", expand=True)
        self.bag_lbl = W.label(barrow, "", font=T.F.bold, width=14)
        self.bag_lbl.pack(side="left", padx=(12, 0))
        tk.Frame(card, bg=T.BORDER, width=1).pack(side="left", fill="y", padx=18)
        right = tk.Frame(card, bg=T.CARD, width=230)
        right.pack(side="left", fill="y")
        right.pack_propagate(False)
        W.caps(right, "Also on").pack(fill="x", pady=(0, 6))
        self.extras = tk.Frame(right, bg=T.CARD)
        self.extras.pack(fill="both", expand=True)

        # Stat tiles
        tiles = tk.Frame(body, bg=T.BG)
        tiles.pack(fill="x", pady=14)
        self.tiles: dict[str, tuple[tk.Label, tk.Label]] = {}
        for i, (key, name) in enumerate([("runtime", "Runtime"), ("gather trips", "Gather trips"),
                                         ("conversions", "Conversions"),
                                         ("resets", "Resets")]):
            tiles.columnconfigure(i, weight=1, uniform="t")
            tile = W.Card(tiles, padding=14)
            tile.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 12, 0))
            W.label(tile, name, font=T.F.small, fg=T.MUTED).pack(fill="x")
            value = W.label(tile, "0", font=T.F.stat)
            value.pack(fill="x", pady=(2, 0))
            sub = W.label(tile, "", font=T.F.small, fg=T.MUTED)
            sub.pack(fill="x")
            self.tiles[key] = (value, sub)

        # Field rotation + activity
        bottom = tk.Frame(body, bg=T.BG)
        bottom.pack(fill="both", expand=True)
        bottom.columnconfigure(0, weight=2, uniform="b")
        bottom.columnconfigure(1, weight=3, uniform="b")
        bottom.rowconfigure(0, weight=1)
        rot = W.Card(bottom, padding=14)
        rot.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        head = tk.Frame(rot, bg=T.CARD)
        head.pack(fill="x", pady=(0, 8))
        W.label(head, "Field rotation", font=T.F.bold).pack(side="left")
        W.Button(head, "Edit", lambda: app.show("gather"), kind="ghost", padx=4,
                 pady=0).pack(side="right")
        self.fields_box = tk.Frame(rot, bg=T.CARD)
        self.fields_box.pack(fill="both", expand=True)

        act = W.Card(bottom, padding=14, bg=T.LOG_BG)
        act.grid(row=0, column=1, sticky="nsew")
        head = tk.Frame(act, bg=T.LOG_BG)
        head.pack(fill="x", pady=(0, 6))
        W.label(head, "Activity", font=T.F.bold).pack(side="left")
        W.Button(head, "Full log", lambda: app.show("log"), kind="ghost", padx=4,
                 pady=0).pack(side="right")
        self.activity = tk.Text(act, height=6, bg=T.LOG_BG, fg=T.LOG_TEXT, font=T.F.mono,
                                relief="flat", highlightthickness=0, wrap="none",
                                state="disabled", cursor="arrow")
        self.activity.pack(fill="both", expand=True)
        self.activity.tag_configure("last", foreground=T.ACCENT)
        self._fields_sig = None
        self._extras_sig = None
        self.refresh()

    # --------------------------------------------------------------
    def refresh(self) -> None:
        app = self.app
        eng = app.engine
        game = getattr(eng, "game", None) if eng else None
        running = bool(eng and eng.running)
        paused = running and eng.control.paused
        stats = game.stats if game is not None and running else None

        for b in (self.btn_start, self.btn_pause, self.btn_stop):
            b.pack_forget()
        if running:
            self.btn_pause.configure(text=("Resume · " if paused else "Pause · ")
                                     + app.cfg.hotkeys.pause.upper())
            self.btn_pause.pack(side="left", padx=(0, 8))
            self.btn_stop.pack(side="left")
        else:
            self.btn_start.pack(side="left")

        runtime = _hm(stats.runtime()) if stats else ""
        if paused:
            self.dot.set(T.WARN)
            self.state_lbl.configure(text=f"Paused · {runtime}", fg=T.WARN)
        elif running:
            self.dot.set(T.GOOD)
            self.state_lbl.configure(text=f"Running · {runtime}", fg=T.GOOD)
        else:
            self.dot.set(T.MUTED)
            self.state_lbl.configure(text="Stopped", fg=T.MUTED)

        fields = app.cfg.gather.fields
        task = stats.current_task if stats else ""
        if running:
            self.task_lbl.configure(text=(task or "Starting").capitalize())
        else:
            self.task_lbl.configure(text="Ready to start" if fields or
                                    app.cfg.gather.disable_gathering else "Add a field to gather in")
        cur = _current_field(fields, task) if running else (fields[0] if fields else None)
        if cur is not None:
            self.detail_lbl.configure(text=_field_summary(cur, app.cfg, long=True))
        else:
            self.detail_lbl.configure(text="")
        pct = getattr(stats, "backpack", None) if stats else None
        self.bag.set((pct or 0) / 100)
        self.bag_lbl.configure(text=f"Backpack {pct}%" if pct is not None else "Backpack –")
        self.subtitle.configure(text=app.status_text)

        counters = stats.counters if stats else {}
        self.tiles["runtime"][0].configure(text=runtime or "0m")
        field_min = int(sum(stats.field_seconds.values()) // 60) if stats else 0
        self.tiles["runtime"][1].configure(text=f"{field_min} min in fields")
        self.tiles["gather trips"][0].configure(text=str(counters.get("gather trips", 0)))
        self.tiles["gather trips"][1].configure(text=f"{len(fields)} fields in rotation")
        self.tiles["conversions"][0].configure(text=str(counters.get("conversions", 0)))
        self.tiles["conversions"][1].configure(
            text="balloon on" if app.cfg.convert.convert_balloon else "balloon off")
        self.tiles["resets"][0].configure(text=str(counters.get("resets", 0)))
        rc = counters.get("reconnects", 0)
        self.tiles["resets"][1].configure(text=f"{rc} reconnect{'s' if rc != 1 else ''}")

        self._draw_fields(fields, cur if running else None)
        self._draw_extras()
        self._draw_activity()

    def _draw_fields(self, fields: list[FieldSlot], cur) -> None:
        sig = ([(f.name, f.style) for f in fields], id(cur) if cur else None)
        if sig == self._fields_sig:
            return
        self._fields_sig = sig
        for child in self.fields_box.winfo_children():
            child.destroy()
        if not fields:
            W.label(self.fields_box, "No fields yet.", fg=T.MUTED).pack(fill="x")
        for f in fields[:6]:
            row = tk.Frame(self.fields_box, bg=T.ACTIVE_BG if f is cur else T.CARD2,
                           padx=10, pady=7)
            row.pack(fill="x", pady=(0, 6))
            color = T.FIELD_COLORS.get(constants.FIELDS.get(f.name, {}).get("color"), T.MUTED)
            W.Dot(row, color).pack(side="left", padx=(0, 8))
            W.label(row, nice(f.name), font=T.F.bold).pack(side="left")
            W.label(row, ("Now · " if f is cur else "") + _style_name(f, self.app.cfg),
                    fg=T.MUTED).pack(side="right")

    def _draw_extras(self) -> None:
        items = _enabled_extras(self.app.cfg)
        if items == self._extras_sig:
            return
        self._extras_sig = items
        for child in self.extras.winfo_children():
            child.destroy()
        if not items:
            W.label(self.extras, "Just gathering and converting.", fg=T.MUTED,
                    wraplength=220).pack(fill="x")
        for text in items[:6]:
            W.label(self.extras, text, wraplength=220).pack(fill="x", pady=1)
        if len(items) > 6:
            W.label(self.extras, f"and {len(items) - 6} more", fg=T.MUTED).pack(fill="x")

    def _draw_activity(self) -> None:
        lines = self.app.log_lines[-8:]
        self.activity.configure(state="normal")
        self.activity.delete("1.0", "end")
        for i, line in enumerate(lines):
            tags = ("last",) if i == len(lines) - 1 else ()
            self.activity.insert("end", line + ("\n" if i < len(lines) - 1 else ""), tags)
        if not lines:
            self.activity.insert("end", "Nothing yet. Press Start or "
                                 f"{self.app.cfg.hotkeys.start.upper()}.")
        self.activity.configure(state="disabled")


# ------------------------------------------------------------------- gather
class GatherPage(Page):
    title = "Gather"

    def __init__(self, app, parent):
        super().__init__(app, parent)
        self.selected = 0
        scroll = W.ScrollPage(self.frame)
        scroll.pack(fill="both", expand=True)
        body = scroll.body
        row, _ = header(body, "Gather", "Fields are visited in order, one per trip.")
        W.Button(row, f"Start · {app.cfg.hotkeys.start.upper()}", app.start, kind="primary",
                 padx=22, pady=10).pack(side="right")
        W.Button(row, "+ Add field", self.add_field, padx=16, pady=10).pack(side="right", padx=8)

        card = W.Card(body, padding=14)
        card.pack(fill="x", pady=(0, 14))
        self.hive = tk.StringVar(value=app.cfg.ai.hive_color)
        W.label(card, "Your hive", font=T.F.bold).pack(side="left", padx=(0, 14))
        W.Segmented(card, self.hive, [(c, c.title()) for c in ("blue", "red", "white", "mixed")],
                    self._use_hive).pack(side="left")
        W.label(card, "Sets which tokens to go for, when to go home and which nectars to grow. "
                "Blue also gathers in Pine Tree, unless you have a blue field already. "
                "Check your walk speed too: it changes with your bees.",
                font=T.F.small, fg=T.MUTED, wraplength=360).pack(side="left", padx=(14, 0))

        main = tk.Frame(body, bg=T.BG)
        main.pack(fill="x")
        self.list_box = tk.Frame(main, bg=T.BG, width=220)
        self.list_box.pack(side="left", fill="y", padx=(0, 14))
        self.list_box.pack_propagate(False)
        self.detail = W.Card(main, padding=18)
        self.detail.pack(side="left", fill="both", expand=True)

        # The rest of GatherSettings and AI gather, as ordinary settings.
        self.form = Form(body, app.cfg.gather, "All fields")
        self.form.frame.pack(fill="x", pady=(18, 0))
        self.render()

    def _use_hive(self) -> None:
        if not self.app.commit():       # keep what was typed on the other pages
            self.hive.set(self.app.cfg.ai.hive_color)
            return
        self.app.cfg.use_hive(self.hive.get())
        for key in ("convert", "planters"):     # they still show the old values
            page = self.app.pages.pop(key, None)
            if page is not None:
                page.frame.destroy()
        self.app.mark_dirty()
        self.render()

    # list of field cards -------------------------------------------
    def render(self) -> None:
        fields = self.app.cfg.gather.fields
        self.selected = max(0, min(self.selected, len(fields) - 1))
        for child in self.list_box.winfo_children():
            child.destroy()
        for i, f in enumerate(fields):
            on = i == self.selected
            card = tk.Frame(self.list_box, bg=T.ACTIVE_BG if on else T.CARD, padx=12, pady=10,
                            highlightthickness=1, cursor="hand2",
                            highlightbackground=T.HONEY if on else T.BORDER)
            card.pack(fill="x", pady=(0, 8))
            num = tk.Label(card, text=str(i + 1), font=T.F.bold, width=2, bg=T.CARD2,
                           fg=T.MUTED)
            num.pack(side="left", padx=(0, 10))
            txt = tk.Frame(card, bg=card.cget("bg"))
            txt.pack(side="left", fill="x", expand=True)
            W.label(txt, nice(f.name), font=T.F.bold).pack(fill="x")
            W.label(txt, _field_summary(f, self.app.cfg), font=T.F.small,
                    fg=T.MUTED, wraplength=140).pack(fill="x")
            for w in (card, num, txt, *txt.winfo_children()):
                w.bind("<Button-1>", lambda e, i=i: self.select(i))
            if len(fields) > 1:
                arrows = tk.Frame(card, bg=card.cget("bg"))
                arrows.pack(side="right")
                if i > 0:
                    W.Button(arrows, "▲", lambda i=i: self.move(i, -1), kind="ghost",
                             padx=3, pady=0, font=T.F.small).pack()
                if i < len(fields) - 1:
                    W.Button(arrows, "▼", lambda i=i: self.move(i, 1), kind="ghost",
                             padx=3, pady=0, font=T.F.small).pack()
        if not fields:
            W.label(self.list_box, "No fields yet. Add one to start gathering.",
                    fg=T.MUTED, wraplength=230).pack(fill="x")
        self.render_detail()

    def select(self, i: int) -> None:
        self.selected = i
        self.render()

    def move(self, i: int, d: int) -> None:
        fields = self.app.cfg.gather.fields
        j = i + d
        fields[i], fields[j] = fields[j], fields[i]
        self.selected = j
        self.app.mark_dirty()
        self.render()

    def add_field(self) -> None:
        fields = self.app.cfg.gather.fields
        used = {f.name for f in fields}
        name = next((n for n in ("sunflower", "dandelion", "pine tree", "strawberry",
                                 "blue flower") if n not in used), "sunflower")
        fields.append(FieldSlot(name=name))
        self.selected = len(fields) - 1
        self.app.mark_dirty()
        self.render()

    def remove_field(self) -> None:
        fields = self.app.cfg.gather.fields
        if fields:
            del fields[self.selected]
            self.app.mark_dirty()
            self.render()

    # selected field detail -----------------------------------------
    def render_detail(self) -> None:
        for child in self.detail.winfo_children():
            child.destroy()
        fields = self.app.cfg.gather.fields
        if not fields:
            W.label(self.detail, "Pick “+ Add field” to choose where to gather.",
                    fg=T.MUTED).pack(fill="x")
            return
        f = fields[self.selected]
        changed = self._changed(f)

        top = tk.Frame(self.detail, bg=T.CARD)
        top.pack(fill="x")
        left = tk.Frame(top, bg=T.CARD)
        left.pack(side="left", fill="y", padx=(0, 20))
        self.preview = tk.Canvas(left, width=200, height=200, bg=T.CARD, highlightthickness=0)
        self.preview.pack()
        W.label(left, "Blue: sprinkler · Dashed: where the AI\nmay walk (it learns the edges)",
                font=T.F.small, fg=T.MUTED).pack(fill="x", pady=(6, 0))
        W.Button(left, "Remove this field", self.remove_field, kind="ghost", padx=0,
                 pady=2).pack(anchor="w", pady=(6, 0))

        side = tk.Frame(top, bg=T.CARD)
        side.pack(side="left", fill="both", expand=True)
        namerow = tk.Frame(side, bg=T.CARD)
        namerow.pack(fill="x", pady=(0, 12))
        name = tk.StringVar(value=f.name)
        W.combo(namerow, name, sorted(constants.FIELDS), width=18).pack(side="left")
        name.trace_add("write", lambda *a: changed(name=name.get()))
        W.caps(side, "AI gather style").pack(fill="x", pady=(0, 6))
        style = tk.StringVar(value=f.style)
        W.Chips(side, style, [("", "Same as AI tab"), ("smart", "Smart"), ("hop", "Hop")],
                columns=3).pack(fill="x")
        style.trace_add("write", lambda *a: changed(style=style.get())
                        if style.get() != f.style else None)
        W.label(side, "No fixed patterns: the AI goes for the best tokens it sees and the "
                "flowers it left longest, and turns back before edges and walls.",
                font=T.F.small, fg=T.MUTED, wraplength=320).pack(fill="x", pady=(6, 0))

        right = tk.Frame(self.detail, bg=T.CARD)
        right.pack(fill="x", pady=(16, 0))
        grid = tk.Frame(right, bg=T.CARD)
        grid.pack(fill="x", pady=(10, 0))
        grid.columnconfigure(0, weight=1, uniform="g")
        grid.columnconfigure(1, weight=1, uniform="g")
        mins, bag = tk.DoubleVar(value=f.gather_minutes), tk.IntVar(value=f.max_backpack)
        sliders = [
            ("Leave after", mins, 1, 60, 1, lambda v: f"{int(v)} min", "gather_minutes"),
            ("Or backpack at", bag, 10, 100, 5, lambda v: f"{int(v)}%", "max_backpack"),
        ]
        for i, (text, var, lo, hi, step, fmt, attr) in enumerate(sliders):
            W.Slider(grid, text, var, lo, hi, step, fmt,
                     command=lambda a=attr, v=var: changed(**{a: v.get()})).grid(
                row=i // 2, column=i % 2, sticky="ew", padx=(0 if i % 2 == 0 else 20, 0),
                pady=(0, 12))

        segs = tk.Frame(right, bg=T.CARD)
        segs.pack(fill="x")
        ret = tk.StringVar(value=f.return_method)
        box = tk.Frame(segs, bg=T.CARD)
        box.pack(side="left", padx=(0, 24))
        W.caps(box, "Go home by").pack(fill="x", pady=(0, 4))
        W.Segmented(box, ret, [("walk", "Walking"), ("reset", "Reset")],
                    command=lambda: changed(return_method=ret.get())).pack(anchor="w")
        W.label(right, "Walking home keeps your pollen; a reset empties the bag."
                + (f" From {f.name} it always resets."
                   if constants.goes_home_by(f.name, "walk") == "reset" else ""),
                font=T.F.small, fg=T.MUTED).pack(fill="x", pady=(4, 0))

        adv = tk.Frame(right, bg=T.CARD)
        adv.pack(fill="x", pady=(4, 0))
        self._adv_entries = []
        for attr, text in [("turn_camera", "Camera turns")]:
            cell = tk.Frame(adv, bg=T.CARD)
            cell.pack(side="left", padx=(0, 16))
            W.label(cell, text, font=T.F.small, fg=T.MUTED).pack(fill="x")
            var = tk.StringVar(value=str(getattr(f, attr)))
            W.entry(cell, var, width=7).pack(anchor="w", ipady=3)
            self._adv_entries.append((f, attr, var))
        self.draw_preview()

    def _changed(self, f: FieldSlot) -> Callable[..., None]:
        def apply(**values):
            for k, v in values.items():
                setattr(f, k, v)
            self.app.mark_dirty()
            self.draw_preview()
            if "name" in values or "style" in values \
                    or "gather_minutes" in values or "max_backpack" in values:
                self._refresh_list_text()
        return apply

    def _refresh_list_text(self) -> None:
        # Cheap: rebuild the card list without touching the detail panel.
        fields = self.app.cfg.gather.fields
        cards = self.list_box.winfo_children()
        for card, f in zip(cards, fields):
            txt = card.winfo_children()[1]
            labels = txt.winfo_children()
            if len(labels) >= 2:
                labels[0].configure(text=nice(f.name))
                labels[1].configure(text=_field_summary(f, self.app.cfg))

    def draw_preview(self) -> None:
        fields = self.app.cfg.gather.fields
        if not fields or not hasattr(self, "preview"):
            return
        f = fields[self.selected]
        c = self.preview
        c.delete("all")
        info = constants.FIELDS.get(f.name, {"size": (30, 30)})
        fw, fd = info["size"]
        box = 196
        scale = box / max(fw, fd)
        w, h = fw * scale, fd * scale
        c.configure(height=int(h) + 4)
        x0, y0 = (200 - w) / 2, 2
        c.create_rectangle(x0, y0, x0 + w, y0 + h, fill=T.FIELD_FILL, outline=T.FIELD_EDGE,
                           width=2)
        cx, cy = x0 + w / 2, y0 + h / 2
        m = 2.0 * scale
        c.create_rectangle(x0 + m, y0 + m, x0 + w - m, y0 + h - m, outline=T.FIELD_EDGE,
                           dash=(3, 3))
        c.create_oval(cx - 5, cy - 5, cx + 5, cy + 5, fill=T.SPRINKLER, outline=T.SPRINKLER)
        c.create_text(x0 + 8, y0 + h - 8, anchor="sw", font=T.F.small, fill=T.MUTED,
                      text=f"{_style_name(f, self.app.cfg)}: no fixed path")

    def commit(self) -> None:
        for f, attr, var in getattr(self, "_adv_entries", []):
            try:
                setattr(f, attr, type(getattr(f, attr))(float(var.get())))
            except ValueError:
                raise ValueError(f"'{var.get()}' isn't a number ({label_for(attr)}).") from None
        self.form.commit()


# ---------------------------------------------------------------------- log
class LogPage(Page):
    title = "Log"

    def __init__(self, app, parent):
        super().__init__(app, parent)
        body = tk.Frame(self.frame, bg=T.BG, padx=28, pady=22)
        body.pack(fill="both", expand=True)
        header(body, "Log", "Everything the macro has done this session.")
        card = W.Card(body, padding=12, bg=T.LOG_BG)
        card.pack(fill="both", expand=True)
        self.text = tk.Text(card, bg=T.LOG_BG, fg=T.LOG_TEXT, font=T.F.mono, relief="flat",
                            highlightthickness=0, state="disabled", wrap="word")
        self.text.pack(fill="both", expand=True)
        self.shown = 0

    def refresh(self) -> None:
        lines = self.app.log_lines
        if self.shown > len(lines):     # the buffer was trimmed
            self.shown = 0
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
            self.text.configure(state="disabled")
        if len(lines) > self.shown:
            self.text.configure(state="normal")
            self.text.insert("end", "\n".join(lines[self.shown:]) + "\n")
            self.text.see("end")
            self.text.configure(state="disabled")
            self.shown = len(lines)


# ------------------------------------------------------------------ helpers
def _hm(seconds: float) -> str:
    h, rem = divmod(int(seconds), 3600)
    return f"{h}h {rem // 60}m" if h else f"{rem // 60}m"


def _style_name(f: FieldSlot, cfg: Config) -> str:
    style = f.style or cfg.ai.style
    return "AI hop" if style == "hop" else "AI smart"


def _field_summary(f: FieldSlot, cfg: Config, long: bool = False) -> str:
    pat = _style_name(f, cfg)
    if long:
        return (f"{pat} · leaves at {f.max_backpack}% or {f.gather_minutes:g} min · "
                f"home by {'walking' if constants.goes_home_by(f.name, f.return_method) == 'walk' else 'reset'}")
    return f"{pat} · {f.gather_minutes:g} min · {f.max_backpack}%"


def _current_field(fields: list[FieldSlot], task: str) -> FieldSlot | None:
    task = (task or "").lower()
    for f in sorted(fields, key=lambda f: -len(f.name)):
        if f.name in task:
            return f
    return None


def _enabled_extras(cfg: Config) -> list[str]:
    out = []
    c = cfg.collect
    on = [k for k, v in c.dispensers.items() if v]
    if on:
        out.append(", ".join(nice(k) for k in on[:2]) + (f" +{len(on) - 2}" if len(on) > 2 else ""))
    bugs = [k for k, v in c.bug_runs.items() if v]
    if bugs:
        out.append("Bug runs: " + ", ".join(bugs))
    bosses = [k for k, v in c.bosses.items() if v]
    if bosses:
        out.append("Bosses: " + ", ".join(bosses))
    if c.mondo == "kill":
        out.append("Mondo Chick every hour")
    boosters = [k for k, v in c.field_boosters.items() if v]
    if boosters:
        out.append(f"{len(boosters)} field booster{'s' if len(boosters) > 1 else ''}")
    if c.extras.get("honeystorm"):
        out.append("Honeystorm")
    boards = [k for k, v in c.memory_match.items() if v]
    if boards:
        out.append("Memory match: " + ", ".join(boards))
    stops = [k for k, v in c.beesmas.items() if v]
    if stops and c.beesmas_time != "off":
        out.append(f"{len(stops)} Beesmas stop{'s' if len(stops) > 1 else ''}")
    machines = [name for name, on in (
        ("blender", any(s.item != "none" for s in c.blender)),
        ("wind shrine", any(s.item != "none" for s in c.wind_shrine)),
        ("sticker printer", c.sticker_printer != "off"),
        ("sticker stack", c.sticker_stack != "off")) if on]
    if machines:
        out.append(", ".join(machines).capitalize())
    if cfg.planters.enabled:
        out.append("Planters")
    quests = [label_for(k).replace(" bee", "").replace(" bear", "")
              for k in GIVERS if getattr(cfg.quests, k)]
    if quests:
        out.append("Quests: " + ", ".join(quests))
    if cfg.vichop.enabled:
        out.append("Vic hop")
    if any(s.enabled for s in cfg.hotbar):
        out.append(f"Hotbar: {sum(s.enabled for s in cfg.hotbar)} slots")
    if cfg.discord.webhook_url or cfg.discord.bot_token:
        out.append("Discord")
    return out
