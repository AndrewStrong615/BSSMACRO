"""Notice when a route's walk is pressing into something and not moving.

andrew (Dec 22) kept seeing the macro walk into a wall on the way to a field
and keep at it. Routes are dead reckoning: a held key runs out its time
whatever happens. While a route holds a move key, :class:`BlockWatch` looks
at a small grey copy of the screen every quarter second; when the view hardly
changes for a second the walk is blocked.

Measured live (Dec 22, round 20261222-1503): walking, the 64x36 grey view
changes by 3 to 67 (mean absolute difference, 0-255) between looks half a
second apart; pressed into hive 1's side by the ramp it changed by 0.1 to 1.3.
"""
from __future__ import annotations

from collections.abc import Callable

import numpy as np

MOVE_KEYS = frozenset("wasd")


class Blocked(Exception):
    """Raised from inside a walk: the view stood still with a move key held."""

    def __init__(self, walked: float):
        super().__init__("blocked")
        self.walked = walked        # seconds of the walk before it stood still


def small_grey(frame) -> np.ndarray:
    """A ~64-wide grey copy of a frame, cheap enough for every look."""
    a = np.asarray(frame)
    step = max(1, a.shape[1] // 64)
    a = a[::step, ::step]
    if a.ndim == 3:
        a = a[..., :3].mean(axis=2)
    return a.astype(np.float32)


class BlockWatch:
    """A mover guard: raises :class:`Blocked` when the view stands still."""

    EVERY = 0.25        # seconds between looks
    WINDOW = 1.0        # seconds of standing still that count as blocked
    STILL = 2.0         # mean grey change below this is "standing still"

    def __init__(self, grab: Callable[[], object], now: Callable[[], float]):
        self.grab, self.now = grab, now
        self.start = now()
        self.last: float | None = None
        self.seen = None        # the picture of the last look
        self.prev: np.ndarray | None = None
        self.still_since: float | None = None
        self.changes: list[float] = []

    def __call__(self) -> None:
        t = self.now()
        if self.last is not None and t - self.last < self.EVERY:
            return
        frame = self.grab()
        if frame is None or frame is self.seen:
            return              # no newer picture yet (core/glance.py)
        self.last, self.seen = t, frame
        view = small_grey(frame)
        if self.prev is None or self.prev.shape != view.shape:
            self.prev = view
            return
        change = float(np.abs(view - self.prev).mean())
        self.prev = view
        self.changes.append(change)
        if change >= self.STILL:
            self.still_since = None
            return
        if self.still_since is None:
            self.still_since = t - self.EVERY     # it stood still since the look before
        if t - self.still_since >= self.WINDOW:
            raise Blocked(max(0.0, self.still_since - self.start))
