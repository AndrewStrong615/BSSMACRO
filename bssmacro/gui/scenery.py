"""The pictures of the game: its fields, places and items, from ``web/game``.

``tools/game_pictures.py`` cuts them out of the macro's own shots. The Live view page
shows the same ones. Fields the player has gathered in show the pictures of that instead
(``album.py``): small ones another each time the window or a page opens, large ones by turns."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPixmap

from .. import album, constants
from . import theme as T

GAME = Path(__file__).parent.parent / "web" / "game"


def colour_of(field: str) -> str:
    return constants.FIELDS.get(field, {}).get("color", "mixed")


def hue(field: str) -> str:
    """The colour that stands for a field."""
    kind = colour_of(field)
    return T.C.honey if kind == "mixed" else T.FLOWERS[kind]


def file(name: str) -> str:
    return name.replace(" ", "_")


own = True                  # the player's own pictures, or only the built-in ones
_visit = 0


def look_again() -> None:
    """A page opens: other small pictures, and see what the macro has added."""
    global _visit
    _visit += 1
    _album.cache_clear()


@lru_cache(maxsize=40)
def _album(name: str) -> list[Path]:
    """The player's own of a field, the newest first."""
    return album.shots(name)[::-1]


def shots(name: str) -> list[Path]:
    """The pictures there are of a field (or of another place: always one)."""
    field = name.removesuffix("_s")
    mine = _album(field) if own and field.replace("_", " ") in constants.FIELDS else []
    return [f for f in mine if f.is_file()] or [GAME / f"{name}.jpg"]


def shot(name: str, turn: int | None = None) -> Path:
    there = shots(name)
    return there[(_visit if turn is None else turn) % len(there)]


def has(name: str) -> bool:
    return any((GAME / f"{name}.{end}").is_file() for end in ("png", "jpg"))


@lru_cache(maxsize=60)
def _item(name: str) -> QPixmap:
    """An item cut out of the game."""
    return QPixmap(str(GAME / f"{name}.png"))


@lru_cache(maxsize=10)
def symbol(name: str, colour: str) -> QPixmap:
    """One of the game's white symbols, in a colour."""
    pix = QPixmap(_item(name))
    p = QPainter(pix)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    p.fillRect(pix.rect(), QColor(colour))
    p.end()
    return pix


def item(name: str) -> QPixmap | None:
    """The picture of an item from the hotbar, or None: we have no shot of some."""
    nectar = name.removesuffix(" vial")
    if nectar in T.NECTARS:
        return symbol(f"nectar_{nectar}", T.NECTARS[nectar])
    return _item(file(name)) if has(file(name)) else None


def _scale(p: QPainter) -> float:
    return p.device().devicePixelRatioF()


@lru_cache(maxsize=160)
def _filled(file: Path, w: int, h: int, up: float) -> QPixmap:
    """A shot scaled once to fill ``w`` by ``h`` pixels; ``up`` is what to keep when it's too
    tall (0 its top, 1 its bottom)."""
    pix = QPixmap(str(file))
    if pix.isNull():
        return pix
    if file.parent != GAME and w <= pix.width() // 6:       # small: only the middle, or it's a blur
        across, down = pix.width() // 2, pix.height() * 3 // 5
        pix = pix.copy((pix.width() - across) // 2, (pix.height() - down) // 2, across, down)
    pix = pix.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                     Qt.TransformationMode.SmoothTransformation)
    return pix.copy((pix.width() - w) // 2, int((pix.height() - h) * up), w, h)


def draw_shot(p: QPainter, name: str, box: QRectF, radius: float = 10, up: float = 0.4,
              turn: int | None = None) -> None:
    """A shot of the game, filling a box with round corners."""
    s = _scale(p)
    path = QPainterPath()
    path.addRoundedRect(box, radius, radius)
    p.save()
    p.setClipPath(path)
    p.fillRect(box, QColor(T.C.raised))
    pix = _filled(shot(name, turn), round(box.width() * s), round(box.height() * s), up)
    if not pix.isNull():
        p.drawPixmap(box, pix, QRectF(pix.rect()))
    p.restore()


def draw_item(p: QPainter, name: str, box: QRectF) -> None:
    """An item, or a small shot, in a square."""
    if (GAME / f"{name}.png").is_file():
        pix = _item(name)
        p.drawPixmap(box, pix, QRectF(pix.rect()))
    else:
        draw_shot(p, name, box, box.width() * 0.26)


def draw_swatch(p: QPainter, field: str, box: QRectF) -> None:
    """What stands out in a field, small."""
    draw_shot(p, file(field) + "_s", box, box.width() * 0.26)


def draw_field(p: QPainter, field: str, box: QRectF, radius: float = 10,
               turn: int | None = None) -> None:
    draw_shot(p, file(field), box, radius, turn=turn)


@lru_cache(maxsize=12)
def _ground(file: Path, w: int, h: int) -> QPixmap:
    """A shot that fades into the card at the left."""
    pix = _filled(file, w, h, 0.35)
    if pix.isNull():
        return pix
    out = QPixmap(w, h)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.drawPixmap(0, 0, pix)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    side = QLinearGradient(0, 0, w, 0)
    for at, much in ((0, 0), (0.18, 70), (0.42, 215), (0.6, 255)):
        side.setColorAt(at, QColor(0, 0, 0, much))
    p.fillRect(0, 0, w, h, side)
    p.end()
    return out


def draw_ground(p: QPainter, field: str, box: QRectF, turn: int | None = None) -> None:
    """Where it is: the field, or the hives when it isn't in one."""
    s = _scale(p)
    pix = _ground(shot(file(field) or "hive", turn), round(box.width() * s), round(box.height() * s))
    if not pix.isNull():
        p.drawPixmap(box, pix, QRectF(pix.rect()))
