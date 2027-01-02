"""The window's own widgets: drawn by hand, so they look the same everywhere and
move smoothly. Each one with a value has ``value()``, ``set_value()`` and a
``changed`` signal that only the user's own changes send."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QIntValidator, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import scenery
from . import theme as T

FAST, SMOOTH = 140, 240         # milliseconds


# ------------------------------------------------------------------- layout
def clear(layout: QLayout) -> None:
    """Take everything out of a layout, at once."""
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            clear(item.layout())


def row(parent: QWidget | QLayout | None = None, *items, gap: int = 10, margins=(0, 0, 0, 0)
        ) -> QHBoxLayout:
    return _box(QHBoxLayout, parent, items, gap, margins)


def column(parent: QWidget | QLayout | None = None, *items, gap: int = 0, margins=(0, 0, 0, 0)
           ) -> QVBoxLayout:
    return _box(QVBoxLayout, parent, items, gap, margins)


def _box(kind, parent, items, gap, margins):
    box = kind()
    box.setSpacing(gap)
    box.setContentsMargins(*margins)
    if isinstance(parent, QWidget):
        parent.setLayout(box)
    elif parent is not None:
        parent.addLayout(box)
    for item in items:
        add(box, item)
    return box


def add(box: QHBoxLayout | QVBoxLayout, item: QWidget | QLayout | int | None) -> None:
    """A widget, a layout, None for a stretch or a gap in pixels."""
    if item is None:
        box.addStretch(1)
    elif isinstance(item, int):
        box.addSpacing(item)
    elif isinstance(item, QLayout):
        box.addLayout(item)
    else:
        box.addWidget(item)


class Text(QLabel):
    """A label that wraps, as high as its lines at the width it gets. Qt's own claims
    room for a narrow one and leaves holes in the page."""

    def minimumSizeHint(self) -> QSize:
        return QSize(60, self.fontMetrics().height())


def label(text: str = "", role: str = "body", wrap: bool = False) -> QLabel:
    lbl = Text(text) if wrap else QLabel(text)
    lbl.setProperty("role", role)
    lbl.setTextFormat(Qt.TextFormat.PlainText)
    if wrap:
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        lbl.setSizePolicy(policy)
        lbl.setWordWrap(True)
    return lbl


def tag(text: str, why: str = "") -> QLabel:
    """A word in a small frame, behind a name."""
    lbl = label(text, "tag")
    lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    lbl.setToolTip(why)
    return lbl


def set_role(lbl: QLabel, role: str) -> None:
    if lbl.property("role") != role:
        lbl.setProperty("role", role)
        lbl.style().unpolish(lbl)
        lbl.style().polish(lbl)


def frame(kind: str = "card") -> QFrame:
    """A "card", an "inset" on one, or the main "panel"."""
    f = QFrame()
    f.setObjectName(kind)
    return f


def line() -> QFrame:
    f = frame("line")
    f.setFixedHeight(1)
    return f


class Glide(QVariantAnimation):
    """A number that moves to where it's sent, telling ``step`` on the way."""

    def __init__(self, owner: QWidget, start: float, step: Callable[[], None] | None = None,
                 ms: int = FAST):
        super().__init__(owner)
        self.setDuration(ms)
        self.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.at = self.goal = float(start)
        self._owner, self._step = owner, step or owner.update
        self.valueChanged.connect(self._moved)

    def _moved(self, v) -> None:
        self.at = float(v)
        self._step()

    def to(self, goal: float) -> None:
        if goal == self.goal:
            return
        self.goal = float(goal)
        self.stop()
        if not self._owner.isVisible():
            self.at = self.goal
            self._step()
            return
        self.setStartValue(self.at)
        self.setEndValue(self.goal)
        self.start()

    def jump(self, goal: float) -> None:
        self.stop()
        self.at = self.goal = float(goal)
        self._step()


def _painter(w: QWidget) -> QPainter:
    p = QPainter(w)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    return p


def _focus_ring(p: QPainter, w: QWidget, radius: float) -> None:
    """Only for the keyboard: a click doesn't leave a ring behind."""
    if w.hasFocus() and w.property("tabbed"):
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(T.C.honey), 1.6))
        p.drawRoundedRect(QRectF(w.rect()).adjusted(1, 1, -1, -1), radius, radius)


