"""When something doesn't work: what's wrong with this PC's setup, and a problem report."""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, QStandardPaths, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import QDialog, QPlainTextEdit, QWidget

from .. import checkup, report
from ..config import WALKSPEEDS, Config
from ..installed import plain_dlls
from ..updater import DISCORD, REPO
from . import theme as T
from . import widgets as W

if TYPE_CHECKING:
    from .app import App

log = logging.getLogger(__name__)
ISSUES = f"https://github.com/{REPO}/issues/new"


def join_discord() -> None:
    QDesktopServices.openUrl(QUrl(DISCORD))


class Mark(QWidget):
    """Whether it's right."""

    def __init__(self, ok: bool):
        super().__init__()
        self.ok = ok
        self.setFixedSize(20, 20)

    def paintEvent(self, _event) -> None:
        colour = T.C.good if self.ok else T.C.warn
        T.draw_icon(QPainter(self), "check" if self.ok else "triangle-alert", QRectF(1, 1, 18, 18),
                    QColor(colour), 2)


class Checks(W.Dialog):
    """What was looked at, each with what to do if it isn't right."""

    def __init__(self, parent: QWidget, title: str, text: str, checks: list[checkup.Check],
                 yes: str = "OK", no: str = ""):
        super().__init__(parent, title, text, yes, no)
        self.card.setFixedWidth(520)
        at = 2 if text else 1
        for check in checks:
            words = W.column(None, W.label(check.name, "strong"),
                             W.label(f"{check.says} {check.fix}".strip(), "small", wrap=True), gap=1)
            line = W.row(None, Mark(check.ok), gap=12, margins=(0, 4, 0, 4))
            line.addLayout(words, 1)
            if check.link and not check.ok:
                line.addWidget(W.Button("Open setting", lambda _=False, c=check: QDesktopServices.openUrl(
                    QUrl(c.link)), small=True))
            self.inside.insertLayout(at, line)
            at += 1


def may_start(app: "App") -> bool:
    """Whether to start, after saying what will keep the macro from reading the game."""
    app.look_through(True)
    try:
        wrong = [c for c in checkup.before_start(app.cfg) if c.says not in app.told]
    except Exception:  # noqa: BLE001 - better to try than to be kept by this
        log.exception("Couldn't check the game's window")
        return True
    finally:
        app.look_through(False)
    if not wrong:
        return True
    app.come_forward()
    if wrong[0].name == "Bee Swarm Simulator":
        W.tell(app.window, "Bee Swarm Simulator isn't open", wrong[0].fix)
        return False
    box = Checks(app.window, "It won't be able to read the game",
                 "Fix this first, or it will walk past things and get stuck.", wrong, "Start anyway", "Not now")
    if box.exec() != QDialog.DialogCode.Accepted:
        return False
    app.told |= {c.says for c in wrong}         # asked once
    return True


def after_stop(app: "App", game) -> None:
    """Say what went wrong that only the player can put right, each thing once: while it
    plays there's only the small bar, and its log is a page away."""
    ask_walkspeed(app, game)
    new = [checkup.Check(title, False, text) for title, (_, text) in getattr(game, "troubles", {}).items()
           if (title, text) not in app.told]
    if new:
        app.told |= {(c.name, c.says) for c in new}
        Checks(app.window, "It ran into trouble", "", new).exec()


def ask_walkspeed(app: "App", game) -> None:
    """Have the walk speed looked up if the walks didn't fit it."""
    doubt, now = getattr(game, "walkspeed_doubt", None), app.cfg.character.walkspeed
    if doubt is None or ("walk speed", now) in app.told:
        return
    app.told.add(("walk speed", now))           # asked once
    low, high = WALKSPEEDS

    def fine(text: str) -> None:
        try:
            if low <= W.to_number(text) <= high:
                return
        except ValueError:
            pass
        raise ValueError("Fill in a number, like 28 or 31.5.")

    said = W.ask_name(
        app.window, "Check your walk speed", f"{now:g}", "Save", fine, what="Walk speed", no="Leave it",
        text=f"It's set to {now:g}, but the walks came out as if it were another. If it's wrong, the macro "
             "misses fields and your hive. The game's settings show it, at the bottom, while you have no haste. "
             + doubt)
    if said and W.to_number(said) != now:
        app.put_walkspeed(W.to_number(said))


def check_setup(app: "App", cfg: "Config | None" = None) -> None:
    """Look everything over, without holding up the window, and say what was found. ``cfg``:
    settings that aren't kept yet."""
    if app.engine is not None and app.engine.running:
        app.toast.put("Stop the macro first, then check.")
        return
    if not app.commit():
        return
    app.toast.put("Looking at the game…", stay=True)
    app.look_through(True)

    def shown(checks: list[checkup.Check]) -> None:
        app.toast.away()
        app.look_through(False)
        app.checks = checks
        app.come_forward()
        bad = sum(not c.ok for c in checks)
        title = "Everything looks good" if not bad else \
            "One thing to fix" if bad == 1 else f"{bad} things to fix"
        Checks(app.window, title, "", checks).exec()

    def work() -> None:
        try:
            checks = checkup.look_over(cfg or app.cfg)
        except Exception:  # noqa: BLE001
            log.exception("The check didn't work")
            checks = [checkup.Check("The check", False, "It didn't work.", "Save a problem report.")]
        app.calls.ask.emit(lambda: shown(checks))

    threading.Thread(target=work, name="checkup", daemon=True).start()


class ReportDialog(W.Dialog):
    def __init__(self, parent: QWidget):
        super().__init__(parent, "What went wrong?", "", "Save the report", "Cancel")
        self.card.setFixedWidth(520)
        self.words = QPlainTextEdit(objectName="words")
        self.words.setPlaceholderText("What did you expect, and what did it do instead? About when was it?")
        self.words.setAccessibleName("What went wrong")
        self.words.setTabChangesFocus(True)
        self.words.setFixedHeight(120)
        box = W.frame()
        W.column(box, self.words, margins=(10, 8, 6, 8))
        self.inside.insertWidget(1, box)
        self.inside.insertWidget(2, W.label(
            "It saves one file on your desktop, with the end of the log, your settings and what this PC "
            "is like. Your name, Discord, private server and pictures are left out. Nothing is sent: you "
            "choose who gets it.", "small", wrap=True))
        self.words.setFocus()


def show_file(path: Path) -> None:
    """Open the folder it's in, with the file picked."""
    if sys.platform == "win32":
        with plain_dlls():
            subprocess.Popen(f'explorer /select,"{path}"')
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))


def save_report(app: "App") -> None:
    box = ReportDialog(app.window)
    if box.exec() != QDialog.DialogCode.Accepted:
        return
    folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
                  or Path.home())
    try:
        path = report.save(folder, app.cfg, box.words.toPlainText(), app.checks)
    except OSError as exc:
        log.warning("Couldn't save the report: %s", exc)
        W.tell(app.window, "The report wasn't saved", "Windows wouldn't let it write on your desktop. "
               "Is the disk full, or is a virus scanner guarding your folders?")
        return
    show_file(path)
    if W.ask(app.window, "The report is on your desktop", f"It's called {path.name}. Send it to whoever "
             "gave you the macro, or add it to a new issue on GitHub. Everyone can read it there.",
             "Open GitHub", "Done"):
        QDesktopServices.openUrl(QUrl(ISSUES))
