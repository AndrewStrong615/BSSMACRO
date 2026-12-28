"""The settings and control window, built with Qt (PySide6).

Layout: a sidebar of pages on the left (Home, Gather, ... grouped into
sections), with a search over every setting, and the page on the right under
the Start, Pause and Stop buttons. While the macro runs, the window makes way
for a small bar in the bottom left corner of the screen. Most settings pages are
generated from the dataclasses in ``config.py`` (see ``forms.py``), so every
new setting appears automatically.
"""

from __future__ import annotations

import logging
import os
import queue
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QWidget,
)

from .. import __version__
from ..config import APP, Config
from ..engine import Engine
from ..hotkeys import start_hotkeys
from . import theme as T
from . import widgets as W
from .forms import search_index
from .pages import GatherPage, HomePage, LivePage, LogPage, Page, QuestsPage, SettingsPage, _doing, _hm
from .planters import PlantersPage

# (section, [(page key, sidebar label, icon, config attr or None, subtitle)])
NAV = [
    ("", [
        ("home", "Home", "house", None, ""),
        ("gather", "Gather", "flower", None, ""),
        ("ai", "AI gather", "sparkles", "ai", "How it moves in every field. It never follows a "
         "fixed pattern."),
        ("convert", "Make honey", "hexagon", "convert", "When to go home, and how long to stay."),
        ("hotbar", "Hotbar", "keyboard", "hotbar", "Items to use on a timer."),
    ]),
    ("Between trips", [
        ("collect", "Stops and bugs", "shopping-basket", "collect",
         "Things to collect, fight and play."),
        ("planters", "Planters", "sprout", None, ""),
        ("quests", "Quests", "scroll-text", "quests", "For the bears and bees you pick."),
        ("vichop", "Vic hop", "swords", "vichop",
         "Join server after server, and fight the Vicious Bee where it's night."),
    ]),
    ("Connections", [
        ("reconnect", "Reconnect", "plug", "reconnect", "What to do after a disconnect."),
        ("discord", "Discord", "message-circle", "discord", "Reports and remote control."),
        ("dashboard", "Live view", "monitor-play", "dashboard",
         "A web page with what the macro does and a report of every hour."),
    ]),
    ("Setup", [
        ("character", "Character", "user-round", "character", "What the macro has to know of you."),
        ("hotkeys", "Hotkeys", "command", "hotkeys", "They work while you're in the game. "
         "Click one to change it, then restart Honeywise Macro."),
        ("capture", "Game window", "app-window", "capture",
         "How the macro finds and reads Roblox."),
        ("training", "Training", "graduation-cap", "training", "Teach the AI from its own runs."),
        ("log", "Log", "terminal", None, ""),
    ]),
]

LOG_LINES = 2000


@dataclass(eq=False)
class LogLine:
    time: str
    level: int
    text: str


class QueueHandler(logging.Handler):
    def __init__(self, q: queue.Queue):
        super().__init__()
        self.q = q

    def emit(self, record: logging.LogRecord) -> None:
        self.q.put(LogLine(time.strftime("%H:%M:%S", time.localtime(record.created)),
                           record.levelno, self.format(record)))


class Calls(QObject):
    """Runs things in the window's own thread, asked from any other."""

    ask = Signal(object)

    def __init__(self):
        super().__init__()
        self.ask.connect(lambda do: do(), Qt.ConnectionType.QueuedConnection)


# ------------------------------------------------------------------ sidebar
class NavItem(W.Press):
    def __init__(self, text: str, icon: str):
        super().__init__()
        self.setText(text)
        self.icon_name = icon
        self.on = False             # the page shown
        self.active = False         # something on the page is switched on
        self.setFixedHeight(31)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def put(self, on: bool | None = None, active: bool | None = None) -> None:
        on = self.on if on is None else on
        active = self.active if active is None else active
        if (on, active) != (self.on, self.active):
            self.on, self.active = on, active
            self.update()

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        if not self.on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.color(c.hover, 0.7 * self.hover.at))
            p.drawRoundedRect(QRectF(self.rect()), 8, 8)
        ink = QColor(c.text) if self.on else T.mix(c.soft, c.text, self.hover.at)
        T.draw_icon(p, self.icon_name, QRectF(10, 7.5, 16, 16),
                    QColor(c.accent) if self.on else T.mix(c.muted, c.text, self.hover.at), 1.9)
        p.setFont(T.font(13, 600 if self.on else 500))
        p.setPen(ink)
        p.drawText(self.rect().adjusted(36, 0, -20, 0), Qt.AlignmentFlag.AlignVCenter,
                   self.text())
        if self.active:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.honey))
            p.drawPolygon(T.hexagon(self.width() - 14, 15.5, 4))
        W._focus_ring(p, self, 8)


