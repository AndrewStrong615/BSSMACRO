"""The settings and control window, built with Qt (PySide6).

Layout: a sidebar with the six pages people use, a search over everything (see
``finding.py``), and the page on the right under the Start, Pause and Stop buttons.
Everything else is a page under Fields, Extra jobs, Settings or Help. With no settings yet, it opens on a few
questions instead (``SetupPage``). Changes save themselves. While the macro runs,
the window makes way for a small bar in the bottom left corner of the screen. Most
settings pages are generated from the dataclasses in ``config.py`` (see
``forms.py``), so every new setting appears automatically.
"""

from __future__ import annotations

import logging
import os
import queue
import re
import shutil
import sys
import threading
import time
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, fields, replace
from pathlib import Path

from PySide6.QtCore import QObject, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeySequence, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QSizePolicy,
    QStackedWidget,
    QWidget,
)

from .. import __version__, opening, presets, report
from ..config import APP, Config
from ..hotkeys import start_hotkeys
from . import forms, scenery
from . import help as helping
from . import theme as T
from . import widgets as W
from .finding import Index, Thing, everything
from .pages import (
    GatherPage,
    HelpPage,
    HivePage,
    HomePage,
    HubPage,
    LivePage,
    TeamPage,
    LogPage,
    MaterialPage,
    MorePage,
    Page,
    QuestsPage,
    SettingsPage,
    SetupPage,
    _doing,
    _hm,
)
from .presets import PresetsPage


# What plays the game takes the longest to load (numpy, OpenCV), and the window can be seen
# without it: none of the window's modules may load it by themselves (tests/test_opening.py).
def Engine(cfg: Config):  # noqa: N802
    from ..engine import Engine
    return Engine(cfg)


def _planters_page(app: App) -> Page:
    from .planters import PlantersPage
    return PlantersPage(app)


@dataclass(frozen=True)
class Spec:
    """A page. ``attrs`` are the parts of the config with its settings; ``also`` are
    other words to find it by."""

    title: str
    icon: str
    about: str = ""
    attrs: tuple[str, ...] = ()
    also: str = ""
    art: str = ""               # its picture, in web/game