# ------------------------------------------------------------------ buttons
class Press(QAbstractButton):
    """What everything clickable shares: hover, keyboard focus and Return."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.hover = Glide(self, 0)

    def enterEvent(self, event) -> None:
        self.hover.to(1)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.hover.to(0)
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:
        self.setProperty("tabbed", event.reason() in (
            Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason))
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.update()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)


class Button(Press):
    """kind: primary, secondary, danger or ghost. ``key`` shows its hotkey."""

    def __init__(self, text: str = "", command: Callable[[], None] | None = None,
                 kind: str = "secondary", icon: str = "", key: str = "", small: bool = False,
                 tip: str = ""):
        super().__init__()
        self.kind, self.icon_name, self.key, self.small = kind, icon, key, small
        self.setText(text)
        if tip:
            self.setToolTip(tip)
            self.setAccessibleName(tip)
        if command:
            self.clicked.connect(lambda: command())
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def put(self, text: str | None = None, icon: str | None = None, key: str | None = None
            ) -> None:
        text = self.text() if text is None else text
        icon = self.icon_name if icon is None else icon
        key = self.key if key is None else key
        if (text, icon, key) != (self.text(), self.icon_name, self.key):
            self.icon_name, self.key = icon, key
            self.setText(text)
            self.updateGeometry()
            self.update()

    def _fonts(self):
        return T.font(14 if self.small else 15, 600), T.font(13, 600)

    def _parts(self) -> list[tuple[str, float]]:
        body, cap = self._fonts()
        parts = []
        if self.icon_name:
            parts.append(("icon", 17 if self.small else 18))
        if self.text():
            parts.append(("text", QFontMetrics(body).horizontalAdvance(self.text()) + 1))
        if self.key:
            parts.append(("key", QFontMetrics(cap).horizontalAdvance(self.key) + 12))
        return parts

    def sizeHint(self) -> QSize:
        parts = self._parts()
        h = 36 if self.small else 42
        if [k for k, _ in parts] == ["icon"]:
            return QSize(h, h)
        pad = 13 if self.small else 16
        return QSize(int(sum(w for _, w in parts) + 8 * (len(parts) - 1) + 2 * pad), h)

    def paintEvent(self, _event) -> None:
        c, p, h = T.C, _painter(self), self.hover.at
        fill, ink, edge = {
            "primary": (T.mix(c.honey, c.honey_hi, h), c.on_honey, None),
            "secondary": (T.mix(c.raised, c.hover, h), c.text, c.edge),
            "danger": (T.mix(c.bad_bg, c.bad, 0.16 * h), c.bad, T.mix(c.bad_bg, c.bad, 0.4)),
            "ghost": (T.color(c.hover, h), T.mix(c.soft, c.text, h), None),
        }[self.kind]
        if self.isDown():
            fill = T.mix(fill, c.bg, 0.12) if self.kind != "ghost" else QColor(c.hover)
        if not self.isEnabled():
            p.setOpacity(0.45)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = 7 if self.small else 9
        p.setPen(QPen(QColor(edge), 1) if edge else Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(r, radius, radius)
        body, cap = self._fonts()
        parts = self._parts()
        x = (self.width() - sum(w for _, w in parts) - 8 * (len(parts) - 1)) / 2
        for kind, w in parts:
            if kind == "icon":
                T.draw_icon(p, self.icon_name, QRectF(x, (self.height() - w) / 2, w, w),
                            QColor(ink), 2)
            elif kind == "text":
                p.setFont(body)
                p.setPen(QColor(ink))
                p.drawText(QRectF(x, 0, w + 2, self.height()), Qt.AlignmentFlag.AlignVCenter,
                           self.text())
            else:
                box = QRectF(x, self.height() / 2 - 11, w, 22)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.color(ink, 0.14))
                p.drawRoundedRect(box, 5, 5)
                p.setPen(T.color(ink, 0.8))
                p.setFont(cap)
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, self.key)
            x += w + 8
        _focus_ring(p, self, radius)


class Toggle(Press):
    """An on/off switch."""

    changed = Signal(bool)

    def __init__(self, value: bool = False, name: str = ""):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(bool(value))
        self.setAccessibleName(name)
        self.setFixedSize(48, 28)
        self.knob = Glide(self, float(bool(value)))
        self.toggled.connect(lambda on: self.knob.to(float(on)))
        self.clicked.connect(self.changed)

    value = QAbstractButton.isChecked
    set_value = QAbstractButton.setChecked

    def paintEvent(self, _event) -> None:
        c, p, t = T.C, _painter(self), self.knob.at
        r = QRectF(1, 1, 46, 26)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.mix(T.mix(c.off, c.muted, 0.35 * self.hover.at), c.honey, t))
        p.drawRoundedRect(r, 13, 13)
        stretch = 3 if self.isDown() else 0
        x = 4 + t * (20 - stretch)
        p.setBrush(T.color(c.shadow, 0.18))
        p.drawRoundedRect(QRectF(x, 5, 20 + stretch, 20), 10, 10)
        p.setBrush(T.mix(c.knob, "#FFFFFF", t))
        p.drawRoundedRect(QRectF(x, 4, 20 + stretch, 20), 10, 10)
        _focus_ring(p, self, 14)


class Segmented(QWidget):
    """A row of options of which one is chosen; the choice slides across."""

    changed = Signal(str)

    def __init__(self, value: str, options: Sequence[tuple[str, str]],
                 dots: dict[str, str] | None = None):
        super().__init__()
        self.options, self.dots = list(options), dots or {}
        self._value = str(value)
        self._hot = -1
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        x, w = self._cell(self._index())
        self.x_at, self.w_at = Glide(self, x, ms=SMOOTH), Glide(self, w, ms=SMOOTH)

    def value(self) -> str:
        return self._value

    def set_value(self, value: str) -> None:
        self._value = str(value)
        x, w = self._cell(self._index())
        self.x_at.to(x)
        self.w_at.to(w)
        self.update()

    def _index(self) -> int:
        return next((i for i, (v, _) in enumerate(self.options) if v == self._value), 0)

    def _widths(self) -> list[int]:
        m = QFontMetrics(T.font(15, 600))
        return [m.horizontalAdvance(t) + 26 + (14 if v in self.dots else 0)
                for v, t in self.options]

    def _cell(self, i: int) -> tuple[int, int]:
        w = self._widths()
        return 3 + sum(w[:i]), w[i]

    def sizeHint(self) -> QSize:
        return QSize(sum(self._widths()) + 6, 40)

    def _pick(self, i: int) -> None:
        if 0 <= i < len(self.options) and self.options[i][0] != self._value:
            self.set_value(self.options[i][0])
            self.changed.emit(self._value)

    def _over(self, event) -> int:
        x = event.position().x()
        return next((i for i in range(len(self.options))
                     if self._cell(i)[0] <= x < sum(self._cell(i))), -1)

    def mousePressEvent(self, event) -> None:
        self.setProperty("tabbed", False)
        self._pick(self._over(event))

    def mouseMoveEvent(self, event) -> None:
        if self._over(event) != self._hot:
            self._hot = self._over(event)
            self.update()

    def leaveEvent(self, _event) -> None:
        self._hot = -1
        self.update()

    def focusInEvent(self, event) -> None:
        self.setProperty("tabbed", event.reason() != Qt.FocusReason.MouseFocusReason)
        self.update()

    def focusOutEvent(self, _event) -> None:
        self.update()

    def keyPressEvent(self, event) -> None:
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(event.key())
        if step:
            self._pick(self._index() + step)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        c, p = T.C, _painter(self)
        p.setPen(QPen(QColor(c.line), 1))
        p.setBrush(QColor(c.panel))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)
        p.setPen(QPen(QColor(c.edge), 1))
        p.setBrush(QColor(c.hover if T.name == "dark" else c.card))
        p.drawRoundedRect(QRectF(self.x_at.at + 0.5, 3.5, self.w_at.at - 1, 33), 7, 7)
        p.setFont(T.font(15, 600))
        for i, (v, text) in enumerate(self.options):
            x, w = self._cell(i)
            on = v == self._value
            if v in self.dots:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.color(self.dots[v], 1 if on else 0.6))
                p.drawEllipse(QPointF(x + 15, 20), 4, 4)
                x, w = x + 14, w - 14
            p.setPen(QColor(c.text if on or i == self._hot else c.muted))
            p.drawText(QRectF(x, 0, w, 40), Qt.AlignmentFlag.AlignCenter, text)
        _focus_ring(p, self, 9)


class Tile(Press):
    """Something to switch on or off, as a tile with its name (and a picture)."""

    changed = Signal(bool)

    def __init__(self, text: str, on: bool = False, art: str = "", note: str = "",
                 tall: bool = False):
        """``art`` is a picture in ``web/game``. ``tall``: as high as one with a note."""
        super().__init__()
        self.setText(text)
        self.art, self.note, self.tall = art, note, tall or bool(note)
        self.setAccessibleDescription(note)
        self.setCheckable(True)
        self.setChecked(bool(on))
        self.lit = Glide(self, float(bool(on)))
        self.toggled.connect(lambda v: self.lit.to(float(v)))
        self.clicked.connect(self.changed)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(80)

    value = QAbstractButton.isChecked
    set_value = QAbstractButton.setChecked

    def sizeHint(self) -> QSize:
        return QSize(200, 62 if self.tall else 56 if self.art else 50)

    def paintEvent(self, _event) -> None:
        c, p, t = T.C, _painter(self), self.lit.at
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        base = T.mix(c.panel, c.hover, 0.7 * self.hover.at)
        p.setBrush(T.mix(base, c.tint, t))
        p.setPen(QPen(T.mix(c.line, c.honey_lo, 0.75 * t), 1))
        p.drawRoundedRect(r, 10, 10)
        x = 12.0
        if self.art:
            size = 38
            scenery.draw_item(p, self.art, QRectF(8, (self.height() - size) / 2, size, size))
            x = 55
        # The tick, in a cell of honeycomb
        cx, cy = self.width() - 21, self.height() / 2
        p.setPen(QPen(T.mix(c.edge, c.honey, t), 1.5))
        p.setBrush(T.color(c.honey, t))
        p.drawPolygon(T.hexagon(cx, cy, 9.5))
        if t > 0.05:
            p.setOpacity(t)
            T.draw_icon(p, "check", QRectF(cx - 6, cy - 6, 12, 12), QColor(c.on_honey), 3.4)
            p.setOpacity(1)
        room = self.width() - x - 38
        f = T.font(15, 500)
        text = QFontMetrics(f).elidedText(self.text(), Qt.TextElideMode.ElideRight, int(room))
        p.setFont(f)
        p.setPen(T.mix(c.soft, c.text, max(t, self.hover.at)))
        up = -10 if self.note else 0
        p.drawText(QRectF(x, up, room, self.height()), Qt.AlignmentFlag.AlignVCenter, text)
        if self.note:
            f = T.font(14)
            p.setFont(f)
            p.setPen(QColor(c.muted))
            p.drawText(QRectF(x, 11, room, self.height()), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(f).elidedText(self.note, Qt.TextElideMode.ElideRight,
                                                  int(room)))
        _focus_ring(p, self, 10)


class Door(Press):
    """Leads to a page: its picture (or icon), its name, and what's on there or what it's for."""

    def __init__(self, text: str, icon: str, note: str, on: bool = False, small: bool = False,
                 art: str = "", tag: str = ""):
        super().__init__()
        self.setText(text)
        self.icon_name, self.note, self.on, self.small = icon, note, on, small
        self.tag = tag
        self.setToolTip(tag)
        self.art = art
        self.setAccessibleDescription(note)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def put(self, note: str, on: bool) -> None:
        if (note, on) != (self.note, self.on):
            self.note, self.on = note, on
            self.setAccessibleDescription(note)
            self.update()

    def sizeHint(self) -> QSize:
        return QSize(330, 60 if self.small else 84 if self.art else 78)

    def paintEvent(self, _event) -> None:
        c, p, h = T.C, _painter(self), self.height()
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen if self.small else
                 QPen(T.mix(c.line, c.edge, self.hover.at), 1))
        p.setBrush(T.color(c.hover, 0.6 * self.hover.at) if self.small
                   else T.mix(c.card, c.hover, 0.6 * self.hover.at))
        p.drawRoundedRect(box, 11, 11)
        side = 40 if self.small else 56 if self.art else 42
        x = 6 if self.small else 14
        cell = QRectF(x, (h - side) / 2, side, side)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c.tint if self.on else c.raised))
        p.drawRoundedRect(cell, 9, 9)
        if self.art:
            edge = 0 if self.art.endswith("_s") else side * 0.1      # a shot fills it
            scenery.draw_item(p, self.art, cell.adjusted(edge, edge, -edge, -edge))
        else:
            T.draw_icon(p, self.icon_name, cell.adjusted(*(side / 4,) * 2, *(-side / 4,) * 2),
                        QColor(c.accent if self.on else c.muted), 1.9)
        left = x + side + 13
        room = int(self.width() - left - 40)
        for text, f, up, ink in ((self.text(), T.font(15, 600), -11, c.text),
                                 (self.note, T.font(14), 12, c.accent if self.on else c.muted)):
            p.setFont(f)
            p.setPen(QColor(ink))
            p.drawText(QRectF(left, up, room, h), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(f).elidedText(text, Qt.TextElideMode.ElideRight, room))
        if self.tag:
            f, after = T.font(12, 600), QFontMetrics(T.font(15, 600)).horizontalAdvance(self.text())
            wide = QFontMetrics(f).horizontalAdvance(self.tag) + 14
            if after + 8 + wide <= room:            # else the tooltip has it
                pill = QRectF(left + after + 8, h / 2 - 11 - 9.5, wide, 19)
                p.setFont(f)
                p.setPen(QPen(QColor(c.warn), 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(pill, 7, 7)
                p.drawText(pill, Qt.AlignmentFlag.AlignCenter, self.tag)
        T.draw_icon(p, "chevron-right", QRectF(self.width() - 28, h / 2 - 8, 16, 16),
                    T.mix(c.muted, c.text, self.hover.at), 2)
        _focus_ring(p, self, 11)


class TileGrid(QWidget):
    """Tiles in as many equal columns as fit."""

    def __init__(self, tiles: Iterable[QWidget] = (), least: int = 190, gap: int = 8):
        super().__init__()
        self.tiles, self.least, self.gap = list(tiles), least, gap
        for t in self.tiles:
            t.setParent(self)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def _columns(self, width: int) -> int:
        return max(1, (width + self.gap) // (self.least + self.gap))

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        if not self.tiles:
            return 0
        rows = -(-len(self.tiles) // self._columns(width))
        return rows * (self.tiles[0].sizeHint().height() + self.gap) - self.gap

    def sizeHint(self) -> QSize:
        return QSize(self.least * 2, self.heightForWidth(self.width() or self.least * 2))

    def minimumSizeHint(self) -> QSize:
        return QSize(self.least, 0)

    def resizeEvent(self, _event) -> None:
        n = self._columns(self.width())
        w = (self.width() - self.gap * (n - 1)) / n
        for i, t in enumerate(self.tiles):
            h = t.sizeHint().height()
            x = round(i % n * (w + self.gap))
            t.setGeometry(x, (i // n) * (h + self.gap), round(w), h)
        self.setMinimumHeight(self.heightForWidth(self.width()))    # not every layout asks


# ------------------------------------------------------------------- values
class Slider(QWidget):
    """A name, the value it's at, and a track to drag it along."""

    changed = Signal(float)

    def __init__(self, text: str, value: float, low: float, high: float, step: float = 1.0,
                 fmt: Callable[[float], str] = lambda v: f"{v:g}", fill: str = "",
                 zero: float | None = None):
        super().__init__()
        self.text_, self.low, self.high, self.step, self.fmt = text, low, high, step, fmt
        self.fill, self.zero = fill, low if zero is None else zero     # where the bar starts
        self._value = value
        self._held = False
        self.grow = Glide(self, 0)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(150)
        self.setAccessibleName(text)

    def value(self) -> float:
        return self._value

    def set_value(self, value: float) -> None:
        self._value = value
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(240, 52)

    def _go(self, value: float) -> None:
        value = min(self.high, max(self.low, value))
        value = round(round(value / self.step) * self.step, 4)
        value = int(value) if float(self.step).is_integer() else value
        if value != self._value:
            self._value = value
            self.update()
            self.changed.emit(value)

    def _to_mouse(self, event) -> None:
        share = (event.position().x() - 8) / max(1, self.width() - 16)
        self._go(self.low + share * (self.high - self.low))

    def mousePressEvent(self, event) -> None:
        self._held = True
        self.setProperty("tabbed", False)
        self.grow.to(1)
        self._to_mouse(event)

    def mouseMoveEvent(self, event) -> None:
        if self._held:
            self._to_mouse(event)

    def mouseReleaseEvent(self, _event) -> None:
        self._held = False
        self.grow.to(0.5 if self.underMouse() else 0)

    def enterEvent(self, _event) -> None:
        self.grow.to(0.5)

    def leaveEvent(self, _event) -> None:
        self.grow.to(1 if self._held else 0)

    def focusInEvent(self, event) -> None:
        self.setProperty("tabbed", event.reason() != Qt.FocusReason.MouseFocusReason)
        self.update()

    def focusOutEvent(self, _event) -> None:
        self.update()

    def keyPressEvent(self, event) -> None:
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Down: -1, Qt.Key.Key_Right: 1,
                Qt.Key.Key_Up: 1}.get(event.key())
        if step:
            self._go(self._value + step * self.step)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        c, p = T.C, _painter(self)
        fill = self.fill or c.honey
        p.setFont(T.font(15))
        p.setPen(QColor(c.soft))
        p.drawText(QRectF(0, 0, self.width(), 24), Qt.AlignmentFlag.AlignLeft
                   | Qt.AlignmentFlag.AlignVCenter, self.text_)
        p.setFont(T.font(15, 600))
        p.setPen(QColor(c.text))
        p.drawText(QRectF(0, 0, self.width(), 24), Qt.AlignmentFlag.AlignRight
                   | Qt.AlignmentFlag.AlignVCenter, self.fmt(self._value))
        y, w = 39.0, self.width() - 16
        x = 8 + w * (self._value - self.low) / max(1e-9, self.high - self.low)
        x = min(8 + w, max(8, x))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c.edge))
        p.drawRoundedRect(QRectF(0, y - 3, self.width(), 6), 3, 3)
        p.setBrush(QColor(fill))
        start = 0.0
        if self.zero != self.low:
            start = 8 + w * (self.zero - self.low) / (self.high - self.low)
            p.drawEllipse(QPointF(start, y), 4, 4)
        p.drawRoundedRect(QRectF(min(start, x), y - 3, abs(x - start), 6), 3, 3)
        if self.grow.at > 0:
            p.setBrush(T.color(fill, 0.22 * self.grow.at))
            p.drawEllipse(QPointF(x, y), 12, 12)
        p.setBrush(QColor(c.card))
        p.setPen(QPen(QColor(fill), 3))
        p.drawEllipse(QPointF(x, y), 8, 8)
        _focus_ring(p, self, 6)