class NavList(QWidget):
    """The pages. The mark behind the one shown slides to the next."""

    def __init__(self, show: Callable[[str], None]):
        super().__init__()
        self.items: dict[str, NavItem] = {}
        box = W.column(self, gap=1)
        for section, items in NAV:
            if section:
                box.addSpacing(12)
                head = W.label(section, "section")
                head.setContentsMargins(10, 0, 0, 3)
                box.addWidget(head)
            for key, text, icon, _attr, _sub in items:
                item = NavItem(text, icon)
                item.clicked.connect(lambda _=False, k=key: show(k))
                box.addWidget(item)
                self.items[key] = item
        box.addStretch(1)
        self.y_at = W.Glide(self, 0, ms=W.SMOOTH)
        self.current = ""

    def put(self, key: str) -> None:
        for k, item in self.items.items():
            item.put(on=k == key)
        first, self.current = not self.current, key
        y = self.items[key].y()
        self.y_at.jump(y) if first else self.y_at.to(y)

    def resizeEvent(self, _event) -> None:
        if self.current:
            self.y_at.jump(self.items[self.current].y())

    def paintEvent(self, _event) -> None:
        if not self.current:
            return
        c, p = T.C, W._painter(self)
        box = QRectF(0.5, self.y_at.at + 0.5, self.width() - 1, 30)
        p.setPen(QPen(QColor(c.edge if T.name == "dark" else c.line), 1))
        p.setBrush(QColor(c.raised if T.name == "dark" else c.card))
        p.drawRoundedRect(box, 8, 8)


