"""Things that are only there for a moment: lobs, blooms and their petals.

**Lobs** (new with Beesmas 2026). An ability, mostly from a hive combo, throws
a second token through the air. It counts only if we touch it before it comes
to rest, after two bounces. The token finder sees it like any other token, but
in another place at every look. Until now that made it a new token each time,
seen once and never gone for.

**Petals** of a popped bloom burst out in a ring and then come down nearly on
the spot, see core/blooms.py. High up, one seems farther from the camera than it
is: we ran after the way they seemed to come in, and caught 84 petals of 135
blooms (live, Dec 26). But it does come down on the line from what's below the
camera through where we see it, and those lines cross as we walk (``landing``).

Lobs are followed from look to look, and met where they will be by the time we
get there. For petals we walk one lap round the bloom, from where one comes down
to where the next one does (``Garden.lap``).
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

from .choose import Tours, beside, walk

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
    plain: bool = False     # a petal of a colour that little else has
    under: float = -math.inf        # when we were last right beneath it
    meet: Point = (0.0, 0.0)        # where we'll get it
    ready: float = 0.0              # ... and in how many seconds at the earliest
    conf: float = 1.0
    tries: int = 0
    entry: None = None
    seen: deque = field(default_factory=lambda: deque(maxlen=5))    # (when, x, z)
    lines: deque = field(default_factory=lambda: deque(maxlen=8))   # (eye, (x, z), least height) of a petal's looks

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
    FAR = 3.0           # studs it must have come in them: a token's place is half a stud off
    OFF = 1.8           # studs each may be off that line
    STILL = 1.4         # studs within which two looks show the same thing lying there
    FASTEST = 45.0      # studs a second
    SLOWEST = 6.0
    GAP = 0.9           # seconds between two looks that may still belong together
    LIVES = {"lob": 5.0, "petal": 5.0}     # seconds after which it's surely gone
    THROWN = 1.0        # seconds after we take a token that its lob may still be new
    NEAR = 2.0          # studs its line may miss that token's place by
    FLUNG = 0.4         # seconds in which a petal flies out
    DRIFTS = 4.0        # studs a petal may be off the line of sight to where we took it to be
    CAUGHT = 0.7        # gone from sight this soon after we were beneath it: we got it

    def __init__(self) -> None:
        self.flyers: list[Flyer] = []
        self.looks: deque = deque(maxlen=5)     # (when, places of loose tokens, their kinds)
        self.seen = {"lob": 0, "petal": 0}      # flights this trip
        self.caught = {"lob": 0, "petal": 0}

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
            lob = Flyer(px, pz, "lob", line[0][0], when, vx, vz, hits=len(line), sure=True)
            lob.seen.extend(line)
            self.flyers.append(lob)
            self.seen["lob"] += 1
            rest = [r for r in rest if r[2] is not tok]
        return rest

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
    def petals(self, found: list[tuple[float, float, float, bool]], when: float, in_view,
               eye: Point, bloom: Point | None = None) -> None:
        """``found``: (x, z, length, plain) of a look, ``eye``: what lies right
        below the camera, ``bloom``: where they come from. A petal that isn't
        ``plain`` to tell, a white one, must be seen to move first."""
        known = [f for f in self.flyers if f.kind == "petal"]
        for x, z, length, plain in found:
            line = eye, (x, z), height(length)
            def off(f: Flyer, line=line) -> float:
                (ex, ez), (fx, fz), _up = line
                k = 1 - HIGHEST / CAMERA
                return beside((f.x, f.z), (ex + (fx - ex) * k, ez + (fz - ez) * k), (fx, fz))

            mine = min(known, key=off, default=None)
            if mine is None or off(mine) > (self.DRIFTS if mine.hits > 1 else 2 * self.DRIFTS):
                mine = Flyer(x, z, "petal", when, when)
                self.flyers.append(mine)
            else:
                known.remove(mine)
                mine.hits, mine.misses, mine.last = mine.hits + 1, 0, when
            if when - mine.first < self.FLUNG:
                mine.lines.clear()      # still on its way out, so those lines don't cross
            mine.lines.append(line)
            mine.plain = plain
            mine.x, mine.z, mine.high = landing(mine.lines, bloom, when - mine.first)
            mine.seen.append((when, x, z))
            fit = straight(list(mine.seen)) if mine.hits >= self.LOOKS else None
            sure = mine.sure or mine.hits >= 2 and plain or \
                fit is not None and fit[2] < 2 * self.OFF and math.hypot(*fit[1]) >= self.SLOWEST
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
    misses: int = 0
    by: float = -math.inf           # when we were last beside it
    came: float | None = None       # when we first got there to pop it
    corner: int = 0
    kind: str = "bloom"
    conf: float = 1.0
    tries: int = 0
    entry: None = None
    hits: int = 2
    meet: Point = (0.0, 0.0)
    ready: float = 0.0


@dataclass(eq=False)
class Corner:
    """A spot to walk by round a bloom that popped."""

    x: float
    z: float
    been: bool = False


class Garden:
    """The blooms standing in the field, and where the last ones popped."""

    SAME = 6.0          # studs apart that still count as the same one
    BESIDE = 8.0        # studs from it that our pollen counts for it
    ROUND = 4.5         # studs from its middle to walk about there
    DWELL = 3.0         # seconds to spend on one; it wants less than we gather in one, mostly
    FOR_QUEST = 10.0    # ... while a quest wants its petals: until it pops
    FLY = 5.0           # seconds after it popped to look for petals
    THROW = 40.0        # studs from it that they come down in
    SOON = 1.0          # seconds it must still have when we get there
    LAP = 2.7           # seconds after it popped that its petals are gone (four pops on film: 2 to 3)
    LAST = 5.0          # ... at most, as long as we still see them
    OUT = 14.0          # studs from it to walk where no petal is in sight (as Fuzzy Macro's BloomsAI does)
    CORNERS = 6         # ... and corners of that round
    STAYS = 0.8         # seconds more to give one that's still in sight then
    TURN_OFF = 1.4      # how much better another way round must be to turn off for it
    BLIND = 0.3         # what such a corner counts, to a petal's 1

    def __init__(self) -> None:
        self.flowers: list[Flower] = []
        self.popped: list[tuple[float, float, float, tuple]] = []       # (when, x, z, hues)
        self.seen = self.pops = 0
        self.counts = lambda hues: False    # whether a quest wants the petals of a bloom of these hues
        self.rounds = Tours()
        self.rounds.HURRY, self.rounds.TURN = 6.0, 0.1      # as many as we can get, in whichever order
        self.rounds.TOKENS, self.rounds.DEEP = 12, 8
        self.lapped: float | None = None                    # when the bloom popped that we walk round
        self.corners: list[Corner] = []
        self.bound = None                                   # the petal or corner we're on our way to

    def look(self, found: list[tuple], when: float, in_view) -> None:
        """``found``: (x, z, seconds left, filled, hues) of each bloom in a look."""
        gone = list(self.flowers)
        for x, z, seconds, filled, hues in found:
            near = min(gone, key=lambda f: math.hypot(f.x - x, f.z - z), default=None)
            if near is not None and math.hypot(near.x - x, near.z - z) <= self.SAME:
                gone.remove(near)
                near.x, near.z, near.last, near.misses = x, z, when, 0
                near.filled, near.until = filled, max(near.until, when + seconds)
                near.hues = hues or near.hues
            else:
                self.flowers.append(Flower(x, z, when + seconds, when, filled, hues))
                self.seen += 1
        for f in gone:
            f.misses += in_view(f.x, f.z)
            if f.misses >= 2:
                self._gone(f, when)
        self.flowers = [f for f in self.flowers if when < f.until]
        self.popped = [p for p in self.popped if when - p[0] < self.FLY]

    def _gone(self, f: Flower, when: float) -> None:
        self.flowers.remove(f)
        # Its time wasn't up, and we were at it: it popped.
        if when < f.until - self.SOON and f.last - f.by < 3.0:
            self.popped.append((f.last, f.x, f.z, f.hues))
            self.pops += 1

    def burst(self, petals: list[Flyer], when: float) -> None:
        """One look without its sign will do if there are petals flying now."""
        for f in [f for f in self.flowers if f.misses and f.last - f.by < 1.0]:
            if sum(p.first >= f.last and math.dist((p.x, p.z), (f.x, f.z)) <= self.THROW for p in petals) >= 2:
                self._gone(f, when)

    def thrown_from(self) -> Point | None:
        """Where the petals flying now come from, as far as we know."""
        if self.popped:
            return self.popped[-1][1:3]
        return next(((f.x, f.z) for f in self.flowers if f.last - f.by < 1.0), None)

    def lap(self, here: Point, heading: tuple[int, int], speed: float, now: float, petals: list[Flyer],
            low, safe) -> list[Point]:
        """Corners of a lap round the bloom that just popped, through where its
        petals come down; empty if there's none. ``low(petal)``: seconds until
        we can touch it. ``safe(x, z)``: where to stand for (x, z), or None."""
        if not self.popped:
            return []
        when, x, z, _hues = self.popped[-1]
        left = max(when + self.LAP - now, self.STAYS if petals and now - when < self.LAST else 0.0)
        if left <= 0:
            return []
        if when != self.lapped:
            turn = math.tau / self.CORNERS
            self.lapped, self.bound = when, None
            self.corners = [Corner(x + self.OUT * math.cos(turn * k), z + self.OUT * math.sin(turn * k))
                            for k in range(self.CORNERS)]
        stops, ready = [], {}
        for f in petals:
            spot = safe(f.x, f.z)
            if spot is not None and math.dist((f.x, f.z), (x, z)) <= RING[0] + 2.5 * RING[1]:
                stops.append((f, *spot, 1.0))
                ready[id(f)] = low(f)
        for c in self.corners:
            c.been = c.been or math.dist(here, (c.x, c.z)) < 4.0
            spot = safe(c.x, c.z)
            if spot is not None and not c.been and all(math.dist(spot, s[1:3]) > self.OUT / 2 for s in stops):
                stops.append((c, *spot, self.BLIND))
        until = {id(s[0]): left for s in stops}

        def plan(first=None):
            return self.rounds.plan(stops, here, heading, speed, first=first, until=until, ready=ready)

        tour = plan()
        # Every look moves them a little: without this it turned round at every other one.
        if any(s[0] is self.bound for s in stops):
            same = plan(self.bound)
            if tour.worth < self.TURN_OFF * same.worth:
                tour = same
        self.bound = tour.order[0] if tour.order else None
        place = {id(s[0]): s[1:3] for s in stops}
        return [place[id(s)] for s in tour.order]

    def step(self, here: Point, now: float) -> None:
        for f in self.flowers:
            if math.dist(here, (f.x, f.z)) <= self.BESIDE:
                f.by = now
                if f.came is None:
                    f.came = now
                if now - f.came > (self.FOR_QUEST if self.counts(f.hues) else self.DWELL):
                    f.tries = 3
            if math.dist(here, f.meet) < 2.0:
                f.corner += 1

    def hues(self) -> tuple:
        """Colours of the petals that may be flying now or in a moment."""
        out = [h for f in self.flowers if f.last - f.by < 1.0 for h in f.hues]
        out += [h for p in self.popped for h in p[3]]
        return tuple(dict.fromkeys(out))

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
            if f.tries >= 3 or spot is None or walk(here, spot) > speed * left:
                continue
            f.meet = spot
            if math.dist(here, (f.x, f.z)) <= self.BESIDE:
                # Round it, not on it: standing still picks up no tokens.
                a = math.pi * (f.corner + 0.5) / 2
                f.meet = safe(f.x + self.ROUND * math.cos(a), f.z + self.ROUND * math.sin(a)) or spot
            out.append((f, left))
        return out
