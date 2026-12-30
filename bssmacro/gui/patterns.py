"""Picking a fixed gathering pattern for a field, and seeing how it lies in there."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPen, QPolygonF
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QWidget

from .. import constants, experimental
from ..config import Config, FieldSlot, PatternCard
from ..constants import sprinkler_spots
from ..core import scripts
from ..core.lua import ScriptError
from ..updater import REPO
from . import theme as T
from . import widgets as W

HOW_TO = f"https://github.com/{REPO}/blob/main/docs/PATTERNS.md"
MARGIN = 4.0                # studs the walk stays off the edge of most fields (two of the map's squares)
OWN = "Its own"
# What the window's search finds in here, each spelled as it is on screen.
FINDS = ("Who picks the way", "Add one", "Whole size", "Length", "Width", "Rounds", "Turned", "Where in the field",
         "Off the edge", "Where the sprinkler goes", "Sprinkler off the edge", "Sprinkler spacing", "Left for right",
         "Up for down", "Copy to my other fields", "Back to its own settings", "How to write one", "Open the folder")
SIZES = {"length": "Length", "width": "Width", "repetitions": "Rounds"}
KEYS = {"length": "Length", "width": "Width", "repetitions": "Repetitions"}     # as scripts call them


class Plan(QWidget):
    """A field from above, with the way a pattern goes in it."""

    def __init__(self, high: int = 220):
        super().__init__()
        self.setFixedHeight(high)
        self.field, self.spots, self.sprinklers, self.problem = "", [], [], ""

    def put(self, slot: FieldSlot, speed: float,
            sprinklers: list[tuple[float, float]] = ()) -> scripts.Moves | None:
        """Show this field's pattern; what it says about itself, or None if it doesn't work.
        ``sprinklers``: where each goes, from the middle of them."""
        self.field, self.spots, self.sprinklers, self.problem, moves = slot.name, [], [], "", None
        info = constants.FIELDS.get(slot.name, {"size": (24, 24)})
        up = (info.get("looks", 0) + slot.turn_camera) % 8
        try:
            moves = scripts.load(slot.walk.name).play(slot.walk, speed, up)
            half = [max(0.0, n * constants.STUDS_PER_FLOWER / 2 - MARGIN) for n in info["size"]]

            def inside(x: float, z: float) -> tuple[float, float]:
                return min(half[0], max(-half[0], x)), min(half[1], max(-half[1], z))
            x0, z0 = scripts.place(moves, (half[0], half[1]))
            self.spots = [inside(x0 + x, z0 + z) for x, z in moves.spots]
            at = scripts.sprinkler(moves, slot.walk, (half[0], half[1]))
            self.sprinklers = [inside(at[0] + x, at[1] + z) for x, z in sprinklers] if at else []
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
        p.setBrush(QColor(T.FLOWERS["blue"]))
        p.setPen(QPen(QColor(c.panel), 2))
        for x, z in self.sprinklers:
            p.drawEllipse(QPointF(at.x() + x * k, at.y() - z * k), 6, 6)


class PatternBox(QWidget):
    """Who picks the way in a field: the AI, or a pattern, and then which and how."""

    def __init__(self, slot: FieldSlot, cfg: Config, ai: QWidget, changed: Callable[[], None],
                 say: Callable[[str], None]):
        """``ai`` is shown while the AI does."""
        super().__init__()
        self.slot, self.cfg, self.ai, self.changed, self.say = slot, cfg, ai, changed, say
        self.who = W.Segmented("pattern" if slot.walk.name else "",
                               [("", "The AI"), ("pattern", "A fixed pattern")])
        self.who.changed.connect(self._who)
        self.inside = QWidget()
        self.box = W.column(self.inside)
        self.tag = W.tag(experimental.TAG, experimental.NOTE)
        W.column(self, W.row(None, W.label("Who picks the way", "soft"), None, self.tag), 6,
                 W.row(None, self.who, None), 14, ai, self.inside)
        self.render_all()

    def _who(self, who: str) -> None:
        self._pick("cornerxsnake" if who else "")

    def _pick(self, key: str) -> None:
        self.slot.walk = PatternCard(name=key)      # sizes of another one mean nothing here
        self.changed()
        self.render_all()

    def _set(self, name: str, value) -> None:
        setattr(self.slot.walk, name, value)
        self.changed()
        self._show()

    def _show(self) -> scripts.Moves | None:
        """Draw it, and say in words what that comes to."""
        speed = self.cfg.character.walkspeed
        moves = self.plan.put(self.slot, speed, _sprinklers(self.cfg))
        if moves is not None:
            left, low, right, high = moves.box
            self.words.setText(f"{right - left:.0f} by {high - low:.0f} studs, about {moves.lap(speed):.0f} "
                               "seconds each time round. The dot is where it begins"
                               + (", and blue is the sprinkler." if self.plan.sprinklers else "."))
        return moves

    def render_all(self) -> None:
        W.clear(self.box)
        card = self.slot.walk
        self.ai.setVisible(not card.name)
        self.inside.setVisible(bool(card.name))
        self.tag.setVisible(bool(card.name))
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
        self.plan, self.words = Plan(), W.label("", "small", wrap=True)
        moves = self._show()
        for item in (W.row(None, self.pick, add, None), 12):
            W.add(self.box, item)
        if moves is None:
            for item in (W.label("This pattern doesn't work, so the AI gathers here.", "strong", wrap=True), 4,
                         W.label(self.plan.problem, "muted", wrap=True)):
                W.add(self.box, item)
        else:
            for item in (self.plan, 8, self.words, 4, W.label(
                    "It walks this way over and over and doesn't turn aside for tokens. The macro "
                    "still keeps it in the field. When a quest needs this field, the AI takes "
                    "over.", "small", wrap=True), 18, *self._shape(moves), 18, *self._place(moves), 18,
                    *self._sprinkler(), 18, *self._flips(), 14, self._others()):
                W.add(self.box, item)
        links = W.row(None, W.Button("How to write one", lambda: QDesktopServices.openUrl(QUrl(HOW_TO)),
                                     "ghost", small=True),
                      W.Button("Open the folder", self.open_folder, "ghost", small=True), None)
        W.add(self.box, 8)
        W.add(self.box, links)

    def _shape(self, moves: scripts.Moves) -> list:
        """How big it is. What a pattern doesn't ask for makes no difference to it."""
        card, said = self.slot.walk, moves.said
        source = scripts.read(scripts.files()[card.name])
        size = W.Slider("Whole size", round(card.size * 100), 25, 400, 5, lambda v: f"{v:g}%", zero=100)
        size.changed.connect(lambda v: self._set("size", v / 100))
        sliders, unused = [size], []
        for name, text in SIZES.items():
            key = KEYS[name]
            own = float(said.get(key, 1.0 if name == "repetitions" else 4.0))
            if f"Pattern.{key}" not in source or own <= 0:
                unused.append(text)
                continue
            whole = name == "repetitions"
            step = 1.0 if whole or own >= 8 else 0.25 if own < 2 else 0.5
            most = 20.0 if whole else max(8 * own, 10.0)
            now = getattr(card, name) or own
            slider = W.Slider(text, now, step, max(most, now), step,
                              lambda v, own=own: f"{v:g}" + (" (its own)" if abs(v - own) < 1e-6 else ""))
            slider.changed.connect(lambda v, n=name, own=own: self._set(
                n, type(getattr(PatternCard, n))(0 if abs(v - own) < 1e-6 else v)))
            sliders.append(slider)
        turn = W.Slider("Turned", card.rotation, 0, 7, 1, lambda v: f"{v * 45:g}°")
        turn.changed.connect(lambda v: self._set("rotation", int(v)))
        out = [W.TileGrid([*sliders, turn], 170, 24)]
        if unused:
            out += [4, W.label(f"This pattern has no {' or '.join(unused).lower()} of its own to set. "
                               "Whole size works for every pattern.", "small", wrap=True)]
        return out

    def _place(self, moves: scripts.Moves) -> list:
        card, own = self.slot.walk, moves.said.get("Position", "center")
        off = W.Slider("Off the edge", max(0.0, moves.distance), 0, 80, 1, _studs)
        off.changed.connect(lambda v: self._set("distance", float(v)))
        where = W.Select(card.position, [("", f"{OWN} ({_place(own)})"), *(
            (p, _place(p).capitalize()) for p in scripts.POSITIONS)], 230)
        off.setVisible(moves.position != "center")
        where.changed.connect(lambda v: (self._set("position", v), off.setVisible((v or own) != "center")))
        return [W.label("Where in the field", "soft"), 6, W.row(None, where, None), 8, off]

    def _sprinkler(self) -> list:
        card, gather = self.slot.walk, self.cfg.gather
        if gather.sprinkler == "none":
            return [W.label("Where the sprinkler goes", "soft"), 6,
                    W.label("You have none, by what's set under Your hive.", "small", wrap=True)]
        edges = [p for p in scripts.POSITIONS if p != "center"]
        where = W.Select(card.sprinkler, [
            ("", "In the middle of the pattern"), (scripts.LANDING, "Where you land in the field"),
            ("center", "Middle of the field"), *((p, _place(p).capitalize()) for p in edges)], 270)
        off = W.Slider("Sprinkler off the edge", card.sprinkler_distance, 0, 80, 1, _studs)
        off.changed.connect(lambda v: self._set("sprinkler_distance", float(v)))
        off.setVisible(card.sprinkler in edges)
        where.changed.connect(lambda v: (self._set("sprinkler", v), off.setVisible(v in edges)))
        out = [W.label("Where the sprinkler goes", "soft"), 6, W.row(None, where, None), 8, off]
        if len(_sprinklers(self.cfg)) > 1:
            apart = W.Slider("Sprinkler spacing", gather.sprinkler_spacing, 0, 40, 1, _studs)
            apart.changed.connect(self._apart)
            out += [8, apart, W.label("How far apart yours stand, in every field.", "small", wrap=True)]
        return out

    def _apart(self, studs: float) -> None:
        self.cfg.gather.sprinkler_spacing = float(studs)
        self.changed()
        self._show()

    def _flips(self) -> list:
        card = self.slot.walk
        sides = W.Tile("Left for right", card.flip_sides)
        sides.changed.connect(lambda on: self._set("flip_sides", bool(on)))
        ends = W.Tile("Up for down", card.flip_ends)
        ends.changed.connect(lambda on: self._set("flip_ends", bool(on)))
        return [W.label("Flip it", "soft"), 6, W.TileGrid([sides, ends], 170)]

    def _others(self) -> QHBoxLayout:
        copy = W.Button("Copy to my other fields", self.copy, small=True,
                        tip="The same pattern and settings in every field on your list")
        copy.setVisible(len(self.cfg.gather.fields) > 1)
        return W.row(None, copy, W.Button("Back to its own settings", lambda: self._pick(self.slot.walk.name),
                                          small=True), None)

    def copy(self) -> None:
        others = [f for f in self.cfg.gather.fields if f is not self.slot]
        theirs = [f.name.title() for f in others if f.walk.name and f.walk != self.slot.walk]
        if theirs and not W.ask(self.window(), "Copy to your other fields?",
                                f"{' and '.join(theirs)} would lose the pattern set there.", "Copy"):
            return
        for f in others:
            f.walk = dataclasses.replace(self.slot.walk)
        self.changed()
        self.say(f"Copied to {len(others)} other field{'s' * (len(others) > 1)}")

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


def _sprinklers(cfg: Config) -> list[tuple[float, float]]:
    return sprinkler_spots(cfg.gather.sprinkler, cfg.gather.sprinkler_spacing)


def _studs(v: float) -> str:
    return f"{v:g} studs"


def _place(position: str) -> str:
    return "middle" if position == "center" else position.replace("-", " ")