class Brand(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(40)

    def paintEvent(self, _event) -> None:
        p = W._painter(self)
        T.draw_logo(p, QRectF(5, 3, 32, 32))
        p.setFont(T.font(17, 700, T.DISPLAY))
        p.setPen(QColor(T.C.text))
        p.drawText(self.rect().adjusted(46, 0, 0, -1), Qt.AlignmentFlag.AlignVCenter, "Honeywise Macro")


class Found(QFrame):
    """What the search over the settings found, under its box."""

    def __init__(self, app: App):
        super().__init__(app.window)
        self.setObjectName("card")
        self.app = app
        self.index: list[tuple[str, str, str, str, str]] = []   # text to match, name, page, key
        for _, items in NAV:
            for key, text, _icon, attr, sub in items:
                self.index.append((f"{text} {sub}".lower(), text, "", key, ""))
                value = getattr(app.cfg, attr or "gather")
                if key not in ("planters", "log", "home") and not isinstance(value, list):
                    self.index += [(f"{n} {desc}".lower(), n, text, key, k)
                                   for n, k, desc in search_index(type(value))]
        self.box = W.column(self, margins=(6, 6, 6, 6), gap=1)
        self.hits: list[tuple] = []
        self.at = 0
        self.hide()

    def find(self, text: str) -> None:
        words = text.lower().split()
        self.hits = [h for h in self.index if all(w in h[0] for w in words)] if words else []
        # A setting named for it before one that only mentions it.
        self.hits.sort(key=lambda h: (not h[1].lower().startswith(words[0]),
                                      not all(w in h[1].lower() for w in words)))
        del self.hits[8:]
        self.at = 0
        W.clear(self.box)
        if not words:
            self.hide()
            return
        for i, (_, name, page, *_rest) in enumerate(self.hits):
            self.box.addWidget(Hit(self, i, name, page))
        if not self.hits:
            none = W.label(f"No setting has “{text.strip()}”.", "muted")
            none.setContentsMargins(10, 8, 10, 8)
            self.box.addWidget(none)
        host = self.app.search
        at = host.mapTo(self.app.window, host.rect().bottomLeft())
        self.setGeometry(at.x(), at.y() + 6, 330, 35 * max(1, len(self.hits)) + 13)
        self.show()
        self.raise_()

    def step(self, d: int) -> None:
        self.at = max(0, min(len(self.hits) - 1, self.at + d))
        for w in self.findChildren(Hit):
            w.update()

    def go(self, i: int | None = None) -> None:
        if self.hits:
            _, _, _, page, key = self.hits[self.at if i is None else i]
            self.app.search.clear()
            self.app.search.clearFocus()
            self.app.show(page)
            if key:
                self.app.pages[page].reveal(key)


class Hit(W.Press):
    def __init__(self, found: Found, i: int, name: str, page: str):
        super().__init__()
        self.found, self.i, self.name, self.page = found, i, name, page
        self.setFixedHeight(34)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName(f"{name}, {page}" if page else name)
        self.clicked.connect(lambda: found.go(i))

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.color(c.hover, 1 if self.found.at == self.i else self.hover.at))
        p.drawRoundedRect(QRectF(self.rect()), 7, 7)
        page = self.page or "Page"
        small = T.font(12)
        room = W.QFontMetrics(small).horizontalAdvance(page) + 14
        p.setFont(small)
        p.setPen(QColor(c.muted))
        p.drawText(self.rect().adjusted(0, 0, -10, 0), Qt.AlignmentFlag.AlignRight
                   | Qt.AlignmentFlag.AlignVCenter, page)
        f = T.font(13, 500)
        p.setFont(f)
        p.setPen(QColor(c.text))
        p.drawText(self.rect().adjusted(10, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter,
                   W.QFontMetrics(f).elidedText(self.name, Qt.TextElideMode.ElideRight,
                                                self.width() - 20 - room))


class Search(W.Entry):
    def __init__(self):
        super().__init__("", 204, hint="Find a setting")
        self.setObjectName("search")
        self.found: Found | None = None

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            self.found.step(1 if key == Qt.Key.Key_Down else -1)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.found.go()
        elif key == Qt.Key.Key_Escape:
            self.clear()
            self.clearFocus()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        QTimer.singleShot(150, lambda: self.hasFocus() or self.found.hide())

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = W._painter(self)
        T.draw_icon(p, "search", QRectF(11, self.height() / 2 - 7.5, 15, 15),
                    QColor(T.C.muted), 2)
        if not self.text() and not self.hasFocus():
            p.setFont(T.font(11, 500))
            p.setPen(QColor(T.C.muted))
            p.drawText(self.rect().adjusted(0, 0, -10, 0), Qt.AlignmentFlag.AlignRight
                       | Qt.AlignmentFlag.AlignVCenter, "Ctrl K")


class Pin(W.Button):
    """An icon that is on or off: "keep on top"."""

    def __init__(self, icon: str, tip: str, on: bool, changed: Callable[[bool], None]):
        super().__init__("", None, "ghost", icon, small=True, tip=tip)
        self.setCheckable(True)
        self.setChecked(on)
        self.clicked.connect(lambda: changed(self.isChecked()))

    def paintEvent(self, event) -> None:
        if self.isChecked():
            p = W._painter(self)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.C.tint))
            p.drawRoundedRect(QRectF(self.rect()), 7, 7)
            T.draw_icon(p, self.icon_name, QRectF(6.5, 6.5, 15, 15), QColor(T.C.accent), 2)
            W._focus_ring(p, self, 7)
        else:
            super().paintEvent(event)


# ------------------------------------------------------------------ windows
class Window(QWidget):
    def __init__(self, app: App):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setObjectName("window")
        self.app = app

    def resizeEvent(self, _event) -> None:
        if hasattr(self.app, "toast"):
            self.app.toast._place()

    def showEvent(self, _event) -> None:
        T.style_frame(self)

    def closeEvent(self, event) -> None:
        event.accept() if self.app.closing() else event.ignore()


