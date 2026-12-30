"""Colours, fonts and styles of the window: a meadow at night (dark) or by day (light).

Everything is drawn from ``C``, the colours in use, so a change of theme only
needs a new style sheet and a repaint."""

from __future__ import annotations

import sys
from functools import cache
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QWidget

from .icons import ICONS

FONT_DIR = Path(__file__).parent / "fonts"
DISPLAY, TEXT, MONO = "BSS Display", "BSS Text", "BSS Mono"

THEMES = {
    "dark": dict(
        bg="#0E1311", panel="#151B18", card="#1B2320", raised="#252F2B", hover="#2B3631",
        line="#27312D", edge="#36433D",
        text="#EDF2ED", soft="#C4CEC7", muted="#A6B4AC",
        honey="#FFC038", honey_hi="#FFD069", honey_lo="#C98B12", on_honey="#1D1503",
        accent="#FFCB57", tint="#2F2A17",
        good="#63D391", warn="#FF9E57", bad="#FF7468", bad_bg="#33201E",
        knob="#F6FAF6", off="#3A4741", cell="#33423C",
        shadow="#000000"),
    "light": dict(
        bg="#E6ECE4", panel="#F6F8F4", card="#FFFFFF", raised="#EBF0E9", hover="#E1E8DF",
        line="#E0E7DD", edge="#C6D1C5",
        text="#151D18", soft="#3B4840", muted="#54635A",
        honey="#FFBB2B", honey_hi="#FFC94F", honey_lo="#D9940C", on_honey="#1D1503",
        accent="#8A5700", tint="#FFF1CC",
        good="#1F8A50", warn="#B85A0A", bad="#C5362B", bad_bg="#FCE9E6",
        knob="#FFFFFF", off="#B9C5BA", cell="#D3DDD1",
        shadow="#5C6B60"),
}
FLOWERS = {"blue": "#5AA8FF", "red": "#FF6B5E", "white": "#F7F4E8"}
NECTARS = {"comforting": "#6DB9EA", "motivating": "#B295FF", "satisfying": "#F4A9C6",
           "refreshing": "#6FD18F", "invigorating": "#F47A68"}

C = SimpleNamespace(**THEMES["dark"])
name = "dark"


def color(value: str, alpha: float = 1.0) -> QColor:
    c = QColor(value)
    c.setAlphaF(alpha)
    return c


def mix(a: str | QColor, b: str | QColor, t: float) -> QColor:
    a, b = QColor(a), QColor(b)
    return QColor.fromRgbF(*(x + (y - x) * t for x, y in zip(a.getRgbF(), b.getRgbF())))


def font(size: int = 15, weight: int = 400, family: str = TEXT) -> QFont:
    f = QFont(family)
    f.setPixelSize(size)
    f.setWeight(QFont.Weight(weight))
    if family == TEXT:
        f.setFeature(QFont.Tag("tnum"), 1)      # digits that don't jump about
    return f


@cache
def _load_fonts() -> None:
    for path in sorted(FONT_DIR.glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(path))


def apply(which: str) -> None:
    """Switch the whole application to a theme."""
    global name
    name = which if which in THEMES else "dark"
    C.__dict__.update(THEMES[name])
    _load_fonts()
    app = QApplication.instance()
    app.setFont(font())
    scheme = Qt.ColorScheme.Dark if name == "dark" else Qt.ColorScheme.Light
    if hasattr(QGuiApplication.styleHints(), "setColorScheme"):     # Qt 6.8 and up
        QGuiApplication.styleHints().setColorScheme(scheme)
    app.setStyleSheet(_qss())
    for w in app.allWidgets():
        w.update()


