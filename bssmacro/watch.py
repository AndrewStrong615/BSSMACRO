"""Lets you follow the macro from anywhere, on the web page in ``bssmacro/web``.

Nothing connects to this PC. The macro sends what the page shows to a small website of
your own (``site/``) every half minute, and every few seconds while somebody looks. Whoever
has the link can look, and only look: the page has no way to tell the macro anything.

The link holds a random number that only this PC knows. The one needed to send is kept
here, and the one to look is worked out from it, so a link can't be used to send.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import logging
import re
import secrets
import threading
import time
import urllib.request
from functools import cache
from pathlib import Path

from . import __version__, materials
from .config import DATA_DIR
from .words import doing, nice

log = logging.getLogger(__name__)

FILE = DATA_DIR / "watch.json"
IDLE, WATCHED = 30.0, 5.0       # s between sends, and while somebody looks
FAILED = 300.0                  # longest wait after sends that fail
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


# ------------------------------------------------------------------- the link
class Keys:
    """The secret this PC sends with, and the link that's worked out from it."""

    def __init__(self, path: Path = FILE):
        self.path = path
        try:
            self.secret = json.loads(path.read_text())["secret"]
        except (OSError, ValueError, KeyError, TypeError):
            self.renew()

    def renew(self) -> None:
        """A new link; what the old one shows gets old, and is thrown away after two weeks."""
        self.secret = secrets.token_hex(24)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"secret": self.secret}))

    @property
    def room(self) -> str:
        return hashlib.sha256(self.secret.encode()).hexdigest()[:32]

    def link(self, site: str) -> str:
        # What follows a # isn't sent to any website, not even this one.
        return f"{site.rstrip('/')}/#{self.room}"


def address(settings) -> str:
    """The website to send to: the player's own (docs/WATCH.md), as there's none of ours."""
    return settings.site.strip().rstrip("/")


# ----------------------------------------------------------------- sending
class Sender:
    """Sends the numbers on, from a thread of its own, for as long as the macro is open."""

    _shared: Sender | None = None

    def __init__(self, site: str, view, pictures: bool = True, keys: Keys | None = None):
        self.site, self.view, self.pictures = site, view, pictures
        self.keys = keys or Keys()
        self.problem = ""               # why the last send failed, for the window
        self.sent = 0.0
        self.watched = False
        self._pictured = 0.0            # when the last picture sent was taken
        self._wake = threading.Event()
        self._closed = False

    @classmethod
    def for_settings(cls, settings, view) -> Sender | None:
        """The one sender for these settings, started if needed (or None if it's off)."""
        old, site = cls._shared, address(settings)
        if settings.remote and site:
            if old and (old.site, old.pictures) == (site, settings.remote_picture):
                old.view = view
                old.wake()
                return old
        if old:
            old.close()
        cls._shared = None
        if settings.remote and site:
            cls._shared = cls(site, view, settings.remote_picture)
            threading.Thread(target=cls._shared._loop, name="watch", daemon=True).start()
        return cls._shared

    def wake(self) -> None:
        self._wake.set()

    def close(self) -> None:
        self._closed = True
        self._wake.set()

    def _loop(self) -> None:
        wait = 0.0
        while True:
            self._wake.wait(wait)
            self._wake.clear()
            if self._closed:
                return
            try:
                self.send()
                self.problem, self.sent = "", time.time()
                wait = WATCHED if self.watched else IDLE
            except Exception as exc:  # no internet must never get in the macro's way
                if not self.problem:
                    log.info("Couldn't reach the web page: %s. Trying again.", exc)
                self.problem = str(exc) or type(exc).__name__
                wait = min(FAILED, max(IDLE, wait * 2))

    def send(self) -> None:
        """Send the numbers, and the game's picture if somebody's looking."""
        doc = self.view()
        if not self.pictures:
            doc.pop("picture", None)
        body = json.dumps(doc, separators=(",", ":")).encode()
        answer = json.loads(self._put("", gzip.compress(body, 6)))
        self.watched = bool(answer.get("watched"))
        if not (self.watched and self.pictures):
            return
        at, frame = self.view.newest()
        if frame is not None and at > self._pictured:
            self._put("/picture", picture(frame))
            self._pictured = at

    def _put(self, path: str, body: bytes) -> bytes:
        request = urllib.request.Request(
            f"{self.site}/api/{self.keys.room}{path}", data=body, method="PUT",
            headers={"Authorization": f"Bearer {self.keys.secret}",
                     "Content-Type": "application/octet-stream",
                     "User-Agent": "HoneywiseMacro"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.read()


class View:
    """What the page shows, of whichever engine runs now."""

    def __init__(self, engine, history):
        self.engine, self.history, self.lines = engine, history, log_lines()

    def __call__(self) -> dict:
        return snapshot(self.engine, self.engine.recorder, self.history, self.lines)

    def newest(self):
        game = getattr(self.engine, "game", None)
        return game.newest if game is not None else (0.0, None)