class Entry(QLineEdit):
    """A text box, with its unit inside. Up and Down change a number."""

    def __init__(self, text: str = "", width: int = 120, unit: str = "", secret: bool = False,
                 hint: str = ""):
        super().__init__(text)
        self.unit = unit
        self.setFixedWidth(width)
        self.setPlaceholderText(hint)
        if secret:
            self.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        if unit:
            room = QFontMetrics(T.font(14)).horizontalAdvance(unit) + 8
            self.setTextMargins(0, 0, room, 0)

    def value(self) -> str:
        return self.text()

    def set_value(self, value: str) -> None:
        self.setText(str(value))

    def set_bad(self, bad: bool) -> None:
        if bool(self.property("bad")) != bad:
            self.setProperty("bad", bad)
            self.style().unpolish(self)
            self.style().polish(self)

    def keyPressEvent(self, event) -> None:
        step = {Qt.Key.Key_Up: 1, Qt.Key.Key_Down: -1}.get(event.key())
        if step and self.unit is not None:
            try:
                new = to_number(self.text()) + step
            except ValueError:
                return super().keyPressEvent(event)
            self.setText(f"{new:g}")
            self.textEdited.emit(self.text())
            return None
        return super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.unit:
            p = QPainter(self)
            p.setFont(T.font(14))
            p.setPen(QColor(T.C.muted))
            p.drawText(self.rect().adjusted(0, 0, -11, 0), Qt.AlignmentFlag.AlignRight
                       | Qt.AlignmentFlag.AlignVCenter, self.unit)


