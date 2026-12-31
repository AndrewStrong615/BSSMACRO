"""The Planters page, laid out like Revolution Macro's: automatic (nectar goals
in percent, by priority) or manual (a schedule of your own), with the three
planter cycles on a timeline."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPen
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from .. import experimental, materials, planting
from ..config import NECTAR_PRESETS, PlanterCycle, PlanterTrack, nectar_goals
from ..planterdata import FIELD_PLANTERS, NECTAR_FIELDS, PLANTERS
from ..state import State
from ..tasks.planters import load_garden, nectar_levels
from ..words import nice
from . import scenery
from . import theme as T
from . import widgets as W
from .pages import WIDE, Page

if TYPE_CHECKING:
    from .app import App

ROW_H, AXIS_H, LEFT = 60, 26, 74        # the timeline's rows, its hours, its row names
AHEAD = 48                              # hours the goals' forecast looks ahead
TABS = [("goals", "Nectar goals"), ("harvest", "Harvest"), ("fields", "Fields"),
        ("planters", "Planter fields")]


def _hours(h: float) -> str:
    return f"{h:g} h" if h >= 1 else f"{h * 60:.0f} min"


def _clock(h: float) -> str:
    """"8:15 AM" for 8.25 hours after midnight."""
    minutes = round(h * 60) % (24 * 60)
    return f"{(minutes // 60 - 1) % 12 + 1}:{minutes % 60:02d} {'AM' if minutes < 720 else 'PM'}"


def _switch(value: bool, text: str, changed, new: bool = False
            ) -> tuple[W.QHBoxLayout, W.Toggle]:
    """A switch with its text on the right of it. ``new``: never tried in Roblox."""
    t = W.Toggle(value, text)
    t.changed.connect(changed)
    line = W.row(None, t, W.label(text, "soft"), gap=10)
    if new:
        line.addWidget(W.tag(experimental.TAG, experimental.NOTE))
    return line, t


class Timeline(QWidget):
    """The three planter cycles over the next hours."""

    picked = Signal(int)

    def __init__(self):
        super().__init__()
        self.bars: list[tuple[planting.Bar, bool]] = []     # with whether it's out now
        self.span = 12
        self.setFixedHeight(planting.CYCLES * ROW_H + AXIS_H)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def put(self, bars: list[tuple[planting.Bar, bool]], span: int) -> None:
        self.bars, self.span = bars, span
        self.update()

    def mousePressEvent(self, event) -> None:
        cycle = int(event.position().y() // ROW_H)
        if cycle < planting.CYCLES:
            self.picked.emit(cycle)

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        wide, bottom = self.width() - LEFT - 2, planting.CYCLES * ROW_H
        per_hour = wide / self.span
        small, bold = T.font(14), T.font(15, 600)
        p.setFont(small)
        for i in range(planting.CYCLES):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.panel))
            p.drawRoundedRect(QRectF(LEFT, i * ROW_H + 3, wide, ROW_H - 6), 8, 8)
            p.setPen(QColor(c.muted))
            p.drawText(QRectF(0, i * ROW_H, LEFT, ROW_H), Qt.AlignmentFlag.AlignVCenter,
                       f"Cycle {i + 1}")
        for h in range(0, self.span + 1, self.span // 6):
            x = LEFT + h * per_hour
            p.setPen(QPen(QColor(c.line), 1))
            if 0 < h < self.span:
                p.drawLine(int(x), 3, int(x), bottom - 3)
            clock = time.strftime("%I:%M %p", time.localtime(time.time() + h * 3600)).lstrip("0")
            p.setPen(QColor(c.muted))
            where = (Qt.AlignmentFlag.AlignLeft if h == 0 else Qt.AlignmentFlag.AlignRight
                     if h == self.span else Qt.AlignmentFlag.AlignHCenter)
            left = x if h == 0 else x - 80 if h == self.span else x - 40
            p.drawText(QRectF(left, bottom + 4, 80, 18), where, clock if h else "Now")
        for bar, out in self.bars:
            x0 = LEFT + bar.start * per_hour + 1
            box = QRectF(x0, bar.cycle * ROW_H + 3, min(bar.end, self.span) * per_hour + LEFT
                         - 1 - x0, ROW_H - 6)
            hue = T.NECTARS[planting.FIELD_NECTAR[bar.field]]
            p.setPen(QPen(QColor(c.text), 1.8) if out else Qt.PenStyle.NoPen)
            p.setBrush(T.mix(c.card, hue, (0.5 if T.name == "dark" else 0.55) if out
                             else (0.36 if T.name == "dark" else 0.42)))
            p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
            for text, f, y, ink in ((nice(bar.field), bold, 8, c.text),
                                    (nice(bar.planter), small, 28, c.soft)):
                room = int(box.width() - 16)
                fits = QFontMetrics(f).elidedText(text, Qt.TextElideMode.ElideRight, room)
                if room > 24:
                    p.setFont(f)
                    p.setPen(QColor(ink))
                    p.drawText(QRectF(x0 + 9, box.top() + y - 2, room, 18),
                               Qt.AlignmentFlag.AlignVCenter, fits)


class GoalRow(QWidget):
    """A nectar, how much there is of it and the slider for how much to keep."""

    def __init__(self, page: PlantersPage, i: int, goal, last: int):
        super().__init__()
        self.hot = W.Glide(self, 0)
        grip = QWidget()
        grip.setFixedSize(16, 20)
        grip.paintEvent = lambda _e: T.draw_icon(
            W._painter(grip), "grip-vertical", QRectF(0, 2, 16, 16), QColor(T.C.muted), 2)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.colour = T.NECTARS[goal.nectar]
        self.note = W.label("", "small")
        names = QWidget()
        names.setFixedWidth(210)
        W.column(names, None, W.label(nice(goal.nectar), "strong"), self.note, None, gap=1)
        slider = W.Slider("Keep at", goal.percent, 0, 100, 5, lambda v: f"{v:g}%", self.colour)

        def moved(v: float) -> None:
            goal.percent = int(v)
            page.changed()
        slider.changed.connect(moved)
        line = W.row(self, grip, W.Symbol(f"nectar_{goal.nectar}", self.colour), names, gap=12,
                     margins=(14, 0, 8, 0))
        line.addWidget(slider, 1)
        arrows = W.column(gap=0)
        for icon, d in (("chevron-up", -1), ("chevron-down", 1)):
            b = W.Button("", lambda d=d: page._move(i, i + d), "ghost", icon, small=True,
                         tip="Higher priority" if d < 0 else "Lower priority")
            b.setFixedSize(34, 30)
            b.setEnabled(0 <= i + d <= last)
            arrows.addWidget(b)
        line.addLayout(W.column(None, None, arrows, None))

    def enterEvent(self, _event) -> None:
        self.hot.to(1)

    def leaveEvent(self, _event) -> None:
        self.hot.to(0)

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        p.setPen(QPen(T.mix(c.line, c.edge, self.hot.at), 1))
        p.setBrush(T.mix(c.panel, c.hover, 0.5 * self.hot.at))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)


class PickRow(W.Press):
    """A field or a planter to look into, with a switch for a field."""

    def __init__(self, text: str, on: bool, switch: W.Toggle | None):
        super().__init__()
        self.setText(text)
        self.on = on
        self.setFixedHeight(44)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if switch:
            W.row(self, None, switch, margins=(0, 0, 8, 0))

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c.tint) if self.on else T.color(c.hover, self.hover.at))
        p.drawRoundedRect(QRectF(self.rect()), 8, 8)
        p.setFont(T.font(15, 600 if self.on else 500))
        p.setPen(QColor(c.text if self.on else c.soft))
        p.drawText(self.rect().adjusted(12, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())
        W._focus_ring(p, self, 8)


def _art(planter: str) -> str:
    return "planter_" + scenery.file(planter)


class TrackChip(W.Press):
    """One planter in a cycle of your own schedule."""

    def __init__(self, track: PlanterTrack, on: bool, clock: bool = False):
        super().__init__()
        self.track, self.on, self.clock = track, on, clock
        self.hue = T.NECTARS[planting.FIELD_NECTAR[track.field]]

    def sizeHint(self) -> W.QSize:
        return W.QSize(200, 58)

    def paintEvent(self, _event) -> None:
        c, p, t = T.C, W._painter(self), self.track
        p.setPen(QPen(QColor(c.honey) if self.on else T.color(self.hue, 0.6), 1.6 if self.on else 1))
        p.setBrush(T.mix(c.card, self.hue, 0.16 + 0.1 * self.hover.at))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 9, 9)
        room = self.width() - 22
        long = f"{_hours(t.hours) if t.hours else 'until grown'}{' · Glitter' if t.glitter else ''}"
        first = f"{_clock(t.start)} · {nice(t.field)}" if self.clock else nice(t.field)
        for text, f, y, ink in ((first, T.font(15, 600), 10, c.text),
                                (f"{nice(t.planter)} · {long}", T.font(14), 30, c.soft)):
            p.setFont(f)
            p.setPen(QColor(ink))
            p.drawText(QRectF(11, y, room, 18), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(f).elidedText(text, Qt.TextElideMode.ElideRight, room))
        W._focus_ring(p, self, 9)


class PlantersPage(Page):
    title = "Planters"
    subtitle = "Kept growing for the nectars you want."

    def __init__(self, app: App):
        super().__init__(app)
        self.cfg = app.cfg.planters
        self.state: State | None = None         # the saved one, while the macro isn't running
        self.tab, self.span = "goals", "12"
        self.picked = {"fields": "sunflower", "planters": ""}
        self.track: tuple[int, int] | None = None       # (cycle, place) picked in manual
        self.chip: TrackChip | None = None              # its chip
        self.goal_notes: dict[str, QLabel] = {}
        self.later = QTimer(self.widget, singleShot=True, interval=120)
        self.later.timeout.connect(self.redraw)

        box = self.scrolling(WIDE)
        self.mine = W.frame()
        inside = W.column(self.mine, margins=(18, 14, 18, 18))
        line, _ = _switch(self.cfg.enabled, "Use planters", lambda on: self.set(enabled=on))
        self.mode = W.Segmented(self.cfg.mode, [("auto", "Automatic"), ("manual", "Manual")])
        self.mode.setAccessibleName("Automatic or manual")
        self.mode.changed.connect(lambda v: self.set(rebuild=True, mode=v))
        inside.addLayout(W.row(None, W.label("Your planters", "h2"), None, self.mode, 6, line))
        self.mine_note = W.label("", "muted", wrap=True)
        inside.addWidget(self.mine_note)
        inside.addSpacing(12)
        tiles = []
        for name in PLANTERS:
            tile = W.Tile(nice(name), bool(self.cfg.allowed_planters.get(name)), _art(name))
            tile.changed.connect(lambda on, n=name: self._have(n, on))
            tiles.append(tile)
        inside.addWidget(W.TileGrid(tiles, 212))
        box.addWidget(self.mine)

        # The rest shows once there's a planter to plan with.
        self.rest = QWidget()
        rest = W.column(self.rest, gap=14)
        card = W.frame()
        spans = W.Segmented(self.span, [(h, f"{h} h") for h in ("12", "24", "48")])
        spans.setAccessibleName("Hours to show")
        spans.changed.connect(self._zoom)
        self.home = W.Button("", self._bring_home, small=True)
        self.line = Timeline()
        self.line.picked.connect(self._pick_cycle)
        self.note = W.label("", "small", wrap=True)
        W.column(card, W.row(None, W.label("Schedule", "h2"), None, spans, self.home,
                             W.Button("Clear", self.clear, "ghost", small=True)),
                 14, self.line, 6, self.note, margins=(18, 14, 18, 14))
        rest.addWidget(card)
        self.body = W.column(gap=12)
        rest.addLayout(self.body)
        box.addWidget(self.rest)
        self.rebuild()

    def make_way(self, thing) -> None:
        """Open the part the search found something in, if it's there to open."""
        tab, how = thing.part, "manual" if thing.part == "manual" else "auto"
        if not tab or not self.owned() or self.cfg.mode != how:
            return
        if tab != "manual":
            self.tab = tab
            if thing.key in FIELD_PLANTERS:
                self.picked["fields"] = thing.key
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
        self.later.start()                      # a slider being dragged changes often

    def refresh(self) -> None:
        self.redraw()

    def live_state(self) -> State:
        game = getattr(self.app.engine, "game", None)
        if game is not None:
            return game.state
        if self.state is None:
            self.state = State()
        return self.state

    def _zoom(self, span: str) -> None:
        self.span = span
        self.redraw()

    def _bring_home(self) -> None:
        self.set(bring_home=not self.cfg.bring_home)
        self.redraw()

    def clear(self) -> None:
        if not W.ask(self.widget, "Clear the schedule?", "This forgets which planters are out and "
                     "starts from the beginning. Pick up the planters that are still in the "
                     "fields yourself.", "Clear schedule", danger=True):
            return
        state = self.live_state()
        for key in ("planters", "planter tracks"):
            state.data.pop(key, None)
        state.save()
        self.redraw()

    # -------------------------------------------------- your planters
    def owned(self) -> list[str]:
        return [p for p in PLANTERS if self.cfg.allowed_planters.get(p)]

    def _have(self, name: str, have: bool) -> None:
        self.cfg.allowed_planters[name] = have
        self.changed(rebuild=True)

    # ------------------------------------------------------ schedule
    def redraw(self) -> None:
        self.later.stop()
        state, span = self.live_state(), int(self.span)
        self.home.put("Place planters again" if self.cfg.bring_home else "Bring planters home")
        W.set_role(self.note, "small")
        if self.cfg.bring_home:
            self.line.put([], span)
            out = [f"{nice(p.planter)} in {nice(p.field)}" for p in load_garden(state).out]
            self.note.setText(
                "The macro harvests these now, grown or not, and places none: " + ", ".join(out)
                + ". It has to be running." if out else "No planters are out, and none are "
                "placed until you press the button again.")
            return
        here = planting.gathered(self.cfg, self.app.cfg.gather, materials.where(self.app.cfg))
        wrong = planting.problems(self.cfg, here)
        if wrong:
            self.line.put([], span)
            self.note.setText("\n".join(wrong))
            W.set_role(self.note, "bad")
            return
        garden, levels = load_garden(state), nectar_levels(state)
        at = state.data.get("planter tracks", [0] * planting.CYCLES)
        bars, course = planting.forecast(self.cfg, garden, levels, time.time(),
                                         max(span, AHEAD), at, here)
        self.line.put([(b, b.start == 0 and garden.cycles[b.cycle] is not None)
                       for b in bars if b.start < span], span)
        for nectar, lbl in self.goal_notes.items():
            line = course.get(nectar) or [0.0]
            settled = line[len(line) // 2:]
            lbl.setText(f"Now {levels.get(nectar, 0):.0f}%, forecast "
                        f"{sum(settled) / len(settled):.0f}%")
        if self.cfg.mode == "auto":
            text = ("A forecast: it's worked out again from your real nectar levels at every "
                    "harvest. Outlined ones are out now.")
        else:
            text = ("Every day at these times. Outlined ones are out now." if self.cfg.follow_clock
                    else "Each cycle repeats its planters in order. Outlined ones are out now.")
            if clashes := planting.clashes(self.cfg):
                text = " ".join(clashes) + " Only one of them gets planted, or it starts late. " \
                    + text
                W.set_role(self.note, "bad")
            lacking = {t.planter for c in self.cfg.cycles for t in c.tracks} - set(self.owned())
            if lacking:
                text += (" Skipped, because you don't have them: "
                         + ", ".join(nice(p) for p in sorted(lacking)) + ".")
        self.note.setText(text if self.cfg.enabled else "Planters are off. " + text)

    def _pick_cycle(self, cycle: int) -> None:
        """In manual, a click on a cycle's row picks that cycle."""
        if self.cfg.mode == "manual" and self.cfg.cycles[cycle].tracks:
            self.track = (cycle, 0)
            self.rebuild()

    # ---------------------------------------------------------- body
    def rebuild(self) -> None:
        W.clear(self.body)
        self.chip = None
        self.goal_notes = {}
        owned = self.owned()
        self.mine_note.setText("The macro only ever uses the ones you switch on." if owned
                               else "Start here: switch on the ones you have. The macro only "
                                    "ever uses those, and plans nothing until you've chosen.")
        self.rest.setVisible(bool(owned))
        self.mode.setVisible(bool(owned))
        if not owned:
            return
        if self.picked["planters"] not in owned:
            self.picked["planters"] = owned[0]
        card = W.frame()
        inside = W.column(card, margins=(18, 18, 18, 18))
        if self.cfg.mode == "manual":
            self._manual(inside)
        else:
            tabs = W.Segmented(self.tab, TABS)
            tabs.setAccessibleName("What to set")
            tabs.changed.connect(self._show_tab)
            self.body.addLayout(W.row(None, tabs, None))
            {"goals": self._goals, "harvest": self._harvest,
             "fields": lambda c: self._pairs(c, "fields"),
             "planters": lambda c: self._pairs(c, "planters")}[self.tab](inside)
        self.body.addWidget(card)
        self.redraw()

    def _show_tab(self, tab: str) -> None:
        self.tab = tab
        QTimer.singleShot(W.SMOOTH, self.rebuild)       # let the choice slide over first

    def _goals(self, box) -> None:
        top = W.row(gap=6)
        top.addWidget(W.label("How much of each nectar to keep, the most important first. "
                              "0% leaves one out.", "muted", wrap=True), 1)
        top.addWidget(W.label("Start from", "muted"))
        for hive in ("blue", "red", "white"):
            top.addWidget(W.Button(f"{hive.title()} hive", lambda h=hive: self._preset(h),
                                   small=True))
        box.addLayout(top)
        box.addSpacing(12)
        rows = [GoalRow(self, i, g, len(self.cfg.goals) - 1)
                for i, g in enumerate(self.cfg.goals)]
        self.goal_notes = {g.nectar: r.note for g, r in zip(self.cfg.goals, rows)}
        order = W.Reorder(rows, 70)
        order.moved.connect(self._move)
        box.addWidget(order)

    def _preset(self, hive: str) -> None:
        fields = NECTAR_PRESETS[hive][1]
        self.set(True, goals=nectar_goals(hive),
                 allowed_fields={f: f in fields for f in FIELD_PLANTERS})

    def _move(self, i: int, to: int) -> None:
        goals = self.cfg.goals
        if i != to and 0 <= to < len(goals):
            goals.insert(to, goals.pop(i))
            self.changed(rebuild=True)

    def _harvest(self, box) -> None:
        cfg = self.cfg
        how = W.Segmented(cfg.harvest, [("auto", "Automatic"), ("full", "Fully grown"),
                                        ("hours", "Between set hours")])
        how.setAccessibleName("When to harvest")
        how.changed.connect(lambda v: self.set(rebuild=True, harvest=v))
        for item in (W.label("When to harvest", "strong"), 8, W.row(None, how, None), 8, W.label(
                {"auto": "Each planter grows for as long as your goals need.",
                 "full": "Every planter stays until it's fully grown: fewer trips, "
                         "slower to reach your goals.",
                 "hours": "As automatic, but never shorter or longer than this."}[cfg.harvest],
                "small")):
            W.add(box, item)

        def slider(text, attr, lo, hi, step, fmt) -> W.Slider:
            s = W.Slider(text, getattr(cfg, attr), lo, hi, step, fmt)

            def moved(v: float) -> None:
                values = {attr: v}
                # Three planters at most: more for one leaves fewer for the other.
                if attr == "build_nectars" and v + cfg.maintain_nectars > 3:
                    values["maintain_nectars"] = 3 - v
                    other[1].set_value(3 - v)
                if attr == "maintain_nectars" and v + cfg.build_nectars > 3:
                    values["build_nectars"] = 3 - v
                    other[0].set_value(3 - v)
                self.set(**values)
            s.changed.connect(moved)
            return s
        if cfg.harvest == "hours":
            box.addSpacing(12)
            box.addLayout(W.row(None, slider("At least", "min_hours", 0.5, 16, 0.5, _hours),
                                slider("At most", "max_hours", 0.5, 16, 0.5, _hours), gap=28))
        other = [slider("Build nectars", "build_nectars", 1, 3, 1, lambda v: f"{v:g}"),
                 slider("Maintain nectars", "maintain_nectars", 0, 2, 1, lambda v: f"{v:g}")]
        for item in (18, W.line(), 16, W.row(
                None, *(W.column(None, s, W.label(text, "small", wrap=True), None, gap=2)
                        for s, text in zip(other, (
                            "Planters for nectars that are below their goal, highest priority "
                            "first.", "Planters to top up nectars that have reached it, lowest "
                            "first."))), gap=28), 16, W.line(), 16):
            W.add(box, item)
        here, _ = _switch(cfg.where_gathering, "Plant in the field you gather in",
                          lambda on: self.set(where_gathering=on), new=True)
        here.addStretch(1)
        box.addLayout(here)
        box.addSpacing(4)
        box.addWidget(W.label(
            "Bees sip from a planter in the field they're in, for much more of its nectar. That "
            "nectar is then grown only there, even if the field is off under Fields. A planter "
            "growing it in another field is harvested right away.", "small", wrap=True))
        box.addSpacing(14)
        self._loot(box)

    def _loot(self, box) -> None:
        line, _ = _switch(self.cfg.auto_loot, "Collect what a harvested planter drops",
                          lambda on: self.set(auto_loot=on))
        line.addStretch(1)
        box.addLayout(line)

    def _pairs(self, box, kind: str) -> None:
        """Fields to allow, or the player's planters; and, for the one picked, which of
        the other go with it."""
        cfg, one = self.cfg, self.picked[kind]
        groups = NECTAR_FIELDS if kind == "fields" else {"": self.owned()}
        side = QWidget()
        side.setFixedWidth(290)
        left = W.column(side, W.label(
            "Pick one of your planters to choose its fields." if kind == "planters" else
            "Switch off fields to keep planters out of, such as the one you gather in.",
            "small", wrap=True), 8, gap=2)
        for group, names in groups.items():
            if group:
                left.addSpacing(8)
                left.addWidget(W.label(nice(group), "section"))
            for name in names:
                switch = None
                if kind == "fields":
                    switch = W.Toggle(bool(cfg.allowed_fields.get(name)), nice(name))

                    def flip(on: bool, n=name) -> None:
                        cfg.allowed_fields[n] = on
                        self.changed()
                    switch.changed.connect(flip)
                item = PickRow(nice(name), name == one, switch)
                item.clicked.connect(lambda _=False, n=name: self._pick(kind, n))
                left.addWidget(item)
        left.addStretch(1)
        right = W.column(None, W.label(f"Planters for {nice(one)}" if kind == "fields"
                                       else f"Fields for the {nice(one)} planter", "h2"),
                         W.label("Best first. Switch off a pair you never want."
                                 if kind == "fields" else "Switch off a pair you never want.",
                                 "small"), 12)
        owned = self.owned()
        others = ([r[0] for r in FIELD_PLANTERS[one] if r[0] in owned] if kind == "fields"
                  else list(planting.FIELD_NECTAR))
        tiles = []
        for other in others:
            planter, field = (other, one) if kind == "fields" else (one, other)
            key = planting.pair(planter, field)
            bonus, _, full = planting.traits(planter, field)
            tile = W.Tile(nice(other), key not in cfg.blocked, _art(other) if kind == "fields"
                          else scenery.file(other) + "_s",
                          f"Nectar ×{bonus:g}, {full:g} h to grow")

            def flip_pair(on: bool, k=key) -> None:
                cfg.blocked = [b for b in cfg.blocked if b != k] + ([] if on else [k])
                self.changed()
            tile.changed.connect(flip_pair)
            tiles.append(tile)
        right.addWidget(W.TileGrid(tiles, 260))
        right.addStretch(1)
        both = W.row(None, side, gap=28)
        both.addLayout(right, 1)
        box.addLayout(both)

    def _pick(self, kind: str, name: str) -> None:
        self.picked[kind] = name
        self.rebuild()

    # -------------------------------------------------------- manual
    def _manual(self, box) -> None:
        cfg = self.cfg
        while len(cfg.cycles) < planting.CYCLES:
            cfg.cycles.append(PlanterCycle())
        if self.track and self.track[1] >= len(cfg.cycles[self.track[0]].tracks):
            self.track = None
        how = W.Segmented("clock" if cfg.follow_clock else "order",
                          [("order", "One after another"), ("clock", "By the clock")])
        how.setAccessibleName("One after another, or by the clock")
        how.changed.connect(self._follow)
        head = W.row(None, None, how, gap=10)
        if cfg.follow_clock:
            head.addWidget(W.tag(experimental.TAG, experimental.NOTE))
        head.addStretch(1)
        box.addLayout(head)
        box.addSpacing(14)
        for i, cycle in enumerate(cfg.cycles[:planting.CYCLES]):
            chips: list[QWidget] = []
            for j, t in enumerate(cycle.tracks):
                chip = TrackChip(t, self.track == (i, j), cfg.follow_clock)
                if chip.on:
                    self.chip = chip
                chip.clicked.connect(lambda _=False, at=(i, j): self._pick_track(at))
                chips.append(chip)
            line = W.row(None, W.label(f"Cycle {i + 1}", "strong"), gap=18)
            if chips:
                line.addWidget(W.TileGrid(chips, 200), 1)
            else:
                line.addWidget(W.label("Nothing in it yet.", "muted"), 1)
            line.addWidget(W.Button("Add", lambda i=i: self._add_track(i), icon="plus",
                                    small=True))
            box.addLayout(line)
            box.addSpacing(10)
            if self.track and self.track[0] == i:
                self._track_editor(box, *self.track)
                box.addSpacing(10)
        for item in (4, W.line(), 14):
            W.add(box, item)
        self._loot(box)

    def _follow(self, how: str) -> None:
        """Going over to the clock keeps the planters in their order, from now on."""
        self.cfg.follow_clock = how == "clock"
        tracks = [t for c in self.cfg.cycles for t in c.tracks]
        if self.cfg.follow_clock and not any(t.start for t in tracks):
            for cycle in self.cfg.cycles:
                at = float(int(planting.hour_of(time.time())))
                for t in cycle.tracks:
                    t.start, at = at, self._after(at, t)
        self.app.mark_dirty()
        QTimer.singleShot(W.SMOOTH, self.rebuild)

    @staticmethod
    def _after(start: float, t: PlanterTrack) -> float:
        """When a track that begins then is over, to the next quarter of an hour."""
        return -(-(start + planting.track_hours(t)) * 4 // 1) / 4 % planting.DAY

    def _pick_track(self, at: tuple[int, int]) -> None:
        self.track = None if at == self.track else at
        self.rebuild()

    def _add_track(self, i: int) -> None:
        tracks = [t for c in self.cfg.cycles for t in c.tracks]
        planters, fields = {t.planter for t in tracks}, {t.field for t in tracks}
        field = next((f for f in FIELD_PLANTERS if self.cfg.allowed_fields.get(f)
                      and f not in fields), "sunflower")
        planter = planting.best_planter(self.cfg, field, planters) or self.owned()[0]
        mine = self.cfg.cycles[i].tracks
        start = self._after(mine[-1].start, mine[-1]) if mine else \
            float(int(planting.hour_of(time.time())))
        mine.append(PlanterTrack(planter, field, start=start if self.cfg.follow_clock else 0.0))
        self.track = (i, len(self.cfg.cycles[i].tracks) - 1)
        self.changed(rebuild=True)

    def _track_editor(self, box, i: int, j: int) -> None:
        tracks = self.cfg.cycles[i].tracks
        t = tracks[j]
        card = W.frame("inset")
        inside = W.column(card, margins=(16, 14, 16, 14))

        def pick(attr: str, value) -> None:
            setattr(t, attr, value)
            self.changed(rebuild=True)

        def shift(d: int) -> None:
            tracks.insert(j + d, tracks.pop(j))
            self.track = (i, j + d)
            self.changed(rebuild=True)

        def remove() -> None:
            del tracks[j]
            self.track = None
            self.changed(rebuild=True)
        top = W.row(gap=10)
        for attr, options in (("planter", self.owned()), ("field", sorted(FIELD_PLANTERS))):
            s = W.Select(getattr(t, attr), [(o, nice(o)) for o in options], 170)
            s.setAccessibleName(attr.title())
            s.changed.connect(lambda v, a=attr: QTimer.singleShot(0, lambda: pick(a, v)))
            top.addWidget(s)
            if attr == "planter":
                top.addWidget(W.label("in", "muted"))
        top.addStretch(1)
        earlier = W.Button("Earlier", lambda: shift(-1), "ghost", small=True)
        later = W.Button("Later", lambda: shift(1), "ghost", small=True)
        earlier.setEnabled(j > 0)
        later.setEnabled(j < len(tracks) - 1)
        order = () if self.cfg.follow_clock else (earlier, later)
        for b in (*order, W.Button("Remove", remove, "ghost", "trash-2", small=True)):
            top.addWidget(b)
        inside.addLayout(top)
        inside.addSpacing(14)

        full = planting.traits(t.planter, t.field)[2]
        grown, _ = _switch(not t.hours, f"Until it's fully grown ({full:g} h)",
                           lambda on: pick("hours", 0.0 if on else max(0.5, round(full) / 2)))
        cut, _ = _switch(t.interrupt, "Stop gathering when it's due",
                         lambda on: pick("interrupt", on))
        inside.addLayout(W.row(None, grown, cut, None, gap=28))
        inside.addSpacing(8)
        glitter, _ = _switch(t.glitter, "Use a Glitter from your bag, so it grows faster",
                             lambda on: pick("glitter", on), new=True)
        inside.addLayout(W.row(None, glitter, None))

        def slider(text: str, attr: str, *how) -> None:
            s = W.Slider(text, getattr(t, attr), *how)

            def moved(v: float) -> None:
                setattr(t, attr, float(v))
                self.changed()
                if self.chip:
                    self.chip.update()
            s.changed.connect(moved)
            inside.addSpacing(12)
            inside.addWidget(s)
        if self.cfg.follow_clock:
            slider("Plant at", "start", 0, 23.75, 0.25, _clock)
        if t.hours:
            slider("Harvest after", "hours", 0.5, max(1.0, full), 0.5, _hours)
        box.addWidget(card)
