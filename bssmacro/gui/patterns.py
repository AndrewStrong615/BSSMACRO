"""Picking a fixed gathering pattern for a field, and seeing how it lies in there."""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPen, QPolygonF
from PySide6.QtWidgets import QFileDialog, QGridLayout, QSizePolicy, QWidget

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
# What the window's search finds in here, each spelled as it is on screen or in the menu.
FINDS = ("Length", "Width", "Rounds", "Distance", "Rotation", "Position", "Flip",
         "More for this pattern", "Copy", "Paste", "Reset to default", "Add a pattern",
         "Open the pattern folder", "How to write a pattern")
FLIPS = [("", "None"), ("sides", "Left and right"), ("ends", "Front and back"), ("both", "Both")]


class Plan(QWidget):
    """A field from above, with the way a pattern goes in it."""

    def __init__(self, wide: int = 150, high: int = 190):
        super().__init__()
        self.setFixedSize(wide, high)
        self.field, self.spots, self.sprinklers, self.problem = "", [], [], ""
        self.setToolTip("How the pattern lies in the field. The small dot is where it begins, and blue is your sprinkler")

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
            at = scripts.sprinkler(moves, (half[0], half[1]))
            self.sprinklers = [inside(at[0] + x, at[1] + z) for x, z in sprinklers]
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
        p.drawEllipse(line[0], 3.5, 3.5)
        p.setBrush(QColor(T.FLOWERS["blue"]))
        p.setPen(QPen(QColor(c.panel), 2))
        for x, z in self.sprinklers:
            p.drawEllipse(QPointF(at.x() + x * k, at.y() - z * k), 5, 5)


def number(now: float | None, put: Callable[[float | None], None], low: float, high: float, unit: str = "",
           empty: str | None = None, whole: bool = False) -> W.Entry:
    """A box for a number, which ``put`` gets if it's a fine one. ``empty`` is what an empty
    box says, if it may be; ``put`` gets None then."""
    box = W.Entry("" if now is None else f"{now:g}", 96, unit if now is not None else "", hint=empty or "")

    def typed(text: str) -> None:
        text = text.strip().replace(",", ".")
        try:
            n = float(text) if text else None
            fine = empty is not None if n is None else low <= n <= high and (not whole or n == int(n))
        except (ValueError, OverflowError):     # not a number, or no end to it
            fine = False
        box.unit = unit if text else ""
        box.set_bad(not fine)
        if fine:
            put(n)
    box.textEdited.connect(typed)
    return box