class Select(Press):
    """One of a list of options, in a menu."""

    changed = Signal(str)

    def __init__(self, value: str, options: Sequence[tuple[str, str]], width: int = 190,
                 picture: Callable[[str], QPixmap | None] = lambda _value: None):
        """``picture`` gives what to show before an option, if anything."""
        super().__init__()
        self.options, self._value, self.picture = list(options), str(value), picture
        self.setFixedSize(width, 40)
        self.clicked.connect(self._open)

    def value(self) -> str:
        return self._value

    def set_value(self, value: str) -> None:
        self._value = str(value)
        self.update()

    def _open(self) -> None:
        menu = popup_menu(self)
        menu.setMinimumWidth(self.width())
        for v, text in self.options:
            act = menu.addAction(text)
            act.setCheckable(True)
            act.setChecked(v == self._value)
            if pix := self.picture(v):
                act.setIcon(QIcon(pix))
                act.setIconVisibleInMenu(True)
            act.triggered.connect(lambda _=False, v=v: self._pick(v))
        menu.popup(self.mapToGlobal(QPoint(0, self.height() + 4)))

    def _pick(self, value: str) -> None:
        if value != self._value:
            self.set_value(value)
            self.changed.emit(value)

    def paintEvent(self, _event) -> None:
        c, p = T.C, _painter(self)
        p.setPen(QPen(T.mix(c.edge, c.muted, self.hover.at), 1))
        p.setBrush(QColor(c.panel))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        text = next((t for v, t in self.options if v == self._value), self._value)
        f = T.font(15)
        p.setFont(f)
        p.setPen(QColor(c.text))
        left = 11
        if pix := self.picture(self._value):
            p.drawPixmap(QRectF(9, 7, 26, 26), pix, QRectF(pix.rect()))
            left = 43
        p.drawText(self.rect().adjusted(left, 0, -30, 0), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(f).elidedText(text, Qt.TextElideMode.ElideRight,
                                              self.width() - left - 31))
        T.draw_icon(p, "chevron-down", QRectF(self.width() - 28, 12, 16, 16), QColor(c.muted), 2)
        _focus_ring(p, self, 8)


