"""Finds an item in the open bag by its name's shape.

Natro Macro looks for the exact pixels of the name. The game now draws those a
little narrower than in Natro's pictures (live, Dec 24: "Paper Planter" is 122
pixels wide, theirs 125), so not one of the twelve planters was found. Here the
picture is made as wide as the name on screen, and they have to cover each other
to within a pixel. Right names score 0.98 and up on live pictures, the most
alike wrong ones 0.92 ("Tacky" for "Ticket").
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np

from . import pictures

HEAD = np.array([244, 247, 246])        # behind an item's name
INK = np.array([27, 42, 53])
HEAD_HEIGHT = 32
EDGES = [97, 98, 99, 303, 304, 305]     # columns left and right of every name
NAME = slice(100, 303)
WIDER = 0.08                            # a name's width differs from its picture's by less
ALIKE = 0.95


def rows(frame: np.ndarray, top: int = 0) -> list[int]:
    """Where each item whose name is whole starts, below ``top``."""
    at_edges = frame[top:, EDGES, :3].astype(np.int16)
    head = (np.abs(at_edges - HEAD) <= 3).all(axis=(1, 2))
    ends = np.flatnonzero(np.diff(np.r_[0, head.astype(np.int8), 0]))
    return [int(a) + top for a, b in zip(ends[::2], ends[1::2]) if b - a == HEAD_HEIGHT]


def _ink(rgb: np.ndarray) -> np.ndarray:
    """How dark each pixel is, from 0 (behind the name) to 1, cut to the letters."""
    dark = np.clip((HEAD - rgb.astype(float)).mean(axis=-1) / (HEAD - INK).mean(), 0, 1)
    ys, xs = np.nonzero(dark > 0.5)
    if not ys.size:
        return dark[:0, :0]
    return dark[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


@lru_cache(maxsize=None)
def _picture(name: str) -> np.ndarray:
    rgb, counts = pictures.load(f"bag_{name}")
    return _ink(np.where(counts[..., None], rgb, HEAD))


def _spread(ink: np.ndarray, by: int) -> np.ndarray:
    """Each pixel as dark as the darkest within ``by`` of it."""
    h, w = ink.shape
    padded = np.pad(ink, by)
    return np.max([padded[y:y + h, x:x + w]
                   for y in range(2 * by + 1) for x in range(2 * by + 1)], axis=0)


def likeness(seen: np.ndarray, name: str) -> float:
    """From 0 to 1: how much of the picture is in ``seen`` (see _ink), and the
    other way round; the lower of the two."""
    picture = _picture(name)
    h, w = picture.shape
    if not seen.size or abs(w / seen.shape[1] - 1) > WIDER:
        return 0.0
    picture = picture[:, np.arange(seen.shape[1]) * w // seen.shape[1]]
    seen = np.pad(seen, ((3, 3), (0, 0)))
    near_seen, best = _spread(seen, 1), 0.0
    for y in range(seen.shape[0] - h + 1):
        laid = np.zeros_like(seen)
        laid[y:y + h] = picture
        # The picture's letters are thinner, so it needs more room around it.
        best = max(best, min((near_seen * laid).sum() / laid.sum(),
                             (_spread(laid, 2) * seen).sum() / seen.sum()))
    return float(best)


def find(frame: np.ndarray, name: str, top: int = 0) -> int | None:
    """Where the row of the item starts, or None if it's not in view."""
    for y in rows(frame, top):
        # Without the line under the name.
        if likeness(_ink(frame[y:y + HEAD_HEIGHT - 2, NAME, :3]), name) >= ALIKE:
            return y
    return None