# In the sidebar.
MAIN = {
    "home": Spec("Home", "house"),
    "gather": Spec("Fields", "flower", "Where to gather, for how long, and how.", ("gather",),
                   "gather round"),
    "hive": Spec("Your hive", "hexagon", "What the macro has to know about you.",
                 ("character", "gather"), "character color blue red white mixed"),
    "jobs": Spec("Extra jobs", "layout-grid", "What else to do between trips. All of it is "
                 "optional."),
    "settings": Spec("Settings", "sliders", "Fine as they are. Change them when you want to."),
    "help": Spec("Help", "circle-help", "For when something doesn't work."),
}
# The pages under those, in sections.
UNDER: dict[str, dict[str, dict[str, Spec]]] = {
    "gather": {
        "For every field": {
            "ai": Spec("AI gathering", "sparkles", "How it moves, which tokens", ("ai",)),
            "convert": Spec("Going home", "house", "When to go, and the balloon",
                            ("convert",), "make honey convert"),
            "travel": Spec("Getting around", "user-round", "Cannon, haste and popups",
                           ("character",), "character travel"),
        },
    },
    "jobs": {
        "Collecting": {
            "material": Spec("Farm a material", "shopping-basket", "Pick one to go for first", ("material",),
                             "farming resource ingredient blueberries strawberries craft", art="blueberry"),
            "stops": Spec("Dispensers", "shopping-basket", "Wealth Clock, Glue, Treats and more",
                          ("collect",), "stops collect", art="clock_s"),
            "planters": Spec("Planters", "sprout", "Grown for the nectars you want", (), "nectar",
                             art="planter_blue_clay"),
            "memory": Spec("Memory Match", "copy", "Play the boards. Costs honey", ("collect",),
                           art="memory_s"),
            "machines": Spec("Machines", "refresh-cw", "Blender, shrine, stickers. Use items", ("collect",), art="super_smoothie"),
            "beesmas": Spec("Beesmas", "gift", "The event's stops, while it's on", ("collect",),
                            art="snowflake"),
        },
        "Quests and fights": {
            "quests": Spec("Quests", "scroll-text", "For the bears and bees you pick", ("quests",),
                           art="token_bear_morph"),
            "bugs": Spec("Bugs and bosses", "bug", "Fight them whenever they're back",
                         ("collect",), "mobs kill", art="beetle_s"),
            "vichop": Spec("Vicious Bee", "swords", "Join other servers to find and fight it",
                           ("vichop",), "vic hop", art="stinger"),
            "mondohop": Spec("Mondo Hop", "swords", "Join servers to fight Mondo Chick",
                             ("mondo_hop",), "server", art="mountain_top_s"),
        },
        "Boosts and items": {
            "boosters": Spec("Field boosters", "zap", "Use one, and gather where it boosts",
                             ("collect",), art="field_dice"),
            "fieldboost": Spec("Auto Field Boost", "sparkles", "Keep one boosted. Uses dice and glitter", ("field_boost",), "afb", art="glitter"),
            "fielditems": Spec("Items while gathering", "zap", "Uses your extracts, oil and more",
                               ("field_items",), "during a boost buff potion smoothie enzymes glue drink stinger hotbar",
                               art="blue_extract"),
            "hotbar": Spec("Hotbar items", "keyboard", "Use items on a timer", ("hotbar",),
                           art="jelly_beans"),
        },
        "Other servers and accounts": {
            "serverhop": Spec("Server Hop", "refresh-cw", "Join other servers until it's night",
                              ("server_hop",), "change server", art="cannon_s"),
            "team": Spec("Helper accounts", "layers", "Let your accounts work together", ("relay",), "relay multi account alts host join code",
                         art="hive_s"),
            "tadsync": Spec("Tad Sync", "sparkles", "Helpers gather in your boosted field", ("tad_sync",), "tadsync alts helper glitter extend",
                            art="token_haste"),
            "robobear": Spec("Robo Bear helpers", "layout-grid", "Helpers gather for Robo Bear's "
                             "quests", ("robo_bear",), "rbc alts challenge", art="token_focus"),
        },
    },
    "settings": {
        "Staying connected": {
            "reconnect": Spec("Reconnect", "plug", "Rejoin after a disconnect",
                              ("reconnect",)),
            "discord": Spec("Discord", "message-circle", "Reports and remote control",
                            ("discord",)),
            "dashboard": Spec("Live tracker", "monitor-play", "Its page in your browser",
                              ("dashboard",), "live view watch from your phone localhost"),
        },
        "The program": {
            "presets": Spec("Presets", "layers", "Save, switch and share setups", (),
                            "import export copy profile"),
            "hotkeys": Spec("Hotkeys", "command", "Start, pause and stop",
                            ("hotkeys",)),
            "capture": Spec("Game window", "app-window", "If it can't see Roblox",
                            ("capture",)),
            "training": Spec("Training", "graduation-cap", "Learn from its own trips",
                             ("training",)),
        },
    },
    "help": {"": {
        "log": Spec("Log", "terminal", "Everything it did"),
    }},
}
PAGES: dict[str, Spec] = {**MAIN, **{k: spec for sections in UNDER.values()
                                     for pages in sections.values() for k, spec in pages.items()}}
PARENT = {k: hub for hub, sections in UNDER.items() for pages in sections.values() for k in pages}

TITLE_BAR = 40      # Windows' own, with some to spare: it isn't part of the window's size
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


def _trouble(troubles: dict[str, tuple[float, str]], now: float) -> str:
    """What the small bar says instead of what it does: the last trouble, for a minute and
    then now and again, as few look at it just then."""
    if not troubles:
        return ""
    title, (since, _) = max(troubles.items(), key=lambda t: t[1][0])
    return title if now - since < 60 or now % 20 < 5 else ""


class Calls(QObject):
    """Runs things in the window's own thread, asked from any other."""

    ask = Signal(object)

    def __init__(self):
        super().__init__()
        self.ask.connect(lambda do: do(), Qt.ConnectionType.QueuedConnection)


