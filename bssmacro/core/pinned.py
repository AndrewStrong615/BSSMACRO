"""Reads the quests pinned to the left edge of the window, with the log closed.

The game's update of Dec 25 can pin a quest: a small pale box with its title, and
under it a bar for each part that isn't done yet, both see-through. So reading it
takes one picture, while the log has to be opened, and scrolled to our quest.
The sizes are from andrew's screen (Dec 26, 2560 across): a title is 20 rows, a bar
20 or, if its words take two lines, 33, with 2 or 3 between them, from the 7th to the
256th column.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

ROWS = slice(100, 900)                  # where to look for them
ACROSS = slice(10, 252)                 # inside the round ends
FACE, CLOSE = 28, 238                   # a title's words are between these two
LEAST, MOST = 14, 36                    # rows of a bar, less its round corners
TWO_LINES = 26                          # with more rows than this it has two lines
APART = 7                               # rows at most from one to the next, corners included
TITLE = 22                              # rows from the top of the title to the first bar
PALE = 140                              # the title, over the darkest night
EDGE = 3                                # rows of a bar above its words


@dataclass
class Bar:
    top: int
    bottom: int
    part: float                 # how much of it is green

    @property
    def lines(self) -> int:
        return 2 if self.bottom - self.top > TWO_LINES else 1


@dataclass
class Pin:
    top: int
    bottom: int
    bars: list[Bar] = field(default_factory=list)


def _colours(rows: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Where a bar is green and where it's red. The red lets 4/10 of what's behind it
    through, the green nearly nothing. So over something blue it's nearly purple (live,
    Dec 26, 9:33 PM CT: 165, 108, 140)."""
    r, g, b = (rows[..., i].astype(np.int16) for i in range(3))
    green = (g > 170) & (g > r + 45) & (g > b + 45)
    red = (r > 135) & (r > g + 30) & (r > b + 5)
    return green, red


def find(frame: np.ndarray) -> list[Pin]:
    """The pinned quests with something left to do, from the top down."""
    rows = frame[ROWS, ACROSS, :3]
    green, red = _colours(rows)
    both = green | red
    ends = np.minimum(both[:, :12].mean(axis=1), both[:, -12:].mean(axis=1))
    is_bar = (both.mean(axis=1) > 0.3) & (ends > 0.8)
    edges = np.flatnonzero(np.diff(np.r_[False, is_bar, False].astype(np.int8)))
    out: list[Pin] = []
    for top, bottom in zip(edges[::2], edges[1::2]):
        if not LEAST <= bottom - top <= MOST:
            continue
        part = float(np.median(green[top + 1:top + 1 + EDGE], axis=0).mean())
        bar = Bar(int(top) + ROWS.start, int(bottom) + ROWS.start, part)
        last = out[-1].bars[-1] if out else None
        if last and bar.top - last.bottom <= APART:
            out[-1].bars.append(bar)
            continue
        title = rows[max(0, top - TITLE + 1):max(0, top - 4)]
        # Its words are dark, the rest pale whatever is behind it.
        pale = (title.min(axis=-1) > PALE).mean(axis=1) if len(title) else np.zeros(1)
        if len(title) and np.median(pale) > 0.6:
            out.append(Pin(bar.top - TITLE, bar.top - 6, [bar]))
    return out


def pieces(frame: np.ndarray, pin: Pin) -> list[np.ndarray]:
    """Its title and each bar as dark words on white, in the game's own size: read_text
    enlarges it. Enlarged here as well, Windows read nothing, and the log was opened
    every time (live, Dec 26)."""
    def clean(top: int, bottom: int, left: int, right: int) -> np.ndarray:
        crop = frame[max(0, top):bottom, left:right, :3].max(axis=-1).astype(np.float32)
        grey = np.clip((crop - 50) * 255 / 90, 0, 255).astype(np.uint8)
        full = np.full((bottom - max(0, top) + 16, ACROSS.stop - ACROSS.start), 255, np.uint8)
        full[8:-8, :right - left] = grey
        return np.repeat(full[..., None], 3, axis=-1)
    return [clean(pin.top, pin.bottom, FACE, CLOSE),
            *(clean(bar.top, bar.bottom, ACROSS.start, ACROSS.stop) for bar in pin.bars)]


def words(frame: np.ndarray, pin: Pin) -> np.ndarray:
    """All of it under each other, to be read in one go."""
    first, *rest = pieces(frame, pin)
    return np.vstack([first, *(piece[8:] for piece in rest)])