class MiniBar(QWidget):
    """What's left of the window while the macro runs. It never takes the keyboard
    from the game, and it's opaque: a see-through one over the game costs frames."""

    SIZE = (640, 52)

    def __init__(self, app: App):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(*self.SIZE)
        self.setWindowTitle("Honeywise Macro bar")     # installed.first_copy looks for the window
        self._grab = None
        self.dot = W.Dot("good")
        self.time = W.label("", "strong")
        self.task = QLabel()
        self.task.setProperty("role", "soft")
        self.task.setFixedWidth(196)
        self.bag = W.Comb(6.5, 2)
        self.pct = W.label("", "strong")
        self.pct.setFixedWidth(38)
        self.pause = W.Button("", app.pause, icon="pause", small=True, tip="Pause")
        stop = W.Button("", app.stop, "danger", "square", small=True, tip="Stop")
        full = W.Button("", lambda: app.compact(False), "ghost", "maximize-2", small=True,
                        tip="Open the window")
        line = W.row(self, 34, self.dot, self.time, self.task, gap=8, margins=(12, 0, 10, 0))
        line.addWidget(self.bag, 1)
        for w in (self.pct, self.pause, stop, full):
            line.addWidget(w)

    def showEvent(self, _event) -> None:
        T.style_frame(self, round_corners=True)
        T.leave_out_of_pictures(self)

    def put_away(self, screen: QRect) -> None:
        """To the bottom left corner, below the game's menus. Halfway up the left edge
        it covered the open quest log, and the macro missed every quest from there
        down (andrew, Dec 26); dragging something out of the bag could catch it too."""
        self.move(screen.x() + 8, screen.bottom() + 1 - self.height())

    def mousePressEvent(self, event) -> None:
        self._grab = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:
        if self._grab is not None:
            self.move(event.globalPosition().toPoint() - self._grab)

    def mouseReleaseEvent(self, _event) -> None:
        self._grab = None

    def paintEvent(self, _event) -> None:
        p = W._painter(self)
        p.fillRect(self.rect(), QColor(T.C.card))
        T.draw_logo(p, QRectF(13, 11, 29, 29))


class Fade(QWidget):
    """The page that was there, fading away over the new one."""

    def __init__(self, over: QWidget, was: QWidget):
        super().__init__(over)
        self.pix = was.grab()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(over.rect())
        self.show()
        self.raise_()
        self.left = W.Glide(self, 1, ms=W.FAST)
        self.left.finished.connect(self.deleteLater)
        self.left.to(0)

    def paintEvent(self, _event) -> None:
        p = W._painter(self)
        p.setOpacity(self.left.at)
        p.fillRect(self.rect(), QColor(T.C.panel))
        p.drawPixmap(0, 0, self.pix)