# ------------------------------------------------------------------ sidebar
class NavItem(W.Press):
    HIGH = 48

    def __init__(self, text: str, icon: str):
        super().__init__()
        self.setText(text)
        self.icon_name = icon
        self.on = False             # the page shown, or the one it's under
        self.setFixedHeight(self.HIGH)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def put(self, on: bool) -> None:
        if on != self.on:
            self.on = on
            self.update()

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        if not self.on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.color(c.hover, 0.7 * self.hover.at))
            p.drawRoundedRect(QRectF(self.rect()), 9, 9)
        T.draw_icon(p, self.icon_name, QRectF(13, self.HIGH / 2 - 10, 20, 20),
                    QColor(c.accent) if self.on else T.mix(c.muted, c.text, self.hover.at), 1.9)
        p.setFont(T.font(16, 600 if self.on else 500))
        p.setPen(QColor(c.text) if self.on else T.mix(c.soft, c.text, self.hover.at))
        p.drawText(self.rect().adjusted(46, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter,
                   self.text())
        W._focus_ring(p, self, 9)


class NavList(QWidget):
    """The pages. The mark behind the one shown slides to the next."""

    def __init__(self, show: Callable[[str], None]):
        super().__init__()
        self.items: dict[str, NavItem] = {}
        box = W.column(self, gap=3)
        for key, spec in MAIN.items():
            item = NavItem(spec.title, spec.icon)
            item.clicked.connect(lambda _=False, k=key: show(k))
            box.addWidget(item)
            self.items[key] = item
        box.addStretch(1)
        self.y_at = W.Glide(self, 0, ms=W.SMOOTH)
        self.current = ""

    def put(self, key: str) -> None:
        for k, item in self.items.items():
            item.put(k == key)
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
        box = QRectF(0.5, self.y_at.at + 0.5, self.width() - 1, NavItem.HIGH - 1)
        p.setPen(QPen(QColor(c.edge if T.name == "dark" else c.line), 1))
        p.setBrush(QColor(c.raised if T.name == "dark" else c.card))
        p.drawRoundedRect(box, 9, 9)


class Brand(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(40)

    def paintEvent(self, _event) -> None:
        p = W._painter(self)
        T.draw_logo(p, QRectF(5, 3, 32, 32))
        p.setFont(T.font(18, 700, T.DISPLAY))
        p.setPen(QColor(T.C.text))
        p.drawText(self.rect().adjusted(46, 0, 0, -1), Qt.AlignmentFlag.AlignVCenter, "Honeywise Macro")


class Found(QFrame):
    """What the search found, under its box."""

    MOST = 40

    def __init__(self, app: App):
        super().__init__(app.window)
        self.setObjectName("card")
        self.app = app
        self.index = Index(everything(PAGES, UNDER, app.cfg), PAGES)
        self.note = W.label("", "muted", wrap=True)
        self.note.setContentsMargins(12, 8, 12, 8)
        self.scroll = W.Scroll(margins=(0, 0, 0, 0), gap=2)
        W.column(self, self.note, self.scroll, margins=(6, 6, 6, 6))
        self.hits: list[Thing] = []
        self.rows: list[Hit] = []
        self.at = 0
        self.hide()

    def find(self, text: str) -> None:
        if not text.strip():
            self.hits = []
            self.hide()
            return
        self.hits, guess = self.index.find(text)
        del self.hits[self.MOST:]
        self.at = 0
        self.note.setText(f"Nothing says “{text.strip()}”." + (" The closest:" if self.hits else
                                                              " Try another word for it."))
        self.note.setVisible(guess or not self.hits)
        W.clear(self.scroll.box)
        self.rows = [Hit(self, i, t, self.index.option(t, text)) for i, t in enumerate(self.hits)]
        for row in self.rows:
            self.scroll.box.addWidget(row)
        self.scroll.setVisible(bool(self.hits))
        self.scroll.verticalScrollBar().setValue(0)
        host = self.app.search
        at = host.mapTo(self.app.window, host.rect().bottomLeft())
        wide = 460
        high = 14 + (Hit.HIGH + 2) * len(self.hits)
        if not self.note.isHidden():
            high += self.note.heightForWidth(wide - 14)
        self.setGeometry(at.x(), at.y() + 6, wide,
                         min(high, self.app.window.height() - at.y() - 24))
        self.show()
        self.raise_()

    def step(self, d: int) -> None:
        self.at = max(0, min(len(self.hits) - 1, self.at + d))
        for w in self.rows:
            w.update()
        if self.rows:
            self.scroll.ensureWidgetVisible(self.rows[self.at], 0, 4)

    def go(self, i: int | None = None) -> None:
        if self.hits:
            thing = self.hits[self.at if i is None else i]
            self.app.search.clear()
            self.app.search.clearFocus()
            self.hide()
            self.app.show(thing.page)
            if thing.key:
                self.app.pages[thing.page].reveal(thing)


class Hit(W.Press):
    """Something found: its name, and the way to it."""

    HIGH = 56

    def __init__(self, found: Found, i: int, thing: Thing, option: str):
        super().__init__()
        self.found, self.i, self.name = found, i, thing.name
        page = PAGES[thing.page]
        self.icon_name = page.icon
        way = [PAGES[PARENT[thing.page]].title] if thing.page in PARENT else []
        way += [page.title] * bool(thing.key or thing.name != page.title)
        way += [thing.where] * (thing.where not in ("", thing.name))
        self.way = " › ".join(way) or page.about
        if option and option != thing.name:
            self.way = f"Has “{option}” · {self.way}"
        self.setFixedHeight(self.HIGH)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName(f"{self.name}, {self.way}")
        self.clicked.connect(lambda: found.go(i))

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        on = self.found.at == self.i
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.color(c.hover, 1 if on else self.hover.at))
        p.drawRoundedRect(QRectF(self.rect()), 8, 8)
        T.draw_icon(p, self.icon_name, QRectF(13, self.HIGH / 2 - 9, 18, 18),
                    QColor(c.accent if on else c.muted), 1.9)
        room = self.width() - 58
        for text, f, y, ink in ((self.name, T.font(15, 600), 7, c.text),
                                (self.way, T.font(13), 29, c.muted)):
            p.setFont(f)
            p.setPen(QColor(ink))
            p.drawText(QRectF(44, y, room, 21), Qt.AlignmentFlag.AlignVCenter,
                       W.QFontMetrics(f).elidedText(text, Qt.TextElideMode.ElideRight, room))


class Search(W.Entry):
    def __init__(self):
        super().__init__("", 228, hint="Search everything")
        self.setAccessibleName("Search everything")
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
        T.draw_icon(p, "search", QRectF(11, self.height() / 2 - 8.5, 17, 17),
                    QColor(T.C.muted), 2)
        if not self.text() and not self.hasFocus():
            p.setFont(T.font(13, 500))
            p.setPen(QColor(T.C.muted))
            p.drawText(self.rect().adjusted(0, 0, -10, 0), Qt.AlignmentFlag.AlignRight
                       | Qt.AlignmentFlag.AlignVCenter, "Ctrl K")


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
        self.pct.setFixedWidth(46)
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
    def __init__(self, preset: Path, later: bool = False):
        """``later``: ``make_ready`` is called once the window shows."""
        self.preset = Path(preset)
        self.cfg = self._load()
        self.told: set = set()                      # what they were asked about, and left as it is
        self.looking = False                        # our window isn't in pictures of the game now
        self.checks: list = []                      # what was found when it was last looked over
        self.engine = None                          # an Engine, once it's loaded
        self.log_q: queue.Queue = queue.Queue()
        self.log_lines: list[LogLine] = []
        self.dirty = False
        self.small = False
        self.fresh = not self.preset.exists()       # nobody has set anything up yet
        self.watched = replace(self.cfg.dashboard)  # what the web pages were set up with
        self.discord = deepcopy(self.cfg.discord)   # and the bot
        self.relay = replace(self.cfg.relay)        # and the line to the other accounts
        self.handler = QueueHandler(self.log_q)
        logging.getLogger().addHandler(self.handler)
        self.calls = Calls()

        T.apply(self.cfg.capture.theme)
        scenery.own = self.cfg.capture.own_pictures
        self.window = Window(self)
        self.window.setWindowTitle("Honeywise Macro")
        self.window.setWindowIcon(T.window_icon())
        # Windows' display scale makes a screen smaller than its pixels: a laptop's of 1366
        # by 768 at 125% has 1093 by 614, and the buttons were below it.
        room = QGuiApplication.primaryScreen().availableGeometry()
        self.window.setMinimumSize(min(1120, room.width()), min(640, room.height() - TITLE_BAR))
        self.window.resize(min(1220, room.width()), min(830, room.height() - TITLE_BAR))
        self.search = Search()
        self.nav = NavList(self.show)
        self.stack = QStackedWidget()
        self.side = self._sidebar()
        W.row(self.window, self.side, self._main(), gap=0, margins=(0, 0, 10, 10))
        self.found = self.search.found = Found(self)
        self.search.textEdited.connect(self.found.find)
        self.search.textChanged.connect(lambda t: t or self.found.hide())
        self.toast = W.Toast(self.window)
        for keys, do in (("Ctrl+S", self.save), ("Ctrl+K", self._to_search),
                         ("Ctrl+F", self._to_search), ("Alt+Left", self.go_back)):
            QShortcut(QKeySequence(keys), self.window, do)
        self.minibar = MiniBar(self)
        self.pages: dict[str, Page] = {}
        self.current: str | None = None
        self.saving = QTimer(self.window, singleShot=True, interval=900)
        self.saving.timeout.connect(self._save_itself)
        self.apply_topmost(self.cfg.capture.always_on_top)
        self.show("setup" if self.fresh else "home")
        self.window.setFocus()              # not in the search, until asked
        if self.damaged:
            QTimer.singleShot(0, lambda: W.tell(self.window, "Your settings couldn't be read", self.damaged))
        self.timer = QTimer(self.window, interval=1000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self._tick()
        if not later:
            self.make_ready()

    def make_ready(self) -> None:
        """Take commands: from the keys, the web pages and Discord."""
        if self.engine is None:             # they may have pressed Start already
            # Made up front so the Discord bot (if set up) can !start the macro.
            self.engine = Engine(self.cfg)
        self.engine.on_status = self._on_engine_status
        hk = self.cfg.hotkeys
        start_hotkeys(hk.start, hk.pause, hk.stop,
                      lambda: self.calls.ask.emit(self.start),
                      lambda: self.calls.ask.emit(self.pause),
                      lambda: self.calls.ask.emit(self.stop),
                      {key: lambda nth=nth: self.calls.ask.emit(lambda: self.move_helper(nth))
                       for nth, key in enumerate((hk.helper_1, hk.helper_2, hk.helper_3))})

    def move_helper(self, nth: int) -> None:
        team = getattr(self.engine, "team", None)
        if team is not None:
            team.move_on(nth)

    def _load(self) -> Config:
        """The settings. A damaged file is put aside, or the window would never open again."""
        self.damaged = ""
        try:
            wrong: list[str] = []
            cfg = Config.load(self.preset, wrong)
            if wrong:
                shutil.copyfile(self.preset, self.preset.with_name(self.preset.name + ".damaged"))
                cfg.save(self.preset)
                names = list(dict.fromkeys(forms.label_for(re.split(r"[. ]", w.split(".", 1)[-1])[0])
                                           for w in wrong))
                self.damaged = ("These weren't right in the file, so they're back to normal: "
                                f"{', '.join(names)}. Everything else is as it was.")
            return cfg
        except Exception as exc:            # edited by hand, or cut short
            aside = self.preset.with_name(self.preset.name + ".damaged")
            logging.getLogger(__name__).error("Can't read %s: %s", self.preset, exc)
            try:
                self.preset.replace(aside)
                self.damaged = f"The file was damaged, so it starts afresh. The old one is kept as {aside.name}."
            except OSError:
                self.damaged = "The file is damaged, so it starts afresh."
            return Config()

    # ------------------------------------------------------------ layout
    def _sidebar(self) -> QWidget:
        side = QWidget()
        side.setFixedWidth(252)
        self.version = W.label(f"v{__version__}", "small")
        self.saved = W.label("", "small")
        self.switcher = W.Select("", [], 228)
        self.switcher.setAccessibleName("Preset")
        self.switcher.changed.connect(
            lambda name: self.use_preset(self.preset.with_name(name)))
        self.switch = QWidget()
        W.column(self.switch, W.label("Preset", "small"), self.switcher, gap=4)
        self.show_presets()
        discord = W.Button("Join our Discord", helping.join_discord, "ghost", "message-circle")
        W.column(side, Brand(), 12, self.search, 14, self.nav, None, discord, 8, self.switch, 8,
                 W.row(None, self.version, None, self.saved, margins=(6, 6, 6, 4)),
                 margins=(12, 14, 12, 0))
        return side

    def _main(self) -> QWidget:
        panel = W.frame("panel")
        self.title, self.sub = W.label("", "h1"), W.label("", "muted", wrap=True)
        self.back = W.Button("", self.go_back, icon="chevron-left")
        self.gap = QWidget()
        self.gap.setFixedWidth(8)
        self.light, self.state = W.Dot(), W.label("", "soft")
        self.btn_start = W.Button("Start", self.start, "primary", "play",
                                  self.cfg.hotkeys.start.upper())
        self.btn_pause = W.Button("Pause", self.pause, icon="pause",
                                  key=self.cfg.hotkeys.pause.upper())
        self.btn_stop = W.Button("Stop", self.stop, "danger", "square",
                                 self.cfg.hotkeys.stop.upper())
        self.head = QWidget()
        self.head.setFixedHeight(88)
        line = W.row(self.head, self.back, self.gap, gap=6, margins=(28, 0, 24, 0))
        line.addLayout(W.column(None, None, self.title, self.sub, None, gap=1), 1)
        for item in (self.light, self.state, 10, self.btn_start, self.btn_pause, self.btn_stop):
            W.add(line, item)
        W.column(panel, self.head, self.stack, margins=(1, 1, 1, 1))
        self.holder = QWidget()
        W.column(self.holder, panel, margins=(0, 10, 0, 0))
        return self.holder

    def _to_search(self) -> None:
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    def _other_theme(self) -> None:
        self.cfg.capture.theme = "light" if T.name == "dark" else "dark"
        old = self.window.grab() if self.window.isVisible() else None
        T.apply(self.cfg.capture.theme)
        T.style_frame(self.window)
        if old is not None:
            fade = Fade(self.window, self.window)
            fade.pix = old
        self.mark_dirty()

    # ------------------------------------------------------------- pages
    def spec(self, key: str) -> Spec:
        return PAGES[key]

    def under(self, hub: str) -> dict[str, dict[str, Spec]]:
        return UNDER[hub]

    def page(self, key: str) -> Page:
        if key not in self.pages:
            own = {"home": HomePage, "gather": GatherPage, "planters": _planters_page,
                   "log": LogPage, "setup": SetupPage, "presets": PresetsPage}
            kinds = {"hive": HivePage, "material": MaterialPage, "jobs": HubPage, "settings": MorePage, "help": HelpPage,
                     "quests": QuestsPage, "dashboard": LivePage,
                     "team": TeamPage, "tadsync": TeamPage, "robobear": TeamPage}
            page = (own[key](self) if key in own
                    else kinds.get(key, SettingsPage)(self, key, PAGES[key]))
            self.pages[key] = page
            self.stack.addWidget(page.widget)
        return self.pages[key]

    def forget(self, key: str) -> None:
        """Build a page again when it's next shown: its settings changed elsewhere."""
        page = self.pages.pop(key, None)
        if page is not None:
            self.stack.removeWidget(page.widget)
            page.widget.deleteLater()

    def use_hive(self, colour: str) -> bool:
        """Set everything that goes with a hive color, on every page."""
        if not self.commit():               # keep what was typed on the other pages
            return False
        self.cfg.use_hive(colour)
        for key in ("convert", "planters", "gather"):   # they still show the old values
            self.forget(key)
        self.mark_dirty()
        return True

    def show_presets(self) -> None:
        """The switcher in the sidebar, for who has more than one."""
        found = presets.files(self.preset.parent)
        self.switcher.options = [(p.name, presets.title(p)) for p in found]
        self.switcher.set_value(self.preset.name)
        self.switch.setVisible(len(found) > 1)

    def use_preset(self, path: Path) -> bool:
        """Switch to another preset. What's about the player and this PC stays."""
        ok = path != self.preset and self._switch(path)
        self.show_presets()
        return ok

    def _switch(self, path: Path) -> bool:
        if self.engine is not None and self.engine.running:
            self.toast.put("Stop the macro first, then switch.")
            return False
        if not self.save():                 # what was typed belongs to the old one
            return False
        try:
            new = presets.keep_own(Config.load(path), self.cfg)
        except Exception as exc:            # edited by hand, or cut short
            logging.getLogger(__name__).warning("Can't read %s: %s", path, exc)
            W.tell(self.window, "That preset can't be read", "Its file is damaged. Nothing "
                   "was changed.")
            return False
        for f in fields(Config):            # the engine has this same object
            setattr(self.cfg, f.name, getattr(new, f.name))
        self.keep_preset(path)
        self._saved()
        here = self.current
        for key in list(self.pages):
            self.forget(key)
        self.show(here)
        self.toast.put(f"Now using {presets.title(path)}")
        return True

    def keep_preset(self, path: Path) -> None:
        """This file is the one in use, also the next time it opens."""
        self.preset = path
        presets.set_current(path)
        self.show_presets()

    def end_setup(self) -> None:
        self.fresh = False
        self.show("home")
        for key in [k for k in self.pages if k != "home"]:
            self.forget(key)
        self.save()

    def go_back(self) -> None:
        if self.current in PARENT:
            self.show(PARENT[self.current])

    def show(self, key: str) -> None:
        if key == "setup" and not self.commit():
            return                          # its answers start from what's set now
        page = self.page(key)
        was = self.stack.currentWidget()
        fade = was is not None and was is not page.widget and self.window.isVisible()
        if fade:
            old = Fade(self.stack, was)
        self.stack.setCurrentWidget(page.widget)
        if fade:
            old.raise_()
        if key != self.current:
            scenery.look_again()
        self.current = key
        asking, hub = key == "setup", PARENT.get(key)
        for w in (self.side, self.head):
            w.setVisible(not asking)
        self.holder.layout().setContentsMargins(10 if asking else 0, 10, 0, 0)
        if not asking:
            self.nav.put(hub or key)
        for w in (self.back, self.gap):
            w.setVisible(hub is not None)
        if hub:
            self.back.put(text=PAGES[hub].title)
            self.back.setToolTip(f"Back to {PAGES[hub].title}")
            self.back.setAccessibleName(self.back.toolTip())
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
        # Lying over the game (live, Dec 28) it was taken for the field: he was "blocked" on
        # all sides. Only while it plays, or nobody could take a picture of the window.
        T.leave_out_of_pictures(self.window, running or self.looking)
        self.light.put("warn" if paused else "good" if running else "muted",
                       running and not paused)
        self.state.setText(f"Paused{runtime and ', running' + runtime}" if paused
                           else f"Running{runtime}" if running else "Not running")
        self.btn_start.setVisible(not running)
        self.btn_pause.setVisible(running)
        self.btn_stop.setVisible(running)
        self.btn_pause.put(text="Resume" if paused else "Pause",
                           icon="play" if paused else "pause")

    def _refresh_minibar(self) -> None:
        eng, bar = self.engine, self.minibar
        game = getattr(eng, "game", None) if eng else None
        stats = game.stats if game is not None else None
        paused = bool(eng and eng.running and eng.control.paused)
        trouble = "" if paused else _trouble(getattr(game, "troubles", {}), time.time())
        bar.dot.put("warn" if paused or trouble else "good")
        bar.time.setText(_hm(stats.runtime()) if stats else "")
        doing, where = _doing((stats.current_task if stats else "") or "")
        text = ("Paused" if paused else trouble if trouble else where if doing == "Now" else f"{doing} {where}")
        bar.task.setText(bar.task.fontMetrics().elidedText(
            text, Qt.TextElideMode.ElideRight, bar.task.width()))
        pct = getattr(stats, "backpack", None) if stats else None
        bar.bag.put((pct or 0) / 100)
        bar.pct.setText(f"{pct}%" if pct is not None else "")
        bar.pause.put(icon="play" if paused else "pause")

    def mark_dirty(self, *_) -> None:
        """Something changed: it's saved once the changes stop coming."""
        self.dirty = True
        self.saved.setText("")
        self.saving.start()

    def _save_itself(self) -> None:
        if self.current == "setup" and self.fresh:
            return                          # half the questions aren't settings yet
        try:
            for page in self.pages.values():
                page.commit()
        except ValueError as exc:           # perhaps still typing, so no question about it
            self.toast.put(f"Not saved yet. {exc}", stay=True)
            return
        self._saved()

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
        self.saving.stop()
        self.cfg.save(self.preset)
        self.dirty = False
        self.fresh = False
        self.saved.setText("Saved")
        self.toast.away()
        if self.engine is not None and self.watched != self.cfg.dashboard:
            self.watched = replace(self.cfg.dashboard)
            self.engine.attach_pages()
        if self.engine is not None and self.discord != self.cfg.discord:
            self.discord = deepcopy(self.cfg.discord)
            self.engine.attach_discord()
        if self.engine is not None and self.relay != self.cfg.relay:
            self.relay = replace(self.cfg.relay)
            self.engine.attach_team()

    def save(self) -> bool:
        if not self.commit():
            return False
        self._saved()
        self._refresh_state()
        return True

    def start(self) -> None:
        going = self.engine is not None and self.engine.running
        if self.current == "setup" and not going and not self.pages["setup"].finish():
            self.come_forward()             # the key works in the game too, where this isn't seen
            return
        if not self.commit():
            return
        self._saved()
        if not going and sys.platform == "win32" and not helping.may_start(self):
            return
        if not going:
            self.engine = Engine(self.cfg)
        self.engine.on_status = self._on_engine_status
        try:
            self.engine.start()
            self.compact(True)
        except ValueError as exc:
            W.tell(self.window, "Can't start yet", str(exc))

    def come_forward(self) -> None:
        """In front of the game, for something that can't wait."""
        if self.window.isMinimized():
            self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()
        if sys.platform == "win32":
            from ..core.screen import bring_forward
            bring_forward(int(self.window.winId()))

    def _on_engine_status(self, text: str) -> None:
        if text == "Stopped":
            which = self.engine
            self.calls.ask.emit(lambda: self._stopped(which))

    def _stopped(self, which: Engine | None) -> None:
        if which is not self.engine:        # it plays again already: stay the small bar
            return
        self.compact(False)
        helping.after_stop(self, getattr(self.engine, "game", None))

    def look_through(self, on: bool) -> None:
        """Have our window left out of pictures of the game: on a small screen it lies over it."""
        self.looking = on
        T.leave_out_of_pictures(self.window, on)

    def put_walkspeed(self, speed: float) -> None:
        if self.commit():
            self.cfg.character.walkspeed = speed
            self._saved()
            here = self.current
            for page in list(self.pages):   # they still show the old one
                self.forget(page)
            self.show(here)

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

    def own_pictures(self, on: bool) -> None:
        """Show the player's own pictures of the fields, and take them; or the built-in ones."""
        self.cfg.capture.own_pictures = scenery.own = on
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
            scenery.look_again()            # the macro may have taken some meanwhile
            self._tick()

    def closing(self) -> bool:
        """The window is being closed: True lets it."""
        if self.dirty and not (self.current == "setup" and self.fresh):
            try:
                for page in self.pages.values():
                    page.commit()
                self._saved()
            except ValueError as exc:
                if not W.ask(self.window, "One setting isn't right", f"{exc}\n\nClose without "
                             "your last changes?", "Close anyway", "Go back"):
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
                why = "" if quiet else f"No update. {updater.in_words(exc)}"
                self.calls.ask.emit(lambda: self._no_update(why))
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
            logging.getLogger(__name__).exception("The update failed")
            W.tell(self.window, "The update didn't work", updater.in_words(exc))
            return
        restart_app()

    def _fetch_update(self, info) -> None:
        """The installed program: fetch the new setup, then make way for it."""
        from .. import installed, updater

        def tell(pct: int) -> None:
            self.calls.ask.emit(lambda: self._downloading(pct))

        def work() -> None:
            try:
                path = installed.download(info, tell)
            except Exception as exc:
                logging.getLogger(__name__).exception("The download failed")
                why = updater.in_words(exc)
                self.calls.ask.emit(lambda: self._no_download(why))
                return
            self.calls.ask.emit(lambda: self._hand_over(path))

        self._downloading(0)
        threading.Thread(target=work, daemon=True).start()

    def _downloading(self, pct: int) -> None:
        self.version.setText(f"Downloading {pct}%")
        self.toast.put(f"Downloading the update: {pct}%. It installs by itself.", stay=True)

    def _no_download(self, why: str) -> None:
        self.version.setText(f"v{__version__}")
        self.toast.away()
        W.tell(self.window, "The update didn't work", why)

    def _hand_over(self, path: Path) -> None:
        from .. import installed, updater

        self.stop()
        if not self.save():         # something on a page isn't right; it says what
            self.version.setText(f"v{__version__}")
            return
        try:
            installed.run_setup(path)
        except OSError as exc:      # a virus scanner may have taken it away
            self.version.setText(f"v{__version__}")
            W.tell(self.window, "The update didn't work", updater.in_words(exc))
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


def _load_the_rest(app: App) -> None:
    """What the window doesn't need to be seen, while it can be used already."""
    log = logging.getLogger(__name__)
    try:
        from .. import engine  # noqa: F401
        from . import planters  # noqa: F401
    except Exception:  # noqa: BLE001 - Start says so again, in words
        log.exception("Couldn't load what plays the game")
    opening.mark("the rest")
    app.calls.ask.emit(app.make_ready)
    log.info("Opening took %s", opening.in_words())
    # Windows can take seconds to say what kind of PC it is.
    log.info("This is %s", report.this_pc().replace("\n", "; "))


def run_gui(preset: Path) -> None:
    if sys.platform == "win32":         # its own icon in the taskbar, not Python's
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HoneywiseMacro")
    qt = QApplication.instance() or QApplication(sys.argv[:1])
    qt.setQuitOnLastWindowClosed(False)     # the window hides while the macro runs
    opening.mark("Qt")
    app = App(preset, later=True)
    opening.mark("window")
    app.window.show()
    qt.processEvents()
    opening.mark("shown")
    opening.take_picture_away()
    threading.Thread(target=_load_the_rest, args=(app,), name="opening", daemon=True).start()
    if APP:     # start.bat looks before it opens the window
        QTimer.singleShot(1500, lambda: app.check_updates(quiet=True))
    qt.exec()
