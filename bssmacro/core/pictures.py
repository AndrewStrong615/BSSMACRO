"""Finds the game's buttons, windows and items on the screen by their pictures.

This is Natro Macro's Gdip_ImageSearch: a picture is there if every one of its
pixels is within ``variation`` of the screen, in each colour. See-through pixels
of the picture match anything. The pictures are Natro's too (GPL-3.0), cut out
by tools/port_natro_pictures.py, and are true to size at 100% display scale.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np

PICTURE_DIR = Path(__file__).resolve().parent / "pictures"

# Which of several places counts as the first, by Natro's SearchDirection: sort
# by row or column first, and whether from the bottom or from the right.
_ROWS_FIRST = {1: (1, 1), 2: (-1, 1), 3: (-1, -1), 4: (1, -1)}      # (down, right)
_COLUMNS_FIRST = {5: (1, 1), 6: (-1, 1), 7: (-1, -1), 8: (1, -1)}

Region = tuple[int, int, int, int]      # left, top, right, bottom


@lru_cache(maxsize=None)
def load(name: str) -> tuple[np.ndarray, np.ndarray]:
    """A picture's colours, and which of its pixels count."""
    from PIL import Image

    rgba = np.asarray(Image.open(PICTURE_DIR / f"{name}.png").convert("RGBA"))
    return rgba[..., :3], rgba[..., 3] > 0


def size(name: str) -> tuple[int, int]:
    """(width, height)"""
    h, w = load(name)[1].shape
    return w, h


@lru_cache(maxsize=None)
def _pixels(name: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The pixels that count, in a mixed order: neighbours tell the least."""
    rgb, counts = load(name)
    ys, xs = np.nonzero(counts)
    order = np.random.default_rng(0).permutation(len(ys))
    ys, xs = ys[order], xs[order]
    return ys, xs, rgb[ys, xs].astype(np.int16)


def find_all(frame: np.ndarray, name: str, variation: int = 0,
             region: Region | None = None, order: int = 1) -> list[tuple[int, int]]:
    """The top left corner of every place in ``frame`` that shows the picture.

    ``region`` limits where the whole picture may be. ``order`` is Natro's
    SearchDirection: 1 from the top, 2 from the bottom, 5 from the left, ...
    """
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = region or (0, 0, w, h)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    pw, ph = size(name)
    if x1 - x0 < pw or y1 - y0 < ph:
        return []
    area = frame[y0:y1, x0:x1, :3]
    rows, cols = y1 - y0 - ph + 1, x1 - x0 - pw + 1
    dys, dxs, colours = _pixels(name)

    def fits(got: np.ndarray, colour: np.ndarray) -> np.ndarray:
        return (np.abs(got.astype(np.int16) - colour) <= variation).all(axis=-1)

    first = area[dys[0]:dys[0] + rows, dxs[0]:dxs[0] + cols]
    ys, xs = np.nonzero(fits(first, colours[0]))
    for dy, dx, colour in zip(dys[1:], dxs[1:], colours[1:]):
        if not ys.size:
            return []
        ok = fits(area[ys + dy, xs + dx], colour)
        ys, xs = ys[ok], xs[ok]
    places = [(int(x) + x0, int(y) + y0) for x, y in zip(xs, ys)]
    if order in _COLUMNS_FIRST:
        down, right = _COLUMNS_FIRST[order]
        return sorted(places, key=lambda p: (right * p[0], down * p[1]))
    down, right = _ROWS_FIRST[order]
    return sorted(places, key=lambda p: (down * p[1], right * p[0]))


def find(frame: np.ndarray, name: str, variation: int = 0,
         region: Region | None = None, order: int = 1) -> tuple[int, int] | None:
    """The first place that shows the picture (its top left corner), or None."""
    places = find_all(frame, name, variation, region, order)
    return places[0] if places else None


def same(a: np.ndarray, b: np.ndarray, variation: int) -> bool:
    """Whether two cuts of the screen show the same."""
    return a.shape == b.shape and int(
        np.abs(a.astype(np.int16) - b.astype(np.int16)).max(initial=0)) <= variation


def draw(frame: np.ndarray, name: str, x: int, y: int) -> np.ndarray:
    """Paint a picture onto ``frame`` (for tests)."""
    rgb, counts = load(name)
    h, w = counts.shape
    frame[y:y + h, x:x + w][counts] = rgb[counts]
    return frame