def grid(boxes: list[tuple[str, QWidget]], across: int = 3) -> QGridLayout:
    """Boxes with their names above them, in even columns from edge to edge."""
    out = QGridLayout()
    out.setHorizontalSpacing(12)
    out.setVerticalSpacing(14)
    for i in range(across):
        out.setColumnStretch(i, 1)
        out.setColumnMinimumWidth(i, 96)
    for i, (name, w) in enumerate(boxes):
        w.setAccessibleName(name)
        w.setMinimumWidth(96)
        w.setMaximumWidth(1000)
        w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        out.addLayout(W.column(None, W.label(name, "soft"), 6, w), i // across, i % across)
    return out


class PatternBox(QWidget):
    """What gathers in a field: the AI or a pattern, and how that lies there. Laid out as
    Revolution Macro's field card: a list to pick from, a few boxes, and a menu."""

    copied: FieldSlot | None = None     # by Copy, for any other field

    def __init__(self, slot: FieldSlot, cfg: Config, ai: QWidget, changed: Callable[[], None],
                 pasted: Callable[[], None], say: Callable[[str], None], plan: Plan):
        """``ai`` is shown while the AI gathers, ``plan`` while a pattern does. ``pasted``:
        more than the pattern changed."""
        super().__init__()
        self.slot, self.cfg, self.ai, self.changed, self.pasted, self.say, self.plan = \
            slot, cfg, ai, changed, pasted, say, plan
        self.tag = W.tag(experimental.TAG, experimental.NOTE)
        self.head, self.inside = W.row(), QWidget()
        self.box = W.column(self.inside)
        W.column(self, W.row(None, W.label("Pattern", "soft"), self.tag, None), 6, self.head, self.inside)
        self.render_all()

    def _pick(self, key: str) -> None:
        self.slot.walk = PatternCard(name=key)      # sizes of another one mean nothing here
        self.changed()
        self.render_all()

    def _set(self, name: str, value) -> None:
        setattr(self.slot.walk, name, value)
        self.changed()
        self._show()

    def _show(self) -> scripts.Moves | None:
        return self.plan.put(self.slot, self.cfg.character.walkspeed, sprinkler_spots(
            self.cfg.gather.sprinkler, self.cfg.gather.sprinkler_spacing))

    def render_all(self) -> None:
        W.clear(self.head)
        W.clear(self.box)
        card = self.slot.walk
        for w in (self.inside, self.tag):
            w.setVisible(bool(card.name))
        self.ai.setVisible(not card.name)
        self.plan.hide()
        found = scripts.files()
        names = [("", "AI gathering"), *(
            (k, scripts.title(k) + ("" if path.parent == scripts.BUILTIN_DIR else " (yours)"))
            for k, path in found.items())]
        if card.name and card.name not in found:
            names.append((card.name, card.name))
        self.pick = W.Select(card.name, names)
        self.pick.setAccessibleName("Pattern")
        self.pick.setMaximumWidth(1000)
        self.pick.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.pick.changed.connect(self._pick)
        self.more = W.Button("", self._menu, icon="ellipsis", tip="More for this pattern")
        for item in (self.pick, self.more):
            W.add(self.head, item)
        if not card.name:
            return
        moves = self._show()
        W.add(self.box, 16)
        if moves is None:
            W.add(self.box, W.label("This pattern doesn't work, so the AI gathers here.", "strong", wrap=True))
            W.add(self.box, 4)
            W.add(self.box, W.label(self.plan.problem, "muted", wrap=True))
            return
        self.plan.show()
        W.add(self.box, grid(self._boxes(moves)))

    def _boxes(self, moves: scripts.Moves) -> list[tuple[str, QWidget]]:
        """What can be set, by name. A size the pattern doesn't ask for isn't there."""
        card, said = self.slot.walk, moves.said
        source = scripts.read(scripts.files()[card.name])
        out: list[tuple[str, QWidget]] = []
        for text, name, key, own, most in (("Length", "length", "Length", 4.0, 200),
                                           ("Width", "width", "Width", 4.0, 200),
                                           ("Rounds", "repetitions", "Repetitions", 1.0, 50)):
            if f"Pattern.{key}" in source:
                own = float(said.get(key, own))
                out.append((text, self._number(name, getattr(card, name) or own, own, 0.05 if key != "Repetitions" else 1, most)))
        own = float(max(0.0, said.get("Distance", 0.0)))
        off = self._number("distance", moves.distance, own, 0, 100, "studs")
        off.setEnabled(moves.position != "center")      # nothing to stay off there
        off.setToolTip("How far it stays off the edge of the field")
        own_place = said.get("Position", "center")

        def put(v: str) -> None:
            self._set("position", "" if v == own_place else v)
            off.setEnabled(v != "center")
        where = W.Select(moves.position, [(p, _place(p)) for p in scripts.POSITIONS])
        where.setToolTip("Your sprinkler goes in the middle of the pattern, so this moves it too")
        where.changed.connect(put)
        place = [("Position", where), ("Distance", off)]
        if len(set(moves.spots)) == 1:
            return out + place              # it stands still
        turn = W.Select(str(card.rotation), [(str(n), f"{n * 45}°") for n in range(8)])
        turn.changed.connect(lambda v: self._set("rotation", int(v)))
        flip = W.Select("both" if card.flip_sides and card.flip_ends else "sides" if card.flip_sides
                        else "ends" if card.flip_ends else "", FLIPS)

        def flipped(v: str) -> None:
            card.flip_ends = v in ("ends", "both")
            self._set("flip_sides", v in ("sides", "both"))
        flip.changed.connect(flipped)
        return [*out, ("Rotation", turn), *place, ("Flip", flip)]

    def _number(self, name: str, now: float, own: float, low: float, high: float, unit: str = "") -> W.Entry:
        """A box for one of the card's numbers. Empty is the pattern's own."""
        none = getattr(PatternCard, name)
        return number(now, lambda n: self._set(name, type(none)(none if n in (None, own) else n)),
                      low, high, unit, f"{own:g}", whole=type(none) is int)

    # ---------------------------------------------------------------- menu
    def _menu(self) -> None:
        menu = W.popup_menu(self.more)
        for text, do in self.actions():
            if do is None:
                menu.addSeparator()
            else:
                menu.addAction(text).triggered.connect(lambda _=False, do=do: do())
        menu.popup(self.more.mapToGlobal(QPoint(0, self.more.height() + 4)))

    def actions(self) -> list[tuple[str, Callable[[], None] | None]]:
        out = [("Copy", self.copy)]
        if PatternBox.copied is not None:
            out.append(("Paste", self.paste))
        if self.slot.walk.name:
            out.append(("Reset to default", lambda: self._pick(self.slot.walk.name)))
        return [*out, ("", None), ("Add a pattern", self.add), ("Open the pattern folder", self.open_folder),
                ("How to write a pattern", lambda: QDesktopServices.openUrl(QUrl(HOW_TO)))]

    def copy(self) -> None:
        PatternBox.copied = copy.deepcopy(self.slot)
        self.say("Copied. Pick another field and paste it there")

    def paste(self) -> None:
        """All but which field it is, and which way the camera should look there."""
        theirs = copy.deepcopy(PatternBox.copied)
        for name in ("walk", "style", "gather_minutes", "max_backpack", "return_method"):
            setattr(self.slot, name, getattr(theirs, name))
        self.say(f"Pasted from {theirs.name.title()}")
        self.pasted()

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
    return "Middle" if position == "center" else position.replace("-", " ").capitalize()