class App:
    def __init__(self, preset: Path):
        self.preset = Path(preset)
        self.cfg = Config.load(preset)
        self.engine: Engine | None = None
        self.log_q: queue.Queue = queue.Queue()
        self.log_lines: list[LogLine] = []
        self.dirty = False
        self.small = False
        self.handler = QueueHandler(self.log_q)
        logging.getLogger().addHandler(self.handler)
        self.calls = Calls()

        T.apply(self.cfg.capture.theme)
        self.window = Window(self)
        self.window.setWindowTitle("Honeywise Macro")
        self.window.setWindowIcon(T.window_icon())
        self.window.setMinimumSize(1120, 640)
        self.window.resize(1220, 830)
        self.search = Search()
        self.nav = NavList(self.show)
        self.stack = QStackedWidget()
        W.row(self.window, self._sidebar(), self._main(), gap=0, margins=(0, 0, 10, 10))
        self.found = self.search.found = Found(self)
        self.search.textEdited.connect(self.found.find)
        self.search.textChanged.connect(lambda t: t or self.found.hide())
        self.toast = W.Toast(self.window)
        for keys, do in (("Ctrl+S", self.save), ("Ctrl+K", self._to_search),
                         ("Ctrl+F", self._to_search)):
            QShortcut(QKeySequence(keys), self.window, do)
        self.minibar = MiniBar(self)
        self.pages: dict[str, Page] = {}
        self.current: str | None = None
        self.apply_topmost(self.cfg.capture.always_on_top)
        self.show("home")
        self.window.setFocus()              # not in the search, until asked
        self.timer = QTimer(self.window, interval=1000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self._tick()
        # Made up front so the Discord bot (if set up) can !start the macro.
        self.engine = Engine(self.cfg)
        self.engine.on_status = self._on_engine_status
        hk = self.cfg.hotkeys
        start_hotkeys(hk.start, hk.pause, hk.stop,
                      lambda: self.calls.ask.emit(self.start),
                      lambda: self.calls.ask.emit(self.pause),
                      lambda: self.calls.ask.emit(self.stop))

    # ------------------------------------------------------------ layout
    def _sidebar(self) -> QWidget:
        side = QWidget()
        side.setFixedWidth(228)
        pages = QScrollArea()
        pages.setWidgetResizable(True)
        pages.setFrameShape(QFrame.Shape.NoFrame)
        pages.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        pages.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        pages.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        pages.setWidget(self.nav)
        self.version = W.label(f"v{__version__}", "small")
        self.sun = W.Button("", self._other_theme, "ghost", "sun", small=True)
        self._name_theme()
        self.pin = Pin("pin", "Keep the window above the game",
                       self.cfg.capture.always_on_top, self.apply_topmost)
        foot = W.row(None, self.version, None, self.pin, self.sun,
                     W.Button("", self.check_updates, "ghost", "refresh-cw", small=True,
                              tip="Check for updates"), gap=2, margins=(6, 6, 0, 0))
        W.column(side, Brand(), 12, self.search, 10, pages, foot, margins=(12, 14, 12, 0))
        return side

    def _main(self) -> QWidget:
        panel = W.frame("panel")
        self.title, self.sub = W.label("", "h1"), W.label("", "muted")
        self.light, self.state = W.Dot(), W.label("", "soft")
        self.btn_start = W.Button("Start", self.start, "primary", "play",
                                  self.cfg.hotkeys.start.upper())
        self.btn_pause = W.Button("Pause", self.pause, icon="pause",
                                  key=self.cfg.hotkeys.pause.upper())
        self.btn_stop = W.Button("Stop", self.stop, "danger", "square",
                                 self.cfg.hotkeys.stop.upper())
        head = QWidget()
        head.setFixedHeight(82)
        W.row(head, W.column(None, None, self.title, self.sub, None, gap=1), None, self.light,
              self.state, 10, self.btn_start, self.btn_pause, self.btn_stop, gap=6,
              margins=(28, 0, 24, 0))
        W.column(panel, head, self.stack, margins=(1, 1, 1, 1))
        holder = QWidget()
        W.column(holder, panel, margins=(0, 10, 0, 0))
        return holder

    def _to_search(self) -> None:
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    def _other_theme(self) -> None:
        self.cfg.capture.theme = "light" if T.name == "dark" else "dark"
        old = self.window.grab() if self.window.isVisible() else None
        T.apply(self.cfg.capture.theme)
        T.style_frame(self.window)
        self._name_theme()
        if old is not None:
            fade = Fade(self.window, self.window)
            fade.pix = old
        self.mark_dirty()

    def _name_theme(self) -> None:
        self.sun.put(icon="sun" if T.name == "dark" else "moon")
        self.sun.setToolTip("Light colors" if T.name == "dark" else "Dark colors")
        self.sun.setAccessibleName(self.sun.toolTip())

    # ------------------------------------------------------------- pages
    def page(self, key: str) -> Page:
        if key not in self.pages:
            kinds = {"home": HomePage, "gather": GatherPage, "planters": PlantersPage,
                     "log": LogPage}
            if key in kinds:
                page = kinds[key](self)
            else:
                text, attr, sub = next((t, a, s) for _, items in NAV
                                       for k, t, _i, a, s in items if k == key)
                page = {"quests": QuestsPage, "dashboard": LivePage}.get(key, SettingsPage)(
                    self, text, attr, sub)
            self.pages[key] = page
            self.stack.addWidget(page.widget)
        return self.pages[key]

    def forget(self, key: str) -> None:
        """Build a page again when it's next shown: its settings changed elsewhere."""
        page = self.pages.pop(key, None)
        if page is not None:
            self.stack.removeWidget(page.widget)
            page.widget.deleteLater()

    def show(self, key: str) -> None:
        page = self.page(key)
        was = self.stack.currentWidget()
        fade = was is not None and was is not page.widget and self.window.isVisible()
        if fade:
            old = Fade(self.stack, was)
        self.stack.setCurrentWidget(page.widget)
        if fade:
            old.raise_()
        self.current = key
        self.nav.put(key)
        self.title.setText(page.title)
        self.sub.setText(page.subtitle)
        self.sub.setVisible(bool(page.subtitle))
        page.refresh()

    # ----------------------------------------------------------- updates
    def _tick(self) -> None:
        while not self.log_q.empty():
            self.log_lines.append(self.log_q.get_nowait())
        if len(self.log_lines) > LOG_LINES:
            del self.log_lines[:len(self.log_lines) - LOG_LINES]
        if self.small:
            self._refresh_minibar()
            return              # nobody sees the window: leave the time to the game
        self._refresh_state()
        if self.current:
            self.pages[self.current].refresh()

    def _refresh_state(self) -> None:
        eng = self.engine
        running = bool(eng and eng.running)
        paused = running and eng.control.paused
        game = getattr(eng, "game", None) if eng else None
        runtime = f" for {_hm(game.stats.runtime())}" if running and game else ""
        self.light.put("warn" if paused else "good" if running else "muted",
                       running and not paused)
        self.state.setText(f"Paused{runtime and ', running' + runtime}" if paused
                           else f"Running{runtime}" if running else "Not running")
        self.btn_start.setVisible(not running)
        self.btn_pause.setVisible(running)
        self.btn_stop.setVisible(running)
        self.btn_pause.put(text="Resume" if paused else "Pause",
                           icon="play" if paused else "pause")
        cfg = self.cfg
        for key, active in (
                ("planters", cfg.planters.enabled), ("vichop", cfg.vichop.enabled),
                ("quests", any(getattr(cfg.quests, g) for g in (
                    "polar_bear", "black_bear", "brown_bear", "bucko_bee", "riley_bee",
                    "honey_bee"))),
                ("discord", bool(cfg.discord.webhook_url or cfg.discord.bot_token)),
                ("hotbar", any(s.enabled for s in cfg.hotbar))):
            self.nav.items[key].put(active=active)

    def _refresh_minibar(self) -> None:
        eng, bar = self.engine, self.minibar
        game = getattr(eng, "game", None) if eng else None
        stats = game.stats if game is not None else None
        paused = bool(eng and eng.running and eng.control.paused)
        bar.dot.put("warn" if paused else "good")
        bar.time.setText(_hm(stats.runtime()) if stats else "")
        doing, where = _doing((stats.current_task if stats else "") or "")
        text = ("Paused" if paused else where if doing == "Now" else f"{doing} {where}")
        bar.task.setText(bar.task.fontMetrics().elidedText(
            text, Qt.TextElideMode.ElideRight, bar.task.width()))
        pct = getattr(stats, "backpack", None) if stats else None
        bar.bag.put((pct or 0) / 100)
        bar.pct.setText(f"{pct}%" if pct is not None else "")
        bar.pause.put(icon="play" if paused else "pause")

    def mark_dirty(self, *_) -> None:
        if not self.dirty:
            self.dirty = True
            self._offer_save()

    def _offer_save(self) -> None:
        self.toast.put("Changes not saved yet", W.Button("Save", self.save, "primary", key="Ctrl S",
                                                         small=True), stay=True)

    # ------------------------------------------------------------ actions
    def commit(self) -> bool:
        try:
            for page in self.pages.values():
                page.commit()
        except ValueError as exc:
            W.tell(self.window, "That won't work", str(exc))
            return False
        return True

    def _saved(self) -> None:
        self.cfg.save(self.preset)
        self.dirty = False
        if self.engine is not None:
            self.engine.attach_pages()

    def save(self) -> bool:
        if not self.commit():
            return False
        self._saved()
        self.toast.put("Saved")
        self._refresh_state()
        return True

    def start(self) -> None:
        if not self.commit():
            return
        self._saved()
        self.toast.away()
        if self.engine is None or not self.engine.running:
            self.engine = Engine(self.cfg)
        self.engine.on_status = self._on_engine_status
        try:
            self.engine.start()
            self.compact(True)
        except ValueError as exc:
            W.tell(self.window, "Can't start yet", str(exc))

    def _on_engine_status(self, text: str) -> None:
        if text == "Stopped":
            self.calls.ask.emit(lambda: self.compact(False))

    def apply_topmost(self, on: bool) -> None:
        """Keep the window above Roblox. It still doesn't take keyboard focus
        from the game, so the macro keeps working."""
        changed = self.cfg.capture.always_on_top != on
        self.cfg.capture.always_on_top = on
        for w in (self.window, self.minibar):
            shown, at = w.isVisible(), w.geometry()
            w.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)
            if shown:                       # Qt hides a window when its flags change
                w.setGeometry(at)
                w.show()
        if changed:
            self.mark_dirty()

    def compact(self, on: bool) -> None:
        """While running, shrink to a small bar in the bottom left corner, so it stays
        visible without covering what the macro reads or clicks."""
        if on == self.small:
            return
        self.small = on
        if on:
            self.minibar.put_away(self.window.screen().availableGeometry())
            self._refresh_minibar()
            self.minibar.show()
            self.window.hide()
        else:
            # The macro may have stopped by itself while someone plays or types elsewhere.
            quiet = Qt.WidgetAttribute.WA_ShowWithoutActivating
            self.window.setAttribute(quiet, True)
            self.window.show()
            self.window.setAttribute(quiet, False)
            self.minibar.hide()
            self._tick()

    def closing(self) -> bool:
        """The window is being closed: True lets it."""
        if self.dirty:
            box = W.Dialog(self.window, "Save your changes?",
                           "They're lost if you close without saving.", "Save", "Close anyway")
            if box.exec() == W.QDialog.DialogCode.Accepted and not self.save():
                return False
        self.stop()
        QApplication.instance().quit()
        return True

    def check_updates(self, quiet: bool = False) -> None:
        """``quiet``: only speak up if there is a new version."""
        from .. import installed, updater

        self.version.setText("Checking…")

        def work() -> None:
            try:
                info = (installed if APP else updater).check()
            except Exception as exc:
                logging.getLogger(__name__).warning("Update check failed: %s", exc)
                self.calls.ask.emit(lambda: self._no_update(
                    "" if quiet else "Couldn't check for updates"))
                return
            self.calls.ask.emit(lambda: self._offer_update(info) if info.available
                                else self._no_update("" if quiet else
                                                     "You have the newest version"))

        threading.Thread(target=work, daemon=True).start()

    def _no_update(self, text: str) -> None:
        self.version.setText(f"v{__version__}")
        if text:
            self.toast.put(text)

    def _offer_update(self, info) -> None:
        self.version.setText(f"v{__version__}")
        if self.small:          # it started playing meanwhile; it asks again next time
            return
        what = (f"Version {info.latest} is out. You have {info.installed}." if APP
                else f"There's a new version: {info.message}")
        if not W.ask(self.window, "Do you want to update?", f"{what}\n\nHoneywise Macro closes, "
                     "installs it and opens again. Your settings are kept.", "Update now", "Not now"):
            return
        if APP:
            self._fetch_update(info)
            return
        self.stop()
        self.save()
        from .. import updater

        try:
            updater.update()
        except Exception as exc:
            W.tell(self.window, "The update didn't work", str(exc))
            return
        restart_app()

    def _fetch_update(self, info) -> None:
        """The installed program: fetch the new setup, then make way for it."""
        from .. import installed

        def tell(text: str) -> None:
            self.calls.ask.emit(lambda: self.version.setText(text))

        def work() -> None:
            try:
                path = installed.download(info, lambda pct: tell(f"Downloading {pct}%"))
            except Exception as exc:
                why = str(exc)
                tell(f"v{__version__}")
                self.calls.ask.emit(lambda: W.tell(self.window, "The update didn't work", why))
                return
            self.calls.ask.emit(lambda: self._hand_over(path))

        tell("Downloading…")
        threading.Thread(target=work, daemon=True).start()

    def _hand_over(self, path: Path) -> None:
        from .. import installed

        self.stop()
        if not self.save():         # something on a page isn't right; it says what
            self.version.setText(f"v{__version__}")
            return
        try:
            installed.run_setup(path)
        except OSError as exc:      # a virus scanner may have taken it away
            self.version.setText(f"v{__version__}")
            W.tell(self.window, "The update didn't work", str(exc))
            return
        os._exit(0)

    def pause(self) -> None:
        if self.engine:
            self.engine.pause()
            self._tick()

    def stop(self) -> None:
        if self.engine:
            self.engine.stop()
        self.compact(False)
        self._refresh_state()

    def close(self) -> None:
        """Let go of everything (the tests open more than one)."""
        self.timer.stop()
        logging.getLogger().removeHandler(self.handler)
        for w in (self.minibar, self.window):
            w.hide()
            w.deleteLater()


def restart_app() -> None:
    """Start a fresh copy of the app (with new dependencies) and exit."""
    import subprocess

    root = Path(__file__).resolve().parents[2]
    # "launch" installs any new requirements, then opens the window.
    subprocess.Popen([sys.executable, "-m", "bssmacro", "launch"], cwd=root)
    os._exit(0)


def run_gui(preset: Path) -> None:
    if sys.platform == "win32":         # its own icon in the taskbar, not Python's
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HoneywiseMacro")
    qt = QApplication.instance() or QApplication(sys.argv[:1])
    qt.setQuitOnLastWindowClosed(False)     # the window hides while the macro runs
    app = App(preset)
    app.window.show()
    if APP:     # start.bat looks before it opens the window
        QTimer.singleShot(1500, lambda: app.check_updates(quiet=True))
    qt.exec()
