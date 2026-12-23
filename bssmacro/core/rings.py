"""The Precise Bee's targets: four-arc rings that lie on the flowers.

Taking a Target Practice token throws three of them. Two are orange; the
farthest is purple when the bee is gifted. Stepping on all three gives a
stack of Precision, on only the purple one a Precise Mark. They are gone
again within a few seconds, so they are looked for by their colours in every
look of the walk, not by the slower token finder.

Measured on live overview pictures of Dec 22 (1280 px wide): the arcs are
RGB (253, 201, 113) and (253, 130, 253) by day and by night, 72 px across.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import partial

import numpy as np

from .vision import VIEWS, cv2

WIDTH = 640             # pixels across at which rings are looked for
RADIUS = 4.2            # studs from the middle to the outside of the arcs
BAND = 1.5              # and how wide the arcs are
MATCH = 0.27            # share of the band that has the colour, less that beside it
CROSSED = 0.17          # ... of an orange ring under beams of light: there the arcs decide
ARCS = 0.45             # share of the four arcs that has the colour, less that of the gaps between
FILLED = 0.3            # ... with at most this much of it inside or round it: beams pass, coins
                        # and tan ground don't
QUARTER = 0.22          # ... at least this much in every quarter: a ring, not a beam
EMPTY = 0.2             # ... and at most this much inside or round it: not a balloon or goo
# Hue, saturation and value (OpenCV's scales) of the arcs.
COLOURS = {"orange": ((16, 105, 215), (24, 170, 255)),
           "purple": ((143, 90, 225), (156, 165, 255))}
UNDER_LIGHT = (12, 70, 190), (28, 200, 255)     # orange under those beams, but tan ground too


@dataclass
class Ring:
    x: float            # pixels in the picture that was given
    y: float
    colour: str         # orange or purple
    match: float


def _kernel(r: float, band: float) -> np.ndarray:
    n = int(r * 1.45) + 1
    y, x = np.mgrid[-n:n + 1, -n:n + 1]
    d = np.hypot(x, y)
    on = (d <= r) & (d >= r - band)
    off = (d < r - band - 1) | ((d > r + 1) & (d < r * 1.4))
    k = np.zeros(d.shape, np.float32)
    k[on], k[off] = 1 / on.sum(), -1 / off.sum()
    return k


_kernels: dict[float, tuple] = {}


def _tools(r: float) -> tuple:
    """The matching kernel for rings of ``r`` pixels, and its band by quarters,
    what's inside it, what's round it, and the band in 24 parts."""
    key = round(r, 1)
    if key not in _kernels:
        band = max(2.0, key * BAND / RADIUS)
        n = int(key * 1.25) + 2
        y, x = np.mgrid[-n:n + 1, -n:n + 1]
        d, a = np.hypot(x, y), (np.degrees(np.arctan2(y, x)) + 360) % 360
        on = (d <= key + 0.5) & (d >= key - band - 0.5)
        _kernels[key] = (_kernel(key, band), n, [on & (a // 90 == q) for q in range(4)],
                         d < key - band - 1, (d > key + 1.5) & (d <= n),
                         [on & (a // 15 == q) for q in range(24)])
    return _kernels[key]


def find_rings(frame: np.ndarray, zoom: float = 1.0) -> list[Ring]:
    """The rings in an overview picture (RGB), of a camera ``zoom`` times too close."""
    if cv2 is None:
        return []
    h, w = frame.shape[:2]
    k = w / WIDTH
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    r = RADIUS * zoom / (VIEWS["overview"]["studs_per_pixel"] * 2560 / WIDTH)
    out: list[Ring] = []
    for colour, (low, high), least, fits in (
            ("orange", COLOURS["orange"], MATCH, _round),
            ("purple", COLOURS["purple"], MATCH, partial(_round, seen=0.4)),
            ("orange", UNDER_LIGHT, CROSSED, _arcs)):
        mask = cv2.inRange(hsv, low, high)
        if k > 1:
            mask = cv2.resize(mask, (WIDTH, round(h / k)), interpolation=cv2.INTER_AREA)
        mask[:int(0.065 * mask.shape[0])] = 0           # the game's own bars
        mask[int(0.905 * mask.shape[0]):] = 0
        if cv2.countNonZero(mask) < 40:
            continue
        mask = mask.astype(np.float32) / 255
        size = r
        best = _matches(mask, [_tools(r * part)[0] for part in
                               ((0.9, 1.0, 1.1) if fits is not _arcs else (1.0,))], least)
        for _ in range(10):
            _low, v, _at, (x, y) = cv2.minMaxLoc(best)
            if v < least:
                break
            cv2.circle(best, (x, y), int(r * 0.8), -9.0, -1)
            known = any(o.colour == colour and math.hypot(o.x / max(k, 1) - x, o.y / max(k, 1) - y) < r
                        for o in out)
            if not known and fits(mask, x, y, size):
                out.append(Ring(x * max(k, 1), y * max(k, 1), colour, float(v)))
    return out


def _matches(mask: np.ndarray, kernels: list[np.ndarray], least: float) -> np.ndarray:
    """The best match of the kernels at every pixel, or -1 where none can come
    to ``least``: there's too little of the colour near. Matching the whole
    picture took a quarter of the time of a look."""
    fewest = min(int((k > 0).sum()) for k in kernels)
    reach = max(int(np.argwhere(k > 0).max()) - k.shape[0] // 2 for k in kernels)
    n = max(k.shape[0] // 2 for k in kernels)
    near = cv2.boxFilter(mask, -1, (2 * reach + 1,) * 2, normalize=False,
                         borderType=cv2.BORDER_CONSTANT)
    hot = cv2.inRange(near, least * fewest - 0.01, math.inf)
    best = np.full_like(mask, -1.0)
    padded = cv2.copyMakeBorder(mask, n, n, n, n, cv2.BORDER_CONSTANT)
    for x, y, w, h, _size in cv2.connectedComponentsWithStats(hot)[2][1:]:
        part = padded[y:y + h + 2 * n, x:x + w + 2 * n]
        for k in kernels:
            got = cv2.filter2D(part, -1, k, borderType=cv2.BORDER_CONSTANT)[n:n + h, n:n + w]
            there = best[y:y + h, x:x + w]
            np.maximum(there, got, out=there)
    return best


def _round(mask: np.ndarray, x: int, y: int, r: float, seen: float = 0.0) -> bool:
    """Whether there's colour all the way round and only there. One quarter
    may be hidden: bees and rings of light fly over them. ``seen`` is how much of
    that one must show: goo and balloons pass for purple rings without it."""
    _k, n, quarters, inside, around, parts = _tools(r)
    padded = cv2.copyMakeBorder(mask, n, n, n, n, cv2.BORDER_CONSTANT)
    part = padded[y:y + 2 * n + 1, x:x + 2 * n + 1]
    if part[inside].mean() > EMPTY or part[around].mean() > EMPTY:
        return False
    if sum(part[p].mean() < 0.35 for p in parts) < 3:
        return False                # no gaps between arcs: a coin, a mushroom
    shares = sorted(float(part[q].mean()) for q in quarters)
    return shares[0] >= QUARTER * seen and shares[1] >= QUARTER


_turn = np.arange(72) * np.pi / 36


def _arcs(mask: np.ndarray, x: int, y: int, r: float) -> bool:
    """Whether the colour lies in four arcs with gaps between them, however
    the ring is turned. In live pictures of Dec 22 one orange ring in five was
    missed for the light that crossed it, when only its colour was judged."""
    _k, n, _quarters, inside, around, _parts = _tools(r)
    padded = cv2.copyMakeBorder(mask, n, n, n, n, cv2.BORDER_CONSTANT)
    part = padded[y:y + 2 * n + 1, x:x + 2 * n + 1]
    if part[inside].mean() > FILLED or part[around].mean() > FILLED:
        return False
    best = 0.0
    for size in (0.95 * r, 1.05 * r):
        out = np.linspace(size * (1 - BAND / RADIUS) + 0.5, size - 0.5, 4)[:, None]
        for dx, dz in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
            band = cv2.remap(mask, (x + dx + out * np.cos(_turn)).astype(np.float32),
                             (y + dz + out * np.sin(_turn)).astype(np.float32),
                             cv2.INTER_LINEAR, borderValue=0).mean(axis=0)
            quarter = band.reshape(4, 18).mean(axis=0)      # every 5 degrees, the four laid together
            twice = np.concatenate([quarter, quarter])
            arcs = np.convolve(twice, np.ones(13) / 13, "valid")[:18]
            gaps = np.convolve(twice, np.ones(3) / 3, "valid")[14:32]
            best = max(best, float((arcs - gaps).max()))
    return best >= ARCS


def studs_from_us(ring: Ring, frame_size: tuple[int, int], zoom: float = 1.0) -> tuple[float, float]:
    """How far right and up of us a ring found in a flattened picture lies."""
    h, w = frame_size
    v = VIEWS["overview"]
    per_px = v["studs_per_pixel"] * 2560 / w / zoom
    return (ring.x - v["player"][0] * w) * per_px, \
        (v["player"][1] * h - ring.y) * per_px / v["vscale"]
