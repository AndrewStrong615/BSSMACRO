"""The pictures of the fields: their real flower grids, from ``constants.FIELDS``."""

from __future__ import annotations

import random
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QTransform,
)

from .. import constants
from . import theme as T

# Which flowers grow in a field of each colour, in tenths.
GROWS = {"blue": ("blue",) * 7 + ("white",) * 2 + ("red",),
         "red": ("red",) * 7 + ("white",) * 2 + ("blue",),
         "white": ("white",) * 7 + ("blue", "red", "white"),
         "mixed": ("blue", "red", "white") * 3 + ("white",)}


def colour_of(field: str) -> str:
    return constants.FIELDS.get(field, {}).get("color", "mixed")


def hue(field: str) -> str:
    """The colour that stands for a field."""
    kind = colour_of(field)
    return T.C.honey if kind == "mixed" else T.FLOWERS[kind]


def _flower(p: QPainter, x: float, y: float, s: float, kind: str, tier: int, shade: float
            ) -> None:
    petal = T.mix(T.FLOWERS[kind], "#10201A", shade)
    r = s * (0.17 + 0.035 * tier)
    p.setBrush(petal)
    if s < 7:
        p.drawEllipse(QPointF(x, y), r * 1.7, r * 1.7)
        return
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        p.drawEllipse(QPointF(x + dx * r * 0.85, y + dy * r * 0.85), r, r)
    p.setBrush(QColor("#FFD34D" if kind != "white" else "#F2B632"))
    p.drawEllipse(QPointF(x, y), r * 0.6, r * 0.6)


@lru_cache(maxsize=80)
def _grid(field: str, cols: int, rows: int, cell: float, scale: float, theme: str) -> QPixmap:
    """``cols`` x ``rows`` flowers of a field. The same field always grows the same."""
    pix = QPixmap(int(cols * cell * scale), int(rows * cell * scale))
    pix.setDevicePixelRatio(scale)
    pix.fill(QColor(T.C.leaf))
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    rnd = random.Random(field)
    grows = GROWS[colour_of(field)]
    for y in range(rows):
        for x in range(cols):
            if (x + y) % 2:
                p.fillRect(QRectF(x * cell, y * cell, cell, cell), QColor(T.C.leaf2))
            _flower(p, (x + 0.5) * cell, (y + 0.5) * cell, cell, rnd.choice(grows),
                    rnd.randint(0, 2), rnd.choice((0, 0, 0.06, 0.14)))
    p.end()
    return pix


def _scale(p: QPainter) -> float:
    return p.device().devicePixelRatioF()


def draw_swatch(p: QPainter, field: str, box: QRectF) -> None:
    """Three by three of its flowers."""
    p.save()
    path = QPainterPath()
    path.addRoundedRect(box, box.width() * 0.26, box.width() * 0.26)
    p.setClipPath(path)
    p.drawPixmap(box, _grid(field, 3, 3, 16, 2 * _scale(p), T.name), QRectF())
    p.restore()


def draw_field(p: QPainter, field: str, box: QRectF, marks: bool = True) -> None:
    """The whole field, as many flowers wide and long as in the game."""
    cols, rows = constants.FIELDS.get(field, {}).get("size", (24, 24))
    cell = min(box.width() / cols, box.height() / rows)
    w, h = cols * cell, rows * cell
    at = QRectF(box.center().x() - w / 2, box.center().y() - h / 2, w, h)
    p.save()
    path = QPainterPath()
    path.addRoundedRect(at, 10, 10)
    p.setClipPath(path)
    p.drawPixmap(at, _grid(field, cols, rows, cell, _scale(p), T.name), QRectF())
    if marks:
        edge = 2 * cell
        inner = at.adjusted(edge, edge, -edge, -edge)
        shade = QPainterPath()
        shade.addRect(at)
        safe = QPainterPath()
        safe.addRoundedRect(inner, 6, 6)
        p.fillPath(shade - safe, T.color("#0B1410", 0.42))
        pen = QPen(T.color("#FFFFFF", 0.85), 1.4, Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([4, 4])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(safe)
        mid = at.center()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.color("#0B1410", 0.45))
        p.drawEllipse(mid, 13, 13)
        p.setPen(QPen(QColor("#FFFFFF"), 2.4))
        p.setBrush(QColor(T.C.honey))
        p.drawPolygon(T.hexagon(mid.x(), mid.y(), 8))
    p.restore()


@lru_cache(maxsize=12)
def _ground(field: str, w: int, h: int, scale: float, theme: str) -> QPixmap:
    """The field from a bee's height, fading into the card at the left and the top."""
    out = QPixmap(int(w * scale), int(h * scale))
    out.setDevicePixelRatio(scale)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if field:
        cell, cols, rows = 40, 20, 14
        flat = _grid(field, cols, rows, cell, 1.0, theme)
        fw, fh = cols * cell, rows * cell
        # Where the corners of the ground end up: far edge narrow, near edge wide.
        to = [QPointF(w * 0.20, h * 0.10), QPointF(w * 0.93, h * 0.10),
              QPointF(w * 1.45, h * 1.25), QPointF(-w * 0.45, h * 1.25)]
        view = QTransform.quadToQuad(QPolygonF([QPointF(0, 0), QPointF(fw, 0), QPointF(fw, fh),
                                                QPointF(0, fh)]), QPolygonF(to))
        p.setTransform(view, True)
        p.drawPixmap(0, 0, flat)
        p.resetTransform()
    else:                               # not in a field: the hive's comb
        r, n = 21.0, 0
        rnd = random.Random(7)
        for j in range(int(h / (r * 1.5)) + 2):
            for i in range(int(w / (r * 1.732)) + 2):
                full = rnd.random()
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.color(T.mix(T.C.honey_lo, T.C.honey, full),
                                   0.95 if full > 0.45 else 0.16))
                p.drawPolygon(T.hexagon(i * r * 1.732 + (r * 0.866 if j % 2 else 0),
                                        j * r * 1.5, r - 2))
                n += 1
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    side = QLinearGradient(0, 0, w, 0)
    side.setColorAt(0, QColor(0, 0, 0, 0))
    side.setColorAt(0.25, QColor(0, 0, 0, 40))
    side.setColorAt(0.6, QColor(0, 0, 0, 200))
    side.setColorAt(1, QColor(0, 0, 0, 255))
    p.fillRect(0, 0, w, h, side)
    down = QLinearGradient(0, h * 0.08, 0, h * 0.55)
    down.setColorAt(0, QColor(0, 0, 0, 0 if field else 160))
    down.setColorAt(1, QColor(0, 0, 0, 255))
    p.fillRect(0, 0, w, h, down)
    p.end()
    return out


def draw_ground(p: QPainter, field: str, box: QRectF) -> None:
    pix = _ground(field, int(box.width()), int(box.height()), _scale(p), T.name)
    p.drawPixmap(box.topLeft(), pix)
