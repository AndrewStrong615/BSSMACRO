"""Lets you follow the macro from any device, on the web page in ``bssmacro/web``.

Nothing connects to this PC. The macro keeps a line open to our small website (``site/``,
or one of your own) and sends what the page shows: now and then to leave something behind,
and every few seconds while somebody looks. Whoever has the passcode can look, and only
look: the page has no way to tell the macro anything.

The passcode is short, to be typed in. What proves to the website that it's this PC that
sends is a secret of its own, which never leaves this PC but for the website.
"""

from __future__ import annotations

import gzip
import io
import json
import logging
import random
import re
import secrets
import threading
import time
from functools import cache
from pathlib import Path

from . import __version__, materials
from .config import DATA_DIR
from .relay import LETTERS, plain
from .words import doing, nice

log = logging.getLogger(__name__)

FILE = DATA_DIR / "watch.json"
SITE = "https://honeywise.andrew-strong.workers.dev/watch"     # ours (wrangler.jsonc)
CODE = 8                        # letters: 650 billion passcodes, and the website takes 100,000 calls a day
IDLE, WATCHED = 900.0, 5.0      # s between sends, and while somebody looks
RETRY, FAILED = 15.0, 300.0     # s before it tries again, and the longest that gets
PING = 45.0                     # s between signs of life on a quiet line
PICTURE = (960, 60)             # the longest side of the game's picture, and its quality
LOG_LINES = 30
ADDRESS = re.compile(r"\b[a-z][\w+.-]*:[\\/]\S*", re.I)


# ----------------------------------------------------------------- the numbers
def snapshot(engine, recorder, history, lines=()) -> dict:
    """Everything the page shows, as it is now."""
    game = getattr(engine, "game", None)
    now = time.time()
    out = {"at": now, "version": __version__, "state": "stopped", "hours": history.dump()}
    if game is None or recorder is None:
        return out
    running = engine.running and recorder.ended is None
    paused = running and engine.control.paused
    stats = game.stats
    line, where = doing(stats.current_task)
    out |= {
        "state": "paused" if paused else "running" if running else "stopped",
        "doing": line, "where": where,
        "round": [nice(name) for name in materials.where(engine.cfg)
                  or [slot.name for slot in engine.cfg.gather.fields]],
        "log": [clean(text) for text in list(lines)[-LOG_LINES:]],
        "honey": recorder.track.have,
        "bag": stats.backpack, "bag_limit": engine.cfg.convert.max_backpack,
        "buffs": recorder.buffs if running else {},
        "nectar": {n: p for n, p in recorder.nectar.items() if p},
        "planters": planters(game.state),
        "picture": game.newest[0],
        "session": {"started": stats.started, "ended": recorder.ended or now,
                    "honey": recorder.earned, "secs": {k: round(v) for k, v in recorder.secs.items()},
                    "counts": dict(stats.counters)},
    }
    return out


def planters(state) -> list[dict]:
    from .tasks.planters import load_garden

    return [{"planter": nice(p.planter), "field": nice(p.field), "nectar": p.nectar,
             "placed": p.placed, "ready": p.harvest_at} for p in load_garden(state).out]


@cache
def log_lines():
    """The last lines of the log, for as long as the macro is open."""
    from .discord_bot import LogTail

    tail = LogTail(LOG_LINES)
    logging.getLogger().addHandler(tail)
    return tail.lines


def clean(line: str) -> str:
    """A line of the log without addresses: a private server's link lets anyone in."""
    return ADDRESS.sub("(link)", line)


def picture(frame) -> bytes:
    from PIL import Image

    side, quality = PICTURE
    image = Image.fromarray(frame)
    image.thumbnail((side, side))
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=quality)
    return out.getvalue()


# --------------------------------------------------------------- the passcode
class Keys:
    """The passcode to look with, and the secret this PC sends with."""

    def __init__(self, path: Path = FILE):
        self.path = path
        try:
            kept = json.loads(path.read_text())
            self.secret, self.code = str(kept["secret"]), plain(kept["code"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.renew()

    def renew(self) -> None:
        self.secret = secrets.token_hex(24)
        self.code = "".join(secrets.choice(LETTERS) for _ in range(CODE))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"secret": self.secret, "code": self.code}))

    @property
    def shown(self) -> str:
        """The passcode as it's easiest to read out: K7QM-4X2P."""
        return f"{self.code[:4]}-{self.code[4:]}"

    def link(self, site: str) -> str:
        # What follows a # isn't sent along when the page is asked for.
        return f"{site}/#{self.code}"


def address(settings) -> str:
    """The website to send to: ours, or the player's own (docs/WATCH.md)."""
    return settings.site.strip().rstrip("/") or SITE


# ----------------------------------------------------------------- sending
def connect(url: str, secret: str):
    import websocket            # as in discord_gateway.py

    return websocket.create_connection(
        url, timeout=20, header={"Authorization": f"Bearer {secret}", "User-Agent": "HoneywiseMacro"})


class Lost(Exception):
    """The line is gone, or was never there. Says why, for the window."""


