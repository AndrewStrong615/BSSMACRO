"""A map of the field we're gathering in, read from the overview camera.

The overview looks straight down and shows about 146 x 87 studs, so most of
the field and what surrounds it is on screen all the time. Every look adds to
a small grid around the saturator (the origin of our position): which squares
are flowers and which are grass, path or something else. From that comes

* ``safe``: where it's fine to stand, a few studs inside the real edge;
* ``route``: how to walk from one spot to another along the eight ways the
  keys allow, going round anything that stopped us (the stump, a wall).

It replaces guessing the edges by walking off them: the learned safe box
shrank to 14 x 14 studs on clover four seconds after landing (live, Dec 21)
and then every token outside it was refused.
"""

from __future__ import annotations

import heapq
import math

import numpy as np

from . import vision

CELL = 2.0          # studs per square
HALF = 56           # squares from the origin to the map's edge (112 studs)
SIZE = 2 * HALF + 1

_STEPS = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]


def _grow(mask: np.ndarray, cells: int) -> np.ndarray:
    """``mask`` widened by ``cells`` squares every way (diagonals included)."""
    out = mask.copy()
    for _ in range(cells):
        wide = out.copy()
        wide[1:] |= out[:-1]
        wide[:-1] |= out[1:]
        out = wide.copy()
        out[:, 1:] |= wide[:, :-1]
        out[:, :-1] |= wide[:, 1:]
    return out


