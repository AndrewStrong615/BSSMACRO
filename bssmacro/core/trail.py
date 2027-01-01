"""A small picture of where we are, once a second along a walk, to see where a miss went wrong."""

from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from typing import Callable

import numpy as np

log = logging.getLogger(__name__)

EVERY = 1.0             # seconds between two pictures
KEEP = 120              # pictures at most, the newest


class Launch:
    """How soon the cannon fires after we press E, on a thread of its own.

    The whole flight goes by the clock from that press. Live (Dec 29 to 31) it came down
    short at Bucko, Polar Bear and the Wealth Clock four to six times in a row, and then
    hit as often, with the same times on our side: does the cannon fire later then? This
    only notes what the game showed, for hits and misses alike.
    """

    EVERY, SECONDS = 0.05, 2.0

    def __init__(self, prompt: Callable[[], bool], middle: Callable[[], np.ndarray],
                 now: Callable[[], float]):
        self.prompt, self.middle, self.now = prompt, middle, now
        self.gone: float | None = None                  # s after E without its prompt
        self.moved: list[tuple[float, float]] = []      # s after E, how much the view changed
        self.thread = threading.Thread(target=self._watch, args=(now(),), name="launch", daemon=True)

    def start(self) -> "Launch":
        self.thread.start()
        return self

    def _watch(self, pressed: float) -> None:
        try:
            first, wait = self.middle().astype(np.int16), threading.Event()
            while (at := self.now() - pressed) < self.SECONDS:
                if self.gone is None and not self.prompt():
                    self.gone = at
                at = self.now() - pressed
                self.moved.append((at, float(np.abs(self.middle() - first).mean())))
                wait.wait(self.EVERY)
        except Exception as exc:  # noqa: BLE001 - the flight goes on without it
            log.debug("Couldn't watch the cannon fire: %s", exc)

    def __str__(self) -> str:
        said, due = [], 0.0
        for at, much in list(self.moved):
            if at >= due:
                said.append(f"{at:.1f} s: {much:.0f}")
                due = at + 0.15
        prompt = "stayed up" if self.gone is None else f"went away {self.gone:.2f} s after E"
        return f"its prompt {prompt}; the view changed by {', '.join(said) or 'nothing seen'}"


class Trail:
    """The pictures of the last walk, with the seconds since it began.

    ``grab`` runs on a thread of its own, so no key ever waits for a picture.
    """

    def __init__(self, grab: Callable[[], np.ndarray], now: Callable[[], float],
                 every: float = EVERY):
        self.grab, self.now, self.every = grab, now, every
        self.looks: list[tuple[float, np.ndarray]] = []

    @contextmanager
    def following(self):
        """Take pictures until the block ends, in place of the last walk's."""
        self.looks = looks = []
        done = threading.Event()
        threading.Thread(target=self._follow, args=(looks, done, self.now()),
                         name="trail", daemon=True).start()
        try:
            yield
        finally:
            done.set()

    def _follow(self, looks: list, done: threading.Event, start: float) -> None:
        while not done.is_set():
            at = self.now() - start
            try:
                looks.append((at, self.grab()))
            except Exception as exc:  # noqa: BLE001 - the walk goes on without it
                log.debug("Couldn't take a picture on the way: %s", exc)
            del looks[:-KEEP]
            done.wait(self.every)
