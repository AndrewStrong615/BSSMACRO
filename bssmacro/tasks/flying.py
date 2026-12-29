"""Things that are only there for a moment: lobs, blooms and their petals.

**Lobs** (new with Beesmas 2026). An ability, mostly from a hive combo, throws
a second token through the air. It counts only if we touch it before it comes
to rest, after two bounces. The token finder sees it like any other token, but
in another place at every look. Until now that made it a new token each time,
seen once and never gone for.

**Petals** of a popped bloom fly out in a ring and are gone at the ground, see
core/blooms.py.

Both are followed from look to look here, and met where they will be by the
time we get there. How high one is shows only in a petal's size, so a thing
high up seems farther from the middle of the picture than it is. That error is
gone by the time we're under it, and we aim anew at every look.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

from .choose import beside, walk

Point = tuple[float, float]
CAMERA = 62.0           # studs from the camera down to the ground


@dataclass(eq=False)
class Flyer:
    """Something in the air (studs, as the tokens' places)."""

    x: float
    z: float
    kind: str               # "lob" or "petal"
    first: float
    last: float
    vx: float = 0.0         # studs a second
    vz: float = 0.0
    hits: int = 1
    misses: int = 0
    high: float = 0.0       # studs above the ground, as far as we can tell
    sure: bool = False      # worth going for
    under: float = -math.inf        # when we were last right beneath it
    meet: Point = (0.0, 0.0)        # where we'll get it
    ready: float = 0.0              # ... and in how many seconds at the earliest
    conf: float = 1.0
    tries: int = 0
    entry: None = None
    hue: int | None = None  # a petal's
    seen: deque = field(default_factory=lambda: deque(maxlen=5))    # (when, x, z)
    lines: deque = field(default_factory=lambda: deque(maxlen=8))   # what ``landing`` goes by

    def at(self, when: float) -> Point:
        t = max(0.0, when - self.last)
        return self.x + self.vx * t, self.z + self.vz * t

    @property
    def speed(self) -> float:
        return math.hypot(self.vx, self.vz)


def straight(points: list[tuple[float, float, float]]) -> tuple[Point, Point, float]:
    """The even motion that fits (when, x, z) best: where it is at the last of
    them, its speed each way, and how many studs the worst one is off it."""
    n, end = len(points), points[-1][0]
    ts = [p[0] - end for p in points]
    mt = sum(ts) / n
    spread = sum((t - mt) ** 2 for t in ts)
    fits = []
    for k in (1, 2):
        mean = sum(p[k] for p in points) / n
        v = sum((t - mt) * (p[k] - mean) for t, p in zip(ts, points)) / spread if spread > 1e-9 else 0.0
        fits.append((mean - v * mt, v))
    (x, vx), (z, vz) = fits
    off = max(math.hypot(x + vx * t - p[1], z + vz * t - p[2]) for t, p in zip(ts, points))
    return (x, z), (vx, vz), off


class Air:
    """Follows what flies, from look to look."""

    TOUCH = 2.5         # studs from us that will do
    LOW = 8.0           # studs above the ground from which we touch it
    FALLS = 15.0        # studs a second a petal comes down (a guess: they last 2.5 to 3 s)
    LOOKS = 3           # looks on one line that make a flight
    PROOF = 4           # ... and one worth going for, if its token isn't plainly an ability's, which is what
                        # throws lobs. Films from before there were any (Dec 22-23) gave 8.7 false ones a
                        # minute with three looks and 3.9 with four, nearly all of these kinds:
    VAGUE = frozenset(("generic", "honey", "treat"))
    FAR = 3.0           # studs it must have come in them: a token's place is half a stud off
    OFF = 1.8           # studs each may be off that line
    STILL = 1.4         # studs within which two looks show the same thing lying there
    FASTEST = 45.0      # studs a second
    SLOWEST = 6.0
    GAP = 0.9           # seconds between two looks that may still belong together
    LIVES = {"lob": 5.0, "petal": 3.4}     # seconds after which it's surely gone
    THROWN = 1.0        # seconds after we take a token that its lob may still be new
    NEAR = 2.0          # studs its line may miss that token's place by
    STOOD = 3.0, 20.0   # studs round what's still there after a petal's time, and seconds nothing there is one
    UP = 1.5, 25.0      # seconds after which a petal is no longer this many studs up
    FLUNG = 0.4         # seconds in which a petal flies out
    DRIFTS = 4.0        # studs a petal may be off the line of sight to where we took it to be
    CAUGHT = 0.7        # gone from sight this soon after we were beneath it: we got it

    def __init__(self) -> None:
        self.flyers: list[Flyer] = []
        self.looks: deque = deque(maxlen=5)     # (when, places of loose tokens, their kinds)
        self.seen = {"lob": 0, "petal": 0}      # flights this trip
        self.caught = {"lob": 0, "petal": 0}
        self.stood: list[tuple[float, float, float]] = []       # (x, z, when) of what passed for a petal

    # ------------------------------------------------------------- lobs
    def tokens(self, found: list[tuple], lying: list, when: float, in_view, taken=()) -> list[tuple]:
        """Take the lobs out of ``found``, the (x, z, token) of a look: what's
        left lies on the ground. ``lying``: the tokens known to. ``taken``:
        (x, z, when) of those we picked up, which is where lobs come from."""
        shift = self._shift(found, lying)
        loose, rest, lobs = [], [], [f for f in self.flyers if f.kind == "lob"]
        for x, z, tok in found:
            mine = self._nearest(lobs, x, z, when)
            if mine is not None:
                lobs.remove(mine)
                self._move(mine, x, z, when)
                self._prove(mine)
            else:
                rest.append((x, z, tok))
                # One we know to lie there doesn't fly.
                if not any(s.hits >= 3 and math.hypot(s.x + shift[0] - x, s.z + shift[1] - z) < 1.5 for s in lying):
                    loose.append((x - shift[0], z - shift[1], tok))
        self._missed(lobs, when, in_view)
        # What another look had in the same place lies there too, known or not.
        # Without this, three times as many lying tokens passed for lobs as
        # there were lobs (simulator).
        still = [s for _t, spots, _k in self.looks for s in spots]
        now = [(x, z) for x, z, _t in loose]
        self.looks.append((when, now, [tok.kind for _x, _z, tok in loose]))
        loose = [(x, z, tok) for x, z, tok in loose if all(math.dist(s, (x, z)) > self.STILL for s in still)]
        for x, z, tok in loose:
            line = self._line(x, z, tok.kind, when, [(t, tx, tz) for tx, tz, t in taken])
            if line is None:
                continue
            (px, pz), (vx, vz), _off = straight(line)
            lob = Flyer(px, pz, "lob", line[0][0], when, vx, vz, hits=len(line))
            lob.seen.extend(line)
            self._prove(lob, tok.kind not in self.VAGUE)
            self.flyers.append(lob)
            rest = [r for r in rest if r[2] is not tok]
        return rest

    def _prove(self, lob: Flyer, plain: bool = False) -> None:
        """Until it's sure, a lob is no token any more, but we don't go for it either."""
        if not lob.sure and (plain or lob.hits >= self.PROOF):
            lob.sure = True
            self.seen["lob"] += 1

    @staticmethod
    def _shift(found, lying) -> Point:
        """How far the whole look is off: a wrong place of ours moves every
        token at once, and none of them flies."""
        off = []
        for s in lying:
            if s.hits >= 2:
                x, z, _t = min(found, key=lambda f: math.hypot(f[0] - s.x, f[1] - s.z), default=(math.inf, 0, 0))
                if math.hypot(x - s.x, z - s.z) < 4.0:
                    off.append((x - s.x, z - s.z))
        if len(off) < 3:
            return 0.0, 0.0
        return tuple(sorted(o[k] for o in off)[len(off) // 2] for k in (0, 1))

    def _line(self, x: float, z: float, kind: str, when: float, taken: list) -> list | None:
        """The looks before that show something of this ``kind`` flying on a
        line to (x, z). One look will do if the line comes from a token we took."""
        best, least = None, self.OFF
        every = [(t, s) for t, spots, _k in self.looks for s in spots]
        before = [(t, [s for s, k in zip(spots, kinds) if k == kind and not any(
            u != t and math.dist(s, o) <= self.STILL for u, o in every)])
            for t, spots, kinds in self.looks if t < when]
        for i in range(len(before) - 1, -1, -1):
            t1, spots = before[i]
            if when - t1 > self.GAP:
                break
            for p in spots:
                v = math.dist(p, (x, z)) / (when - t1)
                if not self.SLOWEST <= v <= self.FASTEST:
                    continue
                for t0, *q in taken:
                    if 0.0 < t1 - t0 and when - t0 <= self.THROWN and math.dist(q, p) >= self.STILL:
                        line = [(t0, *q), (t1, *p), (when, x, z)]
                        _at, way, off = straight(line)
                        if off < min(least, self.NEAR) and math.dist(q, (x, z)) >= self.FAR \
                                and math.hypot(*way) <= self.FASTEST:
                            best, least = line, off
                for t0, older in before[max(0, i - 2):i]:
                    if t1 - t0 > self.GAP:
                        continue
                    for q in older:
                        line = [(t0, *q), (t1, *p), (when, x, z)]
                        _at, way, off = straight(line)
                        if off < least and math.dist(q, (x, z)) >= self.FAR \
                                and self.SLOWEST <= math.hypot(*way) <= self.FASTEST:
                            best, least = line, off
        return best

    # ----------------------------------------------------------- petals
    def petals(self, found: list[tuple], when: float, in_view) -> None:
        """``found``: (x, z, length, plain[, hue]) of a look. A petal that isn't
        ``plain`` to tell, a white one, must be seen to fly first."""
        known = [f for f in self.flyers if f.kind == "petal"]
        self.stood = [s for s in self.stood if when - s[2] < self.STOOD[1]]
        for x, z, length, plain, *hue in found:
            if any(math.dist(s[:2], (x, z)) <= self.STOOD[0] for s in self.stood):
                continue
            mine = self._nearest(known, x, z, when)
            if mine is None:
                mine = Flyer(x, z, "petal", when, when, hue=hue[0] if hue else None)
                mine.seen.append((when, x, z))
                self.flyers.append(mine)
            else:
                known.remove(mine)
                self._move(mine, x, z, when)
            if when - mine.first > self.UP[0] and height(length) > self.UP[1]:
                self.stood.append((x, z, when))         # still that high: a balloon
                self.flyers.remove(mine)
                continue
            # It turns as it flies: edge on to us it looks shorter, never longer.
            mine.high = max(mine.high - self.FALLS * (when - mine.last), height(length))
            fit = straight(list(mine.seen)) if mine.hits >= self.LOOKS else None
            sure = mine.sure or mine.hits >= 2 and plain or \
                fit is not None and fit[2] < 2 * self.OFF and mine.speed >= self.SLOWEST
            self.seen["petal"] += sure and not mine.sure
            mine.sure = sure
        self._missed(known, when, in_view)

    def falling(self, found: list[tuple], when: float, in_view, eye: Point, bloom: tuple) -> None:
        """The same for the petals of a ``bloom`` (when, x, z) that just popped, when we do
        nothing but catch them: ``x`` and ``z`` are where each one comes down. ``eye``: what
        lies right below the camera."""
        popped, *middle = bloom
        known = [f for f in self.flyers if f.kind == "petal"]
        for x, z, length, _plain, *hue in found:
            line = eye, (x, z), height(length)

            def off(f: Flyer, line=line) -> float:
                (ex, ez), (fx, fz), _up = line
                k = 1 - HIGHEST / CAMERA
                return beside((f.x, f.z), (ex + (fx - ex) * k, ez + (fz - ez) * k), (fx, fz))

            mine = min(known, key=off, default=None)
            if mine is None or off(mine) > (self.DRIFTS if mine.hits > 1 else 2 * self.DRIFTS):
                mine = Flyer(x, z, "petal", when, when, hue=hue[0] if hue else None)
                self.flyers.append(mine)
            else:
                known.remove(mine)
                mine.hits, mine.misses, mine.last = mine.hits + 1, 0, when
            if when - popped < self.FLUNG:
                mine.lines.clear()      # still on its way out, so those lines don't cross
            mine.lines.append(line)
            mine.x, mine.z, mine.high = landing(mine.lines, tuple(middle), when - popped)
            sure = RING[0] - 2.5 * RING[1] <= math.dist((mine.x, mine.z), middle) <= RING[0] + 2.5 * RING[1]
            self.seen["petal"] += sure and not mine.sure
            mine.sure = sure
        self._missed(known, when, in_view)

    # ------------------------------------------------------------- both
    def _nearest(self, flyers: list[Flyer], x: float, z: float, when: float) -> Flyer | None:
        def reach(f: Flyer) -> float:
            t = when - f.last
            return 1.5 + (12.0 if f.hits >= self.LOOKS else self.FASTEST) * min(t, self.GAP)

        near = min(flyers, key=lambda f: math.dist(f.at(when), (x, z)), default=None)
        return near if near is not None and math.dist(near.at(when), (x, z)) <= reach(near) else None

    @staticmethod
    def _move(f: Flyer, x: float, z: float, when: float) -> None:
        if when <= f.last:
            return
        f.seen.append((when, x, z))
        (f.x, f.z), (f.vx, f.vz), _off = straight(list(f.seen))
        f.last, f.hits, f.misses = when, f.hits + 1, 0

    @staticmethod
    def _missed(flyers: list[Flyer], when: float, in_view) -> None:
        for f in flyers:
            f.misses += in_view(*f.at(when))

    def step(self, was: Point, here: Point, now: float) -> list[Flyer]:
        """We walked from ``was`` to ``here``. What we caught."""
        got, stay = [], []
        for f in self.flyers:
            # Live, Dec 28: 1593 petals "seen" from 143 blooms, which throw 3 to 6 each. Balloons
            # and the like were taken for new ones again and again.
            if f.kind == "petal" and f.misses < 3 and f.last - f.first > self.LIVES[f.kind] - 0.3:
                self.stood.append((f.x, f.z, now))
                continue
            if f.sure and beside(f.at(now), was, here) <= self.TOUCH and self.height(f, now) <= self.LOW:
                f.under = now
            if f.misses < 3 and now - f.last < self.GAP and now - f.first < self.LIVES[f.kind]:
                stay.append(f)
            elif f.sure and f.last - f.under < self.CAUGHT:
                got.append(f)
                self.caught[f.kind] += 1
        self.flyers = stay
        return got

    def height(self, f: Flyer, when: float) -> float:
        return max(0.0, f.high - self.FALLS * max(0.0, when - f.last))

    def reachable(self, here: Point, speed: float, now: float, safe) -> list[tuple[Flyer, float]]:
        """What we can still get, and how many seconds that takes. ``safe(x, z)``:
        where to stand for something at (x, z), or None. Each one's ``meet`` is set."""
        out = []
        for f in self.flyers:
            left = f.first + self.LIVES[f.kind] - now
            t = 0.1
            while f.sure and t < left:
                spot = safe(*f.at(now + t)) if self.height(f, now + t) <= self.LOW else None
                if spot is not None and walk(here, spot) - self.TOUCH / 2 <= speed * t:
                    f.meet, f.ready = spot, t
                    out.append((f, left))
                    break
                t += 0.1
        return out


def blooms_last() -> float:
    from ..core.blooms import LASTS
    return LASTS


def height(length: float) -> float:
    """Studs above the ground of a petal that looks ``length`` pixels long."""
    from ..core.blooms import LENGTH
    return CAMERA * max(0.0, 1.0 - LENGTH / max(length, 1.0))


HIGHEST = 26.0          # studs up that a petal flies
RING = 16.0, 5.0        # studs from its bloom that a petal comes down, and give or take


def landing(lines, bloom: Point | None, age: float = 0.0) -> tuple[float, float, float]:
    """Where a petal comes down, and how high it is now, from ``lines`` of sight:
    (what's below the camera, where it seems to be on the ground, least height).

    It hangs somewhere over the last line, so that's where we look, for the
    spot nearest to the other lines too. ``bloom``: where it came from.
    ``age``: seconds since we first saw it, by which it must have come down some."""
    (ex, ez), (x, z), _low = lines[-1]
    best = math.inf, x, z, 0.0
    most = HIGHEST * min(1.0, max(0.0, 1 - (age - 0.8) / (Garden.LAP - 0.8)))
    for up in range(0, int(most) + 1, 2):
        k = 1 - up / CAMERA
        px, pz = ex + (x - ex) * k, ez + (z - ez) * k
        # Its size gives the least height only: it looks shorter as it turns.
        cost = (max(0.0, lines[-1][2] - up) / 5.0) ** 2
        if bloom is not None:
            cost += ((math.dist((px, pz), bloom) - RING[0]) / RING[1]) ** 2
        for (ax, az), (bx, bz), _up in list(lines)[:-1]:
            c = 1 - HIGHEST / CAMERA
            cost += beside((px, pz), (ax + (bx - ax) * c, az + (bz - az) * c), (bx, bz)) ** 2
        best = min(best, (cost, px, pz, float(up)))
    return best[1:]


@dataclass(eq=False)
class Flower:
    """A bloom we know of."""

    x: float
    z: float
    until: float                    # when it wilts
    last: float                     # when we last saw it
    filled: float = 0.0
    hues: tuple = ()
    leaves: tuple = ()              # (hue, share of the way round) of each, as core/blooms.py saw them
    sign: bool = False              # whether we ever read its sign; else it may be a look-alike
    misses: int = 0
    by: float = -math.inf           # when we were last beside it
    came: float | None = None       # when we first got there to pop it
    corner: int = 0
    kind: str = "bloom"
    conf: float = 1.0
    tries: int = 0
    entry: None = None
    hits: int = 2                   # looks that had it; one without its sign counts from the second
    meet: Point = (0.0, 0.0)
    ready: float = 0.0


def _turn(a: float) -> float:
    """The same angle from -pi to pi."""
    return (a + math.pi) % math.tau - math.pi


@dataclass(eq=False)
class Round:
    """The circle we walk round a bloom that popped, whatever else there is."""

    when: float             # it popped
    x: float
    z: float
    way: int = 0            # 1 or -1: which way round; 0 before we know
    to: object = None       # what we're bound for: a petal, or a corner of the circle
    at: float = 0.0         # which way from the bloom that is, in radians
    swept: float = 0.0      # how far round we've come
    spot: Point | None = None   # where to walk for it,
    been: bool = False          # ... and whether we've been there


class Garden:
    """The blooms standing in the field, and where the last ones popped."""

    SAME = 6.0          # studs apart that still count as the same one
    BESIDE = 8.0        # studs from it that our pollen counts for it
    ROUND = 4.5         # studs from its middle to walk about there
    DWELL = 3.0         # seconds to spend on one; it wants less than we gather in one, mostly
    FOR_QUEST = 20.0    # ... while a quest wants its petals: until it pops
    UNREAD = 8.0        # ... at most, on one whose sign we never read
    FLY = 4.0           # seconds after it popped to look for petals
    THROW = 40.0        # studs from it that they come down in
    SOON = 1.0          # seconds it must still have when we get there
    MAYBE = 8.0         # seconds one may still have whose clock we couldn't read
    STILL = 3.0         # ... and has at least, whenever we see it again
    HIDDEN = 4          # looks one can be covered up for: nobody pops it while we're away
    TAKES = 3.0         # seconds it takes to pop one and get its petals, about: how far the next may be
    STAND = 5.0         # studs from its middle to stand still at,
    PATIENT = 4.0       # ... for so many seconds; then round it, as the flowers there may be bare
    AGAIN = 1.5         # seconds a bloom has had at least if it was there before: no new one
    AWAY = 6.0          # studs from it that its petals are at once: nearer are its own leaves
    LAP = 2.7           # seconds after it popped that its petals are gone (four pops on film: 2 to 3)
    LAST = 3.2          # ... at most, as long as we still see them
    OUT = 14.0          # studs from it to walk where no petal is in sight (as Fuzzy Macro's BloomsAI does)
    CORNERS = 8         # ... and corners of that round: each side of it is one heading
    IN, FAR = 8.0, 24.0         # studs from it that a petal may lie to go by it on the way round
    MOST = 4.5          # seconds after it popped to end the round by, full or not

    def __init__(self) -> None:
        self.flowers: list[Flower] = []
        self.popped: list[tuple[float, float, float, tuple]] = []       # (when, x, z, hues)
        self.seen = self.pops = 0
        self.dwell = self.DWELL
        self.one: Flower | None = None      # the one we stick to, while a quest wants petals
        self.covered: list[Flower] = []     # those of ``popped``, should they turn up again
        self.round: Round | None = None     # the one we're on
        self.rounded = -math.inf            # when the last bloom popped that we went round

    def look(self, found: list[tuple], when: float, in_view) -> None:
        """``found``: (x, z, seconds left, filled, hues[, leaves]) of each bloom
        in a look. Seconds left are None if only its flower was seen."""
        gone = list(self.flowers)
        for x, z, seconds, filled, hues, *leaves in found:
            leaves = leaves[0] if leaves else ()
            near = min(gone, key=lambda f: math.hypot(f.x - x, f.z - z), default=None)
            if near is None or math.hypot(near.x - x, near.z - z) > self.SAME:
                near = self._not_popped(x, z, seconds, when)
                if near is not None:
                    gone.append(near)
            if near is not None and math.hypot(near.x - x, near.z - z) <= self.SAME:
                gone.remove(near)
                near.x, near.z, near.last, near.misses = x, z, when, 0
                near.until = max(near.until, when + (self.STILL if seconds is None else seconds))
                near.filled = near.filled if seconds is None else filled
                near.hits += 1
                near.sign |= seconds is not None
                self.seen += near.hits == 2
                # Half of it may be covered up in this look.
                if not near.leaves or sum(s for _h, s in leaves) >= sum(s for _h, s in near.leaves):
                    near.hues, near.leaves = hues or near.hues, leaves
            else:
                sign = seconds is not None
                self.flowers.append(Flower(x, z, when + (seconds if sign else self.MAYBE), when, filled, hues, leaves,
                                           sign, hits=2 if sign else 1))
                self.seen += sign
        for f in gone:
            f.misses += in_view(f.x, f.z)
            if f.misses >= (2 if f.hits < 2 or f.last - f.by < 3.0 else self.HIDDEN):
                self._gone(f, when)
        self.flowers = [f for f in self.flowers if when < f.until]
        self.popped = [p for p in self.popped if when - p[0] < self.FLY]

    def _gone(self, f: Flower, when: float) -> None:
        self.flowers.remove(f)
        # Its time wasn't up, and we were at it: it popped.
        if f.hits >= 2 and when < f.until - self.SOON and f.last - f.by < 3.0:
            self.popped.append((f.last, f.x, f.z, f.hues))
            self.covered = [c for c in self.covered if when - c.last < self.FLY] + [f]
            self.pops += 1

    def _not_popped(self, x: float, z: float, seconds: float | None, when: float) -> Flower | None:
        """The bloom at (x, z) we took for popped, if it's still there: a balloon or bees covered it."""
        for f in self.covered:
            if math.dist((f.x, f.z), (x, z)) <= self.SAME and when - f.last < self.FLY \
                    and (seconds is None or seconds < blooms_last() - self.AGAIN):
                self.covered.remove(f)
                self.popped = [p for p in self.popped if p[:3] != (f.last, f.x, f.z)]
                self.pops -= 1
                self.flowers.append(f)
                return f
        return None

    def burst(self, petals: list[Flyer], when: float) -> None:
        """One look without it will do if there are petals flying now: a second one costs
        a fifth of the time they fly."""
        for f in [f for f in self.flowers if f.misses and f.last - f.by < 1.0]:
            if sum(p.first >= f.last and self.AWAY <= math.dist((p.x, p.z), (f.x, f.z)) <= self.THROW
                   for p in petals) >= 2:
                self._gone(f, when)

    # ------------------------------------------- one at a time, for a quest
    def pick(self, here: Point, speed: float, now: float, safe, worth) -> Flower | None:
        """The bloom to be at: the one we're at until it pops or wilts, then the one that
        brings most for the time it takes. ``worth(flower)``: 0 for one that doesn't count."""
        ways = [f for f, _left in self.reachable(here, speed, now, safe) if worth(f) > 0]
        if self.one not in ways:
            self.one = max(ways, key=lambda f: worth(f) / (walk(here, f.meet) / max(speed, 1.0) + self.TAKES),
                           default=None)
        return self.one

    def circle(self, here: Point, now: float, speed: float, petals: list[Flyer], ready, safe, counts) -> list[Point]:
        """The rest of the way round the bloom that popped, by where its petals come down;
        empty if there's none, or it's done. Once begun we go on all the way, one way round
        (andrew, Dec 29: "once it breaks a bloom it fully commits for a brief time and makes
        the full circle"). Planning anew at every look turned us back 2.3 times in the 3 s
        after a pop in Clover, and 8 of 134 rounds were whole (live, Dec 29).
        ``ready(petal)``: seconds until it's low enough to touch. ``safe(x, z)``: where to
        stand for (x, z), or None. ``counts(hues)``: whether a quest counts such a bloom."""
        r = self.round
        if r is not None and (now - r.when > self.MOST
                              or r.swept >= math.tau and (now - r.when > self.LAST
                                                          or not self._thrown(petals, r.when, r.x, r.z))
                              or now - r.when < self.FLY - 0.5 and all(p[0] != r.when for p in self.popped)):
            r = self.round = None
        if r is None:
            for when, x, z, hues in reversed(self.popped):
                # Of 37 in Clover whose colours we couldn't read hardly one gave a petal that
                # counts (live, Dec 29): only if we see one.
                if when > self.rounded and now - when < self.LAP - self.SOON and counts(hues) \
                        and (hues or self._thrown(petals, when, x, z)):
                    r = self.round = Round(when, x, z)
                    self.rounded = when
                    break
            else:
                return []
        stops = []
        for f in self._thrown(petals, r.when, r.x, r.z):
            stops.append((f, f.x, f.z))
        side = math.tau / self.CORNERS
        for k in range(self.CORNERS):
            a = side * (k + 0.5)
            if all(abs(_turn(math.atan2(z - r.z, x - r.x) - a)) > side / 2 for _f, x, z in stops):
                stops.append((k, r.x + self.OUT * math.cos(a), r.z + self.OUT * math.sin(a)))
        spots = {}
        for to, x, z in stops:
            spot = safe(x, z)
            if spot is not None:
                spots[to] = spot, math.atan2(z - r.z, x - r.x)
        if not spots:
            self.round = None
            return []
        if not r.way:
            r.to, r.way = self._begin(r, here, now, speed, spots, ready)
            r.at = spots[r.to][1]
        elif r.to not in spots:         # caught, or a petal has taken the place of that corner
            self._next(r, spots)
        else:
            r.at = spots[r.to][1]
        r.spot = spots[r.to][0]
        for _ in spots:
            self.walked(here)
            if not r.been:
                break
            self._next(r, spots)
        order = sorted((k for k in spots if k != r.to), key=lambda k: (r.way * (spots[k][1] - r.at)) % math.tau)
        return [spots[k][0] for k in [r.to, *order]]

    def _thrown(self, petals: list[Flyer], when: float, x: float, z: float) -> list[Flyer]:
        """Those of a bloom that popped: what was there before is a balloon."""
        return [p for p in petals if p.first >= when and self.IN <= math.dist((p.x, p.z), (x, z)) <= self.FAR]

    def _begin(self, r: Round, here: Point, now: float, speed: float, spots: dict, ready) -> tuple:
        """Where to begin and which way round, for as many petals as we can: they come down
        in the last second or so, and what we pass before is still too high."""
        ways = {}
        for way in (1, -1):
            ring = sorted(spots, key=lambda k: way * spots[k][1])
            for i, first in enumerate(ring):
                t, at, got = now, here, set()
                for k in (ring[i:] + ring[:i]) * 2:
                    t += walk(at, spots[k][0]) / max(speed, 1.0)
                    at = spots[k][0]
                    if t - r.when > self.LAST:
                        break
                    if isinstance(k, Flyer) and t >= now + ready(k):
                        got.add(k)
                ways[first, way] = len(got) - walk(here, spots[first][0]) / 100.0
        return max(ways, key=ways.get)

    @staticmethod
    def _next(r: Round, spots: dict) -> None:
        """On to the next stop round the way we go."""
        ahead = {k: (r.way * (at - r.at)) % math.tau for k, (_spot, at) in spots.items() if k != r.to}
        if ahead:
            to = min(ahead, key=ahead.get)
            r.swept += ahead[to]
            r.to, r.at = to, spots[to][1]
        else:
            r.swept += math.tau
        r.spot, r.been = spots[r.to][0], False

    def walked(self, here: Point) -> None:
        """At every step: a look comes some 10 studs apart, and going by those we turned back."""
        r = self.round
        if r is None or r.spot is None or r.been:
            return
        past = r.way * _turn(math.atan2(here[1] - r.z, here[0] - r.x) - r.at)
        off = math.dist(here, r.spot)
        r.been = off <= 3.0 or off < 12.0 and math.dist(here, (r.x, r.z)) > 6.0 and 0.0 < past < math.pi / 2

    def step(self, here: Point, now: float) -> None:
        for f in self.flowers:
            if math.dist(here, (f.x, f.z)) <= self.BESIDE:
                f.by = now
                if f.came is None:
                    f.came = now
                if now - f.came > (self.dwell if f.sign else min(self.dwell, self.UNREAD)):
                    f.tries = 3
            if math.dist(here, f.meet) < 2.0:
                f.corner += 1

    def hues(self) -> tuple:
        """Colours of the petals that may be flying now or in a moment."""
        out = [h for f in self.flowers if f.last - f.by < 1.0 for h in f.hues]
        out += [h for p in self.popped for h in p[3]]
        return tuple(dict.fromkeys(out))

    def throwing(self) -> bool:
        """May petals be flying now or in a moment?"""
        return bool(self.popped) or any(f.last - f.by < 1.0 for f in self.flowers)

    def threw(self, x: float, z: float) -> bool:
        """May a petal at (x, z) be one of ours? Not the leaves of a flower that stands."""
        if any(math.hypot(f.x - x, f.z - z) < 4.5 and not f.misses for f in self.flowers):
            return False
        places = [(f.x, f.z) for f in self.flowers if f.last - f.by < 1.0] + [p[1:3] for p in self.popped]
        return any(math.dist(p, (x, z)) <= self.THROW for p in places)

    def reachable(self, here: Point, speed: float, now: float, safe) -> list[tuple[Flower, float]]:
        """The blooms worth a walk, and how many seconds they have left."""
        out = []
        for f in self.flowers:
            left = f.until - self.SOON - now
            spot = safe(f.x, f.z)
            if f.hits < 2 or f.tries >= 3 or spot is None or walk(here, spot) > speed * left:
                continue
            f.meet = spot
            if math.dist(here, (f.x, f.z)) <= self.BESIDE:
                # Round it, not on it: standing still picks up no tokens.
                a = math.pi * (f.corner + 0.5) / 2
                f.meet = safe(f.x + self.ROUND * math.cos(a), f.z + self.ROUND * math.sin(a)) or spot
            out.append((f, left))
        return out