class FieldMap:
    """What's flowers and what isn't, in squares of ``CELL`` studs."""

    MARGIN = 1          # squares kept between a safe spot and the edge
    NECK = 4            # flowers joined by fewer squares than this are two fields
    BLOCK_SECONDS = 60.0
    ODD_LOOKS = 20      # looks in a row (about 2 s) that don't fit before starting over

    def __init__(self, size: tuple[float, float], margin: int | None = None):
        self.margin = self.MARGIN if margin is None else margin
        self.home = HALF, HALF              # the square the field is joined to
        self.flower_share = 1.0             # how much of the last look was flowers
        # ``size`` is the field's (long or short, other) sides in studs. Routes
        # face fields differently, so either side may run along x.
        self.long, self.short = max(size), min(size)
        self.votes = np.zeros((SIZE, SIZE), np.float32)     # + flowers, - not, 0 not seen yet
        self.blocked = np.zeros((SIZE, SIZE), np.float32)   # until when to keep off a square
        self.now = 0.0
        self.looks = 0
        self.odd_looks = 0
        self.restarts = 0
        self._safe: np.ndarray | None = None
        self._field: np.ndarray | None = None

    # ------------------------------------------------------------ squares
    @staticmethod
    def cell(x: float, z: float) -> tuple[int, int]:
        return (min(SIZE - 1, max(0, int(round(z / CELL)) + HALF)),
                min(SIZE - 1, max(0, int(round(x / CELL)) + HALF)))

    @staticmethod
    def centre(row: int, col: int) -> tuple[float, float]:
        return (col - HALF) * CELL, (row - HALF) * CELL

    # --------------------------------------------------------------- looks
    def observe(self, frame: np.ndarray, pose: tuple[float, float], now: float) -> bool:
        """Add what ``frame``, taken standing at ``pose``, shows of the ground.

        Returns False (and learns nothing) when the look doesn't fit the map:
        under a big leaf the game pulls the camera in close for a moment
        (clover, Dec 21), and then nothing is where it seems. A few of those
        in a row mean the map is what's wrong, so it starts again.
        """
        self.now = now
        ground, xs, ys = vision.ground_grid(frame)
        self.flower_share = float((ground > 0).mean())
        h, w = frame.shape[:2]
        v = vision.view()
        per_px = v["studs_per_pixel"] * 2560 / w
        cols = np.round((pose[0] + (xs - v["player"][0] * w) * per_px) / CELL).astype(int) + HALF
        rows = np.round((pose[1] - (ys - v["player"][1] * h) * per_px / v["vscale"]) / CELL
                        ).astype(int) + HALF
        rr, cc = np.meshgrid(rows, cols, indexing="ij")
        ok = (rr >= 0) & (rr < SIZE) & (cc >= 0) & (cc < SIZE) & (ground != 0)
        flat = rr[ok] * SIZE + cc[ok]
        total = np.bincount(flat, weights=ground[ok], minlength=SIZE * SIZE)
        count = np.bincount(flat, minlength=SIZE * SIZE)
        seen = (count > 0).reshape(SIZE, SIZE)
        mean = (total / np.maximum(count, 1)).reshape(SIZE, SIZE)
        known = seen & (np.abs(self.votes) > 1.0) & (np.abs(mean) > 0.5)
        if known.sum() >= 60:
            same = np.sign(mean) == np.sign(self.votes)
            kinds = [known & (self.votes > 0), known & (self.votes < 0)]
            fits = min((same[k].mean() for k in kinds if k.sum() >= 30), default=1.0)
            if fits < 0.6:
                self.odd_looks += 1
                if self.odd_looks < self.ODD_LOOKS:
                    return False
                self.votes[:] = 0.0
                self.home = self.cell(*pose)
                self.restarts += 1
        self.odd_looks = 0
        # Bees, bubbles and light hide the ground for a moment: average over looks.
        self.votes[seen] = np.clip(self.votes[seen] * 0.85 + mean[seen] * 0.5, -3.0, 3.0)
        self.looks += 1
        self._safe = self._field = None
        return True

    def block(self, x: float, z: float, keys, reach: float = 6.0) -> None:
        """Something stopped us at (x, z) walking ``keys``: go round it for a while."""
        dx = ("d" in keys) - ("a" in keys)
        dz = ("w" in keys) - ("s" in keys)
        if not dx and not dz:
            return
        n = math.hypot(dx, dz)
        dx, dz = dx / n, dz / n
        d = CELL
        while d <= reach:
            for side in (-CELL, 0.0, CELL):
                r, c = self.cell(x + dx * d - dz * side, z + dz * d + dx * side)
                self.blocked[r, c] = self.now + self.BLOCK_SECONDS
            d += CELL
        self._safe = None

    def avoid(self, x: float, z: float, reach: float, seconds: float) -> None:
        """Keep ``reach`` studs away from (x, z) for a while (a dangerous mob)."""
        i = (np.arange(SIZE) - HALF) * CELL
        near = (i[None, :] - x) ** 2 + (i[:, None] - z) ** 2 <= reach ** 2
        self.blocked[near] = np.maximum(self.blocked[near], self.now + seconds)
        self._safe = None

    # --------------------------------------------------------------- areas
    @property
    def field(self) -> np.ndarray:
        """Squares that belong to our field: flowers joined to the saturator's
        spot, no farther from it than the field is long."""
        if self._field is None:
            down = np.arange(SIZE) - self.home[0]
            along = np.arange(SIZE) - self.home[1]
            near = (np.abs(along)[None, :] * CELL <= self.long) & \
                   (np.abs(down)[:, None] * CELL <= self.long)
            flowers = (self.votes > 0.2) & near
            # Before the first look, and round the spot the route left us on.
            start = (np.abs(along)[None, :] <= 2) & (np.abs(down)[:, None] <= 2)
            flowers |= start & (self.votes > -1.5)
            # Close one-square holes (a bee, a glow), then keep what's joined to us.
            flowers = ~_grow(~_grow(flowers, 1), 1) | flowers
            flowers &= self.votes > -1.5
            flowers |= _dips(flowers, self.votes)
            # Another field can show right past a ledge, touching ours where a
            # leaf hides the drop (clover sits above blue flower, and we walked
            # off it, Dec 21): a neck under NECK squares doesn't join anything.
            core = ~_grow(~flowers, self.NECK // 2)
            begin = self._start(core)
            if core[begin] and begin != self.home or core[self.home]:
                field = _grow(_joined(core, begin), self.NECK // 2) & flowers
            else:
                field = _joined(flowers, self._start(flowers))
            self._field = field | _dips(field, self.votes)
        return self._field

    def _start(self, flowers: np.ndarray) -> tuple[int, int]:
        """The saturator's square, or if we landed beside the field, the
        nearest one that's part of a real patch of flowers."""
        home = self.home
        if vision.cv2 is None:
            return home
        _n, lab, stats, _ = vision.cv2.connectedComponentsWithStats(flowers.astype(np.uint8),
                                                                    connectivity=4)
        if flowers[home] and stats[lab[home], vision.cv2.CC_STAT_AREA] >= 60:
            return home
        rows, cols = np.nonzero(flowers & (stats[lab, vision.cv2.CC_STAT_AREA] >= 60))
        far = (rows - home[0]) ** 2 + (cols - home[1]) ** 2
        if not len(far) or far.min() > (30 / CELL) ** 2:
            return home
        i = int(np.argmin(far))
        return int(rows[i]), int(cols[i])

    @property
    def safe(self) -> np.ndarray:
        """Squares to walk on: in the field, off its edge and off obstacles."""
        if self._safe is None:
            inside = ~_grow(~self.field, self.margin)
            inside &= self.blocked <= self.now
            if not inside.any():
                inside = self.field.copy()
            self._safe = inside
        return self._safe

    @property
    def middle(self) -> tuple[float, float]:
        rows, cols = np.nonzero(self.safe)
        if not len(rows):
            return 0.0, 0.0
        i = np.argmin((rows - rows.mean()) ** 2 + (cols - cols.mean()) ** 2)
        return self.centre(rows[i], cols[i])

    def on_field(self, x: float, z: float) -> bool:
        return bool(self.field[self.cell(x, z)])

    def is_safe(self, x: float, z: float) -> bool:
        return bool(self.safe[self.cell(x, z)])

    def nearest_safe(self, x: float, z: float) -> tuple[float, float]:
        if self.is_safe(x, z):
            return x, z
        rows, cols = np.nonzero(self.safe)
        if not len(rows):
            return 0.0, 0.0
        i = np.argmin(((cols - HALF) * CELL - x) ** 2 + ((rows - HALF) * CELL - z) ** 2)
        return self.centre(rows[i], cols[i])

    # --------------------------------------------------------------- routes
    def _clear(self, a, b) -> bool:
        n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / (CELL * 0.75)))
        return all(self.is_safe(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)
                   for i in range(1, n + 1))

    def route(self, a: tuple[float, float], b: tuple[float, float]) -> list[tuple[float, float]] | None:
        """Corners to walk through from ``a`` to ``b``, or None if there's no safe way.

        Each part runs along one of the eight ways the keys walk. Usually
        that's one diagonal and one straight part, whichever order is clear.
        """
        dx, dz = b[0] - a[0], b[1] - a[1]
        diag = min(abs(dx), abs(dz))
        ux, uz = math.copysign(diag, dx), math.copysign(diag, dz)
        start = a if self.is_safe(*a) else self.nearest_safe(*a)
        for corner in ((a[0] + ux, a[1] + uz), (b[0] - ux, b[1] - uz)):
            if start is a and self._clear(a, corner) and self._clear(corner, b):
                return [corner, b]
        path = self._search(self.cell(*start), self.cell(*b))
        if path is None:
            return None
        points = [self.centre(*c) for c in path]
        return ([start] if start is not a else []) + points[1:] + [b]

    def _search(self, a: tuple[int, int], b: tuple[int, int]) -> list[tuple[int, int]] | None:
        """A* over the safe squares; only the corners of the path are returned."""
        safe = self.safe
        if not safe[b]:
            return None
        cost = {a: 0.0}
        came: dict = {}
        heap = [(0.0, a)]
        while heap:
            _, cur = heapq.heappop(heap)
            if cur == b:
                break
            for dr, dc in _STEPS:
                nxt = cur[0] + dr, cur[1] + dc
                if not (0 <= nxt[0] < SIZE and 0 <= nxt[1] < SIZE) or not safe[nxt]:
                    continue
                c = cost[cur] + (1.4142 if dr and dc else 1.0)
                if c < cost.get(nxt, math.inf) - 1e-9:
                    cost[nxt], came[nxt] = c, cur
                    r, q = abs(nxt[0] - b[0]), abs(nxt[1] - b[1])
                    heapq.heappush(heap, (c + max(r, q) + 0.4142 * min(r, q), nxt))
        else:
            return None
        path = [b]
        while path[-1] != a:
            path.append(came[path[-1]])
        path.reverse()
        corners = [path[0]]
        for prev, cur, nxt in zip(path, path[1:], path[2:]):
            if (cur[0] - prev[0], cur[1] - prev[1]) != (nxt[0] - cur[0], nxt[1] - cur[1]):
                corners.append(cur)
        return corners + ([path[-1]] if len(path) > 1 else [])