def popup_menu(parent: QWidget) -> QMenu:
    menu = QMenu(parent)
    menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint
                        | Qt.WindowType.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    return menu


class Chips(QWidget):
    """Any number of a list of options."""

    changed = Signal(list)

    def __init__(self, chosen: Iterable[str], options: Sequence[str], text=str.capitalize):
        super().__init__()
        self.options = list(dict.fromkeys([*options, *chosen]))     # keep one we don't know
        chosen = set(chosen)
        self.tiles = {o: Tile(text(o), o in chosen) for o in self.options}
        for t in self.tiles.values():
            t.changed.connect(lambda _on: self.changed.emit(self.value()))
        longest = max(map(len, self.options), default=0)
        column(self, TileGrid(self.tiles.values(), 165 if longest <= 14 else 210 if longest <= 20 else 270))

    def value(self) -> list[str]:
        return [o for o, t in self.tiles.items() if t.value()]


KEYS = {Qt.Key.Key_Home: "home", Qt.Key.Key_End: "end", Qt.Key.Key_Insert: "insert",
        Qt.Key.Key_Delete: "delete", Qt.Key.Key_PageUp: "page_up",
        Qt.Key.Key_PageDown: "page_down", Qt.Key.Key_Pause: "pause",
        Qt.Key.Key_ScrollLock: "scroll_lock",
        **{getattr(Qt.Key, f"Key_F{i}"): f"f{i}" for i in range(1, 13)}}


class KeyPicker(Press):
    """Click it, then press the key you want."""

    changed = Signal(str)

    def __init__(self, value: str, optional: bool = False):
        super().__init__()
        self._value, self.listening, self.optional = str(value), False, optional
        self.setFixedSize(140, 40)
        self.clicked.connect(self._listen)

    def value(self) -> str:
        return self._value

    def _listen(self) -> None:
        self.listening = True
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.update()

    def keyPressEvent(self, event) -> None:
        if not self.listening:
            return super().keyPressEvent(event)
        key = event.key()
        name = KEYS.get(key)
        if name is None and 0x21 <= key <= 0x7E:
            name = QKeySequence(key).toString().lower()
        if key == Qt.Key.Key_Escape or name:
            self.listening = False
            if not name and self.optional:
                name = ""                   # Esc takes the key away
            if name is not None and name != self._value:
                self._value = name
                self.changed.emit(name)
            self.update()
        return None

    def focusOutEvent(self, event) -> None:
        self.listening = False
        super().focusOutEvent(event)

    def paintEvent(self, _event) -> None:
        c, p, on = T.C, _painter(self), self.listening
        p.setPen(QPen(QColor(c.honey) if on else T.mix(c.edge, c.muted, self.hover.at), 1))
        p.setBrush(QColor(c.tint if on else c.raised))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        p.setFont(T.font(15, 600))
        p.setPen(QColor(c.accent if on else c.text))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                   ("Esc for none" if self.optional else "Press a key…") if on
                   else self._value.replace("_", " ").upper() or "None")
        _focus_ring(p, self, 8)


