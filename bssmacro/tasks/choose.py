"""Where the walk goes next: which tokens, which rings, which flowers.

roam.py keeps us on the field and presses the keys; this decides what is
worth walking to.

**Targets of the Precise Bee.** Taking a Target Practice token throws three
rings on the flowers for about 2.5 seconds (see core/rings.py). All three
walked over give a stack of Precision (+2% super-crit, ten at most, gone a
minute after the last one: each new one renews them all, seen in films of
Revolution at ten stacks) and collect every ability token on the field, as a
Token Link does. With a gifted bee, only the purple one walked over
gives a Precise Mark instead: +7% crit and super-crit while we stand by it. So
we collect stacks until there are ten, then go for the marks, with a full set
in between in time to keep the ten (andrew, Dec 22).

They come before everything else, Token Links too, and a set once begun is
finished: until Dec 23 a ring covered for 0.6 seconds passed for gone, and we
turned off for some token right before the last one. At the last ring we stay
for a second (andrew, Dec 23).

**Tokens.** On Dec 22 the walk turned 150 times a minute, 50 of them right
round, because any new token beside us was worth turning for. That looks
random, and it is not what boosters do. So the best tokens count for much
more than their priority says, every turn costs, and a plan is kept until
another is clearly better: cheap tokens are picked up on the way to good ones,
or when there is nothing better about.
"""

from __future__ import annotations

import functools
import itertools
import logging
import math
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

Point = tuple[float, float]


@dataclass
class Target:
    """One ring on the ground (studs, as the tokens' places)."""

    x: float
    z: float
    colour: str
    first: float
    last: float
    hits: int = 1
    on: float | None = None     # when we walked over it
    off: float = 0.0            # studs from us when we first saw it
    misses: int = 0             # looks in a row that should have shown it and didn't
    beam: str = ""              # not seen itself: where its beam "ends", or is "cut" off from view


@dataclass
class Throw:
    """The rings of one Target Practice token."""

    at: float
    rings: list[Target] = field(default_factory=list)

    def room(self, colour: str) -> bool:
        return sum(r.colour == colour for r in self.rings) < (1 if colour == "purple" else 2)


