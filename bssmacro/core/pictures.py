"""Finds the game's buttons, windows and items on the screen by their pictures.

This is Natro Macro's Gdip_ImageSearch: a picture is there if every one of its
pixels is within ``variation`` of the screen, in each colour. See-through pixels
of the picture match anything. The pictures are Natro's too (GPL-3.0), cut out
by tools/port_natro_pictures.py, and are true to size at 100% display scale.
"""

from __future__ import annotations

from collections.abc import Iterable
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
def _pixels(name: str, badge: bool = False) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The pixels that count, in a mixed order: neighbours tell the least.
    With ``badge``, not those of the upper right, where the game puts one."""
    rgb, counts = load(name)
    if badge:
        counts = counts.copy()
        counts[:counts.shape[0] // 2, counts.shape[1] // 2:] = False
    ys, xs = np.nonzero(counts)
    order = np.random.default_rng(0).permutation(len(ys))
    ys, xs = ys[order], xs[order]
    return ys, xs, rgb[ys, xs].astype(np.int16)


def find_all(frame: np.ndarray, name: str, variation: int = 0,
             region: Region | None = None, order: int = 1,
             badge: bool = False) -> list[tuple[int, int]]:
    """The top left corner of every place in ``frame`` that shows the picture.

    ``region`` limits where the whole picture may be. ``order`` is Natro's
    SearchDirection: 1 from the top, 2 from the bottom, 5 from the left, ...
    With ``badge``, its upper right may be covered.
    """
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = region or (0, 0, w, h)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    pw, ph = size(name)
    if x1 - x0 < pw or y1 - y0 < ph:
        return []
    area = frame[y0:y1, x0:x1, :3]
    rows, cols = y1 - y0 - ph + 1, x1 - x0 - pw + 1
    dys, dxs, colours = _pixels(name, badge)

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
         region: Region | None = None, order: int = 1,
         badge: bool = False) -> tuple[int, int] | None:
    """The first place that shows the picture (its top left corner), or None."""
    places = find_all(frame, name, variation, region, order, badge)
    return places[0] if places else None


ALIKE = 0.93        # of a picture's pixels; see alike
LOOSE = 40          # how far a colour may be off there
FIRST, SAMPLE = 10, 48      # pixels to rule most places out with


@lru_cache(maxsize=None)
def _telling(name: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """As :func:`_pixels`, but every other one, while they last, is unlike most
    of the picture: a plain wall has the rest."""
    ys, xs, colours = _pixels(name)
    shades, counts = np.unique(colours // 32, axis=0, return_counts=True)
    usual = colours[(colours // 32 == shades[counts.argmax()]).all(axis=1)].mean(axis=0)
    odd = np.abs(colours - usual).max(axis=1) > 2 * LOOSE
    place = np.where(odd, 2 * np.cumsum(odd), 2 * np.cumsum(~odd) + 1)
    order = np.argsort(place, kind="stable")
    return ys[order], xs[order], colours[order].astype(np.uint8)


@lru_cache(maxsize=None)
def _gaps(name: str) -> tuple[np.ndarray, np.ndarray]:
    """The see-through pixels of a picture that don't touch one that counts."""
    counts = load(name)[1]
    wide = np.pad(counts, 1)
    near = np.zeros_like(counts)
    for dy in range(3):
        for dx in range(3):
            near |= wide[dy:dy + counts.shape[0], dx:dx + counts.shape[1]]
    return np.nonzero(~near)