# ------------------------------------------------------------------ showing
class Dot(QWidget):
    """The status light. It breathes while the macro runs."""

    def __init__(self, colour: str = "muted", size: int = 8):
        super().__init__()
        self.colour, self.size_ = colour, size
        self.setFixedSize(size + 10, size + 10)
        self.pulse = QVariantAnimation(self)
        self.pulse.setDuration(1800)
        self.pulse.setLoopCount(-1)
        self.pulse.setStartValue(0.0)
        self.pulse.setEndValue(1.0)
        self.pulse.valueChanged.connect(lambda _v: self.update())

    def put(self, colour: str, alive: bool = False) -> None:
        """``colour``: the name of a theme colour, or a colour."""
        if colour != self.colour:
            self.colour = colour
            self.update()
        going = self.pulse.state() == QAbstractAnimation.State.Running
        if alive != going:
            self.pulse.start() if alive else self.pulse.stop()
            self.update()

    def paintEvent(self, _event) -> None:
        p, ink = _painter(self), getattr(T.C, self.colour, self.colour)
        mid, r = QPointF(self.rect().center()) + QPointF(0.5, 0.5), self.size_ / 2
        p.setPen(Qt.PenStyle.NoPen)
        if self.pulse.state() == QAbstractAnimation.State.Running:
            t = float(self.pulse.currentValue() or 0)
            p.setBrush(T.color(ink, 0.35 * (1 - t)))
            p.drawEllipse(mid, r + 5 * t, r + 5 * t)
        p.setBrush(QColor(ink))
        p.drawEllipse(mid, r, r)


class Symbol(QWidget):
    """One of the game's symbols, in a colour of its own."""

    def __init__(self, name: str, colour: str, size: int = 24):
        super().__init__()
        self.name, self.colour = name, colour
        self.setFixedSize(size, size)

    def paintEvent(self, _event) -> None:
        pix = scenery.symbol(self.name, self.colour)
        _painter(self).drawPixmap(QRectF(self.rect()), pix, QRectF(pix.rect()))


class Comb(QWidget):
    """The backpack as honeycomb: cells fill up with honey, and a mark shows at how
    much the trip ends."""

    def __init__(self, radius: float = 9, rows: int = 2):
        super().__init__()
        self.r, self.rows = radius, rows
        self.mark: float | None = None
        self.level = Glide(self, 0, ms=600)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(int(radius * 1.5 * (rows - 1) + 2 * radius) + 4)

    def put(self, share: float | None, mark: float | None = None) -> None:
        self.level.to(max(0.0, min(1.0, share or 0.0)))
        if mark != self.mark:
            self.mark = mark
            self.update()

    def paintEvent(self, _event) -> None:
        c, p, r = T.C, _painter(self), self.r
        dx = r * 1.732
        n = max(1, int((self.width() - dx / 2 - 2) / dx))
        total = n * self.rows
        full = self.level.at * total
        end = round(self.mark * total) if self.mark is not None else total
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(total):                  # column by column, bottom row first
            col, line_ = i // self.rows, self.rows - 1 - i % self.rows
            cx = 1 + dx / 2 + col * dx + (dx / 2 if line_ % 2 else 0)
            cy = 2 + r + line_ * r * 1.5
            much = max(0.0, min(1.0, full - i))
            p.setBrush(QColor(c.cell) if i < end else T.color(c.cell, 0.45))
            p.drawPolygon(T.hexagon(cx, cy, r - 1.2))
            if much:
                p.setBrush(T.color(T.mix(c.honey_lo, c.honey, min(1, 0.45 + i / total)), much))
                p.drawPolygon(T.hexagon(cx, cy, (r - 1.2) * (0.5 + 0.5 * much)))


class Turns(QTimer):
    """Shows a field's pictures one after another in ``owner``, each fading into the next."""

    EVERY = 8000            # ms

    def __init__(self, owner: QWidget, field: str = ""):
        super().__init__(owner, interval=self.EVERY)
        self.owner, self.field, self.turn = owner, field, 0
        self.fade = Glide(owner, 1, ms=900)
        self.timeout.connect(self.next)
        self.start()

    def put(self, field: str) -> None:
        self.field, self.turn = field, 0
        self.fade.jump(1)
        self.start()

    def next(self) -> None:
        if self.owner.isVisible() and len(scenery.shots(scenery.file(self.field))) > 1:
            self.turn += 1
            self.fade.jump(0)
            self.fade.to(1)

    def paint(self, p: QPainter, draw: Callable, box: QRectF, solid: bool = True) -> None:
        """``draw`` is scenery's. ``solid``: one covers the other, so that one stays whole."""
        new = self.fade.at
        if new < 1:
            p.setOpacity(1 if solid else 1 - new)
            draw(p, self.field, box, turn=self.turn - 1)
        p.setOpacity(new)
        draw(p, self.field, box, turn=self.turn)
        p.setOpacity(1)


class Picture(QWidget):
    """A shot of a field, as wide as there's room for."""

    def __init__(self, field: str = "", high: int = 180):
        super().__init__()
        self.turns = Turns(self, field)
        self.setFixedHeight(high)

    def paintEvent(self, _event) -> None:
        self.turns.paint(_painter(self), scenery.draw_field, QRectF(self.rect()))


