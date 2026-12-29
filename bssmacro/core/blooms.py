"""Blooms and their petals, as the overview camera shows them.

A bloom is a big flower that stands on a field for 20 seconds. Gather enough
pollen beside it and it pops: its petals fly out in a ring, up to some 25
studs, and are gone when they reach the ground two or three seconds later.
Each one caught gives honey and ten seconds of a buff (+40% instant
conversion and 1.25 to 2 times the pollen of its kind), and a bloom one level
higher grows. A flower has as many petals as it lets fly, in the same colours.

Read off 180 live pictures with blooms (Dec 21-23), at 2560 px across:

* over each one hangs a sign: a round clock of two browns with the seconds
  left, "Bloom (Lvl N)", and a bar that fills up green as pollen goes in;
* below that lies the flower, whose middle is 46 px of plain light orange.
  Tokens and bees often lie over one of the two, so a bloom is known by either;
* a flying petal is one plain, glossy leaf, 85 px long by the ground and up to
  250 px high up by the camera. Nothing else that size has one plain colour
  but goo, which has straight sides, and the game's own circles.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import layout
from .vision import cv2

SIGN = Path(__file__).resolve().parent.parent / "models" / "bloom_sign.png"     # "Bloom", in grey
FULL = 2560             # pixels across at which all this was measured
LEAST = 0.43            # of that, the smallest picture to look for blooms in
SIZES = 0.9, 1.0, 1.1, 1.25, 1.45       # the farther off or the closer the camera, the smaller or bigger
MATCH = 0.58            # least likeness of the word: 0.60 to 0.90 live, by day and night
LASTS = 20.0            # seconds a bloom stands
# Red, green and blue of the clock: the time left, and the time gone.
LEFT, GONE = ((176, 132, 70), (228, 180, 122)), ((60, 34, 28), (138, 98, 98))
CLOCK = 26, 66          # its size in pixels
MIDDLE = (225, 165, 85), (255, 232, 190)        # the flower's middle by day
HEART = (14, 60, 100), (25, 175, 255)           # ... by day or night, as hue, saturation, value
HEAD = 30, 76           # its size: 37 to 55 on most looks, the closer the bigger
ROUND = 0.18            # least share of the way round it that leaves of one colour take
BEYOND = 0.12           # most of it that colour may take farther out than leaves reach
YELLOW = 14, 34         # hues of coins, ramps and bees, which are orange in the middle as well
PETAL = 1100, 60000     # pixels of a flying petal, edge on by the ground to flat up by the camera
SOLID = 0.86            # share of its outline that's filled: 0.9 and more for a petal
HUE = 9                 # how far a petal's hue is from the flower's (OpenCV's scale, of 180)
# Blue balloons, which blue bees leave all over a field, are see-through: at most hue 113 at
# saturation 183 or hue 112 at 199 (live, Dec 26). Blue leaves are 114 to 116 at 200 to 219.
BLUE, DEEP = (104, 124), (113, 188)
LENGTH = 95.0           # pixels a petal is long by the ground
SLIM = 0.2              # least width of one to its length


@dataclass
class Bloom:
    x: float                        # the flower's middle, in pixels of the picture given
    y: float
    seconds: float = LASTS          # until it's gone
    filled: float = 0.0             # share of the pollen it needs
    colours: list = field(default_factory=list)     # (hue, saturation, value, share) of its petals
    match: float = 1.0              # 0 if only the flower was seen, so ``seconds`` and ``filled`` aren't known
    sign: tuple[int, int] = (0, 0)  # where its name starts


@dataclass
class Petal:
    x: float                        # its middle, in pixels of the picture given
    y: float
    length: float                   # ... as well, at 2560 across: how high it is
    hue: int                        # of 180, or -1 for white


@lru_cache(maxsize=1)
def _signs() -> list[np.ndarray]:
    word = cv2.imdecode(np.frombuffer(SIGN.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
    return [cv2.resize(word, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
            for s in SIZES]


def _clocks(frame: np.ndarray) -> list[tuple[int, int, int]]:
    """(middle, middle, across) of what has the clock's browns and its size."""
    half = frame[::2, ::2]
    brown = cv2.inRange(half, *map(np.array, LEFT)) | cv2.inRange(half, *map(np.array, GONE))
    # The digits lie across it.
    brown = cv2.morphologyEx(brown, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    # What touches it, a trunk or another bloom's leaf, is cut off.
    brown = cv2.morphologyEx(brown, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    n, _lab, stats, _mid = cv2.connectedComponentsWithStats(brown)
    out = []
    for x, y, w, h, area in stats[1:n]:
        if CLOCK[0] <= 2 * max(w, h) and 2 * max(w, h) <= 3 * CLOCK[1] and area >= 0.45 * w * h:
            out.append((int(2 * x + w), int(2 * y + h), int(2 * max(w, h))))
    return out


def find_blooms(frame: np.ndarray) -> list[Bloom]:
    """The blooms in a full window picture (RGB) of the overview camera."""
    if cv2 is None or not SIGN.exists():
        return []
    k = frame.shape[1] / FULL
    if k < LEAST:
        return []               # the simulator's
    if not 0.8 <= k <= 1.2:
        # A window of another size. Shrunk and enlarged again, of five live ones all five are still
        # found at 1377 rows, four from 1080 down to 900, and those four by their flower at 690.
        found = find_blooms(cv2.resize(frame, (FULL, round(frame.shape[0] / k)),
                                       interpolation=cv2.INTER_CUBIC if k < 1 else cv2.INTER_AREA))
        for b in found:
            b.x, b.y = b.x * k, b.y * k
        return found
    found = _by_sign(frame)
    # In 448 full-size pictures (Dec 22) signs alone gave 66, and with these it's 87, a few of them look-alikes.
    found += [b for b in _by_flower(frame)
              if all(math.dist((b.x, b.y), (f.x, f.y)) > 70 for f in found)]
    return found


def _by_flower(frame: np.ndarray) -> list[Bloom]:
    """Those whose flower is plain to see: an orange middle, by day or by night,
    with leaves of one colour round it. Yellow and black ones aren't told."""
    h = frame.shape[0]
    hsv = cv2.cvtColor(np.ascontiguousarray(frame[::2, ::2, :3]), cv2.COLOR_RGB2HSV)
    disc = cv2.inRange(hsv, *map(np.array, HEART))
    disc = cv2.morphologyEx(disc, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    n, _lab, stats, mid = cv2.connectedComponentsWithStats(disc)
    out = []
    for (_x, _y, bw, bh, area), (cx, cy) in zip(stats[1:n], mid[1:n]):
        across, x, y = 2 * max(bw, bh), 2 * float(cx), 2 * float(cy)
        if not HEAD[0] <= across <= HEAD[1] or max(bw, bh) > 1.6 * min(bw, bh) or area < 0.66 * bw * bh \
                or not 0.1 * h < y < 0.9 * h:
            continue
        size = min(1.5, max(0.8, across / 46))
        leaves = _colours(frame, x, y, size)
        # Coins, ramps and bees are orange in the middle too, and yellow round
        # it; white is also light, paper and a good many tokens.
        hues = [c[0] for c in leaves]
        if any(share(leaves, hue) >= ROUND and (hue >= 0 or hues.count(hue) >= 3) and _ends(frame, x, y, size, hue)
               for hue in dict.fromkeys(hues) if not YELLOW[0] <= hue <= YELLOW[1]):
            out.append(Bloom(x, y, colours=leaves, match=0.0))
    return out


def _ends(frame: np.ndarray, x: float, y: float, size: float, hue: int) -> bool:
    """Whether this colour stops where a flower's leaves do: a wall's goes on."""
    n = int(110 * size)
    x0, y0 = max(0, int(x) - n), max(0, int(y) - n)
    mask = _of_hue(cv2.cvtColor(np.ascontiguousarray(frame[y0:int(y) + n, x0:int(x) + n, :3]), cv2.COLOR_RGB2HSV), hue)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17)))
    yy, xx = np.mgrid[:mask.shape[0], :mask.shape[1]]
    ring = np.hypot(xx + x0 - x, yy + y0 - y)
    return (mask[(ring > 88 * size) & (ring < n)] > 0).mean() < BEYOND