def _around(area: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The lowest and highest each colour gets within a pixel of every pixel."""
    h, w = area.shape[:2]
    wide = np.pad(area, ((1, 1), (1, 1), (0, 0)), mode="edge")
    low = high = area
    for dy in range(3):
        for dx in range(3):
            moved = wide[dy:dy + h, dx:dx + w]
            low, high = np.minimum(low, moved), np.maximum(high, moved)
    return low.astype(np.int16), high.astype(np.int16)


def alike(frame: np.ndarray, name: str, region: Region | None = None,
          share: float = ALIKE) -> tuple[int, int] | None:
    """The place that looks most like the picture, for buttons with letters.

    The game draws letters by fractions of a pixel elsewhere than in Natro's
    pictures (live, Dec 24: the X that closes a window), so :func:`find` misses
    them. Here a pixel is right when its colour lies between those of the pixels
    around it on screen, and ``share`` of them must be.
    """
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = region or (0, 0, w, h)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    pw, ph = size(name)
    if x1 - x0 < pw or y1 - y0 < ph:
        return None
    low, high = _around(frame[y0:y1, x0:x1, :3])
    low = np.clip(low - LOOSE, 0, 255).astype(np.uint8)
    high = np.clip(high + LOOSE, 0, 255).astype(np.uint8)
    dys, dxs, colours = _telling(name)
    rows, cols = y1 - y0 - ph + 1, x1 - x0 - pw + 1
    first = min(FIRST, len(dys))
    right = np.zeros((rows, cols), np.uint8)
    for dy, dx, colour in zip(dys[:first], dxs[:first], colours[:first]):
        spot = slice(dy, dy + rows), slice(dx, dx + cols)
        right += ((low[spot] <= colour) & (colour <= high[spot])).all(axis=-1)
    ys, xs = np.nonzero(right >= (share - 0.25) * first)
    for n, slack in ((SAMPLE, 0.12), (4 * SAMPLE, 0.06), (None, 0.0)):    # more and more pixels
        if not ys.size:
            return None
        at = ys[:, None] + dys[:n], xs[:, None] + dxs[:n]
        got = ((low[at] <= colours[:n]) & (colours[:n] <= high[at])).all(axis=-1).mean(axis=1)
        ys, xs, got = (part[got >= share - slack] for part in (ys, xs, got))
    # Between the letters of a cut-out word there must be something else than their
    # colour: "Yes" also fits in a bigger word, or a white cloud.
    gaps = _gaps(name)
    if gaps[0].size and ys.size:
        x, y = xs[:, None] + gaps[1], ys[:, None] + gaps[0]
        area = frame[y0:y1, x0:x1, :3].astype(np.int16)
        other = (np.abs(area[y, x] - colours.mean(axis=0)) > LOOSE).any(axis=-1).mean(axis=1)
        ys, xs, got = (part[other >= share] for part in (ys, xs, got))
    if not ys.size:
        return None
    best = int(got.argmax())
    return int(xs[best]) + x0, int(ys[best]) + y0


def same(a: np.ndarray, b: np.ndarray, variation: int, share: float = 0.99) -> bool:
    """Whether two cuts of the screen show the same, give or take a pixel's edge."""
    if a.shape != b.shape or not a.size:
        return False
    low, high = _around(a)
    b = b.astype(np.int16)
    return bool(((low - variation <= b) & (b <= high + variation)).all(axis=-1).mean() >= share)


def _off(area: np.ndarray, name: str) -> np.ndarray | None:
    """How far off a picture is on average, at every place in the area."""
    area = area[:, :, :3].astype(np.int16)
    dys, dxs, colours = _pixels(name)
    pw, ph = size(name)
    rows, cols = area.shape[0] - ph + 1, area.shape[1] - pw + 1
    if rows < 1 or cols < 1:
        return None
    off = np.zeros((rows, cols))
    for dy, dx, colour in zip(dys, dxs, colours):
        off += np.abs(area[dy:dy + rows, dx:dx + cols] - colour).mean(axis=-1)
    return off / len(dys)


def nearest(frame: np.ndarray, name: str, region: Region, within: float = 20.0,
            last: bool = False) -> tuple[int, int] | None:
    """Where a tiny picture is least far off, on average at most ``within``;
    with ``last``, the rightmost such place."""
    x0, y0, x1, y1 = region
    off = _off(frame[y0:y1, x0:x1], name)
    if off is None:
        return None
    ys, xs = np.nonzero(off <= within)
    if not ys.size:
        return None
    i = max(range(ys.size), key=lambda k: (xs[k] if last else 0, -off[ys[k], xs[k]]))
    return int(xs[i]) + x0, int(ys[i]) + y0


def most_like(cut: np.ndarray, names: Iterable[str], within: float) -> str | None:
    """Which of the pictures is in this cut of the screen: the one least far off."""
    offs = {name: off.min() for name in names if (off := _off(cut, name)) is not None}
    best = min(offs, key=offs.get, default=None)
    return best if best is not None and offs[best] <= within else None


def _ink(rgb: np.ndarray) -> np.ndarray:
    """How white each pixel of white text on blue is, from 0 to 1."""
    return np.clip((rgb.astype(float).mean(axis=-1) - 95) / 151, 0, 1)


@lru_cache(maxsize=None)
def _digits() -> dict[str, np.ndarray]:
    """Each digit, as it looks moved by a few parts of a pixel."""
    out = {}
    for n in "0123456789":
        ink = _ink(load(f"digit_{n}")[0])
        still = np.zeros((13, 9))
        still[2:2 + ink.shape[0], 2:2 + ink.shape[1]] = ink
        out[n] = np.stack([_moved(_moved(still, dy, 0), dx, 1)
                           for dy in (-0.6, -0.3, 0, 0.3, 0.6)
                           for dx in (-0.9, -0.6, -0.3, 0, 0.3, 0.6, 0.9)])
    return out


def _moved(ink: np.ndarray, by: float, axis: int) -> np.ndarray:
    return (1 - abs(by)) * ink + abs(by) * np.roll(ink, int(np.sign(by)), axis)


def digit(frame: np.ndarray, x: int, y: int) -> str | None:
    """The small digit whose top left corner is within a pixel of (x, y)."""
    scores = []
    for n, looks in _digits().items():
        best = 0.0
        for top in range(y - 3, y):
            for left in range(x - 3, x):
                seen = _ink(frame[top:top + 13, left:left + 9, :3])
                if seen.shape == looks.shape[1:] and seen.any():
                    best = max(best, ((looks * seen).sum(axis=(1, 2)) / np.sqrt(
                        (looks ** 2).sum(axis=(1, 2)) * (seen ** 2).sum())).max())
        scores.append((float(best), n))
    (first, n), (second, _) = sorted(scores)[:-3:-1]
    return n if first >= 0.88 and first - second >= 0.02 else None


def draw(frame: np.ndarray, name: str, x: int, y: int) -> np.ndarray:
    """Paint a picture onto ``frame`` (for tests)."""
    rgb, counts = load(name)
    h, w = counts.shape
    frame[y:y + h, x:x + w][counts] = rgb[counts]
    return frame