class Precision:
    """Follows the rings, and the stacks we should have from them."""

    SAME = 6.0          # studs apart that still count as the same ring: we run while we look
    TOUCH = 3.4         # this near its middle we're on it (it reaches 4.2)
    SURE = 2.8          # this near the way the keys already take us, we'll be on it: turn for the next
    LIFE = 2.5          # seconds a ring stays after we first see it. At a safe 2.2 we turned away
                        # from the last ring of many a set we'd still have made
    LAST_LANDS = 0.5    # seconds after the first ring of a throw in which the purple one lands
    DUE = 1.2           # seconds after picking up Target Practice in which its rings land
    TOGETHER = 2.2      # rings that show within this many seconds belong to one throw: they come at
                        # once, but one of them often lands out of sight (live, Dec 22)
    SETTLED = 1.4       # seconds a throw is waited for at least before it's counted
    GONE = 0.6          # seconds out of sight after which a throw may be counted
    MISSES = 4          # looks in a row at its place without it: it isn't there any more. Bees, light
                        # and numbers cover rings: of 78 sets that lacked one ring live (Dec 23),
                        # most had lost it from sight a second or more before its time was up
    OVERTIME = 0.6      # seconds past LIFE by which a ring is surely gone: we don't know to the
                        # tenth when it landed, so one we'd reach a little late is still tried
    STAY = 1.0          # seconds to stay at the last ring
    FULL = 10           # stacks there can be
    LASTS = 60.0        # seconds the stacks last after the last one
    RENEW = 35.0        # with ten stacks, seconds before they run out to go for a set again: about
                        # every second set is missed, and in films two came 53 seconds apart
    FEWER = 3           # looks in a row that must show fewer stacks
    GREEN = 0.2         # seconds after which one we were on can't still be orange or purple
    TURN = 0.12         # seconds a change of direction costs
    LATE = 0.15         # seconds until the keys act on what we saw
    HIDDEN = 4.0        # seconds the buff bar may be out of sight or shifting
    NOT_OURS = 12       # throws in a row without a stack after which rings are left alone: without a
                        # Precise Bee of our own they're others', or no rings. On a blue hive we ran
                        # to 584 of them in 16 trips for one stack at most (live, Dec 25)
    AGAIN = 4           # ... of which each new trip tries this many again
    OURS = 4.0          # seconds after picking up Target Practice in which the rings are ours

    def __init__(self, stacks: int = 0, at: float = -math.inf):
        self.throws: list[Throw] = []
        self.stacks = stacks
        self.stacked_at = at
        self.shown_at: float | None = None      # when the buff bar last showed them
        self.fewer = 0                          # looks in a row that it showed fewer
        self.sets = self.marks = self.thrown = 0
        self.full_at = -math.inf                # when we were last on the third ring of a set
        self.here: Point = 0.0, 0.0
        self.due = -math.inf                    # when we last picked up Target Practice
        self.last: tuple[float, float, float] = 0.0, 0.0, -math.inf     # ring that ended a set, and when
        self.barren = 0                         # throws in a row that we had no stack from

    def new_trip(self) -> None:
        """The rings we knew of are gone; the stacks outlast a trip."""
        self.throws.clear()
        self.barren = min(self.barren, self.NOT_OURS - self.AGAIN)

    def ours(self, now: float) -> bool:
        """Are the rings that show worth going for, as far as we can tell?"""
        return self.barren < self.NOT_OURS or now - self.due < self.OURS

    def landing(self, now: float) -> bool:
        """Are there rings of a throw still to come into sight?"""
        return now - self.due < self.DUE \
            and sum(len(t.rings) for t in self.throws if t.at >= self.due) < 3

    def have(self, now: float) -> int:
        """Stacks we have now: what the buff bar says, or else by our own count."""
        shown = self.shown_at is not None and now - self.shown_at <= self.HIDDEN
        if now - self.stacked_at > self.LASTS and not shown:
            self.stacks = 0
        return self.stacks

    def bar(self, stacks: int, left: float, now: float) -> None:
        """``stacks`` the buff bar shows, 0 if its icon isn't there, and the
        seconds ``left`` of them, 60 for anything over 40."""
        if stacks:
            # They all go at once, a minute after the last. One in 14 looks at
            # ten read one, and the next ten then passed for a new stack.
            self.fewer = self.fewer + 1 if stacks < self.have(now) else 0
            if 0 < self.fewer < self.FEWER:
                self.shown_at = now
                stacks = self.stacks
            since = now - self.LASTS + left if left < 40 else now - 20
            if stacks > self.stacks:
                self.stacked_at = now if self.stacks else since
            elif left < 40 and now - self.stacked_at > 1.0:
                # Only ever less than we thought. The icon is see-through, and
                # over Pepper's red pepper it looks full with 12 to 34 seconds
                # left (films): believing that loses all ten, while a full set
                # too early costs one mark.
                self.stacked_at = min(self.stacked_at, since)
            self.stacks, self.shown_at, self.barren = stacks, now, 0
        elif self.shown_at is not None and now - max(self.shown_at, self.stacked_at) > self.HIDDEN:
            self.stacks = 0     # we can read it, and it's gone

    def marks_only(self, now: float) -> bool:
        """Ten stacks that will last a while: go for the purple rings alone."""
        return self.have(now) >= self.FULL and now - self.stacked_at < self.LASTS - self.RENEW

    def lying(self, r: Target, now: float) -> bool:
        """Is this ring still there to be walked over, as far as we know?"""
        return r.on is None and r.misses < self.MISSES and now < r.first + self.LIFE + self.OVERTIME

    def look(self, found: list[tuple[float, float, str]], now: float, in_view=None) -> bool:
        """``found``: (x, z, colour) of the rings in a look. True if there's a new one.
        ``in_view(x, z)``: would the look have shown a ring there?"""
        new = False
        rings = [r for t in self.throws for r in t.rings]
        if in_view is not None:
            for r in rings:
                if not r.beam:
                    r.misses += in_view(r.x, r.z)   # those we find start from 0 again
        for x, z, colour in found:
            near = min((r for r in rings if r.colour == colour),
                       key=lambda r: math.hypot(r.x - x, r.z - z), default=None)
            if near is not None and math.hypot(near.x - x, near.z - z) <= self.SAME:
                near.x, near.z = x, z
                near.last, near.hits, near.misses, near.beam = now, near.hits + 1, 0, ""
                if near.on is not None and now - near.on > self.GREEN:
                    near.on = None      # it would have turned green: we ran past it
                continue
            hidden = next((r for t in reversed(self.throws) for r in t.rings
                           if r.beam and r.colour == colour and now < r.first + self.LIFE + self.OVERTIME), None)
            if hidden is not None:      # there's the one we knew of only by its beam
                hidden.x, hidden.z, hidden.beam, hidden.on = x, z, "", None
                hidden.last, hidden.hits, hidden.misses = now, hidden.hits + 1, 0
                new = True
                continue
            throw = next((t for t in reversed(self.throws) if now - t.at < self.TOGETHER and t.room(colour)), None)
            if throw is None:
                throw = Throw(now)
                self.throws.append(throw)
                self.thrown += 1
            ring = Target(x, z, colour, now, now, off=math.dist(self.here, (x, z)))
            throw.rings.append(ring)
            rings.append(ring)
            new = True
        self._settle(now)
        return new

    def beam(self, x: float, z: float, cut: bool, now: float) -> None:
        """The beam to a purple ring that isn't in sight ends at (x, z), or is
        ``cut`` off from view there and leads farther that way."""
        for t in reversed(self.throws):
            r = next((r for r in t.rings if r.beam), None)
            if r is None and now - t.at < self.TOGETHER and t.room("purple") \
                    and any(o.last == now for o in t.rings):
                # It landed half a second after the first at the latest.
                r = Target(x, z, "purple", min(now, t.at + self.LAST_LANDS), now, off=math.dist(self.here, (x, z)))
                t.rings.append(r)
            if r is not None:
                if r.on is None:
                    r.x, r.z, r.beam, r.last, r.misses = x, z, "cut" if cut else "ends", now, 0
                return

    def walked(self, was: Point, x: float, z: float, now: float) -> list[Target]:
        """Rings on the way from ``was`` to where we are: with haste a tick is 2 studs."""
        got, self.here = [], (x, z)
        for t in self.throws:
            for r in t.rings:
                if self.lying(r, now) and beside((r.x, r.z), was, (x, z)) <= self.TOUCH:
                    if r.beam == "cut":
                        r.misses = self.MISSES      # it's farther on, if the beam still shows
                        continue
                    r.on = now
                    got.append(r)
                    full = sum(o.on is not None for o in t.rings) == 3
                    if full:
                        self.full_at = now
                    if full or r.colour == "purple" and self.marks_only(now):
                        self.last = r.x, r.z, now
        return got

    def staying(self, now: float) -> Point | None:
        """The last ring of a set, for as long as we stay there."""
        x, z, at = self.last
        return (x, z) if now - at < self.STAY else None

    def missing(self, now: float) -> bool:
        """Have we been on all the rings we saw of a throw, with one still to be found?"""
        return any(len(t.rings) < 3 and now - t.at < self.LIFE and all(r.on is not None for r in t.rings)
                   for t in self.throws) and not self.marks_only(now)

    def _settle(self, now: float) -> None:
        """Count what a throw gave once its rings are gone."""
        for t in list(self.throws):
            if now - max(r.last for r in t.rings) < self.GONE or now - t.at < self.SETTLED \
                    or any(self.lying(r, now) for r in t.rings):
                continue
            self.throws.remove(t)
            on = [r.colour for r in t.rings if r.on is not None]
            log.debug("A throw of rings: %s; %d stacks", ", ".join(
                f"{r.colour} {r.off:.0f} studs off, seen {r.first - t.at:.1f} to {r.last - t.at:.1f} s, "
                f"{'missed' if r.on is None else f'on it at {r.on - t.at:.1f}'}"
                f"{' by its beam' if r.beam else ''}" for r in t.rings), self.stacks)
            if on and not self.have(now):
                self.barren += 1
                if self.barren == self.NOT_OURS and len(on) < 3:
                    log.info("%d throws of rings gave no Precision; leaving the rings alone.", self.barren)
            if len(on) == 3:
                self.barren = 0
                self.sets += 1
                self.stacks = min(self.FULL, self.have(now) + 1)
                self.stacked_at = now
            elif on == ["purple"]:
                self.marks += 1

    def plan(self, here: Point, heading: tuple[int, int], speed: float, now: float) -> list[Target]:
        """The rings to walk over next, in order; empty if none is in reach.
        ``here`` is where a key pressed now takes hold, not where we are."""
        best, order = 0.0, []
        only = self.marks_only(now)
        for t in self.throws:
            lying = [r for r in t.rings if self.lying(r, now)]
            open_ = [r for r in lying if beside((r.x, r.z), self.here, here) > self.SURE]
            on = sum(r.on is not None for r in t.rings) + len(lying) - len(open_)
            if only:
                open_ = [r for r in open_ if r.colour == "purple"]
            for n in range(1, len(open_) + 1):
                for perm in itertools.permutations(open_, n):
                    value = self._value(perm, on, only, len(t.rings), here, heading, speed, now)
                    if value > best:
                        best, order = value, list(perm)
        return order

    def _value(self, perm, on: int, only: bool, seen: int, here, heading, speed, now) -> float:
        t, at, way, sure = now + self.LATE, here, heading, 1.0
        for r in perm:
            t += max(0.0, walk(at, (r.x, r.z)) - self.TOUCH) / max(speed, 1.0)
            new = _toward(at, (r.x, r.z))
            t += self.TURN * (new != way)
            sure = min(sure, 1 - (t - r.first - self.LIFE) / self.OVERTIME)
            if sure <= 0:
                return 0.0
            at, way = (r.x, r.z), new
        if only:
            return 3.0 * sure
        # One ring is a Focus token; the third is what the walk is for. While
        # some haven't shown yet, what we've got may still become a set.
        done = on + len(perm)
        lost = seen - done
        return sure * (done + (3.0 if done >= 3 else 0.8 if not lost else 0.0)) - 0.1 * (t - now)