def share(leaves: list[tuple], hue: int) -> float:
    """How much of the way round a flower's middle has leaves of this hue, 0 to 0.7."""
    return sum(part for h, _s, _v, part in leaves if (h < 0) == (hue < 0) and abs(h - hue) <= 3)


def _by_sign(frame: np.ndarray) -> list[Bloom]:
    grey, found = None, []
    for cx, cy, across in _clocks(frame):
        if any(math.dist((cx, cy), (b.x, b.y)) < 60 for b in found):
            continue
        if grey is None:
            grey = cv2.cvtColor(np.ascontiguousarray(frame[..., :3]), cv2.COLOR_RGB2GRAY)
        x0, y0 = max(0, cx - across // 2 + 10), max(0, cy - across // 2 - 40)
        view = grey[y0:cy + across // 2 + 12, x0:cx + across // 2 + 110]
        best = 0.0, 1.0, 0, 0
        for size, word in zip(SIZES, _signs()):
            if across <= CLOCK[1] and abs(across - 42 * size) > 10:
                continue
            if view.shape[0] <= word.shape[0] or view.shape[1] <= word.shape[1]:
                continue
            _, v, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(view, word, cv2.TM_CCOEFF_NORMED))
            best = max(best, (v, size, x, y))
        if best[0] < MATCH:
            continue
        v, size, x, y = best
        x, y = x0 + x, y0 + y
        if any(math.dist((x, y), b.sign) < 40 for b in found):
            continue
        bloom = _read(frame, x, y, size)
        bloom.match, bloom.sign = v, (x, y)
        found.append(bloom)
    return found


def _read(frame: np.ndarray, x: int, y: int, size: float) -> Bloom:
    """The clock, the bar and the flower of the bloom whose name starts at (x, y)."""
    def cut(x0, y0, x1, y1):
        x0, x1 = (int(max(0, x + v * size)) for v in (x0, x1))
        y0, y1 = (int(max(0, y + v * size)) for v in (y0, y1))
        return frame[y0:y1, x0:x1, :3], x0, y0

    clock = cut(-64, -2, -18, 44)[0].astype(np.int16)
    left = ((clock >= LEFT[0]) & (clock <= LEFT[1])).all(axis=2).sum()
    gone = ((clock >= GONE[0]) & (clock <= GONE[1])).all(axis=2).sum()
    seconds = LASTS * left / max(1, left + gone)
    bar = cut(-10, 26, 106, 40)[0].astype(np.int16)
    green = (bar[..., 1] - np.maximum(bar[..., 0], bar[..., 2]) > 110).any(axis=0)
    filled = float(green.mean()) if green.size else 0.0
    # Its middle hangs a little to the right, some 100 px below its name.
    view, x0, y0 = cut(-40, 55, 80, 165)
    fx, fy, colours = x + 15 * size, y + 100 * size, []
    if view.size:
        disc = cv2.inRange(view, *map(np.array, MIDDLE))
        disc = cv2.morphologyEx(disc, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
        n, _lab, stats, mid = cv2.connectedComponentsWithStats(disc)
        if n > 1:
            k = 1 + int(stats[1:, 4].argmax())
            fx, fy = x0 + float(mid[k][0]), y0 + float(mid[k][1])
        colours = _colours(frame, fx, fy, size)
    return Bloom(fx, fy, seconds, filled, colours)


def _colours(frame: np.ndarray, x: float, y: float, size: float) -> list[tuple[int, int, int, float]]:
    """(hue, saturation, value, share of the way round) of the leaves round a
    flower's middle, plain over some stretch. Those that touch count as one."""
    n = int(75 * size)
    x0, y0 = max(0, int(x) - n), max(0, int(y) - n)
    view = np.ascontiguousarray(frame[y0:int(y) + n, x0:int(x) + n, :3])
    if min(view.shape[:2], default=0) < 20:
        return []
    hsv = cv2.cvtColor(view, cv2.COLOR_RGB2HSV)
    yy, xx = np.mgrid[:view.shape[0], :view.shape[1]]
    ring = np.hypot(xx + x0 - x, yy + y0 - y)
    ring = (ring > 28 * size) & (ring < 62 * size)
    out = []
    for hue, mask in _plain(hsv):
        mask = mask & (ring * 255).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17)))
        n, lab, stats, _mid = cv2.connectedComponentsWithStats(mask)
        for k in range(1, n):
            if stats[k, 4] >= 420 * size * size:
                s, v = np.median(hsv[lab == k][:, 1:], axis=0)
                out.append((hue, int(s), int(v), float(stats[k, 4]) / (math.pi * (62 ** 2 - 28 ** 2) * size * size)))
    return out