def _qss() -> str:
    c = C
    return f"""
* {{ font-family: "{TEXT}"; font-size: 15px; color: {c.text}; outline: 0; }}
QWidget#window, QDialog {{ background: {c.bg}; }}
QFrame#panel {{ background: {c.panel}; border: 1px solid {c.line}; border-radius: 14px; }}
QFrame#card {{ background: {c.card}; border: 1px solid {c.line}; border-radius: 12px; }}
QFrame#inset {{ background: {c.panel}; border: 1px solid {c.line}; border-radius: 10px; }}
QFrame#line {{ background: {c.line}; border: 0; }}
QLabel {{ background: transparent; }}
QLabel[role="display"] {{ font-family: "{DISPLAY}"; font-size: 36px; font-weight: 700; }}
QLabel[role="h1"] {{ font-family: "{DISPLAY}"; font-size: 24px; font-weight: 700; }}
QLabel[role="figure"] {{ font-family: "{DISPLAY}"; font-size: 24px; font-weight: 700; }}
QLabel[role="h2"] {{ font-size: 17px; font-weight: 600; }}
QLabel[role="strong"] {{ font-weight: 600; }}
QLabel[role="soft"] {{ color: {c.soft}; }}
QLabel[role="muted"] {{ color: {c.muted}; }}
QLabel[role="small"] {{ color: {c.muted}; font-size: 14px; }}
QLabel[role="section"] {{ color: {c.muted}; font-size: 14px; font-weight: 500; }}
QLabel[role="tag"] {{ color: {c.warn}; font-size: 12px; font-weight: 600;
    border: 1px solid {c.warn}; border-radius: 7px; padding: 0 6px; }}
QLabel[role="bad"] {{ color: {c.bad}; font-size: 14px; }}
QLineEdit {{ background: {c.panel}; border: 1px solid {c.edge}; border-radius: 8px;
  padding: 0 10px; min-height: 38px; selection-background-color: {c.honey};
  selection-color: {c.on_honey}; }}
QLineEdit:disabled {{ color: {c.muted}; background: transparent; border-color: {c.line}; }}
QLineEdit:hover {{ border-color: {c.muted}; }}
QLineEdit:focus {{ border-color: {c.honey}; }}
QLineEdit[bad="true"] {{ border-color: {c.bad}; }}
QLineEdit#search {{ background: {c.panel}; border-color: {c.line}; padding-left: 34px; }}
QLineEdit#search:focus {{ border-color: {c.honey}; }}
QPlainTextEdit {{ background: transparent; border: 0; font-family: "{MONO}"; font-size: 14px;
  color: {c.soft}; selection-background-color: {c.honey}; selection-color: {c.on_honey}; }}
QPlainTextEdit#words {{ font-family: "{TEXT}"; font-size: 15px; color: {c.text}; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background: transparent; width: 14px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c.edge}; border-radius: 5px; min-height: 44px; }}
QScrollBar::handle:vertical:hover {{ background: {c.muted}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page
  {{ background: transparent; height: 0; width: 0; }}
QScrollBar:horizontal {{ height: 0; }}
QToolTip {{ background: {c.raised}; color: {c.text}; border: 1px solid {c.edge};
  padding: 5px 8px; }}
QMenu {{ background: {c.card}; border: 1px solid {c.edge}; border-radius: 10px; padding: 5px; }}
QMenu::item {{ padding: 9px 26px 9px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {c.hover}; }}
QMenu::item:checked {{ color: {c.accent}; font-weight: 600; }}
QMenu::indicator {{ width: 0; }}
"""


# ------------------------------------------------------------------- pictures
@cache
def _svg(icon: str, rgba: str, width: float) -> QSvgRenderer:
    return QSvgRenderer(QByteArray((
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' "
        f"stroke='{rgba}' stroke-width='{width}' stroke-linecap='round' "
        f"stroke-linejoin='round'>{ICONS[icon]}</svg>").encode()))


def draw_icon(p: QPainter, icon: str, rect: QRectF, colour: QColor, width: float = 1.8) -> None:
    p.save()
    p.setOpacity(p.opacity() * colour.alphaF())
    _svg(icon, colour.name(), width).render(p, rect)
    p.restore()


def hexagon(cx: float, cy: float, r: float):
    """A pointy-top hexagon."""
    import math

    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPolygonF
    return QPolygonF([QPointF(cx + r * math.sin(math.radians(60 * i)),
                              cy - r * math.cos(math.radians(60 * i))) for i in range(6)])


def draw_logo(p: QPainter, rect: QRectF) -> None:
    """Three cells of honeycomb, one of them full."""
    from PySide6.QtGui import QPen
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = rect.width() / 3.9
    cx, cy = rect.center().x(), rect.center().y()
    dx, dy = r * 0.98, r * 0.86
    pen = QPen(QColor(C.honey), max(1.4, r * 0.26))
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    for x, y, full in ((cx, cy - dy, True), (cx - dx, cy + dy, False), (cx + dx, cy + dy, False)):
        p.setBrush(QColor(C.honey) if full else color(C.honey, 0.16))
        p.drawPolygon(hexagon(x, y, r * 0.9))
    p.restore()


def window_icon() -> QIcon:
    pix = QPixmap(128, 128)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    draw_logo(p, QRectF(4, 4, 120, 120))
    p.end()
    return QIcon(pix)


# ------------------------------------------------------------- Windows' own frame
def leave_out_of_pictures(window: QWidget, out: bool = True) -> bool:
    """Have Windows (10 of 2020 or later) leave a window out of screenshots: what's
    under it is in them instead, so it can't hide anything from the macro."""
    if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
        return False
    import ctypes
    try:            # WDA_EXCLUDEFROMCAPTURE
        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(
            ctypes.c_void_p(int(window.winId())), 0x11 if out else 0))
    except (AttributeError, OSError):
        return False


def style_frame(window: QWidget, round_corners: bool = False) -> None:
    """Colour the title bar like the window (Windows 11; others keep their own), and round
    the corners of one without a frame. Not see-through, which would cost the game frames."""
    if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
        return
    import ctypes
    hwnd = ctypes.c_void_p(int(window.winId()))

    def put(attribute: int, value: int) -> None:
        v = ctypes.c_int(value)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(v), 4)

    def ref(value: str) -> int:
        q = QColor(value)
        return q.red() | q.green() << 8 | q.blue() << 16
    try:
        put(20, int(name == "dark"))        # DWMWA_USE_IMMERSIVE_DARK_MODE
        put(35, ref(C.bg))                  # DWMWA_CAPTION_COLOR
        put(36, ref(C.text))                # DWMWA_TEXT_COLOR
        put(34, ref(C.edge))                # DWMWA_BORDER_COLOR
        if round_corners:
            put(33, 2)                      # DWMWA_WINDOW_CORNER_PREFERENCE: round
    except (AttributeError, OSError):
        pass
