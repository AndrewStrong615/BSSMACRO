"""Reads the open quest log: a pale title per quest, and under it a bar per objective.

Natro Macro (GPL-3.0, nm_PolarQuestProg) knows the places in pixels at 100%
display scale: titles are 30 high, bars 40, with 10 of the log's own blue
between them. A bar is red until its objective is done, and fills with green
from the left; once it's done all of it is another green.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

PANEL = slice(20, 290)                      # across: inside every title and bar
TOP = 172                                   # below the menu's icons
BLUE = np.array([150, 195, 222])            # the log itself (Natro's questbargap)
TITLE = np.array([229, 240, 247])
TODO = (np.array([244, 108, 85]), np.array([110, 255, 96]))     # not begun, and begun
DONE = np.array([130, 255, 135])            # live, Dec 21
EDGE = 4                                    # rows of a bar above its words
LEAST, MOST = 12, 60                        # rows of a title or bar


@dataclass
class Bar:
    top: int
    bottom: int
    done: bool


@dataclass
class Entry:
    """A quest as it shows: where its title is, and its bars."""

    top: int
    bottom: int
    bars: list[Bar] = field(default_factory=list)


def _near(rows: np.ndarray, colour: np.ndarray, off: int = 12) -> np.ndarray:
    return (np.abs(rows.astype(np.int16) - colour) <= off).all(axis=-1)


def _boxes(frame: np.ndarray) -> list[tuple[int, int]]:
    """(top, bottom) of everything that isn't the log's own blue."""
    blue = _near(frame[TOP:, PANEL, :3], BLUE).mean(axis=1) > 0.9
    if not blue.any():
        return []
    ends = np.flatnonzero(np.diff(np.r_[False, ~blue, False].astype(np.int8)))
    return [(int(a) + TOP, int(b) + TOP) for a, b in zip(ends[::2], ends[1::2]) if b - a >= LEAST]


def entries(frame: np.ndarray) -> list[Entry]:
    """The quests whose title shows, from the top down. A box cut off by the menu's
    icons or the window's edge doesn't count."""
    out: list[Entry] = []
    for top, bottom in _boxes(frame):
        if top == TOP:
            continue
        if bottom >= frame.shape[0]:
            break
        rows = frame[top + 1:top + 1 + EDGE, PANEL, :3]
        if _near(rows, TITLE).mean() > 0.5:
            out.append(Entry(top, bottom))
            continue
        red, begun, done = (_near(rows, c).mean() for c in (*TODO, DONE))
        if red + begun + done > 0.5:
            if out:                         # else its title is scrolled out of view
                out[-1].bars.append(Bar(top, bottom, done=done > red + begun))
        elif bottom - top <= MOST:
            out.append(Entry(top, bottom))  # Beesmas quests have titles in other colours
        else:
            break                           # not the log any more
    return out


def shows(frame: np.ndarray) -> bool:
    """Whether the log's own blue is there, with or without quests."""
    return bool((_near(frame[TOP:, PANEL, :3], BLUE).mean(axis=1) > 0.9).sum() >= LEAST)


def words(frame: np.ndarray, box: Entry | Bar) -> np.ndarray:
    """The part of the picture to read a title or a bar from."""
    return frame[box.top:box.bottom, 6:304]
