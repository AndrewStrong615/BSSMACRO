"""The Precise Bee's targets: four-arc rings that lie on the flowers.

Taking a Target Practice token throws three of them. Two are orange; the
farthest is purple when the bee is gifted. Stepping on all three gives a
stack of Precision, on only the purple one a Precise Mark. They are gone
again within a few seconds, so they are looked for by their colours in every
look of the walk, not by the slower token finder.

Measured on live overview pictures of Dec 22 (1280 px wide): the arcs are
RGB (253, 201, 113) and (253, 130, 253) by day and by night, 72 px across.

A straight beam in a ring's colour runs from the bee to its middle for as
long as it lies there. That tells where the purple one is when a mushroom's
cap covers it or it's out of sight.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import partial

import numpy as np

from . import layout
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
BEAM = 28               # how much more of its colour a beam has than what's beside it
FAINT = 150             # least red of a beam
SHORTEST = 100          # pixels of a beam (at 1280 across): goo makes shorter purple lines
COVERED = 45            # pixels of a beam that bees may cover
UNDER_LIGHT = (12, 70, 190), (28, 200, 255)     # orange under those beams, but tan ground too


@dataclass
class Ring:
    x: float            # pixels in the picture that was given
    y: float
    colour: str         # orange or purple
    match: float


@dataclass
class Beam:
    """The purple ring's end of its beam, as far as it can be seen."""

    x: float            # pixels in the picture that was given
    y: float
    way: tuple[float, float]    # the direction it runs in there, from the bee
    cut: bool           # it goes on where nothing can be seen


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


def purple_beam(frame: np.ndarray, rings: list[Ring]) -> Beam | None:
    """Where the beam to a purple ring leads that isn't in sight itself. One end
    is the ring, the other the bee, and that's where the beams of the orange
    ``rings`` meet it. On 64 live pictures with both colours in sight, 46 ends lay
    within 5 studs of the purple ring, and most others led to one of a second
    bee's (Dec 23)."""
    if cv2 is None or not rings:
        return None
    if frame.shape[1] < 2 * WIDTH:      # the simulator's: too thin a line there
        k = 2 * WIDTH / frame.shape[1]
        beam = purple_beam(cv2.resize(frame, None, fx=k, fy=k),
                           [Ring(r.x * k, r.y * k, r.colour, r.match) for r in rings])
        return beam and Beam(beam.x / k, beam.y / k, beam.way, beam.cut)
    h, w = frame.shape[:2]
    red, green, blue = cv2.split(frame)
    low = np.ones((9, 9), np.uint8)

    def thin(colour: np.ndarray) -> np.ndarray:
        lines = cv2.subtract(colour, cv2.morphologyEx(colour, cv2.MORPH_OPEN, low))
        return cv2.bitwise_and(cv2.inRange(lines, BEAM + 1, 255), cv2.inRange(red, FAINT + 1, 255))

    purple = thin(cv2.subtract(cv2.min(red, blue), green))
    purple[:int(0.72 * layout.top() * h)] = 0
    lines = cv2.HoughLinesP(purple, 1, math.pi / 360, 45, minLineLength=70, maxLineGap=30)
    if lines is None or not len(lines):
        return None
    orange = thin(cv2.subtract(red, blue))
    to_bee = [(r.x, r.y, way) for r in rings for way in [_ray(orange, r.x, r.y)] if way is not None]
    for line in sorted(lines.reshape(-1, 4).tolist(), key=lambda q: -math.dist(q[:2], q[2:]))[:4]:
        n = math.dist(line[:2], line[2:])
        ux, uy = (line[2] - line[0]) / n, (line[3] - line[1]) / n
        ends = _beam_end(purple, line[:2], (-ux, -uy)), _beam_end(purple, line[2:], (ux, uy))
        long = math.dist(*ends)
        if long < SHORTEST:
            continue
        bee = set()             # which end that is, going by each orange beam
        for x, y, (vx, vy) in to_bee:
            cross = ux * vy - uy * vx
            dx, dy = x - ends[0][0], y - ends[0][1]
            if abs(cross) < 0.06 or (dx * uy - dy * ux) / cross < 30:
                continue        # side by side, or they meet behind the ring
            at = (dx * vy - dy * vx) / cross / long
            if not 0.3 <= at <= 0.7:
                bee.add(int(at > 0.5))
        if len(bee) != 1:
            continue
        (x, y), way = (ends[1], (ux, uy)) if bee == {0} else (ends[0], (-ux, -uy))
        px, py = int(x + way[0] * 22), int(y + way[1] * 22)
        cut = not (0 <= px < w and 0.78 * layout.top() * h <= py < h) or not frame[py, px].any()
        return Beam(x, y, way, cut)
    return None


def _ray(mask: np.ndarray, x: float, y: float) -> tuple[float, float] | None:
    """Which way a beam runs from the ring at (x, y): 82 in 100 orange rings
    of live pictures show theirs that clearly."""
    turned = cv2.warpPolar(mask, (260, 720), (x, y), 260, cv2.WARP_POLAR_LINEAR)[:, 52:]
    share = (cv2.dilate(turned, np.ones((3, 1), np.uint8)) > 100).mean(axis=1)
    i = int(np.argmax(share))
    a = i * math.pi / 360
    return (math.cos(a), math.sin(a)) if share[i] > 0.45 else None


def _beam_end(mask: np.ndarray, at, way: tuple[float, float], far: int = 900) -> tuple[float, float]:
    """How far a beam goes on past ``at``, also behind bees."""
    # The line may have run on into the ring's far side: start before that.
    at = at[0] - way[0] * 68, at[1] - way[1] * 68
    t, aside = np.arange(0.0, far, 2.0), np.arange(-2, 3)[:, None]
    on = cv2.remap(mask, (at[0] + way[0] * t - way[1] * aside).astype(np.float32),
                   (at[1] + way[1] * t + way[0] * aside).astype(np.float32),
                   cv2.INTER_NEAREST).max(axis=0) > 0
    last = piece = before = 0
    for i in np.flatnonzero(on).tolist():
        if (i - last) * 2 > COVERED:
            break
        if (i - last) * 2 > 14:
            before, piece = last, i
        last = i
    if piece and (last - piece) * 2 < 22:
        last = before           # that was an arc of the ring, not the beam
    return at[0] + way[0] * last * 2, at[1] + way[1] * last * 2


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
