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

ROWS = slice(100, 1400)                 # where to look for them
ALONE, NEXT = 900, 60                   # from this row on only one that close under another
ACROSS = slice(10, 252)                 # inside the round ends
FACE, CLOSE = 28, 238                   # a title's words are between these two
LEAST, MOST = 16, 36                    # rows of a bar
TWO_LINES = 26                          # with more rows than this it has two lines
APART = 6                               # rows at most from one to the next
HIGH = (20, 33)                         # with one line and with two, on andrew's screen
GAP = range(2, 5)                       # and usually
TITLE = 22                              # rows from the top of the title to the first bar
EDGE = 3                                # rows of a bar above its words
# The paint of each, less what's behind it, and how much of that shines through.
PALE, RED, GREEN = ((152, 152, 153), 0.4), ((140, 66, 53), 0.4), ((119, 199, 82), 0.12)
OFF, STEP = 26, 6                       # as far off as the paint may be; a change from row to row
SURE, PERHAPS = 0.65, 0.4               # parts of a row
HALF = 0.5                              # of a title's last row, if a whole bar is right under it
WHITE = 242                             # from here the pale title can't be told from it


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
    more: bool = False          # there's something like a bar under them that isn't clear


def _like(there: np.ndarray, behind: np.ndarray, paint: tuple[int, int, int],
          through: float) -> np.ndarray:
    """Where it looks like this paint with so much of what's behind it shining through."""
    return (np.abs(there - np.float32(paint) - through * behind) <= OFF).all(axis=-1)


def _bar(there: np.ndarray, *behind: np.ndarray) -> float:
    """How much of this row looks like a bar's, over any of these."""
    return np.any([_like(there, one, *paint) for one in behind for paint in (RED, GREEN)],
                  axis=0).mean(axis=-1)


def _bottom(rows: np.ndarray, step: np.ndarray, top: int) -> int | None:
    """Where the bar that begins at this row ends, or None if it isn't one.

    What's behind it can change anywhere: in front of the hive, a neighbour's green one
    begins behind the bars. Live, Dec 31: that edge passed for the first bar's bottom, or
    hid where the second begins, so of a new quest only the first part was seen. So both
    ends may match what's above it or what's below, and of several edges the bottom is the
    one with the next bar after it, or else the one that makes it as high as a bar is.
    """
    count, above = len(rows), rows[top - 1]
    ends = [t for t in range(top + LEAST, min(top + MOST + 1, count - GAP.stop))
            if step[t] > SURE and _bar(rows[t - 3], above, rows[t]) > SURE
            and _bar(rows[top + 2], above, rows[t]) > SURE]
    return next((t for t in ends if any(step[t + gap] > SURE for gap in GAP)),
                min(ends, key=lambda t: min(abs(t - top - high) for high in HIGH), default=None))


def find(frame: np.ndarray) -> list[Pin]:
    """The pinned quests, from the top down.

    By colour alone they can't be found: over something blue the red is purple, over a
    bright green field it's brown (both live, Dec 26, and the log was opened each time).
    So each row between two of them is painted over, and compared with the next rows.
    """
    rows = frame[ROWS, ACROSS, :3].astype(np.float32)
    if len(rows) < LEAST + 6:
        return []
    count = len(rows)
    step, title = np.zeros(count), np.zeros(count)
    step[1:] = (np.abs(rows[1:] - rows[:-1]).max(axis=-1) > STEP).mean(axis=-1)
    title[3:] = _like(rows[:-3], rows[3:], *PALE).mean(axis=-1)
    # Only where a title ends can the first bar begin: that's nearly nowhere. Over white
    # it has no edge (live in Clover, Dec 26, and the log was opened), but its bars do.
    ends = step.copy()
    ends[1:] = ((np.abs(rows[1:] - rows[:-1]).max(axis=-1) > STEP)
                | (rows[1:].min(axis=-1) >= WHITE)).mean(axis=-1)
    out: list[Pin] = []
    y = 0
    for gap in np.flatnonzero((title > HALF) & (ends > SURE)):
        # Live, Dec 31: with a name in big letters, or the sky's edge, behind the title only
        # 55% of its last row looked pale, and the log was opened 20 times. Then a whole bar
        # has to follow, just where one would.
        clear = title[gap] > SURE
        top = next((int(t) for t in range(gap + 1, min(gap + APART, count - 3))
                    if step[t] > SURE
                    and (_bar(rows[t + 2], rows[t - 1]) > SURE or _bottom(rows, step, t) if clear
                         else t - gap in GAP and _bar(rows[t + 2], rows[t - 1]) > SURE
                         and _bottom(rows, step, t))), None)
        if gap < y or top is None:
            continue
        pin = Pin(top - TITLE + ROWS.start, top - 6 + ROWS.start)
        while top is not None:
            bottom = _bottom(rows, step, top)
            if bottom is None:
                pin.more = True
                break
            green = _like(rows[top + 1:top + 1 + EDGE], rows[top - 1], *GREEN) \
                | _like(rows[top + 1:top + 1 + EDGE], rows[bottom], *GREEN)
            pin.bars.append(Bar(top + ROWS.start, bottom + ROWS.start,
                                float(np.median(green, axis=0).mean())))
            y, top = bottom, None
            for t in range(bottom + 1, min(bottom + APART, count - 3)):
                alike = _bar(rows[t + 2], rows[t - 1]) if step[t] > PERHAPS else 0
                if step[t] > SURE and (alike > SURE or _bottom(rows, step, t)):
                    top, pin.more = t, False
                    break
                # A clear edge right where the next one would begin may be one too.
                pin.more = pin.more or bool(alike > PERHAPS
                                            or step[t] > SURE and t - bottom in GAP)
        out.append(pin)
    # With a quest of every giver they reach further down than one ever did by itself.
    for nth, pin in enumerate(out):
        if pin.top > ALONE and (not nth or pin.top > (out[nth - 1].bars or [pin])[-1].bottom + NEXT):
            return out[:nth]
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