def _plain(hsv: np.ndarray):
    """(hue, where it is) of each strong hue, then of white."""
    strong = (hsv[..., 1] > 165) & (hsv[..., 2] > 45)
    seen = np.bincount(hsv[..., 0][strong], minlength=180).astype(float)
    if not seen.any():
        seen[0] = 0.0
    near = np.ones(7)
    for _ in range(6):
        smooth = np.convolve(np.concatenate([seen[-3:], seen, seen[:3]]), near, "valid")
        hue = int(smooth.argmax())
        if smooth[hue] < 250:
            break
        yield hue, _of_hue(hsv, hue)
        for d in range(-HUE, HUE + 1):
            seen[(hue + d) % 180] = 0.0
    yield -1, _of_hue(hsv, -1)


def _of_hue(hsv: np.ndarray, hue: int) -> np.ndarray:
    if hue < 0:
        return cv2.inRange(hsv, np.array((0, 0, 165)), np.array((179, 45, 255)))
    lo, hi = hue - HUE, hue + HUE
    # A green petal is far brighter than leaves and grass, and pink is never strong.
    least = (200, 170) if 40 <= hue <= 85 else (110, 120) if 135 <= hue <= 168 else (160, 45)
    out = cv2.inRange(hsv, np.array((max(0, lo), *least)), np.array((min(179, hi), 255, 255)))
    if lo < 0:
        out |= cv2.inRange(hsv, np.array((180 + lo, *least)), np.array((179, 255, 255)))
    if hi > 179:
        out |= cv2.inRange(hsv, np.array((0, *least)), np.array((hi - 180, 255, 255)))
    return out


