"""Picking a fixed gathering pattern for a field, and seeing how it lies in there."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPen, QPolygonF
from PySide6.QtWidgets import QFileDialog, QWidget

from .. import constants, experimental
from ..config import FieldSlot, PatternCard
from ..core import scripts
from ..core.fieldmap import CELL
from ..core.lua import ScriptError
from ..updater import REPO
from . import theme as T
from . import widgets as W

HOW_TO = f"https://github.com/{REPO}/blob/main/docs/PATTERNS.md"
MARGIN = 2 * CELL           # studs the walk stays off the edge of most fields
OWN = "Its own"


class Plan(QWidget):
    """A field from above, with the way a pattern goes in it."""

    def __init__(self, high: int = 220):
        super().__init__()
        self.setFixedHeight(high)
        self.field, self.spots, self.problem = "", [], ""

    def put(self, slot: FieldSlot, speed: float) -> scripts.Moves | None:
        """Show this field's pattern; what it says about itself, or None if it doesn't work."""
        self.field, self.spots, self.problem, moves = slot.name, [], "", None
        info = constants.FIELDS.get(slot.name, {"size": (24, 24)})
        up = (info.get("looks", 0) + slot.turn_camera) % 8
        try:
            moves = scripts.load(slot.walk.name).play(slot.walk, speed, up)
            half = [max(0.0, n * constants.STUDS_PER_FLOWER / 2 - MARGIN) for n in info["size"]]
            x0, z0 = scripts.place(moves, (half[0], half[1]))
            self.spots = [(min(half[0], max(-half[0], x0 + x)), min(half[1], max(-half[1], z0 + z)))
                          for x, z in moves.spots]
        except ScriptError as exc:
            self.problem = str(exc)
        self.setAccessibleName(self.problem or "The way the pattern goes in the field")
        self.update()
        return moves

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        wide, high = (n * constants.STUDS_PER_FLOWER
                      for n in constants.FIELDS.get(self.field, {"size": (24, 24)})["size"])
        k = min((self.width() - 2) / wide, (self.height() - 2) / high)
        box = QRectF(0, 0, wide * k, high * k)
        box.moveCenter(QPointF(self.width() / 2, self.height() / 2))
        p.setPen(QPen(QColor(c.edge), 1))
        p.setBrush(QColor(c.panel))
        p.drawRoundedRect(box, 8, 8)
        if not self.spots:
            return
        at = box.center()
        line = QPolygonF([QPointF(at.x() + x * k, at.y() - z * k) for x, z in self.spots])
        p.setBrush(Qt.BrushStyle.NoBrush)
        pen = QPen(QColor(c.honey), 2)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawPolyline(line)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c.text))
        p.drawEllipse(line[0], 4, 4)


class PatternBox(QWidget):
    """Who picks the way in a field: the AI, or a pattern, and then which and how."""

    def __init__(self, slot: FieldSlot, speed: float, ai: QWidget, changed: Callable[[], None],
                 say: Callable[[str], None]):
        """``ai`` is shown while the AI does."""
        super().__init__()
        self.slot, self.speed, self.ai, self.changed, self.say = slot, speed, ai, changed, say
        self.who = W.Segmented("pattern" if slot.walk.name else "",
                               [("", "The AI"), ("pattern", "A fixed pattern")])
        self.who.changed.connect(self._who)
        self.inside = QWidget()
        self.box = W.column(self.inside)
        W.column(self, W.label("Who picks the way", "soft"), 6, W.row(None, self.who, None), 14, ai,
                 self.inside)
        self.render_all()

    def _who(self, who: str) -> None:
        self.slot.walk = PatternCard(name="cornerxsnake" if who else "")
        self.changed()
        self.render_all()

    def _pick(self, key: str) -> None:
        self.slot.walk = PatternCard(name=key)      # sizes of another one mean nothing here
        self.changed()
        self.render_all()

    def _set(self, name: str, value) -> None:
        setattr(self.slot.walk, name, value)
        self.changed()
        self.plan.put(self.slot, self.speed)

    def render_all(self) -> None:
        W.clear(self.box)
        card = self.slot.walk
        self.ai.setVisible(not card.name)
        self.inside.setVisible(bool(card.name))
        if not card.name:
            return
        found = scripts.files()
        names = [(k, scripts.title(k) + ("" if path.parent == scripts.BUILTIN_DIR else " (yours)"))
                 for k, path in found.items()]
        if card.name not in found:
            names.append((card.name, card.name))
        self.pick = W.Select(card.name, names, 230)
        self.pick.changed.connect(self._pick)
        add = W.Button("Add one", self.add, icon="plus", tip="A pattern in Lua, also one made for Revolution Macro")
        self.plan = Plan()
        moves = self.plan.put(self.slot, self.speed)
        for item in (W.row(None, self.pick, add, None, W.tag(experimental.TAG, experimental.NOTE)), 12):
            W.add(self.box, item)
        if moves is None:
            for item in (W.label("This pattern doesn't work, so the AI gathers here.", "strong", wrap=True), 4,
                         W.label(self.plan.problem, "muted", wrap=True)):
                W.add(self.box, item)
        else:
            for item in (self.plan, 8, W.label(
                    "It walks this way over and over and doesn't turn aside for tokens. The macro "
                    "still keeps it in the field. When a quest needs this field, the AI takes "
                    "over.", "small", wrap=True), 14, *self._shape(moves)):
                W.add(self.box, item)
        links = W.row(None, W.Button("How to write one", lambda: QDesktopServices.openUrl(QUrl(HOW_TO)),
                                     "ghost", small=True),
                      W.Button("Open the folder", self.open_folder, "ghost", small=True), None)
        W.add(self.box, 8)
        W.add(self.box, links)

    def _shape(self, moves: scripts.Moves) -> list:
        """What can be changed about it: only what makes a difference to this one."""
        card, said = self.slot.walk, moves.said
        source = scripts.read(scripts.files()[card.name])
        sliders = []
        for key, text, name in (("Length", "Length", "length"), ("Width", "Width", "width"),
                                ("Repetitions", "Rounds", "repetitions")):
            own = float(said.get(key, 1.0 if key == "Repetitions" else 4.0))
            if f"Pattern.{key}" not in source or own <= 0:
                continue
            step = 1.0 if key == "Repetitions" or own >= 2 or key == "Width" else 0.25
            slider = W.Slider(text, getattr(card, name) or own, step, max(4 * own, 4 * step), step,
                              lambda v, own=own: f"{v:g}" + (" (its own)" if abs(v - own) < 1e-6 else ""))
            slider.changed.connect(lambda v, n=name, own=own: self._set(
                n, type(getattr(PatternCard, n))(0 if abs(v - own) < 1e-6 else v)))
            sliders.append(slider)
        turn = W.Slider("Turned", card.rotation, 0, 7, 1, lambda v: f"{v * 45:g}°")
        turn.changed.connect(lambda v: self._set("rotation", int(v)))
        off = W.Slider("Off the edge", max(0.0, moves.distance), 0, 60, 2, lambda v: f"{v:g} studs")
        off.changed.connect(lambda v: self._set("distance", float(v)))
        own = said.get("Position", "center")
        where = W.Select(card.position, [("", f"{OWN} ({_place(own)})"), *(
            (p, _place(p).capitalize()) for p in scripts.POSITIONS)], 230)
        off.setVisible(moves.position != "center")
        where.changed.connect(lambda v: (self._set("position", v), off.setVisible((v or own) != "center")))
        sides = W.Tile("Left for right", card.flip_sides)
        sides.changed.connect(lambda on: self._set("flip_sides", bool(on)))
        ends = W.Tile("Up for down", card.flip_ends)
        ends.changed.connect(lambda on: self._set("flip_ends", bool(on)))
        return [W.TileGrid([*sliders, turn], 150, 24), 14, W.label("Where in the field", "soft"), 6,
                W.row(None, where, None), 8, off, 12, W.label("Flip it", "soft"), 6,
                W.TileGrid([sides, ends], 150)]

    # ------------------------------------------------------------- scripts
    def add(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self.window(), "Add a pattern", str(Path.home()),
                                              "Patterns (*.lua)")
        if not name:
            return
        try:
            key = scripts.add(Path(name))
        except ScriptError as exc:
            W.tell(self.window(), "That pattern doesn't work", str(exc))
            return
        self._pick(key)
        self.say(f"Added {scripts.title(key)}")

    def open_folder(self) -> None:
        folder = scripts.own_dir()
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def _place(position: str) -> str:
    return "middle" if position == "center" else position.replace("-", " ")
