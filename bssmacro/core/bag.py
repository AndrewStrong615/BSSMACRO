"""Finds an item in the open bag by its name's shape.

The names on screen aren't exactly as wide as in Natro Macro's pictures (see
letters.py), so none of the twelve planters was found by those. Right names score
0.98 and up on live pictures, the most alike wrong ones 0.92 ("Tacky" for "Ticket").
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np

from . import letters, pictures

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


def _name(rgb: np.ndarray) -> np.ndarray:
    return letters.trim(letters.ink(rgb, HEAD, INK))


@lru_cache(maxsize=None)
def _picture(name: str) -> np.ndarray:
    rgb, counts = pictures.load(f"bag_{name}")
    return _name(np.where(counts[..., None], rgb, HEAD))


def _alike(seen: np.ndarray, name: str) -> bool:
    picture = _picture(name)
    if not seen.size or abs(picture.shape[1] / seen.shape[1] - 1) > WIDER:
        return False
    return letters.likeness(seen, letters.widen(picture, seen.shape[1]), room=2) >= ALIKE


def find(frame: np.ndarray, name: str, top: int = 0) -> int | None:
    """Where the row of the item starts, or None if it's not in view."""
    for y in rows(frame, top):
        # Without the line under the name.
        if _alike(_name(frame[y:y + HEAD_HEIGHT - 2, NAME, :3]), name):
            return y
    return None
