"""A map of the field we're gathering in, read from the overview camera.

Looks are flattened first (``vision.flatten``) and show about 146 x 80 studs, so most of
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
HALF = 84           # squares from the origin to the map's edge (168 studs): the farthest end of a field
                    # is 136 from where the route stops (bamboo)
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


def _planes(part: np.ndarray) -> tuple:
    """Red, green and blue apart, and the most and the least of the three. The
    walk waits for this at every look, and numpy takes ten times as long."""
    cv2 = vision.cv2
    r, g, b = cv2.split(part)
    return r, g, b, cv2.max(cv2.max(r, g), b), cv2.min(cv2.min(r, g), b)


class FieldMap:
    """What's flowers and what isn't, in squares of ``CELL`` studs."""

    MARGIN = 1          # squares kept between a safe spot and the edge
    NECK = 4            # flowers joined by fewer squares than this are two fields
    BLOCK_SECONDS = 60.0
    ODD_LOOKS = 20      # looks in a row (about 2 s) that don't fit before starting over

    PLAIN = 0.85        # share of a look that must fit the edges to tell our place by them
    CLEAR = 0.04        # and how much better than anywhere else
    TWIN = 150          # squares of flowers that make a field of their own
    BESIDE = 30.0       # studs from where we landed to a field we may have meant
    STOOD = 15          # looks in a row on one, with no other near, that settle it too
    SETTLING = 60       # looks after which the field we're on is ours, whatever its colour
    EDGE_SEEN = 0.4     # share of an edge that must show for a field's middle to be known
    DARK = 8            # looks that could not tell what a square is, and it is no flowers
    EDGE_WORTH = 5.0    # squares of flowers that one of its edge is worth
    PATCH = 60          # squares of flowers that can be part of a field, not just a thing
    PLAIN_IN = 0.4      # ... and how much one of plain ground in it counts against a box
    AS_GOOD = 100.0     # ... and by how many one box must suit better than those elsewhere
    SETTLED = 10        # looks that must agree on which of two fields is ours
    REDS = 0.05         # share of red among a row's flowers that makes it ours, above a blue field
    LITTLE = 0.02       # ... if we've seen this much of its flowers, to the most of any row

    def __init__(self, size: tuple[float, float], margin: int | None = None,
                 white: bool | None = None, colour: str | None = None, ledge: bool = False):
        # Two fields can lie side by side with a strip of grass between, one
        # with more white flowers than the other (pumpkin and cactus). Is ours
        # the whiter one? None: there's only one.
        self.white = white
        # Red fields have no blue flowers and blue ones no red: enough to tell
        # ours from the one next to it when the route left us between the two.
        self.colour = colour \
            if colour in ("red", "blue", "white", "mixed") and white is None else None
        # Does a field without red flowers begin right under our lower edge?
        self.ledge = ledge
        self.under: int | None = None       # then the lowest row that is ours, as far as we know
        self.tint = np.zeros((SIZE, SIZE, 3), np.float32)   # red, blue, any flower pixels per square
        self.pale = np.zeros((SIZE, SIZE), np.float32)      # white pixels per flower square
        self.other: np.ndarray | None = None                # the other field's squares
        self.agreed = 0                     # looks in a row that said ours is where we are
        self.stood = 0                      # looks in a row we stood on a field
        self.margin = self.MARGIN if margin is None else margin
        self.home = HALF, HALF              # the square the field is joined to
        self.flower_share = 1.0             # how much of the last look was flowers
        # ``size`` is how wide and how high the field is in the picture, in
        # studs. Most of the map only minds the long side and the short one.
        self.size = size
        self.long, self.short = max(size), min(size)
        self.votes = np.zeros((SIZE, SIZE), np.float32)     # + flowers, - not, 0 not seen yet
        self.blocked = np.zeros((SIZE, SIZE), np.float32)   # until when to keep off a square
        self.now = 0.0
        self._mob: np.ndarray | None = None     # squares kept clear of a mob
        self.plain = np.zeros((SIZE, SIZE), np.float32)     # how often each square was plain
        self.dark = np.zeros((SIZE, SIZE), np.float32)      # and how often nothing could tell
        self.looks = 0
        self.odd_looks = 0
        self.restarts = 0
        self.view = None                    # the last look's ground, as it was on screen
        self._safe: np.ndarray | None = None
        self._field: np.ndarray | None = None
        self._middles: tuple = -1, None     # ``lies`` of the look with that number: it takes 4 ms

    # ------------------------------------------------------------ squares
    @staticmethod
    def cell(x: float, z: float) -> tuple[int, int]:
        return (min(SIZE - 1, max(0, int(round(z / CELL)) + HALF)),
                min(SIZE - 1, max(0, int(round(x / CELL)) + HALF)))

    @staticmethod
    def centre(row: int, col: int) -> tuple[float, float]:
        return (col - HALF) * CELL, (row - HALF) * CELL

    # --------------------------------------------------------------- looks
    def observe(self, frame: np.ndarray, pose: tuple[float, float], now: float,
                learn: bool = True, ground=None, zoom: float = 1.0) -> bool:
        """Add what ``frame``, taken standing at ``pose``, shows of the ground
        (``learn`` off: only note what's round us, as ``pose`` is a guess).
        ``ground`` is what ``vision.ground_grid`` made of it, if that's known,
        and ``zoom`` how much too close the camera was before ``vision.shrink``.

        Returns False (and learns nothing) when the look doesn't fit the map:
        under a big leaf the game pulls the camera in close for a moment
        (clover, Dec 21), and then nothing is where it seems. A few of those
        in a row mean the map is what's wrong, so it starts again.
        """
        self.now = now
        ground, xs, ys = ground or vision.ground_grid(frame)
        self.view = ground, xs, ys, frame.shape
        # Taken from close by, the picture fills only the middle of the frame.
        # Twice too close is a quarter of it, which passed for no flowers and
        # ended trips on mushroom in the middle of the field (Dec 22).
        self.flower_share = min(1.0, float((ground > 0).mean()) * max(1.0, zoom) ** 2)
        if not learn:
            self._safe = None
            return False
        flat, ok, mean, seen = self._spread(self.view, pose)
        known = seen & (np.abs(self.votes) > 1.0) & (np.abs(mean) > 0.5)
        if known.sum() >= 60:
            same = np.sign(mean) == np.sign(self.votes)
            kinds = [known & (self.votes > 0), known & (self.votes < 0)]
            fits = min((same[k].mean() for k in kinds if k.sum() >= 30), default=1.0)
            if fits < 0.6:
                self.odd_looks += 1
                if self.odd_looks < self.ODD_LOOKS:
                    return False
                self.restart(pose)
        self.odd_looks = 0
        # Bees, bubbles and light hide the ground for a moment: average over looks.
        # Plain ground seen again and again is a rim or a path, whatever shows
        # beside it later: flowers win it back slowly (clover's rim is only
        # two squares wide, with blue flower's flowers right past it).
        rim = (self.plain >= 6) & (mean > 0)
        gain = np.where(rim, 0.12, 0.5)
        self.votes[seen] = np.clip(self.votes[seen] * 0.85 + (mean * gain)[seen], -3.0, 3.0)
        self.plain[seen & (mean < -0.5)] += 1
        self.plain[seen & (mean > 0.5)] -= 0.25
        np.clip(self.plain, 0, 20, out=self.plain)
        # Black is what's out of sight. Counted in, the strip where the picture ends
        # passed for an edge of dandelion, 27 studs too high (simulator).
        half = max(1, int(xs[1] - xs[0]) // 3)
        shown = np.any([frame[np.ix_((ys + dy).astype(int), (xs + dx).astype(int))].any(axis=-1)
                        for dx in (-half, 0, half) for dy in (-half, 0, half)], axis=0)
        untold = np.where((ground == 0) & shown, 1.0, 0.0)
        self.dark[self._spread((untold, *self.view[1:]), pose)[3]] += 1
        self.dark[seen & (mean > 0.5)] -= 3
        np.clip(self.dark, 0, 20, out=self.dark)
        self.looks += 1
        self._safe = self._field = None
        if self.white is not None:
            self._pick_twin(frame, xs, ys, flat, ok, pose)
        elif self.colour and self.agreed < self.SETTLED and self.looks <= self.SETTLING:
            self._pick_colour(frame, xs, ys, flat, ok)
        elif self.ledge and vision.cv2 is not None:
            self._count_tints(frame, xs, ys, flat, ok, step=2)
        if self.ledge:
            self._find_ledge()
        return True

    def _find_ledge(self) -> None:
        """Our lowest row, by its red flowers. From above, blue flower's begin 3 studs
        below clover's edge: they passed for more of clover, on the map and in the look
        itself, and we walked on over the edge (live, Dec 26: both trips of a night)."""
        half = int((self.size[0] / 2 + 10) / CELL)
        near = slice(max(0, self.home[1] - half), self.home[1] + half + 1)
        rows = self.tint[:, near].sum(axis=1)
        pairs = rows[:-1] + rows[1:]            # a row of flowers is two squares high
        seen = np.flatnonzero(pairs[:, 2] > self.LITTLE * pairs[:, 2].max())
        reds = seen[pairs[seen, 0] >= self.REDS * pairs[seen, 2]]
        under = int(reds[0]) if len(reds) else None
        if under is not None and rows[under, 0] < self.REDS * rows[under, 2]:
            under += 1
        # The lowest row we've seen is no edge: there must be others below it, without red.
        if under is not None and seen[0] > under - 2:
            under = None
        if under != self.under:
            self.under, self._safe, self._field = under, None, None

    @staticmethod
    def _spread(view, pose: tuple[float, float]) -> tuple:
        """What a look taken at ``pose`` says of the map's squares: which
        square each of its blocks lies in, which blocks count, and per square
        their mean (+ flowers, - not) and whether any lies there."""
        ground, xs, ys, (h, w) = (*view[:3], view[3][:2])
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
        mean = (total / np.maximum(count, 1)).reshape(SIZE, SIZE)
        return flat, ok, mean, (count > 0).reshape(SIZE, SIZE)

    def agrees(self, ground, shape, pose: tuple[float, float], slack: int = 2) -> float:
        """How well a look taken at ``pose`` fits what we know of the field, 0
        to 1: the share of its flowers, or of its bare ground if that's less,
        that is so on the map too, give or take ``slack`` squares. 1.0 when it
        shows too little of either to tell: used-up flowers pass for bare
        ground here and there.

        One patch of flowers looks much like another, the field's edges don't:
        on pineapple we were taken for 40 studs from where we were and walked
        out over an edge in plain sight (live, Dec 22)."""
        _, _, mean, seen = self._spread((*ground, shape), pose)
        i, j = np.nonzero(seen & (np.abs(mean) > 0.5))
        inside = (i >= slack) & (i < SIZE - slack) & (j >= slack) & (j < SIZE - slack)
        i, j = i[inside], j[inside]
        up = mean[i, j] > 0
        best = 0.0
        for di in range(-slack, slack + 1):
            for dj in range(-slack, slack + 1):
                there = self.votes[i + di, j + dj]
                known = np.abs(there) > 1.0
                shares = [float((there[k] * sign > 0).mean()) for k, sign, least in
                          ((up & known, 1, 40), (~up & known, -1, 100)) if k.sum() >= least]
                best = max(best, min(shares, default=1.0))
        return best

    def place(self, ground, shape, near: tuple[float, float], reach: float) -> tuple[float, float] | None:
        """Where a look within ``reach`` studs of ``near`` was taken, to a
        square, going by the field's edges in it, or None if they don't tell.
        For fields where the flowers all look alike: below spider's edge we
        didn't know our place for 15 s, with three of its sides in sight
        (simulator)."""
        cv2 = vision.cv2
        if cv2 is None:
            return None
        _, _, mean, seen = self._spread((*ground, shape), near)
        plain = seen & (np.abs(mean) > 0.5)
        if not plain.any():
            return None
        rows, cols = np.nonzero(plain.any(axis=1))[0], np.nonzero(plain.any(axis=0))[0]
        part = slice(rows[0], rows[-1] + 1), slice(cols[0], cols[-1] + 1)
        n = max(3, int(reach / CELL))
        votes = np.pad(self.votes, n)[rows[0]:rows[-1] + 1 + 2 * n, cols[0]:cols[-1] + 1 + 2 * n]
        ups, downs = ((plain & (mean * sign > 0))[part].astype(np.float32) for sign in (1, -1))
        known = [(votes * sign > 1.0).astype(np.float32) for sign in (1, -1)]
        fits, seen_before = [], 0.0
        for ours, right, wrong in ((ups, *known), (downs, *known[::-1])):
            good, bad = (cv2.matchTemplate(k, ours, cv2.TM_CCORR) for k in (right, wrong))
            many = good + bad >= max(60.0, 0.2 * float(ours.sum()))
            fits.append(np.where(many, good / np.maximum(good + bad, 1.0), 0.0))
            seen_before = seen_before + good + bad
        # Just past an edge most of the ground below us is new to the map: asking
        # for half of it, we didn't know ourselves below spider's (simulator).
        fit = np.where(seen_before >= 0.4 * float(ups.sum() + downs.sum()), np.minimum(*fits), 0.0)
        i, j = np.unravel_index(int(fit.argmax()), fit.shape)
        best = float(fit[i, j])
        if best < self.PLAIN:
            return None
        # One side of the field tells how far across we are and not how far along
        # it: held up below strawberry's left side we took ourselves for 52 studs
        # farther right (simulator). Along it, stay as near to the guess as fits.
        rows, cols = np.nonzero(fit > best - self.CLEAR)
        if np.ptp(rows) > 4 and np.ptp(cols) > 4:
            return None
        if np.ptp(rows) > 4:
            i = int(rows[np.abs(rows - n).argmin()])
        elif np.ptp(cols) > 4:
            j = int(cols[np.abs(cols - n).argmin()])
        return near[0] + (j - n) * CELL, near[1] + (i - n) * CELL

    def _pick_twin(self, frame, xs, ys, flat, ok, pose) -> None:
        """With two fields in sight, make sure ours is the one we're in.

        The route to cactus stops on the grass between it and pumpkin, and
        the nearest flowers were now one's, now the other's: we stood between
        them for 10 of 18 seconds (Dec 22).

        That's settled in the first seconds. Later ours has holes where the
        flowers are used up, and is in pieces: then two fields farther off
        were compared, one of them became ours, and we walked there from the
        middle of cactus (live, Dec 22)."""
        if vision.cv2 is None:
            return
        size = int(xs[1] - xs[0])
        top, left = int(ys[0] - size / 2), int(xs[0] - size / 2)
        part = frame[top:top + size * len(ys), left:left + size * len(xs), :3]
        r, g, b, most, least = _planes(part)
        low = least > 0.7 * most                            # white or grey, not green
        # White is lighter than the leaves, by night too: judged by day's light
        # no field had any, so ours counted as the other one and we stood at
        # its edge all trip (simulator, Dec 22).
        leaf = g > 1.15 * vision.cv2.max(r, b)
        light = low & (most > (min(140.0, 1.1 * float(np.median(g[leaf])))
                               if leaf.any() else 140.0))
        share = vision.cv2.resize(light.astype(np.float32), (len(xs), len(ys)),
                                  interpolation=vision.cv2.INTER_AREA)
        count = np.bincount(flat, minlength=SIZE * SIZE).reshape(SIZE, SIZE)
        now = np.bincount(flat, weights=share[ok], minlength=SIZE * SIZE).reshape(SIZE, SIZE)
        seen = count > 0
        self.pale[seen] = 0.8 * self.pale[seen] + 0.2 * now[seen] / count[seen]
        # Until we know which is ours, a strip of the other at the picture's edge
        # counts: 20 studs short of cactus we stood on pumpkin and took it for
        # ours, the strip of cactus in sight being too small (simulator).
        lab, big = self._beds(self.TWIN if self.agreed >= self.SETTLED else self.TWIN // 2)
        if self.agreed < self.SETTLED:
            self._count_tints(frame, xs, ys, flat, ok)
        # Landed beside it with no other field near, there was nothing to settle.
        # Then the one we've walked about on is ours: 47 looks on, a blue field
        # came into sight and had a little less white than cactus (simulator).
        here = lab[self.cell(*pose)]
        self.stood = self.stood + 1 if here in big else 0
        if self.stood >= self.STOOD and not self.agreed and self.other is None \
                and not self._third(lab == here):
            self._settle(lab, here, big)
            self.agreed = self.SETTLED
        if self.agreed >= self.SETTLED:
            self._part_twin(lab, big)
            return
        near = self._nearest(lab, big)
        # Pine tree next door has less white than cactus: we left cactus for it
        # 3 seconds into a trip. And between it and pumpkin we walked onto it,
        # as it was nearer, and stayed there all trip (simulator).
        big = [i for i in near if not self._third(lab == i)]
        if len(big) == 1 and len(near) > 1:
            self._settle(lab, big[0], near)
        if len(big) < 2:
            return
        white = {i: float(self.pale[lab == i].mean()) for i in big[:2]}
        ours = max(white, key=white.get) if self.white else min(white, key=white.get)
        if min(white.values()) >= 0.7 * max(white.values()):
            return                          # too alike to tell
        self._settle(lab, ours, big[:2])

    def _beds(self, least: int = TWIN, first: bool = False) -> tuple[np.ndarray, list[int]]:
        """The flowers in pieces, numbered, and the numbers of the big ones.
        ``first``: from the first looks, so holes in them say nothing yet."""
        up = self.votes > 0.2
        # One look leaves a row or column out here and there, and squares between
        # the flowers, and those cut both fields beside us into pieces too small
        # to count: we set off for the nearer one, blue flower, not clover, and
        # from mushroom for clover (simulator). Later the holes are flowers used
        # up, and filling them joined cactus to the field next door (live).
        filled = ~_grow(~_grow(up, 1), 1)
        up = filled if first else up | filled & (np.abs(self.votes) <= 0.2)
        beds = ~_grow(~up, self.NECK // 2)
        n, lab, stats, _ = vision.cv2.connectedComponentsWithStats(beds.astype(np.uint8),
                                                                   connectivity=4)
        return lab, [i for i in range(1, n) if stats[i, vision.cv2.CC_STAT_AREA] >= least]

    def _nearest(self, lab: np.ndarray, big: list[int], reach: float = BESIDE) -> list[int]:
        """The pieces near where we landed, nearest first; others are farther
        off than the strip between two fields is wide."""
        off = {}
        for i in big:
            rows, cols = np.nonzero(lab == i)
            off[i] = ((rows - self.home[0]) ** 2 + (cols - self.home[1]) ** 2).min()
        return sorted((i for i in big if off[i] <= (reach / CELL) ** 2), key=off.get)

    def _settle(self, lab: np.ndarray, ours: int, big: list[int]) -> None:
        """``ours`` is our field, the rest of ``big`` isn't."""
        self.other = _grow(np.isin(lab, [i for i in big if i != ours]), self.NECK // 2)
        if lab[self.home] == ours:
            self.agreed += 1
            return
        self.agreed = self.stood = 0
        rows, cols = np.nonzero(lab == ours)
        i = int(np.argmin((rows - self.home[0]) ** 2 + (cols - self.home[1]) ** 2))
        self.home = int(rows[i]), int(cols[i])
        self._safe = self._field = None

    def _pick_colour(self, frame, xs, ys, flat, ok) -> None:
        """Of two fields near where we landed, ours is the one with flowers of
        its colour and none of the other, or if it's white, few of either, or
        if it's mixed, some of both. Beside mushroom we walked into clover, and
        beside strawberry into the white field (simulator)."""
        if vision.cv2 is None:
            return
        self._count_tints(frame, xs, ys, flat, ok)
        # Ours may be but a strip at the top of the picture yet, or a piece at
        # its side: beside clover we took blue flower, 10 studs nearer (simulator).
        lab, big = self._beds(self.TWIN // 4, first=True)
        near = self._nearest(lab, big)[:3]
        ours = [i for i in near if self._ours_by_colour(lab == i)]
        if not ours and near:
            near = self._nearest(lab, big, 2 * self.BESIDE)[:4]
            ours = [i for i in near if self._ours_by_colour(lab == i)]
        if not ours and self.colour == "white" and len(near) >= 2:
            # One corner of a white field can have more of a colour than the
            # whole: beside sunflower's (13% red) we took mushroom's (55%) for
            # it, being nearer, and went to and fro between them (simulator).
            tints = [self.tint[lab == i].sum(axis=0) for i in near]
            least, i = min((max(t[:2]) / max(t[2], 1e-6), i) for t, i in zip(tints, near))
            if least < 0.2 and all(max(t[:2]) > 2.5 * least * t[2]
                                   for t, j in zip(tints, near) if j != i):
                ours = [i]
        if len(near) >= 2 and len(ours) == 1:
            self._settle(lab, ours[0], near)

    def _count_tints(self, frame, xs, ys, flat, ok, step: int = 1) -> None:
        """Add the red, the blue and all flower pixels of a look to the squares, or
        every ``step``th each way: all of them take 23 ms."""
        size = int(xs[1] - xs[0])
        top, left = int(ys[0] - size / 2), int(xs[0] - size / 2)
        part = frame[top:top + size * len(ys):step, left:left + size * len(xs):step, :3].astype(np.float32)
        r, g, b, most, least = _planes(part)
        leaf = g > 1.15 * vision.cv2.max(r, b)
        light = float(np.median(g[leaf])) if leaf.any() else 140.0      # less by night
        red = (r > 1.8 * g) & (r > 1.8 * b) & (r > 0.7 * light)
        blue = (b > 1.35 * g) & (b > 1.6 * r) & (b > 0.7 * light)
        white = (least > 0.7 * most) & (most > min(140.0, 1.1 * light))
        for n, m in enumerate((red, blue, red | blue | white)):
            share = vision.cv2.resize(m.astype(np.float32), (len(xs), len(ys)),
                                      interpolation=vision.cv2.INTER_AREA)
            self.tint[..., n] += np.bincount(flat, weights=share[ok],
                                             minlength=SIZE * SIZE).reshape(SIZE, SIZE)

    def _third(self, bed: np.ndarray) -> bool:
        """Are these squares neither cactus nor pumpkin? Those have flowers of
        both colours or few of either; pine tree beside them has 30% blue
        and no red (live), strawberry red and no blue."""
        reds, blues, all_ = self.tint[bed].sum(axis=0)
        return max(reds, blues) >= 0.2 * all_ > 0 and min(reds, blues) < 0.1 * max(reds, blues)

    def _ours_by_colour(self, bed: np.ndarray) -> bool:
        """Do these squares have the flowers of our field?"""
        reds, blues, all_ = self.tint[bed].sum(axis=0)
        if self.colour == "white":
            # Live: 5% of either where white fields are; 14% and more by them.
            return max(reds, blues) < 0.12 * all_
        if self.colour == "mixed":
            # Clover, live: 15% red and 19% blue. Beside it blue flower has 1%
            # red, and mushroom 1% blue.
            return min(reds, blues) >= 0.03 * all_
        its, not_its = (reds, blues) if self.colour == "red" else (blues, reds)
        # Live, Dec 21-22: 8% and more of its own, 3% at most of the other.
        return its >= 0.06 * all_ and not_its < 0.04 * all_

    def _part_twin(self, lab: np.ndarray, big: list[int]) -> None:
        """Keep the flowers of the other kind out of our field."""
        ours = lab[self.home]
        if ours not in big:
            return
        mine = float(self.pale[lab == ours].mean())
        others = []
        for i in big:
            if i == ours:
                continue
            its = float(self.pale[lab == i].mean())
            low, high = (its, mine) if self.white else (mine, its)
            if low < 0.7 * high:
                others.append(i)
        self.other = _grow(np.isin(lab, others), self.NECK // 2)

    def restart(self, pose: tuple[float, float]) -> None:
        """Forget the ground: read the field round ``pose`` afresh."""
        self.votes[:] = 0.0
        self.plain[:] = 0.0
        self.dark[:] = 0.0
        self.pale[:] = 0.0
        self.tint[:] = 0.0
        self.other = self.under = None
        self.agreed = self.stood = 0
        self.home = self.cell(*pose)
        self.restarts += 1
        self._safe = self._field = None

    def edge_ahead(self, heading: tuple[int, int], reach: float,
                   since: tuple[float, float] = (0.0, 0.0)) -> float | None:
        """Studs from us to where the flowers end that way, in the last look
        itself, or None within ``reach``. This holds even when our position on
        the map is wrong. ``since`` is how far we've come since that look."""
        if self.view is None or not any(heading):
            return None
        ground, xs, ys, (h, w) = self.view[0], self.view[1], self.view[2], self.view[3][:2]
        v = vision.view()
        per_px = v["studs_per_pixel"] * 2560 / w
        n = math.hypot(*heading)
        ux, uz = heading[0] / n, heading[1] / n
        size = xs[1] - xs[0]
        bare = 0
        d = 3.0
        while d <= reach:
            plain = 0
            for side in (-CELL, 0.0, CELL):
                px = v["player"][0] * w + (since[0] + ux * d - uz * side) / per_px
                py = v["player"][1] * h - (since[1] + uz * d + ux * side) / per_px * v["vscale"]
                j, i = int((px - xs[0]) / size + 0.5), int((py - ys[0]) / size + 0.5)
                if 0 <= i < len(ys) and 0 <= j < len(xs):
                    plain += ground[i, j] < 0
            bare = bare + 1 if plain >= 2 else 0
            if bare == 2:
                return d - 2 * CELL     # the first bare square shows a little late
            d += CELL
        return None

    def block(self, x: float, z: float, keys, reach: float = 6.0,
              seconds: float = BLOCK_SECONDS) -> None:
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
                self.blocked[r, c] = max(self.blocked[r, c], self.now + seconds)
            d += CELL
        self._safe = None

    def avoid(self, x: float, z: float, reach: float, seconds: float) -> None:
        """Keep ``reach`` studs away from (x, z) for a while (a dangerous mob)."""
        i = (np.arange(SIZE) - HALF) * CELL
        near = (i[None, :] - x) ** 2 + (i[:, None] - z) ** 2 <= reach ** 2
        near &= self.blocked <= self.now        # walls stay blocked for as long as they were
        self.blocked[near] = self.now + seconds
        self._mob = near
        self._safe = None

    def keep_off(self, squares: int) -> None:
        """Stay this many squares inside the edge from now on."""
        if squares != self.margin:
            self.margin = squares
            self._safe = None

    def unavoid(self) -> None:
        """The mob has moved: only where it is now counts."""
        if self._mob is not None:
            self.blocked[self._mob] = 0.0
            self._mob = self._safe = None

    @property
    def avoiding(self) -> bool:
        """Whether part of the map is kept clear of a mob right now."""
        return self._mob is not None and bool((self.blocked[self._mob] > self.now).any())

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
            if self.other is not None:
                flowers &= ~self.other
            if self.under is not None:
                flowers[:self.under] = False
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
            field |= _dips(field, self.votes)
            if self.other is not None:
                field &= ~self.other
            if self.under is not None:
                field[:self.under] = False
            self._field = self._no_bigger(field)
        return self._field

    def _no_bigger(self, field: np.ndarray) -> np.ndarray:
        """``field``, or the part of it that suits our field best if it's
        bigger than ours can be: then another one's flowers are in it, like
        strawberry's below the top of cactus."""
        rows, cols = np.nonzero(field)
        if not len(rows):
            return field
        sides = [int(round(s / CELL)) + 1 for s in (self.long, self.short)]
        high, wide = np.ptp(rows) + 1, np.ptp(cols) + 1
        if min(high, wide) <= sides[1] and max(high, wide) <= sides[0]:
            return field
        # Flowers inside count for a box, plain ground inside against it, and
        # so do flowers just outside: a box half on ours and half on the next
        # field has the strip between them inside it.
        worth = np.where(field, 1.0, np.where(self.votes < -0.2, -1.5, 0.0))
        # ... and plain ground just outside is a good sign. Where a cactus hid
        # the strip on one side, the box slid that way to take in another row
        # of strawberry's, and we walked off the edge there (Dec 22).
        round_it = np.pad((self.votes < -0.2).astype(float), 2)
        total = np.pad(worth.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        plain = np.pad(round_it.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        r0, c0 = self.home
        best, box = -np.inf, None
        for a, b in {(sides[0], sides[1]), (sides[1], sides[0])}:
            top = np.arange(max(0, r0 - a + 1), min(r0, SIZE - a) + 1)
            left = np.arange(max(0, c0 - b + 1), min(c0, SIZE - b) + 1)
            if not len(top) or not len(left):
                continue
            t, q = top[:, None], left[None, :]
            inside = total[t + a, q + b] - total[t, q + b] - total[t + a, q] + total[t, q]
            inside = inside + (plain[t + a + 4, q + b + 4] - plain[t, q + b + 4]
                               - plain[t + a + 4, q] + plain[t, q]
                               - plain[t + a + 2, q + b + 2] + plain[t + 2, q + b + 2]
                               + plain[t + a + 2, q + 2] - plain[t + 2, q + 2])
            i, j = np.unravel_index(int(inside.argmax()), inside.shape)
            if inside[i, j] > best:
                best, box = float(inside[i, j]), (int(top[i]), int(left[j]), a, b)
        if box is None:
            return field
        r, c, a, b = box
        out = np.zeros_like(field)
        out[r:r + a, c:c + b] = field[r:r + a, c:c + b]
        return out

    def lies(self) -> tuple[float | None, float | None]:
        """The middle of our field, from its edges and its size, each way None
        if we haven't seen enough edge to say. Unlike ``middle`` it doesn't
        shift with how much of the field we have seen."""
        # By night nothing tells grass from flowers used up, but those were seen
        # as flowers first. Blue flower's middle was 18 studs off for the strip
        # of grass above it (simulator).
        grass = (self.dark >= self.DARK) & (self.votes < 1.0)
        ours, plain = self.field & ~grass, (self.votes < -0.2) | grass
        others = (self.votes > 0.2) & ~ours & ~grass    # ``field`` may have been cut short
        if self.other is not None:
            others &= ~self.other
        if self.under is not None:
            others[:self.under], plain[:self.under] = False, True
        if vision.cv2 is not None:
            # By night the outlines of the planks below mushroom pass for flowers,
            # and that row looked as good an edge as the field's own, 17 studs
            # farther up (simulator).
            _n, lab, stats, _ = vision.cv2.connectedComponentsWithStats(others.astype(np.uint8),
                                                                        connectivity=4)
            others &= stats[lab, vision.cv2.CC_STAT_AREA] >= self.PATCH
        b, a = (int(round(s / CELL)) for s in self.size)
        pad = min(a, b)                             # the field may lie partly off the map

        def boxes(squares: np.ndarray, a: int, b: int) -> np.ndarray:
            """The sum of every box of ``a`` rows and ``b`` columns."""
            total = np.pad(np.pad(squares, pad).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
            return total[a:, b:] - total[:-a, b:] - total[a:, :-b] + total[:-a, :-b]

        # What stands in a field hides its flowers, so plain ground inside
        # says less against a box than flowers do for it.
        inside = np.where(ours, 1.0, np.where(others, 0.5, np.where(plain, -self.PLAIN_IN, 0.0)))
        # An edge is where flowers end and plain ground begins, to a square.
        edges = []
        for axis, way in ((0, -1), (0, 1), (1, -1), (1, 1)):
            next_to = np.roll(plain, -way, axis) | np.roll(plain, -2 * way, axis)
            edge = (ours | others) & next_to
            edges.append((edge | np.roll(edge, 1, axis) | np.roll(edge, -1, axis)).astype(float))
        down, across = boxes(edges[0], 1, b), boxes(edges[2], a, 1)
        up, right = boxes(edges[1], 1, b), boxes(edges[3], a, 1)
        lines = (down[:-a + 1], up[a - 1:], across[:, :-b + 1], right[:, b - 1:])
        score = boxes(inside, a, b) + self.EDGE_WORTH * sum(lines)
        i, j = np.unravel_index(int(score.argmax()), score.shape)
        shown = [float(line[i, j]) / n for line, n in zip(lines, (b, b, a, a))]
        # A box farther off that suits as well: we can't say either.
        rows, cols = np.nonzero(score >= score[i, j] - self.AS_GOOD)
        sure = max(abs(rows - i)) <= 3, max(abs(cols - j)) <= 3
        x, z = self.centre(i - pad + (a - 1) / 2, j - pad + (b - 1) / 2)
        return (x if sure[1] and max(shown[2:]) >= self.EDGE_SEEN else None,
                z if sure[0] and max(shown[:2]) >= self.EDGE_SEEN else None)

    def _bounds(self) -> np.ndarray:
        """Our field's whole rectangle, by its real size, once its edges have
        shown where it lies (andrew, Dec 23): a hard limit, whatever hides the
        ground or passes for flowers past it. No limit yet on a side we can't tell.
        In 7,100 looks on all 17 fields it was known in 82%, and more than 4
        studs off in 5 (simulator); a square to spare allows for the rest."""
        i = (np.arange(SIZE) - HALF) * CELL
        wide, high = (np.ones(SIZE, bool) if at is None else np.abs(i - at) <= side / 2 + CELL
                      for at, side in zip(self.lies(), self.size))
        return high[:, None] & wide[None, :]

    def _start(self, flowers: np.ndarray) -> tuple[int, int]:
        """The saturator's square, or if we landed beside the field, the
        nearest one that's part of a real patch of flowers."""
        home = self.home
        if vision.cv2 is None:
            return home
        _n, lab, stats, _ = vision.cv2.connectedComponentsWithStats(flowers.astype(np.uint8),
                                                                    connectivity=4)
        if flowers[home] and stats[lab[home], vision.cv2.CC_STAT_AREA] >= self.PATCH:
            return home
        rows, cols = np.nonzero(flowers & (stats[lab, vision.cv2.CC_STAT_AREA] >= self.PATCH))
        far = (rows - home[0]) ** 2 + (cols - home[1]) ** 2
        # A mushroom hid pepper's nearest flowers from us, and we stood beside the
        # field all trip when 30 studs was as far as we looked (simulator). The
        # first two looks may be from too close by, and 50 studs then are only 10.
        reach = 50 if self.looks > 2 else 30
        if not len(far) or far.min() > (reach / CELL) ** 2:
            return home
        i = int(np.argmin(far))
        return int(rows[i]), int(cols[i])

    @property
    def safe(self) -> np.ndarray:
        """Squares to walk on: in the field, off its edge and off obstacles."""
        if self._safe is None:
            inside = ~_grow(~(self.field & self._bounds()), self.margin)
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

    def by_edge(self, x: float, z: float) -> bool:
        """Whether (x, z) is outside our field or right by its edge. What stands in it,
        and what stopped us there a moment ago, is no edge."""
        out = _joined(np.pad(~(self.field & self._bounds()), 1, constant_values=True), (0, 0))
        row, col = (i + 1 for i in self.cell(x, z))
        rows, cols = (slice(max(0, i - self.margin), i + self.margin + 1) for i in (row, col))
        return bool(out[rows, cols].any())

    def unseen(self, x: float, z: float) -> bool:
        """Whether (x, z) is well inside our field by the field's edges and size, but no
        look has shown the ground there. Tokens show beside the hotbar, where the ground
        isn't read, and passed for tokens off the field."""
        if self.votes[self.cell(x, z)] != 0.0:
            return False
        if self._middles[0] != self.looks:
            self._middles = self.looks, self.lies()
        return all(at is not None and abs(p - at) <= side / 2 - self.margin * CELL
                   for p, at, side in zip((x, z), self._middles[1], self.size))

    def nearest_flower(self, x: float, z: float) -> tuple[float, float]:
        """The nearest spot of our field, right up to its edge."""
        rows, cols = np.nonzero(self.field)
        if not len(rows) or self.on_field(x, z):
            return x, z
        i = np.argmin(((cols - HALF) * CELL - x) ** 2 + ((rows - HALF) * CELL - z) ** 2)
        return self.centre(rows[i], cols[i])

    def nearest_safe(self, x: float, z: float) -> tuple[float, float]:
        if self.is_safe(x, z):
            return x, z
        rows, cols = np.nonzero(self.safe)
        if not len(rows):
            return 0.0, 0.0
        i = np.argmin(((cols - HALF) * CELL - x) ** 2 + ((rows - HALF) * CELL - z) ** 2)
        return self.centre(rows[i], cols[i])

    # --------------------------------------------------------------- routes
    def clear(self, a, b) -> bool:
        n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / (CELL * 0.75)))
        return all(self.is_safe(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)
                   for i in range(1, n + 1))

    def route(self, a: tuple[float, float], b: tuple[float, float],
              going: tuple[int, int] = (0, 0)) -> list[tuple[float, float]] | None:
        """Corners to walk through from ``a`` to ``b``, or None if there's no safe way.

        Each part runs along one of the eight ways the keys walk. Usually
        that's one diagonal and one straight part, whichever order is clear;
        if both are, the one that carries on the way we're ``going``.
        """
        dx, dz = b[0] - a[0], b[1] - a[1]
        diag = min(abs(dx), abs(dz))
        ux, uz = math.copysign(diag, dx), math.copysign(diag, dz)
        start = a if self.is_safe(*a) else self.nearest_safe(*a)
        corners = [(a[0] + ux, a[1] + uz), (b[0] - ux, b[1] - uz)]
        if any(going):
            corners.sort(key=lambda c: -((c[0] - a[0]) * going[0] + (c[1] - a[1]) * going[1])
                         / max(1e-6, math.hypot(c[0] - a[0], c[1] - a[1])))
        for corner in corners:
            if start is a and self.clear(a, corner) and self.clear(corner, b):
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
