"""Reads the messages the game shows at the lower right: the red ones when it refuses
something, and blue ones like "Balloon Blessing"."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

import numpy as np

from . import letters, pictures

RED, BLUE, WHITE = (201, 41, 30), (34, 87, 168), (255, 255, 255)
VARIATION = 30                  # Natro's
WIDE = 60                       # coloured pixels in a row of a message, letters and all
TALL = range(17, 27)            # rows of a message; they're 21 (live)
WIDTHS = 0.96, 1.08             # as many times as wide as in Natro's pictures
ALIKE = 0.92                    # the live refusal 0.96, wrong words up to 0.90


def _lines(frame: np.ndarray, paper=RED) -> Iterator[np.ndarray]:
    """The inked letters of each message on ``paper``, the newest (lowest) first."""
    h, w = frame.shape[:2]
    corner = frame[h // 2:, w // 2:, :3]
    on = (np.abs(corner.astype(np.int16) - paper) <= VARIATION).all(axis=2)
    rows = on.sum(axis=1) >= WIDE
    ends = np.flatnonzero(np.diff(np.r_[0, rows.astype(np.int8), 0]))
    for top, bottom in reversed(list(zip(ends[::2], ends[1::2]))):
        if bottom - top in TALL:
            xs = np.flatnonzero(on[top:bottom].any(axis=0))
            line = corner[top:bottom, xs[0]:xs[-1] + 1]
            # The ground shows through, more so as a message fades: measure both colours.
            behind = np.median(line[on[top:bottom, xs[0]:xs[-1] + 1]], axis=0)
            pen = np.percentile(line.reshape(-1, 3), 99.95, axis=0)
            yield letters.ink(line, behind, pen)


@lru_cache(maxsize=None)
def _picture(name: str, paper=RED) -> np.ndarray:
    words = pictures.load(name)[0]
    # Thin letters aren't quite white. The red pictures were tried live as if they
    # were, and measured they'd pass for other messages.
    pen = WHITE if paper == RED else np.percentile(words.reshape(-1, 3), 99.5, axis=0)
    return letters.trim(letters.ink(words, paper, pen))


def _likeness(line: np.ndarray, picture: np.ndarray) -> float:
    """Of the picture and the part of the line most like it."""
    inked = np.r_[False, (line > 0.4).any(axis=0)]
    low, high = (round(picture.shape[1] * k) for k in WIDTHS)
    return max((letters.likeness(line[:, x:x + width], letters.widen(picture, width))
                for x in np.flatnonzero(inked[1:] & ~inked[:-1])        # where a letter starts
                for width in range(low, min(high, line.shape[1] - x) + 1)), default=0.0)


def shown(frame: np.ndarray, names: tuple[str, ...], paper=RED) -> str | None:
    """Which of these pictures of words is in a message on ``paper``, or None."""
    for line in _lines(frame, paper):
        alike, name = max((_likeness(line, _picture(name, paper)), name) for name in names)
        if alike >= ALIKE:
            return name
    return None