class Buffs:
    """What the ability tokens we took still give us, so that we go for another
    one only when it adds something. Revolution's gatherer passes over Melody
    and Baby Love while they run, and Focus at its most stacks (its docs, Dec 2026).

    Times are the wiki's (Ability Tokens, Dec 2026). They're counted from our
    own pickups: what the buff bar adds is only what we got without seeing it."""

    ONCE = {"baby love": 30.0, "melody": 30.0}      # seconds; a second one only starts them again
    STACKS = {"focus": 20.0, "haste": 20.0, "red boost": 15.0, "blue boost": 15.0}
    MOST = 10           # stacks; each token starts the time of all of them again
    SOON = 7.0          # seconds before they run out to go for the next
    LITTLE = 35         # priority of one that adds little: a treat's

    def __init__(self, field_colour: str | None = None):
        self.at: dict[str, float] = {}
        self.stacks: dict[str, int] = {}
        # A boost is for flowers of its colour, and Pineapple has next to no red
        # ones: we took 70 red boosts there in an hour (live, Dec 24).
        self.useless = {f"{c} boost" for c in ("red", "blue")
                        if field_colour in ("red", "blue", "white") and c != field_colour}

    def took(self, kind: str, now: float) -> None:
        lasts = self.STACKS.get(kind)
        if lasts is not None:
            on = now - self.at.get(kind, -math.inf) < lasts
            self.stacks[kind] = min(self.MOST, self.stacks[kind] + 1) if on else 1
        self.at[kind] = now

    def enough(self, kind: str, now: float) -> bool:
        """Would another one of these add little now?"""
        if kind in self.useless:
            return True
        lasts = self.ONCE.get(kind) or self.STACKS.get(kind, 0.0)
        if now - self.at.get(kind, -math.inf) >= lasts - self.SOON:
            return False
        return kind in self.ONCE or self.stacks[kind] >= self.MOST


