"""Compares words on the screen with Natro Macro's pictures of them by shape.

Natro looks for the exact pixels. The game now spaces its letters a little
differently than in those pictures (live, Dec 24: names in the bag are about 3%
narrower, messages about 4% wider), so none of them fit. Here the picture is
made as wide as the words on screen, and the two have to cover each other to
within a pixel or two.
"""

from __future__ import annotations

import numpy as np


def ink(rgb: np.ndarray, paper, pen) -> np.ndarray:
    """How much of the pen's colour each pixel has, from 0 (paper) to 1."""
    paper, pen = np.asarray(paper, float), np.asarray(pen, float)
    line = pen - paper
    return np.clip((rgb.astype(float) - paper) @ line / (line @ line), 0, 1)


def trim(inked: np.ndarray) -> np.ndarray:
    """Cut to the letters."""
    ys, xs = np.nonzero(inked > 0.5)
    if not ys.size:
        return inked[:0, :0]
    return inked[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def widen(picture: np.ndarray, width: int) -> np.ndarray:
    return picture[:, np.arange(width) * picture.shape[1] // width]


def _spread(inked: np.ndarray, by: int) -> np.ndarray:
    """Each pixel as inked as the most inked one within ``by`` of it."""
    h, w = inked.shape
    padded = np.pad(inked, by)
    return np.max([padded[y:y + h, x:x + w]
                   for y in range(2 * by + 1) for x in range(2 * by + 1)], axis=0)


def likeness(seen: np.ndarray, picture: np.ndarray, room: int = 1) -> float:
    """From 0 to 1: how much of the picture is in ``seen``, equally wide, and the
    other way round; the lower of the two, at the height where they fit best.
    ``room`` is how many pixels the picture's letters may be off: 2 if they're thinner."""
    seen = np.pad(seen, ((3, 3), (0, 0)))
    if not seen.any() or picture.shape[0] > seen.shape[0]:
        return 0.0
    near_seen, best = _spread(seen, 1), 0.0
    for y in range(seen.shape[0] - picture.shape[0] + 1):
        laid = np.zeros_like(seen)
        laid[y:y + picture.shape[0]] = picture
        best = max(best, min((near_seen * laid).sum() / laid.sum(),
                             (_spread(laid, room) * seen).sum() / seen.sum()))
    return float(best)
