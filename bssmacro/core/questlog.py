"""Reads the open quest log: a pale title per quest, and under it a bar per objective.

Natro Macro (GPL-3.0, nm_PolarQuestProg) knows the places in pixels at 100%
display scale: titles are 30 high, bars 40, with 10 of the log's own blue
between them. Our pictures of Dec 25 agree, and show what Natro doesn't say:
between two quests the log is see-through; a bar is red, and fills with green
from the left as its objective gets done; and once it's done, its green keeps
changing, from yellowish to bluish and from pale to dark.

The game's update of Dec 25 changed the log: titles got the giver's face on the
left and a button on the right, and bars are round, a bit narrower and further
to the left. Since Dec 26 there's an "Always Pin" box above the first quest, and
Beesmas quests are red with green titles. Everything here works on all of them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

PANEL = slice(20, 290)                      # across: inside every title and bar
SIDE = slice(304, 306)                      # right of the bars, but inside the titles
WIDTH = slice(16, 297)                      # a bar, in the old look as well as the new
END = slice(290, 294)                       # the right end of a bar, which turns green last
BUTTON = slice(286, 296)                    # in a title, since Dec 25
TOP = 170                                   # below the menu's icons and the log's edge
UNDER = 80                                  # rows of the window below the log
BLUE = np.array([150, 195, 222])            # the log itself (Natro's questbargap)
TITLE = np.array([229, 240, 247])
EVENT_LOG = np.array([208, 47, 29])         # the same two for a Beesmas quest
EVENT_TITLE = np.array([59, 176, 88])
EDGE = 5                                    # rows of a bar above its words
LEAST, MOST = 12, 60                        # rows of a title or bar
UNPINNED = np.array([106, 119, 127])        # the button of a quest that isn't pinned
BUTTON_AT = 291
INK = 90                                    # the words are darker than this


@dataclass
class Bar:
    top: int
    bottom: int
    done: bool
    part: float = 0.0       # how much of it is green


@dataclass
class Entry:
    """A quest as it shows: where its title is, and its bars."""

    top: int
    bottom: int
    bars: list[Bar] = field(default_factory=list)


def _near(rows: np.ndarray, colour: np.ndarray, off: int = 12) -> np.ndarray:
    return (np.abs(rows.astype(np.int16) - colour) <= off).all(axis=-1)


def _log(rows: np.ndarray) -> np.ndarray:
    return _near(rows, BLUE) | _near(rows, EVENT_LOG)


def _title(rows: np.ndarray) -> np.ndarray:
    return _near(rows, TITLE) | _near(rows, EVENT_TITLE)


def _runs(rows: np.ndarray) -> list[tuple[int, int]]:
    """(first, last + 1) of every stretch of True, in rows of the window."""
    ends = np.flatnonzero(np.diff(np.r_[False, rows, False].astype(np.int8)))
    return [(int(a) + TOP, int(b) + TOP) for a, b in zip(ends[::2], ends[1::2])]


def _titles(frame: np.ndarray) -> list[tuple[int, int]]:
    """(top, bottom) of the titles, from the top down. Next to the bars the log has one
    colour from one quest to the next: what hasn't, is a title and what's above it, a
    gap or the top of the log."""
    side = frame[TOP:frame.shape[0] - UNDER, SIDE, :3]
    pale = _title(side).mean(axis=1) > 0.9
    out = []
    for top, bottom in _runs(_log(side).mean(axis=1) <= 0.9):
        titles = [run for run in _runs(pale) if top <= run[0] < bottom
                  and (run[0] < top + MOST or run[1] == bottom) and run[1] - run[0] >= LEAST]
        if titles:
            out.append(titles[0])
        elif LEAST < bottom - top <= MOST:
            out.append((top, bottom))       # a title in a colour we don't know
    return out


def entries(frame: np.ndarray) -> list[Entry]:
    """The quests whose title shows, from the top down. One cut off by the menu's
    icons or the log's lower edge doesn't count."""
    titles = _titles(frame)
    out = [Entry(top, bottom) for top, bottom in titles]
    between = _log(frame[TOP:, END, :3]).mean(axis=1) > 0.9
    for top, bottom in _runs(~between):
        above = [e for e in out if e.bottom < top]
        if not above or not LEAST <= bottom - top <= MOST or \
                any(top < e.bottom and bottom > e.top for e in out):
            continue                        # its title is out of view, or it's no bar
        red, green, blue_ = np.median(
            frame[top + 1:top + 1 + EDGE, END, :3].reshape(-1, 3).astype(int), axis=0)
        if max(red, green) > blue_ + 40:    # else something that isn't the log's
            done = bool(green > red + 40)
            above[-1].bars.append(Bar(top, bottom, done, 1.0 if done else _part(frame, top)))
    return [e for e in out if e.top > TOP
            and _log(frame[e.bottom:e.bottom + 1, SIDE, :3]).any()]


def unpinned(frame: np.ndarray, entry: Entry) -> tuple[int, int] | None:
    """Where to click to pin this quest to the edge of the window, if it isn't yet."""
    middle = (entry.top + entry.bottom) // 2
    button = frame[middle - 4:middle + 4, BUTTON_AT - 4:BUTTON_AT + 4, :3]
    return (BUTTON_AT, middle) if _near(button, UNPINNED).mean() > 0.95 else None


def _part(frame: np.ndarray, top: int) -> float:
    """How far a bar's green comes from the left, above its words."""
    across = np.median(frame[top + 1:top + 1 + EDGE, WIDTH, :3].astype(int), axis=0)
    return float((across[:, 1] > across[:, 0] + 40).mean())


def shows(frame: np.ndarray) -> bool:
    """Whether the log's own colour is there, with or without quests."""
    return bool((_log(frame[TOP:, PANEL, :3]).mean(axis=1) > 0.9).sum() >= LEAST)


def _ink(frame: np.ndarray) -> np.ndarray:
    """Where the words are; not in the gaps, where a dark night would pass for some."""
    rows = frame[TOP:frame.shape[0] - UNDER, :, :3]
    side = rows[:, SIDE]
    ours = (_log(side) | _title(side)).all(axis=1)
    return (rows[:, PANEL] < INK).all(axis=-1) & ours[:, None]


def same_place(before: np.ndarray, now: np.ndarray) -> bool:
    """Whether the log didn't move between two pictures: their words are in the same
    places. The rest can't tell, since finished bars keep changing colour."""
    old, new = _ink(before), _ink(now)
    return bool((old & new).sum() >= 0.9 * (old | new).sum())


def words(frame: np.ndarray, box: Entry | Bar) -> np.ndarray:
    """The part of the picture to read a title or a bar from."""
    if isinstance(box, Entry):
        middle = (box.top + box.bottom) // 2
        if not _title(frame[middle - 2:middle + 2, BUTTON, :3]).any():
            return frame[box.top:box.bottom, 44:280]    # without the face and the button
    return frame[box.top:box.bottom, 9:304]