def find_petals(frame: np.ndarray, hues, flowers=()) -> list[Petal]:
    """Flying petals of these ``hues`` in a picture (RGB) of any size.
    ``flowers``: middles of the blooms in it, whose own leaves don't count."""
    if cv2 is None or not len(hues):
        return []
    h, w = frame.shape[:2]
    k = w / FULL
    hsv = cv2.cvtColor(np.ascontiguousarray(frame[..., :3]), cv2.COLOR_RGB2HSV)
    # The game's own buttons, bars and messages.
    top, low = int(layout.top() * h), int(layout.end() * h)
    round_ = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, round(22 * k)),) * 2)
    out: list[Petal] = []
    for hue in dict.fromkeys(hues):
        mask = _of_hue(hsv, hue)
        mask[:top] = mask[low:] = 0
        # The field's own flowers are 15 to 20 px of one colour, a petal 25 and more.
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, round_)
        n, lab, stats, mid = cv2.connectedComponentsWithStats(mask)
        for i in range(1, n):
            x, y, bw, bh, area = stats[i]
            if not PETAL[0] * k * k <= area <= PETAL[1] * k * k:
                continue
            cx, cy = mid[i]
            if any(math.dist((cx, cy), f) < 75 * k for f in flowers):
                continue
            edge, _ = cv2.findContours((lab[y:y + bh, x:x + bw] == i).astype(np.uint8),
                                       cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            shape = max(edge, key=cv2.contourArea)
            hull = cv2.contourArea(cv2.convexHull(shape))
            (_c, (a, b), _t) = cv2.minAreaRect(shape)
            long, wide = max(a, b), min(a, b)
            if not hull or area < SOLID * hull or wide < SLIM * long:
                continue
            fills = hull / max(1.0, long * wide)
            if fills > 0.84:            # a square of goo, a block of a bee
                continue
            if BLUE[0] <= hue <= BLUE[1]:
                tone, deep = np.median(hsv[y:y + bh, x:x + bw][lab[y:y + bh, x:x + bw] == i][:, :2], axis=0)
                if tone < DEEP[0] or deep < DEEP[1]:
                    continue            # a piece of a balloon
            out.append(Petal(float(cx), float(cy), long / k, hue))
    return out