def _dips(field: np.ndarray, votes: np.ndarray, small: int = 6) -> np.ndarray:
    """Holes inside the field that are field too: gathered-out dips (we can't
    tell what they are) and anything small. Something solid, like the stump,
    reads as plain ground and stays a hole to walk round."""
    out = np.zeros_like(field)
    if vision.cv2 is None:
        return out
    n, lab, stats, _ = vision.cv2.connectedComponentsWithStats((~field).astype(np.uint8),
                                                               connectivity=4)
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if x == 0 or y == 0 or x + w == SIZE or y + h == SIZE:
            continue                    # open to the outside: not a hole
        hole = lab == i
        if area <= small or votes[hole].mean() > -0.8:
            out |= hole
    return out


def _joined(mask: np.ndarray, start: tuple[int, int]) -> np.ndarray:
    """The part of ``mask`` connected to ``start`` (side by side, not corner to corner)."""
    if not mask[start]:
        return np.zeros_like(mask)
    if vision.cv2 is not None:
        _n, lab = vision.cv2.connectedComponents(mask.astype(np.uint8), connectivity=4)
        return lab == lab[start]
    out = np.zeros_like(mask)
    todo = [start]
    out[start] = True
    while todo:
        r, c = todo.pop()
        for nxt in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
            if 0 <= nxt[0] < SIZE and 0 <= nxt[1] < SIZE and mask[nxt] and not out[nxt]:
                out[nxt] = True
                todo.append(nxt)
    return out