@dataclass
class Tour:
    """Which tokens to walk through next, in order, and what that's worth."""

    order: list = field(default_factory=list)
    worth: float = 0.0


class Tours:
    """Plans a round through the tokens we know of."""

    BEST = 2.0          # power of a token's priority: 100 counts for 6 times 40
    HURRY = 4.0         # seconds in which a waiting token loses two thirds of its worth
    TURN = 0.5          # seconds a turn right round is put at; it costs less, but looks restless
    TOKENS = 9          # tokens a tour is planned over
    DEEP = 5            # tokens in a tour
    WIDE = 12           # half-made tours kept at each step

    def worth(self, priority: float) -> float:
        return (max(priority, 1.0) / 100) ** self.BEST

    def plan(self, tokens: list[tuple[object, float, float, float]], here: Point,
             heading: tuple[int, int], speed: float, first=None, until: dict | None = None,
             ready: dict | None = None) -> Tour:
        """The best tour through ``tokens``: (token, x, z, worth). ``first``: only
        tours that start with this one. ``until``: seconds after which a token
        is gone, by its id(). ``ready``: seconds until it can be had at all."""
        until, ready = until or {}, ready or {}
        speed = max(speed, 1.0)
        near = sorted(tokens, key=lambda t: -t[3] * math.exp(
            -walk(here, (t[1], t[2])) / speed / self.HURRY))[:self.TOKENS]
        if first is not None and not any(t[0] is first for t in near):
            near += [t for t in tokens if t[0] is first]
        best = Tour()
        # From here (last) and from each token to each: seconds to walk, and which way.
        spots = [(x, z) for _s, x, z, _w in near]
        legs = [[(walk(a, b) / speed, _toward(a, b)) for b in spots] for a in (*spots, here)]
        begins = [ready.get(id(t[0]), 0.0) for t in near]
        ends = [until.get(id(t[0]), math.inf) for t in near]
        beam = [(0.0, 0.0, len(near), heading, ())]     # worth, seconds, where we are, heading, tokens
        for step in range(self.DEEP):
            grown = []
            for value, t, at, way, order in beam:
                for i, (token, _x, _z, w) in enumerate(near):
                    if i in order or (step == 0 and first is not None and token is not first):
                        continue
                    far, new = legs[at][i]
                    t2 = max(t + far + self.TURN * _turn(way, new), begins[i])
                    if order and t2 > ends[i]:
                        continue
                    grown.append((value + w * math.exp(-t2 / self.HURRY), t2, i,
                                  new if new != (0, 0) else way, (*order, i)))
            if not grown:
                break
            grown.sort(key=lambda g: -g[0])
            beam = grown[:self.WIDE]
            if beam[0][0] > best.worth:
                best = Tour([near[i][0] for i in beam[0][4]], beam[0][0])
        return best


@functools.cache
def _turn(a: tuple[int, int], b: tuple[int, int]) -> float:
    """How much of a turn right round it is from heading ``a`` to ``b``: 0 to 1."""
    n = math.hypot(*a) * math.hypot(*b)
    return 0.0 if n < 1e-9 else (1 - (a[0] * b[0] + a[1] * b[1]) / n) / 2


def walk(a: Point, b: Point) -> float:
    """Studs from ``a`` to ``b`` along diagonals and straights."""
    dx, dz = abs(a[0] - b[0]), abs(a[1] - b[1])
    return max(dx, dz) + (math.sqrt(2) - 1) * min(dx, dz)


def _toward(a: Point, b: Point) -> tuple[int, int]:
    dx, dz = b[0] - a[0], b[1] - a[1]
    return (0 if abs(dx) < 2 else int(math.copysign(1, dx)),
            0 if abs(dz) < 2 else int(math.copysign(1, dz)))


def beside(p: Point, a: Point, b: Point) -> float:
    """Studs from ``p`` to the line from ``a`` to ``b``."""
    dx, dz = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dz * dz
    k = 0.0 if n < 1e-9 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dz) / n))
    return math.hypot(p[0] - a[0] - k * dx, p[1] - a[1] - k * dz)
