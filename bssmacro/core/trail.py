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
