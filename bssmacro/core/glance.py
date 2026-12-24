"""The newest picture of the screen, without waiting for it.

While a route walks, three things look at the screen with a key held down:
the haste reader, the wall watch and the look-out for our own hive. Each took
its own screenshot and the walk waited for it, so a leg ran on past its end by
however long the last screenshots took. That matters most on short legs: the
walks home step 1.5 tiles (0.18 s) back off the hive wall to walk along the
pads. Here one long-lived thread takes the pictures and the walk uses the
newest one there is.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

import numpy as np

log = logging.getLogger(__name__)

SLOW = 0.5      # s: a look that takes this long says the game or the PC hangs


class Glance:
    """Takes pictures on a thread of its own, only when somebody asks."""

    def __init__(self, grab: Callable[[], np.ndarray], now: Callable[[], float]):
        self.grab, self.now = grab, now
        self._newest: tuple[np.ndarray, float] | None = None    # and when it was asked for
        self._wanted = threading.Event()
        self._thread: threading.Thread | None = None

    def newest(self) -> np.ndarray | None:
        """The last finished picture; None before the first. Orders the next.

        The same picture comes back until a newer one is done, so a caller
        that compares pictures has to check it isn't the one it had.
        """
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="glance", daemon=True)
            self._thread.start()
        self._wanted.set()
        newest = self._newest
        return None if newest is None else newest[0]

    def fresh(self) -> np.ndarray:
        """Wait for a picture taken now. Only while no key is held."""
        at, frame = self.now(), self.grab()
        self._newest = (frame, at)
        return frame

    def _loop(self) -> None:
        while True:
            self._wanted.wait()
            self._wanted.clear()
            at = self.now()
            try:
                frame = self.grab()
            except Exception as exc:  # noqa: BLE001 - the walk goes on without it
                log.debug("Couldn't look at the screen while walking: %s", exc)
                continue
            took = self.now() - at
            if took > SLOW:     # keys sent in such a moment can reach the game late
                log.debug("A look at the screen took %.1f s on the way.", took)
            if self._newest is None or at >= self._newest[1]:
                self._newest = (frame, at)
