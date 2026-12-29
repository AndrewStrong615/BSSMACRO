"""Timers that survive a restart (dispensers, mobs, planters, boosts)."""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .config import STATE_FILE

log = logging.getLogger(__name__)

AHEAD = 24 * 3600.0         # s: some are set in the future, for a stop that can wait longer


class State:
    def __init__(self, path: Path | None = STATE_FILE,
                 clock: Callable[[], float] = time.time):
        self.path = Path(path) if path else None
        self.clock = clock
        self._lock = threading.Lock()
        self.timers: dict[str, float] = {}
        self.data: dict[str, Any] = {}
        self.load()

    # ---------------------------------------------------------------- io
    def load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            timers = {k: float(v) for k, v in raw.get("timers", {}).items()}
            self.data = dict(raw.get("data", {}))
        except (ValueError, TypeError, AttributeError, OSError) as exc:
            log.warning("Could not read %s (%s); starting fresh", self.path, exc)
            return
        # The PC's clock was ahead when these were noted: they'd hold a stop up for as long.
        now = self.clock()
        self.timers = {k: v if v <= now + AHEAD else now for k, v in timers.items()}

    def save(self) -> None:
        if not self.path:
            return
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            text = json.dumps({"timers": self.timers, "data": self.data}, indent=2)
            for again in (True, True, False):
                try:
                    tmp.write_text(text, encoding="utf-8")
                    tmp.replace(self.path)
                    return
                except OSError as exc:      # Windows: a virus scanner has it open; or a full disk
                    if not again:
                        log.warning("Couldn't save the timers: %s", exc)
                time.sleep(0.05)

    # ------------------------------------------------------------ timers
    def mark(self, key: str, when: float | None = None) -> None:
        self.timers[key] = self.clock() if when is None else when
        self.save()

    def last(self, key: str) -> float:
        return self.timers.get(key, 0.0)

    def since(self, key: str) -> float:
        last = self.timers.get(key)
        return float("inf") if last is None else self.clock() - last

    def ready(self, key: str, cooldown: float) -> bool:
        return self.since(key) >= cooldown

    def remaining(self, key: str, cooldown: float) -> float:
        return max(0.0, cooldown - self.since(key))

    def clear(self, key: str) -> None:
        self.timers.pop(key, None)
        self.save()