class QR(QWidget):
    """A code for a phone's camera, always dark on white, as cameras want it."""

    EDGE = 4                    # modules of white around it, as the standard asks for

    def __init__(self, size: int = 188):
        super().__init__()
        self.text, self.dots = "", []
        self.setFixedSize(size, size)
        self.setAccessibleName("QR code of the link")

    def put(self, text: str) -> None:
        if text != self.text:
            import segno

            self.text = text
            self.dots = [bytes(line) for line in segno.make_qr(text, error="m").matrix]
            self.update()

    def paintEvent(self, _event) -> None:
        p = _painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#fff"))
        p.drawRoundedRect(QRectF(self.rect()), 10, 10)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        one = self.width() / (len(self.dots) + 2 * self.EDGE)
        at = [round((i + self.EDGE) * one) for i in range(len(self.dots) + 1)]
        for y, line_ in enumerate(self.dots):
            for x, dark in enumerate(line_):
                if dark:
                    p.fillRect(at[x], at[y], at[x + 1] - at[x], at[y + 1] - at[y], QColor("#000"))


class Swatch(QWidget):
    """A small rounded picture of a field."""

    def __init__(self, field: str, size: int = 34):
        super().__init__()
        self.field = field
        self.setFixedSize(size, size)

    def put(self, field: str) -> None:
        self.field = field
        self.update()

    def paintEvent(self, _event) -> None:
        scenery.draw_swatch(_painter(self), self.field, QRectF(self.rect()))


# ---------------------------------------------------------------- containers
class Scroll(QScrollArea):
    """A page that glides under the wheel. Content goes in ``box``."""

    def __init__(self, widest: int = 0, margins=(28, 4, 28, 84), gap: int = 14):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        holder = QWidget()
        self.body = QWidget()
        self.box = column(self.body, gap=gap)
        if widest:
            self.body.setMaximumWidth(widest)
        column(holder, self.body, None, margins=margins)    # as high as what's on it
        self.setWidget(holder)
        self.glide = QPropertyAnimation(self.verticalScrollBar(), b"value", self)
        self.glide.setEasingCurve(QEasingCurve.Type.OutCubic)

    def wheelEvent(self, event) -> None:
        bar = self.verticalScrollBar()
        exact = event.pixelDelta().y()
        if exact:                                   # a touchpad is smooth already
            self.glide.stop()
            bar.setValue(bar.value() - exact)
        elif event.angleDelta().y():
            running = self.glide.state() == QAbstractAnimation.State.Running
            at = self.glide.endValue() if running else bar.value()
            self.go(at - event.angleDelta().y(), 220)
        event.accept()

    def go(self, y: int, ms: int = 320) -> None:
        bar = self.verticalScrollBar()
        y = max(bar.minimum(), min(bar.maximum(), int(y)))
        self.glide.stop()
        self.glide.setDuration(ms)
        self.glide.setStartValue(bar.value())
        self.glide.setEndValue(y)
        self.glide.start()

    def show_widget(self, w: QWidget, above: int = 12) -> None:
        self.go(w.mapTo(self.widget(), QPoint(0, 0)).y() - above)


class Fold(QWidget):
    """A heading that opens and closes what's under it."""

    def __init__(self, title: str, note: str = "", is_open: bool = False):
        super().__init__()
        self.head = _FoldHead(title, note)
        self.inside = QWidget()
        self.box = column(self.inside, margins=(0, 10, 0, 0))
        column(self, self.head, self.inside)
        self.head.setChecked(is_open)
        self.inside.setVisible(is_open)
        self.head.toggled.connect(self.inside.setVisible)

    def open(self) -> None:
        self.head.setChecked(True)

    def put(self, note: str) -> None:
        self.head.note = note
        self.head.update()


class _FoldHead(Press):
    def __init__(self, title: str, note: str):
        super().__init__()
        self.setText(title)
        self.note = note
        self.setCheckable(True)
        self.turn = Glide(self, 0)
        self.toggled.connect(lambda on: self.turn.to(float(on)))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(200, 52)

    def paintEvent(self, _event) -> None:
        c, p = T.C, _painter(self)
        p.setPen(QPen(T.mix(c.line, c.edge, self.hover.at), 1))
        p.setBrush(T.mix(c.card, c.hover, 0.6 * self.hover.at))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 11, 11)
        p.save()
        p.translate(24, 26)
        p.rotate(90 * self.turn.at)
        T.draw_icon(p, "chevron-right", QRectF(-8, -8, 16, 16), QColor(c.muted), 2.2)
        p.restore()
        f = T.font(16, 600)
        p.setFont(f)
        p.setPen(QColor(c.text))
        p.drawText(QRectF(44, 0, self.width(), self.height()), Qt.AlignmentFlag.AlignVCenter, self.text())
        f, x = T.font(14), 44 + QFontMetrics(f).horizontalAdvance(self.text()) + 14
        room = self.width() - x - 14
        p.setFont(f)
        p.setPen(QColor(c.muted))
        p.drawText(QRectF(x, 1, room, self.height()), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(f).elidedText(self.note, Qt.TextElideMode.ElideRight, int(room)))
        _focus_ring(p, self, 9)


