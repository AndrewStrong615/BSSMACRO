"""What the macro did, hour by hour: the numbers behind the hourly reports.

As in StatMonitor, the hourly report of Natro Macro, this follows the honey, how full
the backpack is, which buffs are on and what the time went to. It only looks at pictures
the macro took for itself, so it costs the game nothing.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import Counter
from collections.abc import Callable
from functools import cache
from pathlib import Path

from .config import DATA_DIR
from .core import buffbar, honey, nectar, vision
from .words import doing, kind

log = logging.getLogger(__name__)

FILE = DATA_DIR / "history.json"
HOURS = 48              # hours to keep
LOOK_EVERY = 6.0        # s between looks at a picture, as StatMonitor
SAVE_EVERY = 60.0
STEP = 1.0
LEVELS = "0123456789A"  # a buff's count in one minute, as a letter; "." if nobody looked


def hour_of(now: float) -> int:
    """When the hour on the clock began. Some clocks are half an hour off the others."""
    t = time.localtime(now)
    return int(now) - t.tm_min * 60 - t.tm_sec


class HoneyTrack:
    """The honey we earned, from readings that can be wrong or missing."""

    MOST = 1.1      # more than this times our honey between two looks is a misreading ...
    SURE = 3        # ... unless this many looks in a row agree

    def __init__(self):
        self.have: int | None = None
        self._other: list[int] = []

    def look(self, seen: int | None) -> int:
        """Take in a reading; returns the honey earned since the last good one."""
        if seen is None:
            return 0
        if self.have is not None and self.have <= seen <= self.have * self.MOST:
            earned, self.have, self._other = seen - self.have, seen, []
            return earned
        if self._other and not self._other[-1] <= seen <= self._other[-1] * self.MOST:
            self._other = []
        self._other.append(seen)
        if len(self._other) < self.SURE:
            return 0
        # It really is something else: honey was spent, or none was read for a while.
        earned = max(0, seen - self.have) if self.have is not None else 0
        self.have, self._other = seen, []
        return earned


def _put(line: str, minute: int, letter: str) -> str:
    return line[:minute] + letter + line[minute + 1:]


def _new_hour(start: int) -> dict:
    return {"t": start, "honey": [0] * 60, "bag": [None] * 60, "did": " " * 60, "seen": "." * 60,
            "secs": {}, "fields": {}, "counts": {}, "buffs": {}}


class History:
    """The last hours, kept in a file so that a restart loses none of them."""

    def __init__(self, path: Path | None = FILE, clock: Callable[[], float] = time.time):
        self.path, self.clock = path, clock
        self.hours: list[dict] = []
        self.lock = threading.Lock()
        if path and path.exists():
            try:
                self.hours = json.loads(path.read_text())["hours"]
            except (ValueError, KeyError, TypeError, OSError) as exc:
                log.warning("Couldn't read %s (%s); the hourly reports start afresh", path, exc)

    def hour(self, now: float) -> tuple[dict, int]:
        """The report ``now`` belongs to, and the minute in it."""
        start = hour_of(now)
        if not self.hours or self.hours[-1]["t"] != start:
            self.hours = [h for h in self.hours if start - HOURS * 3600 < h["t"] < start]
            self.hours.append(_new_hour(start))
        return self.hours[-1], min(59, int(now - start) // 60)

    def dump(self) -> list[dict]:
        with self.lock:
            oldest = hour_of(self.clock()) - HOURS * 3600
            return json.loads(json.dumps([h for h in self.hours if h["t"] > oldest]))

    def save(self) -> None:
        if not self.path:
            return
        text = json.dumps({"hours": self.dump()}, separators=(",", ":"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(text)
        tmp.replace(self.path)


@cache
def shared() -> History:
    """The one the macro writes in; pressing Start makes a new engine, not new reports."""
    return History()


class Recorder:
    """Writes down one session, from Start to Stop, once a second."""

    def __init__(self, engine, history: History):
        self.engine, self.history = engine, history
        self.track = HoneyTrack()
        self.earned = 0
        self.secs: Counter = Counter()
        self.buffs: dict[str, float] = {}       # as last seen ...
        self.nectar: dict[str, float] = {}
        self.looked = 0.0                       # ... and when
        self._before: Counter = Counter()       # the counts at the last tick
        self._minute: tuple[int, int] | None = None
        self._time_in: Counter = Counter()      # what this minute went to
        self._levels: dict[str, list[float]] = {}
        self._looks = 0
        self.ended: float | None = None
        self._stop = threading.Event()

    # ------------------------------------------------------------ thread
    def start(self) -> None:
        threading.Thread(target=self._run, name="recorder", daemon=True).start()

    def stop(self) -> None:
        self.ended = self.history.clock()
        self._stop.set()

    def _run(self) -> None:
        last = saved = time.monotonic()
        while not self._stop.wait(STEP):
            now = time.monotonic()
            try:
                # A PC that was asleep didn't gather all that time.
                self.tick(min(now - last, 5 * STEP))
                if now - saved >= SAVE_EVERY:
                    saved = now
                    self.history.save()
            except Exception:       # a report must never get in the macro's way
                log.debug("Couldn't write down this second", exc_info=True)
            last = now
        try:
            self.tick(0.0)
            self.history.save()
        except Exception:
            log.debug("Couldn't save the hourly reports", exc_info=True)

    # -------------------------------------------------------------- a second
    def tick(self, passed: float) -> None:
        game = self.engine.game
        if game is None:
            return
        now = self.history.clock()
        with self.history.lock:
            hour, minute = self.history.hour(now)
            if self._minute != (hour["t"], minute):
                self._minute = (hour["t"], minute)
                self._time_in.clear()
                self._levels.clear()
                self._looks = 0
            did = "p" if self.engine.control.paused else kind(game.stats.current_task)
            if passed:
                self._time_in[did] += passed
                self.secs[did] += passed
                hour["secs"][did] = round(hour["secs"].get(did, 0) + passed, 1)
                most = self._time_in.most_common(1)[0][0]
                hour["did"] = _put(hour["did"], minute, most)
                if did == "g":
                    field = doing(game.stats.current_task)[1]
                    hour["fields"][field] = round(hour["fields"].get(field, 0) + passed, 1)
            counts = Counter(game.stats.counters)
            for name, n in (counts - self._before).items():
                hour["counts"][name] = hour["counts"].get(name, 0) + n
            self._before = counts
            if did != "p" and game.stats.backpack is not None:
                hour["bag"][minute] = game.stats.backpack
        at, frame = game.newest
        if frame is not None and at > self.looked and now - self.looked >= LOOK_EVERY:
            self.look(at, frame, hour, minute)

    def look(self, at: float, frame, hour: dict, minute: int) -> None:
        """Read the honey, the backpack and the buffs off a picture."""
        self.looked = at
        game = self.engine.game
        bag = vision.backpack_percent(frame, game.cfg.capture.backpack_offset)
        if bag is not None:         # covered for a moment: the last one still tells more
            game.stats.backpack = bag
        earned = self.track.look(honey.honey_total(frame))
        self.buffs, self.nectar = buffbar.read(frame), nectar.read_nectars(frame)
        with self.history.lock:
            self.earned += earned
            hour["honey"][minute] += earned
            self._looks += 1
            hour["seen"] = _put(hour["seen"], minute, "0")
            for name in buffbar.MOST:
                if name in self.buffs or name in self._levels:
                    self._levels.setdefault(name, []).append(self.buffs.get(name, 0))
            for name in {*hour["buffs"], *self._levels}:
                # Looks before it first showed this minute count as none.
                mean = sum(self._levels.get(name, [])) / self._looks
                level = LEVELS[min(10, max(mean > 0, round(mean)))]
                hour["buffs"][name] = _put(hour["buffs"].get(name, hour["seen"]), minute, level)
