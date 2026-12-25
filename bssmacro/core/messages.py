"""Reads the red messages the game shows at the lower right when it refuses something."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

import numpy as np

from . import letters, pictures

RED, WHITE = (201, 41, 30), (255, 255, 255)
VARIATION = 30                  # Natro's
WIDE = 60                       # red pixels in a row of a message, letters and all
TALL = range(17, 27)            # rows of a message; they're 21 (live)
WIDTHS = 0.96, 1.08             # as many times as wide as in Natro's pictures
ALIKE = 0.88                    # live: right words 0.92, wrong ones up to 0.83


def _lines(frame: np.ndarray) -> Iterator[np.ndarray]:
    """The inked letters of each red message, the newest (lowest) first."""
    h, w = frame.shape[:2]
    corner = frame[h // 2:, w // 2:, :3]
    red = (np.abs(corner.astype(np.int16) - RED) <= VARIATION).all(axis=2)
    rows = red.sum(axis=1) >= WIDE
    ends = np.flatnonzero(np.diff(np.r_[0, rows.astype(np.int8), 0]))
    for top, bottom in reversed(list(zip(ends[::2], ends[1::2]))):
        if bottom - top in TALL:
            xs = np.flatnonzero(red[top:bottom].any(axis=0))
            yield letters.ink(corner[top:bottom, xs[0]:xs[-1] + 1], RED, WHITE)


@lru_cache(maxsize=None)
def _picture(name: str) -> np.ndarray:
    return letters.trim(letters.ink(pictures.load(name)[0], RED, WHITE))


def _has(line: np.ndarray, picture: np.ndarray) -> bool:
    inked = np.r_[False, (line > 0.4).any(axis=0)]
    low, high = (round(picture.shape[1] * k) for k in WIDTHS)
    for x in np.flatnonzero(inked[1:] & ~inked[:-1]):           # where a letter starts
        for width in range(low, min(high, line.shape[1] - x) + 1):
            if letters.likeness(line[:, x:x + width], letters.widen(picture, width)) >= ALIKE:
                return True
    return False


def shown(frame: np.ndarray, names: tuple[str, ...]) -> str | None:
    """Which of these pictures of words is in a red message, or None."""
    for line in _lines(frame):
        for name in names:
            if _has(line, _picture(name)):
                return name
    return None