class Reorder(QWidget):
    """Rows of the same height to drag into another order; the others make way."""

    moved = Signal(int, int)
    picked = Signal(int)

    def __init__(self, rows: Sequence[QWidget], height: int, gap: int = 8):
        super().__init__()
        self.rows, self.h, self.gap = list(rows), height, gap
        self.setFixedHeight(max(0, len(self.rows) * (height + gap) - gap))
        self._drag: tuple[int, float] | None = None     # which row, and where it was grabbed
        self._to, self._moving = 0, False
        self._runs: dict[QWidget, QPropertyAnimation] = {}
        for i, w in enumerate(self.rows):
            w.setParent(self)
            w.installEventFilter(self)
            w.move(0, i * (height + gap))
            w.show()

    def resizeEvent(self, _event) -> None:
        for w in self.rows:
            w.resize(self.width(), self.h)

    def eventFilter(self, w, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._drag = (self.rows.index(w), event.position().y())
            self._to, self._moving = self._drag[0], False
            return True
        if kind == QEvent.Type.MouseMove and self._drag:
            i, grab = self._drag
            y = self.mapFromGlobal(event.globalPosition()).y() - grab
            if not self._moving and abs(y - i * (self.h + self.gap)) < 6:
                return True
            if not self._moving:
                self._moving = True
                w.raise_()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            y = max(-6, min(self.height() - self.h + 6, y))
            w.move(0, int(y))
            to = max(0, min(len(self.rows) - 1, round(y / (self.h + self.gap))))
            if to != self._to:
                self._to = to
                for j, other in enumerate(self.rows):
                    if j != i:
                        slot = j - (i < j <= to) + (to <= j < i)
                        self._slide(other, slot)
            return True
        if kind == QEvent.Type.MouseButtonRelease and self._drag:
            (i, _), self._drag = self._drag, None
            self.unsetCursor()
            if not self._moving:
                self.picked.emit(i)
            elif self._to == i:
                self._slide(w, i)
            else:
                run = self._slide(w, self._to)
                run.finished.connect(lambda i=i, to=self._to: self.moved.emit(i, to))
            return True
        return False

    def _slide(self, w: QWidget, slot: int) -> QPropertyAnimation:
        run = QPropertyAnimation(w, b"pos", self)
        run.setDuration(FAST)
        run.setEasingCurve(QEasingCurve.Type.OutCubic)
        run.setEndValue(QPoint(0, slot * (self.h + self.gap)))
        if w in self._runs:
            self._runs[w].stop()
        self._runs[w] = run
        run.start()
        return run


# ----------------------------------------------------------- over the window
class Toast(QWidget):
    """A line that slides in at the bottom, and out again unless it's to stay."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.text, self.icon, self.button = "", "", None
        self.box = row(self, margins=(16, 0, 7, 0), gap=12)
        self.lbl = label("", "strong")
        self.box.addWidget(self.lbl)
        self.slide = Glide(self, 0, self._place, SMOOTH)
        self.slide.finished.connect(lambda: self.setVisible(self.slide.goal > 0))
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(lambda: self.slide.to(0))
        self.hide()

    def put(self, text: str, button: Button | None = None, stay: bool = False,
            ms: int = 2600) -> None:
        if self.button is not None:
            self.button.deleteLater()
        self.button = button
        self.lbl.setText(text)
        if button:
            self.box.addWidget(button)
        self.box.setContentsMargins(16, 0, 7 if button else 16, 0)
        self.resize(self.box.sizeHint().width(), 52)
        self.show()
        self.raise_()
        self.slide.to(1)
        self._place()
        self.timer.stop()
        if not stay:
            self.timer.start(ms)

    def away(self) -> None:
        self.timer.stop()
        self.slide.to(0)

    def _place(self) -> None:
        host = self.parentWidget()
        self.move((host.width() - self.width()) // 2, int(host.height() - 68 * self.slide.at))

    def paintEvent(self, _event) -> None:
        c, p = T.C, _painter(self)
        p.setPen(QPen(QColor(c.edge), 1))
        p.setBrush(QColor(c.raised if T.name == "dark" else c.card))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)


class Dialog(QDialog):
    """A question or a message, over a dimmed window."""

    def __init__(self, parent: QWidget, title: str, text: str = "", yes: str = "OK", no: str = "",
                 danger: bool = False):
        super().__init__(parent, Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(True)
        top = parent.window()
        self.setGeometry(top.geometry())
        self.card = frame()
        self.card.setFixedWidth(460)
        self.inside = column(self.card, label(title, "h1", wrap=True), margins=(24, 22, 24, 20),
                             gap=10)
        if text:
            self.inside.addWidget(label(text, "soft", wrap=True))
        if yes:
            self.inside.addSpacing(8)
            buttons = row(None, None)
            if no:
                buttons.addWidget(Button(no, self.reject))
            ok = Button(yes, self.accept, kind="danger" if danger else "primary")
            buttons.addWidget(ok)
            self.inside.addLayout(buttons)
            ok.setFocus()
        column(self, None, row(None, None, self.card, None), None)

    def mousePressEvent(self, event) -> None:
        if not self.card.geometry().contains(event.position().toPoint()):
            self.reject()

    def paintEvent(self, _event) -> None:
        _painter(self).fillRect(self.rect(), T.color("#050807", 0.55))


def ask(parent: QWidget, title: str, text: str, yes: str, no: str = "Cancel",
        danger: bool = False) -> bool:
    return Dialog(parent, title, text, yes, no, danger).exec() == QDialog.DialogCode.Accepted


class NameDialog(Dialog):
    """Asks for a name, or something else to type in, until ``check`` takes it (it raises
    ValueError with what's wrong)."""

    def __init__(self, parent: QWidget, title: str, name: str, yes: str,
                 check: Callable[[str], object], text: str = "", no: str = "Cancel", what: str = "Name"):
        super().__init__(parent, title, text, yes, no)
        self.check = check
        self.entry, self.wrong = Entry(name, 412), label("", "small", wrap=True)
        self.entry.setAccessibleName(what)
        self.entry.selectAll()
        self.entry.returnPressed.connect(self.accept)
        at = 2 if text else 1
        self.inside.insertWidget(at, self.entry)
        self.inside.insertWidget(at + 1, self.wrong)
        self.wrong.hide()
        self.entry.setFocus()

    def accept(self) -> None:
        try:
            self.check(self.entry.text())
        except ValueError as exc:
            self.entry.set_bad(True)
            self.wrong.setText(str(exc))
            self.wrong.show()
            return
        super().accept()


def ask_name(parent: QWidget, title: str, name: str, yes: str,
             check: Callable[[str], object], **more) -> str:
    """"" when there's none after all."""
    box = NameDialog(parent, title, name, yes, check, **more)
    return " ".join(box.entry.text().split()) if box.exec() == QDialog.DialogCode.Accepted else ""


def tell(parent: QWidget, title: str, text: str) -> None:
    Dialog(parent, title, text).exec()


def to_number(text: str) -> float:
    """What was typed as a number, also as 28,5. ValueError if it isn't one."""
    n = float(text.strip().replace(",", "."))
    if not math.isfinite(n):
        raise ValueError(text)
    return n


def whole_numbers(entry: Entry, low: int = 0, high: int = 9999) -> Entry:
    entry.setValidator(QIntValidator(low, high, entry))
    return entry