def reason(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    if status == 403:
        return "another PC uses this passcode. Make a new one"
    if status in (404, 426):
        return "there's no tracker at that address"
    if status == 429 or status and status >= 500:
        return "the website is too busy now"
    return str(exc) if isinstance(exc, Lost) else "no connection to the website"


class Sender:
    """Keeps the line to the website, from a thread of its own, while the macro is open."""

    _shared: Sender | None = None

    def __init__(self, site: str, view, pictures: bool = True, keys: Keys | None = None):
        self.site, self.view, self.pictures = site, view, pictures
        self.keys = keys or Keys()
        self.problem = ""               # why there's no line, for the window
        self.sent = 0.0
        self.watched = False
        self._pictured = 0.0            # when the last picture sent was taken
        self._wake = threading.Event()
        self._closed = self._forget = self._news = False

    @classmethod
    def for_settings(cls, settings, view) -> Sender | None:
        """The one sender for these settings, started if needed (or None if it's off)."""
        old, site = cls._shared, address(settings)
        if old and settings.remote and (old.site, old.pictures) == (site, settings.remote_picture):
            old.view = view
            return old
        if old:
            old.close(forget=not settings.remote or old.site != site)
        cls._shared = None
        if settings.remote:
            cls._shared = cls(site, view, settings.remote_picture)
            threading.Thread(target=cls._shared.run, name="watch", daemon=True).start()
        return cls._shared

    def wake(self) -> None:
        """The macro started, paused or stopped: say so now, not at the next turn."""
        self._news = True

    def close(self, forget: bool = False) -> None:
        """Stop sending; with ``forget`` the website also throws away what it has."""
        self._forget, self._closed = forget, True
        self._wake.set()

    def renew(self) -> None:
        """A new passcode. Whoever looks with the old one is out at once."""
        self._forget = True
        self._wake.set()

    def run(self) -> None:
        wait = 0.0
        while True:
            self._wake.wait(wait)
            self._wake.clear()
            if self._closed:
                return
            if self._forget:            # there was no line: the old passcode just gets old
                self._new_code()
            before = self.sent
            try:
                self._talk()
                wait = 0.0
            except Exception as exc:  # no internet must never get in the macro's way
                problem = reason(exc)
                if not self.problem:
                    log.info("The live tracker's website: %s. Trying again.", problem)
                self.problem, self.watched = problem, False
                again = RETRY if self.sent > before else min(FAILED, max(RETRY, wait * 2))
                # Not everyone at the same moment when the website was away.
                wait = again * random.uniform(0.75, 1.25)

    def _new_code(self) -> None:
        self.keys.renew()
        self._forget = False

    def _talk(self) -> None:
        """One line to the website, until it's lost or no longer wanted."""
        import websocket

        host = re.match(r"\w+://[^/]+", self.site)
        if not host:
            raise Lost("there's no tracker at that address")
        line = connect(f"{re.sub('^http', 'ws', host[0])}/api/live/{self.keys.code}", self.keys.secret)
        try:
            due, heard, pinged = 0.0, time.monotonic(), time.monotonic()
            while True:
                if self._closed or self._forget:
                    if self._forget:
                        line.send("forget")
                    if not self._closed:
                        self._new_code()
                    return
                now = time.monotonic()
                if self._news or now >= due:
                    self._news = False
                    line.settimeout(20)
                    self.send(line)
                    self.problem, self.sent = "", time.time()
                    due = time.monotonic() + (WATCHED if self.watched else IDLE)
                if now - pinged > PING:
                    line.ping()
                    pinged = now
                if now - heard > PING * 2.5:
                    raise Lost("the connection dropped")
                line.settimeout(0.5)
                try:
                    code, frame = line.recv_data_frame(True)
                except websocket.WebSocketTimeoutException:
                    continue
                heard = time.monotonic()
                if code == websocket.ABNF.OPCODE_CLOSE:
                    raise Lost("the connection dropped")
                if code == websocket.ABNF.OPCODE_TEXT:
                    self.watched = frame.data == b"watch"
                    if self.watched:        # somebody new, who has seen nothing yet
                        due = self._pictured = 0.0
        finally:
            line.close(timeout=1)

    def send(self, line) -> None:
        """Send the numbers, and the game's picture if somebody's looking."""
        doc = self.view()
        if not self.pictures:
            doc.pop("picture", None)
        line.send_binary(gzip.compress(json.dumps(doc, separators=(",", ":")).encode(), 6))
        if not (self.watched and self.pictures):
            return
        at, frame = self.view.newest()
        if frame is not None and at > self._pictured:
            line.send_binary(picture(frame))
            self._pictured = at


class View:
    """What the page shows, of whichever engine runs now."""

    def __init__(self, engine, history):
        self.engine, self.history, self.lines = engine, history, log_lines()

    def __call__(self) -> dict:
        return snapshot(self.engine, self.engine.recorder, self.history, self.lines)

    def newest(self):
        game = getattr(self.engine, "game", None)
        return game.newest if game is not None else (0.0, None)
