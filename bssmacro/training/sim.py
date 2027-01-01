"""Try AI gathering without Roblox: the real gather code in a pretend field.

Recorded screenshots can score the token finder (see :mod:`.replay`), but not
the walking: a recording doesn't change when the AI decides differently. So
here the real :class:`~bssmacro.tasks.gather.GatherTask` runs against a small
simulated field with its own clock: held keys move a player, tokens drop and
expire, walls stop it, and past the edge there is grass. Each trip is scored
on the four things andrew asks of the AI:

1. **right tokens**: of the valuable tokens it saw, how many it took;
2. **sees tokens**: of the tokens in view, how many the finder reported (set
   by ``recall`` here; :mod:`.replay` measures the real figure);
3. **takes what it sees**: of every token it saw, how many it took, and why
   the others were missed;
4. **in bounds**: time spent off the field, and walking into walls.

The pretend game is a guess wherever the real one hasn't been measured: how
often tokens drop and how close counts as touching are the fields of
:class:`World`. (How long they last is known: ``LASTS`` in core/tokens.py.)
Use it to compare two versions of the code or two settings, not to predict
the score in the real game.
"""

from __future__ import annotations

import contextlib
import dataclasses
import logging
import math
import random
import tempfile
import types
from collections import Counter, deque
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .. import constants
from ..config import Config, FieldSlot
from ..core import blooms, buffs, layout, vision
from ..core.buffs import SpeedBuffs
from ..core.control import Control
from ..core.input import FakeInput
from ..core.routes import RouteBook
from ..core.screen import FakeScreen
from ..core.tokens import LASTS, LASTS_ELSE, Token, TokenDetector, priorities_for
from ..questdata import Objective, Quest

log = logging.getLogger(__name__)

W, H = 640, 382                 # the pretend window: small, so looks are cheap
STUDS_PER_PIXEL = 0.057 * 4     # the overview camera's scale at this width
ANCHOR = vision.VIEWS["overview"]["player"]
ASTRAY = 6.0                    # studs beside its start from which a walk home misses the hive row
VALUABLE = 70                   # priority from which a token counts as one it must take

# What drops, by weight: mostly honey and treats, some boosts and marks.
DROPS = {"honey": 30, "treat": 14, "other": 16, "blue boost": 8, "red boost": 6, "haste": 5,
         "focus": 4, "precise mark": 3, "token link": 4, "bomb": 5, "melody": 3, "inspire": 2}

# ... and what does on andrew's blue hive, so that a trip shows each kind about as often as the 16
# trips of Dec 25 did (Pine Tree, 160 minutes): a third are blue boosts and bombs, and hardly any
# Target Practice or red boosts, for which the films of his white hive had us run about.
BLUE_DROPS = {"honey": 14, "treat": 3, "other": 8, "blue boost": 30, "bomb": 15, "focus": 6, "inspire": 3,
              "token link": 3, "haste": 1.5, "baby love": 1.5, "melody": 1, "bear morph": 0.5}

# ... and what may drop on a red and on a mixed one, by the bees such hives have (wiki, Ability
# Tokens): guesses, since we have no film of either. "other" is Inferno, Flame Fuel, Red Pulse and
# so on. Good for telling whether anything breaks, not for what earns most.
RED_DROPS = {"honey": 18, "treat": 5, "other": 22, "red boost": 22, "target practice": 7, "focus": 8, "haste": 6,
             "bomb": 8, "token link": 4, "melody": 2, "inspire": 1, "baby love": 1}
MIXED_DROPS = {"honey": 24, "treat": 9, "other": 14, "blue boost": 12, "red boost": 12, "bomb": 9, "focus": 5,
               "haste": 5, "token link": 3, "inflate balloons": 2, "inspire": 2, "melody": 2, "baby love": 1}


@dataclass
class World:
    """How the pretend game behaves. Distances are studs, times seconds."""

    tokens_per_minute: float = 40.0
    token_life: tuple[float, float] = (6.0, 14.0)
    fades: float = 0.0              # above 0: each kind lasts as in core/tokens.py, times this
    token_spread: float = 10.0      # how far from the player bees drop them (std dev)
    touch: float = 2.5              # tokens this close are picked up
    recall: float = 0.8             # chance the finder reports a token on one look
    false_per_look: float = 0.05    # made-up tokens per look
    look_seconds: float = 0.35      # time one look takes the token finder
    grab_seconds: float = 0.05      # time one screenshot takes
    see_seconds: float = 0.11       # time the walk's look at one takes, on its own thread
    think_seconds: float = 0.0      # ... and the walk then takes to find its place in it, doing nothing else
    flashes: float = 0.0            # a minute: things that pass for a token in one place, briefly (see filmed)
    flash_seconds: float = 0.6      # ... for this long on average
    bees: int = 0                   # bees flying round us that can pass for tokens
    bee_share: float = 0.15         # how often a look takes each of them for one
    aim_error: float = 0.5          # std dev of a token's measured position
    speed_error: float = 0.04       # we really walk up to this much faster or slower
    arrival_error: float = 5.0      # how far from the middle the route may leave us
    haste: int = 0                  # stacks of haste we have all along
    haste_every: float = 0.0        # ... or from none, a stack every so many seconds, then none again
    haste_unseen: float = 0.0       # share of the time the buff bar doesn't show it
    walls: str = "random"           # sides with a wall (letters of "wasd"), or "random"
    signs: int = 0                  # things that look like tokens but can't be picked up
    hidden: float = 0.0             # chance that a look can't see the saturator
    ring: float = 0.0               # studs out at which blue lights circle the saturator, 0 = none
    obstacle: float = 0.0           # radius of something solid in the field (the stump), 0 = none
    # Only on the traced fields (``land``), from here on.
    land: bool = False              # the real fields with what lies round them, see lands.py
    key_lag: float = 0.0            # time from a key press until the game moves us
    beside: float = 0.0             # land this far outside the field at most, where a way in is
    about: float = 0.0              # ... and that near the route's usual end, if one is so near (live: 30)
    missed: str = ""                # the field the route really ends in, if it isn't the right one
    picture_lag: float = 0.0        # how old a screenshot is when we get it
    near: float = 1.0               # how many times too close the camera stands until we zoom out
    hiccups: float = 0.0            # share of looks that take up to a second longer
    night: float = 0.0              # share of trips in the dark
    storm: float = 0.0              # share of trips with a honeystorm's haze for a while
    precise: bool = False           # a gifted Precise Bee: Target Practice tokens throw rings
    # Rings as filmed (Revolution's IntelliPepper video of Dec 3, ten pictures a second).
    ring_life: float = 2.5          # seconds each ring stays
    ring_gap: float = 0.1           # seconds between one ring and the next
    ring_throw: float = 14.0        # studs from us to the middle of the three (std dev each way)
    ring_apart: float = 9.0         # studs of the rings from that middle (std dev each way)
    ring_hidden: float = 0.0        # share of the time bees, light and numbers cover each ring
    hive: str = ""                  # its tokens: HIVE_DROPS, "" for the films of a white one
    balloons: int = 0               # blue ones over the field at a time, each for half a minute
    strays: float = 0.0             # orange rings a minute that aren't ours: nothing comes of them
    # Blooms as in the pictures of Dec 21-23; how petals and lobs fly is mostly a guess (training/air.py).
    blooms: float = 0.0             # first blooms a minute; each that pops grows the next
    lobs: float = 0.0               # share of the tokens taken that lob another one
    quest: str = ""                 # tokens a quest counts, like "blue petal"
    counting: float = 0.6           # share of the blooms that have petals of that colour then

    @classmethod
    def live(cls, **changes) -> "World":
        """As close to the live rounds of Dec 22 as we know how."""
        return dataclasses.replace(
            cls(land=True, fades=1.0, tokens_per_minute=90.0, recall=0.7, false_per_look=0.3, look_seconds=0.12,
                grab_seconds=0.0, see_seconds=0.19, think_seconds=0.07, bees=4, bee_share=0.1, haste=8, haste_unseen=0.05, precise=True,
                key_lag=0.05, picture_lag=0.03, hiccups=0.005, night=0.3, storm=0.1,
                ring_throw=22.0, ring_apart=22.0, ring_gap=0.25, ring_hidden=0.25), **changes)


    @classmethod
    def filmed(cls, **changes) -> "World":
        """A live round as our films show it to the token finder (Dec 22-23: nine of
        about a minute, each picture's place worked out anew). Tokens
        fall all over the field, not just round us, and half of what the finder
        reports is in no other look: tokens a link pulls in, things that spin,
        bees. ``live`` has next to none of that, so what was tuned on it kept
        believing in tokens long gone."""
        return cls.live(**{"tokens_per_minute": 170.0, "token_spread": 30.0, "flashes": 600.0,
                           "haste": 4, "blooms": 4.0} | changes)

    @classmethod
    def blue(cls, **changes) -> "World":
        """The same with andrew's blue hive (since Dec 25): no Precise Bee's
        rings, but a field full of balloons."""
        return cls.filmed(**{"precise": False, "hive": "blue", "tokens_per_minute": 120.0, "flashes": 400.0,
                             "balloons": 10, "blooms": 6.0, "bees": 5, "bee_share": 0.2} | changes)

    @classmethod
    def red(cls, **changes) -> "World":
        """A guess at a red hive: the white one's films (it had Precise Bees too) with its tokens."""
        return cls.filmed(**{"hive": "red"} | changes)

    @classmethod
    def mixed(cls, **changes) -> "World":
        """... and at a mixed one: a few balloons, and no Precise Bee."""
        return cls.filmed(**{"precise": False, "hive": "mixed", "tokens_per_minute": 120.0,
                             "balloons": 3} | changes)


HIVE_DROPS = {"blue": BLUE_DROPS, "red": RED_DROPS, "mixed": MIXED_DROPS}

# What the finder takes those for, by weight (the same films).
FLASHES = {"generic": 54, "honey": 31, "treat": 5, "target practice": 4, "bomb": 4, "focus": 4, "red boost": 3,
           "haste": 2, "melody": 2,
           "token link": 0.5}           # bees from the side, signs: 13 in 1024 pictures (Dec 21-22)
BLUE_FLASHES = {"generic": 30, "honey": 25, "blue boost": 8, "bomb": 6, "treat": 2, "focus": 2, "inspire": 1,
                "token link": 0.5}


@dataclass
class _Drop:
    x: float
    z: float
    kind: str
    born: float
    dies: float
    in_view: bool = False
    seen: bool = False
    reach: bool = False
    taken: bool = False
    collected: bool = False         # ... by a Token Link or a full set of rings, not walked to


@dataclass
class Score:
    """What happened over one or more trips."""

    seconds: float = 0.0
    off_field: float = 0.0
    wall_seconds: float = 0.0
    walls_hit: int = 0
    trips: int = 0
    lost: int = 0                   # trips given up as off the field
    standing: float = 0.0           # seconds not moving
    stops: int = 0                  # times all walking keys came up
    turns: int = 0                  # changes of direction
    backs: int = 0                  # ... that turned us back the way we came
    in_view: int = 0
    seen: int = 0
    taken: int = 0
    collected: int = 0              # ... of them by a Token Link or a full set of rings, not walked to
    valuable_seen: int = 0
    valuable_taken: int = 0
    missed: Counter = field(default_factory=Counter)
    left: int = 0                   # trips that fell off, or were off the field for 2 s on end
    false_alarms: int = 0           # trips given up while still on the field
    points: float = 0.0             # priority of every token taken, added up, in hundreds
    aimless: float = 0.0            # seconds walking without a token or ring to go to
    sets: int = 0                   # times three rings were thrown
    full_sets: int = 0              # ... and we were on all three: a stack of Precision
    marks: int = 0                  # ... and only on the purple one: a Precise Mark
    rings: int = 0                  # rings we were on
    shade: float = 0.0              # seconds by a balloon, times how many (three count at most)
    strays: int = 0                 # ... and those that weren't ours
    stack_seconds: float = 0.0      # stacks of Precision times how long we had them
    ten_seconds: float = 0.0        # seconds with all ten
    blooms: int = 0                 # that stood in the field
    popped: int = 0
    petals: int = 0                 # let fly
    petals_caught: int = 0
    petals_counted: int = 0         # ... of the colour a quest wants
    lobs: int = 0                   # thrown
    lobs_caught: int = 0
    astray: int = 0                 # walks home begun from the wrong spot
    story: list = field(default_factory=list)       # what went wrong, trip by trip

    def add(self, other: "Score") -> None:
        for f in dataclasses.fields(self):
            setattr(self, f.name, getattr(self, f.name) + getattr(other, f.name))

    @staticmethod
    def _share(a: float, b: float) -> float:
        return 100.0 * a / b if b else 0.0

    @property
    def right_tokens(self) -> float:
        return self._share(self.valuable_taken, self.valuable_seen)

    @property
    def sees(self) -> float:
        return self._share(self.seen, self.in_view)

    @property
    def takes(self) -> float:
        return self._share(self.taken, self.seen)

    @property
    def off_field_share(self) -> float:
        return self._share(self.off_field, self.seconds)

    @property
    def walls_per_minute(self) -> float:
        return self.walls_hit / (self.seconds / 60) if self.seconds else 0.0

    def purpose(self) -> str:
        """How well it went for the best things, for :func:`gathering`."""
        minutes = max(self.seconds / 60, 1e-9)
        return (f"{self.points / minutes:10.1f} {self.taken / minutes:10.1f} {self.right_tokens:5.0f}% "
                f"{self._share(self.aimless, self.seconds):7.0f}% "
                f"{self.turns / minutes:9.0f} {self.backs / minutes:9.0f} {self.sets / minutes:8.1f} "
                f"{self._share(self.full_sets, self.sets):8.0f}% {self._share(self.marks, self.sets):5.0f}% "
                f"{self.stack_seconds / max(self.seconds, 1e-9):10.1f} "
                f"{self._share(self.ten_seconds, self.seconds):6.0f}%"
                + (f"   popped {self.popped}/{self.blooms}, petals {self.petals_caught}/{self.petals}, "
                   f"{self.petals_counted / minutes:.1f} a minute counted, "
                   f"lobs {self.lobs_caught}/{self.lobs}" if self.blooms or self.lobs else ""))

    def line(self) -> str:
        return (f"{self.right_tokens:5.0f}% {self.sees:5.0f}% {self.takes:5.0f}% "
                f"{self.off_field_share:6.1f}% {self.walls_per_minute:6.2f} {self.lost:5d} "
                f"{self._share(self.standing, self.seconds):5.0f}% "
                f"{self.stops / max(self.seconds / 60, 1e-9):6.1f}")


HEADER = f"{'':22s} right  sees takes offfield walls/min lost still stops/min"


class PretendField(TokenDetector):
    """The world, the clock, the screen and the token finder in one."""

    DROPS = DROPS

    def __init__(self, name: str, cfg: Config, world: World, seed: int):
        self.cfg, self.world, self.rng, self.seed = cfg, world, random.Random(seed), seed
        self.noise = random.Random(seed + 77)       # its own, so that the rest of a trip stays the same
        self.name = name
        self.arrived = True             # been on the field yet?
        rng = self.rng
        w, d = constants.FIELDS[name]["size"]
        if rng.random() < 0.5:          # routes face either way
            w, d = d, w
        self.hx, self.hz = w * 2.0, d * 2.0
        e = world.arrival_error
        # The true position is measured from the field's middle; the macro
        # counts from wherever it arrived, which is where the saturator is.
        self.trip = None                # the gather task's own notes on the trip
        self.saturators: list[tuple[float, float]] = []     # where one was put down, in order
        self.bare = False               # none was where we landed (only the pictures of land.py show this)
        self.home = (rng.uniform(-e, e), rng.uniform(-e, e))
        self.x, self.z = self.home
        self.own_speed = 1 + rng.uniform(-world.speed_error, world.speed_error)
        self.walls = (rng.sample("wasd", rng.randint(0, 2)) if world.walls == "random"
                      else list(world.walls))
        # Something solid stands a little way from where the route ends.
        a, far = rng.uniform(0, math.tau), world.obstacle + 6.0
        self.solid = (self.home[0] + far * math.cos(a), self.home[1] + far * math.sin(a))
        self._was: tuple[float, float] | None = None
        self._way = self._going = (0, 0)
        self.t = 1000.0
        self.yaw = 0
        self.roaming = False
        self.near = world.near          # ... because the setup didn't zoom out all the way
        self.zoom = 1.0                 # how many times closer the camera is than it should be
        self.off_since: float | None = None
        self.drops: list[_Drop] = []
        self.next_drop = self.t
        self.flashes: list[tuple[float, float, str, float]] = []     # (x, z, kind, until)
        self.next_flash = self.t
        self.inp: FakeInput | None = None
        self.gathering = True
        self.score = Score(trips=1)
        self.at_wall = False
        self.signs = [(rng.uniform(-self.hx, self.hx), rng.uniform(-self.hz, self.hz))
                      for _ in range(world.signs)]
        self.shots: deque = deque(maxlen=8)         # the last pictures, and where they were taken
        self.ground = self._paint(seed)

    # ------------------------------------------------------------- time
    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        while seconds > 1e-9:
            dt = min(0.05, seconds)
            seconds -= dt
            self._step(dt)

    def _step(self, dt: float) -> None:
        self.t += dt
        held = self._held()
        dx, dz = ("d" in held) - ("a" in held), ("w" in held) - ("s" in held)
        blocked = self._walk(dx, dz, dt)
        if not self.gathering:
            return
        s = self.score
        moved = math.hypot(self.x - self._was[0], self.z - self._was[1]) if self._was else 1.0
        self._was = (self.x, self.z)
        s.standing += dt * (moved < 1e-6)
        way = (dx, dz)
        if way != self._way:
            s.stops += way == (0, 0)
            s.turns += 1
            s.backs += way[0] * self._going[0] + way[1] * self._going[1] < 0
            self._going = way if way != (0, 0) else self._going
            self._way = way
        s.seconds += dt
        if blocked:
            s.wall_seconds += dt
            s.walls_hit += not self.at_wall
        self.at_wall = blocked
        if self.on_field(self.x, self.z) or getattr(self.trip, "walking_out", False):
            self.off_since = None
        else:
            s.off_field += dt
            self.off_since = self.t if self.off_since is None else self.off_since
            # Back at a landing beside the field we're where the way home starts.
            if self.t - self.off_since > 2.0 and math.dist((self.x, self.z), self.home) > ASTRAY:
                self.went_off("off the field")
        self._drop_tokens()
        for d in self.drops:
            if not d.taken and d.dies > self.t and \
                    math.hypot(d.x - self.x, d.z - self.z) <= self.world.touch:
                d.taken = True

    def _held(self) -> set[str]:
        """The keys the game walks us by."""
        return self.inp.held if self.inp else set()

    def _walk(self, dx: int, dz: int, dt: float) -> bool:
        """Move us, and say whether something was in the way."""
        if dx or dz:
            step = self.cfg.character.walkspeed * self.speed * dt / math.hypot(dx, dz)
            self.x += dx * step
            self.z += dz * step
        blocked, held = False, self._held()
        for side, axis, limit in (("d", "x", self.hx), ("a", "x", -self.hx),
                                  ("w", "z", self.hz), ("s", "z", -self.hz)):
            pos, sign = getattr(self, axis), math.copysign(1, limit)
            if side in self.walls and (pos - limit) * sign >= 0:
                setattr(self, axis, limit)
                blocked = blocked or side in held
        if self.world.obstacle:
            ox, oz = self.x - self.solid[0], self.z - self.solid[1]
            d = math.hypot(ox, oz)
            if d < self.world.obstacle:     # pushed back out, sliding round it
                k = self.world.obstacle / max(d, 1e-6)
                self.x, self.z = self.solid[0] + ox * k, self.solid[1] + oz * k
                blocked = blocked or bool(held & set("wasd"))
        return blocked

    def pressed(self, key: str, down: bool) -> None:
        pass

    def on_field(self, x: float, z: float) -> bool:
        return abs(x) <= self.hx and abs(z) <= self.hz

    def went_off(self, how: str) -> None:
        """Note the first time a trip leaves its field."""
        if not self.score.left and self.arrived:
            self.score.left = 1
            self.score.story.append(f"{how} at ({self.x:.0f}, {self.z:.0f}) after {self.score.seconds:.0f} s")

    def _drop_tokens(self) -> None:
        rng, world = self.rng, self.world
        while self.t >= self.next_drop:
            self.next_drop += rng.expovariate(world.tokens_per_minute / 60)
            x = self.x + rng.gauss(0, world.token_spread)
            z = self.z + rng.gauss(0, world.token_spread)
            if self.on_field(x, z):
                kind = rng.choices(list(self.DROPS), self.DROPS.values())[0]
                life = rng.uniform(*world.token_life)
                if world.fades:
                    low, high = world.token_life
                    life = world.fades * (LASTS.get(kind, LASTS_ELSE) if kind != "other"
                                          else 4.0 if life < (low + high) / 2 else 12.0)
                self.drops.append(_Drop(x, z, kind, self.t, self.t + life))

        flashes = BLUE_FLASHES if world.hive == "blue" else FLASHES
        while world.flashes and self.t >= self.next_flash:
            self.next_flash += self.noise.expovariate(world.flashes / 60)
            self.flashes = [f for f in self.flashes if f[3] > self.t]
            self.flashes.append((self.x + self.noise.gauss(0, world.token_spread),
                                 self.z + self.noise.gauss(0, world.token_spread),
                                 self.noise.choices(list(flashes), flashes.values())[0],
                                 self.t + self.noise.expovariate(1 / world.flash_seconds)))

    # ------------------------------------------------------- the screen
    def _paint(self, seed: int) -> np.ndarray:
        """The ground from above: flower tiles on the field, grass round it."""
        rng = np.random.default_rng(seed)
        self.margin = 60.0              # studs of grass drawn past the edge
        nx = int((2 * self.hx + 2 * self.margin) / STUDS_PER_PIXEL)
        nz = int((2 * self.hz + 2 * self.margin) / STUDS_PER_PIXEL)
        img = np.empty((nz, nx, 3), np.uint8)
        img[:] = (80, 140, 55)
        m = int(self.margin / STUDS_PER_PIXEL)
        fz, fx = nz - 2 * m, nx - 2 * m
        tile = constants.STUDS_PER_FLOWER / STUDS_PER_PIXEL
        white, blue, red = (230, 235, 225), (60, 85, 215), (215, 45, 40)
        petals = np.array({"red": (white, red, red), "blue": (white, blue, blue)}.get(
            constants.FIELDS[self.name]["color"], (white, blue, red)), np.uint8)
        colour = petals[rng.integers(0, 3, (int(fz // tile) + 1, int(fx // tile) + 1))]
        field = np.empty((fz, fx, 3), np.uint8)
        field[:] = (58, 150, 72)
        yy, xx = np.mgrid[:fz, :fx]
        flower = (yy % tile - tile / 2) ** 2 + (xx % tile - tile / 2) ** 2 < (0.3 * tile) ** 2
        field[flower] = colour[(yy // tile).astype(int), (xx // tile).astype(int)][flower]
        img[m:m + fz, m:m + fx] = field
        img += rng.integers(0, 5, img.shape, dtype=np.uint8)
        px, pz = self._pixel(*self.home)
        yy, xx = np.ogrid[:nz, :nx]
        img[(xx - px) ** 2 + (yy - pz) ** 2 <= 7 ** 2] = vision.SATURATOR_RGB
        if self.world.obstacle:
            ox, oz = self._pixel(*self.solid)
            img[(xx - ox) ** 2 + (yy - oz) ** 2
                <= (self.world.obstacle / STUDS_PER_PIXEL) ** 2] = (110, 80, 60)
        return img

    def _pixel(self, x: float, z: float) -> tuple[int, int]:
        return (int((x + self.hx + self.margin) / STUDS_PER_PIXEL),
                int((self.hz + self.margin - z) / STUDS_PER_PIXEL))

    def _picture(self) -> tuple[np.ndarray, float, float]:
        """What the camera sees, without the game's own bars, and from where."""
        px, pz = self._pixel(self.x, self.z)
        x0, y0 = px - int(ANCHOR[0] * W), pz - int(ANCHOR[1] * H)
        out = np.full((H, W, 3), (80, 140, 55), np.uint8)
        gh, gw = self.ground.shape[:2]
        sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(gw, x0 + W), min(gh, y0 + H)
        if sx1 > sx0 and sy1 > sy0:
            out[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = self.ground[sy0:sy1, sx0:sx1]
        if self.world.ring:
            sx, sz = self._pixel(*self.home)
            for n in range(3):
                a = self.t * 1.7 + n * 2.1
                bx = sx - x0 + int(math.cos(a) * self.world.ring / STUDS_PER_PIXEL)
                by = sz - y0 + int(math.sin(a) * self.world.ring / STUDS_PER_PIXEL)
                if 8 <= bx < W - 8 and 8 <= by < H - 8:
                    out[by - 7:by + 7, bx - 5:bx + 5] = vision.SATURATOR_RGB
        if vision.view() is vision.VIEWS["overview"] and vision.cv2 is not None:
            out = vision.unflatten(out)     # the real camera leans a little
        return out, self.x, self.z

    def frame(self) -> np.ndarray:
        self.sleep(self.world.grab_seconds)
        out, x, z = self._picture()
        out[:15] = 30
        if self.world.hidden and random.Random(int(self.t * 2)).random() < self.world.hidden:
            out[np.abs(out.astype(int) - vision.SATURATOR_RGB).max(axis=2) < 40] = 120
        # The pollen counter's digits change while we gather, and stand still off the field.
        on = self.on_field(self.x, self.z)
        digits = np.random.default_rng(int(self.t * 20) if on else 0).random((10, 60)) < 0.4
        out[4:14, W // 2 + 8:W // 2 + 68][digits] = 255
        dx, dy = self.cfg.capture.backpack_offset
        colour = dict(vision.BACKPACK_COLORS)[50]
        out[max(0, dy - 2):dy + 2, W // 2 + dx - 3:W // 2 + dx + 4] = colour
        self.shots.append((out, x, z, self.zoom))
        return out

    # -------------------------------------------------- the token finder
    @property
    def hasty(self) -> int:
        """Stacks of haste right now."""
        most, every = self.world.haste, self.world.haste_every
        if not every:
            return most
        return min(most, int((self.t - 1000.0) / every) % (most + 4))

    @property
    def speed(self) -> float:
        """How many times our walkspeed we go."""
        return self.own_speed * SpeedBuffs(self.hasty).factor(self.cfg.character.walkspeed)

    def read_speed_buffs(self, _frame) -> SpeedBuffs:
        """What the buff bar shows: now and then no haste for two seconds."""
        unseen = random.Random(f"{self.seed} {int(self.t / 2)}").random() < self.world.haste_unseen
        return SpeedBuffs(0 if unseen else self.hasty)

    def hiccup(self) -> float:
        """How much longer than usual a look takes: mostly not at all."""
        slow = self.world.hiccups and self.rng.random() < self.world.hiccups
        return self.rng.uniform(0.2, 1.0) if slow else 0.0

    def turned(self, key: str) -> None:
        self.yaw += {".": 1, ",": -1}.get(key, 0)

    @staticmethod
    def _on_screen(x: float, y: float) -> tuple[float, float]:
        return vision.flat_point(x, y, (H, W), back=True) \
            if vision.view() is vision.VIEWS["overview"] else (x, y)

    def detect(self, frame) -> list[Token]:
        world, rng = self.world, self.rng
        a = math.radians(45 * self.yaw)
        ca, sa = math.cos(a), math.sin(a)
        reach = float("inf") if self.roaming else getattr(self.cfg.ai, "hop_reach", 8.0)
        out = []
        scale = STUDS_PER_PIXEL / self.zoom
        for d in self.drops:
            if d.taken or d.dies <= self.t:
                continue
            dx, dz = d.x - self.x, d.z - self.z
            if math.hypot(dx, dz) <= reach:
                d.reach = d.reach or d.seen
            sx = (dx * ca - dz * sa + rng.gauss(0, world.aim_error)) / scale + 0.5 * W
            sy = ANCHOR[1] * H - (dx * sa + dz * ca + rng.gauss(0, world.aim_error)) / scale
            sx, sy = self._on_screen(sx, sy)
            if not (0.03 * W < sx < 0.97 * W and 0.12 * H < sy < 0.9 * H):
                continue
            d.in_view = True
            if rng.random() < world.recall:
                d.seen = True
                d.reach = d.reach or math.hypot(dx, dz) <= reach
                out.append(Token(int(sx), int(sy), 8, "generic" if d.kind == "other" else d.kind,
                                 self._sureness(d.kind)))
        for x, z, kind, until in self.flashes:
            sx, sy = self._on_screen((x - self.x) / scale + 0.5 * W, ANCHOR[1] * H - (z - self.z) / scale)
            if until > self.t and 0.03 * W < sx < 0.97 * W and 0.12 * H < sy < 0.9 * H \
                    and self.noise.random() < world.recall:
                out.append(Token(int(sx), int(sy), 8, kind, self.noise.uniform(0.4, 0.95)))
        for x, z in self.signs:
            dx, dz = x - self.x, z - self.z
            sx, sy = self._on_screen(dx / STUDS_PER_PIXEL + 0.5 * W,
                                     ANCHOR[1] * H - dz / STUDS_PER_PIXEL)
            if self.roaming and 0.03 * W < sx < 0.97 * W and 0.12 * H < sy < 0.9 * H \
                    and rng.random() < world.recall:
                out.append(Token(int(sx), int(sy), 8, "generic", 0.7))
        for n in range(world.bees):
            if self.roaming and rng.random() < world.bee_share:
                bx = self.x + 22 * math.sin(self.t * (0.9 + 0.13 * n) + n * 1.7)
                bz = self.z + 16 * math.sin(self.t * (1.1 + 0.11 * n) + n * 2.9)
                sx, sy = self._on_screen((bx - self.x) / STUDS_PER_PIXEL + 0.5 * W,
                                         ANCHOR[1] * H - (bz - self.z) / STUDS_PER_PIXEL)
                out.append(Token(int(sx), int(sy), 8, "generic", rng.uniform(0.4, 0.75)))
        if rng.random() < world.false_per_look:
            out.append(Token(rng.randint(20, W - 20), rng.randint(50, H - 40), 8, "honey", 0.5))
        if not self.roaming:            # the roaming walk looks while it walks (PretendLooker)
            self.sleep(world.look_seconds)
        return out

    def _sureness(self, kind: str) -> float:
        """The finder's confidence in a real token. Links are the plainest: on film 3 in 4 get 0.75
        and more, so they do in the worlds made after the films."""
        sure = self.rng.uniform(0.5, 0.95)
        return 0.5 + 0.49 * math.sqrt((sure - 0.5) / 0.45) if kind == "token link" and self.world.flashes else sure

    # ---------------------------------------------------------- scoring
    def finish(self) -> Score:
        s = self.score
        if not self.arrived:
            self.arrived = True
            self.went_off("never got onto the field: ended")
        prios = priorities_for(self.cfg.ai)
        s.points = sum(prios.get("generic" if d.kind == "other" else d.kind, 10)
                       for d in self.drops if d.taken) / 100
        floor = self.cfg.ai.min_priority
        for d in self.drops:
            if d.dies > self.t and not d.taken:
                continue                # still lying there when the trip ended
            prio = prios.get("generic" if d.kind == "other" else d.kind, 10)
            s.in_view += d.in_view
            s.seen += d.seen
            if not d.seen:
                continue
            s.taken += d.taken
            s.collected += d.collected
            if prio >= VALUABLE:
                s.valuable_seen += 1
                s.valuable_taken += d.taken
            if not d.taken:
                s.missed["not worth it (below min_priority)" if prio < floor
                         else "never within hop_reach" if not d.reach
                         else "in reach but not fetched in time"] += 1
        return s


class PretendLooker:
    """The token finder on its own thread, in pretend time."""

    def __init__(self, world: PretendField):
        self.world, self.job, self.ready = world, None, 0.0
        world.roaming = True

    def close(self) -> None:
        pass

    @property
    def idle(self) -> bool:
        return self.job is None

    def start(self, frame, tag) -> None:
        w = self.world
        here = w.x, w.z, w.zoom
        for shot, x, z, zoom in w.shots:
            if shot is frame:
                w.x, w.z, w.zoom = x, z, zoom         # what the picture shows, not where we are by now
        self.job, self.ready = (w.detect(frame), tag), w.now() + w.world.look_seconds
        w.x, w.z, w.zoom = here

    def poll(self):
        if self.job is None or self.world.now() < self.ready:
            return None
        done, self.job = self.job, None
        return done


class PretendEyes:
    """The walk's looks on their own thread, in pretend time."""

    def __init__(self, world: PretendField):
        self.world, self.done, self.ready = world, None, 0.0

    def close(self) -> None:
        pass

    @property
    def idle(self) -> bool:
        return self.done is None

    def start(self, see) -> None:
        grab, self.world.world = self.world.world, \
            dataclasses.replace(self.world.world, grab_seconds=0.0)
        try:
            self.done = see()
        finally:
            self.world.world = grab
        self.ready = self.world.now() + grab.see_seconds + self.world.hiccup()

    def poll(self):
        if self.done is None or self.world.now() < self.ready:
            return None
        done, self.done = self.done, None
        self.world.sleep(self.world.world.think_seconds)
        return done


class _SimInput(FakeInput):
    def __init__(self, world: PretendField):
        super().__init__(0.0)
        self.world = world

    def _raw_key(self, key: str, down: bool) -> None:
        super()._raw_key(key, down)
        self.world.pressed(key, down)
        if down:
            self.world.turned(key)
            if key == str(self.world.cfg.gather.sprinkler_slot):
                self.world.saturators.append((self.world.x, self.world.z))


def _slot(name: str, minutes: float) -> FieldSlot:
    """An AI slot, whichever settings this version of FieldSlot has."""
    known = {f.name for f in dataclasses.fields(FieldSlot)}
    want = {"name": name, "pattern": "ai", "gather_minutes": minutes, "max_backpack": 100}
    return FieldSlot(**{k: v for k, v in want.items() if k in known})


@contextlib.contextmanager
def _patched(module, **values):
    old = {k: getattr(module, k) for k in values}
    try:
        for k, v in values.items():
            setattr(module, k, v)
        yield
    finally:
        for k, v in old.items():
            setattr(module, k, v)


def run_trip(name: str, cfg: Config | None = None, world: World | None = None,
             minutes: float = 3.0, seed: int = 0) -> Score:
    """One gather trip on the pretend ``name`` field with the real gather code."""
    from ..game import Game
    from ..state import State
    from ..tasks import gather

    cfg = Config.from_dict((cfg or Config()).to_dict())
    cfg.ai.studs_per_pixel = STUDS_PER_PIXEL * H / layout.HIGH
    cfg.character.haste_compensation = bool(world and world.haste)
    cfg.training.log_trips = cfg.training.auto_tune = cfg.training.record_frames = False
    cfg.convert.max_backpack = 100
    cfg.convert.max_minutes = 0
    cfg.hotbar = []
    walk = [f.walk for f in cfg.gather.fields][:1]
    cfg.gather.fields = [_slot(name, minutes)]
    if walk:
        cfg.gather.fields[0].walk = walk[0]     # a fixed pattern, if that's what is tried
    world = world or World()
    if world.land:
        from .land import LandField
        pretend = LandField(world.missed or name, cfg, world, seed)
    else:
        pretend = PretendField(name, cfg, world, seed)
    control = Control(clock=pretend.now, sleeper=pretend.sleep)
    pretend.inp = inp = _SimInput(pretend)
    left = []

    def leave(*_a, **_k):
        pretend.gathering = False

    def go_home(method="walk"):
        leave()
        if method != "walk":
            return      # a reset starts from anywhere
        # The route home is walked blind from where the route here ended.
        # That's made for where the route usually ends. Which way we see no
        # edge of the field, where this trip landed is the best we can do.
        usual = pretend.land.start if pretend.world.land else pretend.home
        spot = constants.FIELDS[name].get("home", (0, 0))
        off = math.hypot(*(min(abs(at - a - on), abs(at - b - on)) for at, a, b, on in
                           zip((pretend.x, pretend.z), usual, pretend.home, spot)))
        if off > ASTRAY and pretend.world.land:
            pretend.score.astray = 1
            pretend.score.story.append(f"began the way home {off:.0f} studs from its start, "
                                       f"at ({pretend.x:.0f}, {pretend.z:.0f})")

    with tempfile.TemporaryDirectory() as tmp:
        game = Game(cfg=cfg, inp=inp, screen=FakeScreen(pretend.frame, (W, H)), control=control,
                    state=State(Path(tmp) / "state.json", clock=pretend.now),
                    routes=RouteBook(Path(tmp) / "routes", None), debug_dir=Path(tmp) / "debug")
        if world.quest:
            # As the quest log leaves it: live, Dec 29, a slip in reading it ended every trip.
            game.quest_tokens = frozenset({world.quest})
            cfg.quests.bucko_bee = True
            petals = world.quest.endswith("petal")
            game.quests = {"bucko_bee": Quest("bucko_bee", "petals" if petals else "tokens", [
                Objective("petals", world.quest.split()[0], tokens=world.quest) if petals
                else Objective("collect", "any", tokens=world.quest)])}
        def go(_name, sprinklers=False, **_k):
            pretend.bare = not sprinklers
            return True
        game.go_to_field = go
        game.place_sprinklers = lambda *_a, **_k: None
        game.return_to_hive = go_home
        game.convert = lambda *_a, **_k: None
        game.reset_character = lambda *_a, **_k: (left.append(1), leave())
        # Gather draws its own random numbers; seed them so runs can be compared.
        dice = types.SimpleNamespace(Random=lambda *_a: random.Random(seed))
        visits: list = []

        def visit(*args):
            visits.append(trip(*args))
            pretend.trip = visits[-1]
            return visits[-1]

        trip = gather.GatherTrip
        fields = dict(constants.FIELDS)
        signs = blooms.find_blooms if not world.blooms else pretend.air.signs
        if world.land:
            fields[name] = fields[name] | {"arrive": pretend.land.start}
        with _patched(constants, FIELDS=fields), \
                _patched(buffs, read_speed_buffs=pretend.read_speed_buffs), \
                _patched(blooms, find_blooms=signs), \
                _patched(gather, create_detector=lambda *_a, **_k: pretend, random=dice, GatherTrip=visit,
                      QUEST_MINUTES=0, TOKEN_MINUTES=0, LAST_TOKEN_MINUTES=0,     # trips as long as asked
                      create_looker=lambda _d: PretendLooker(pretend),
                      create_eyes=lambda: PretendEyes(pretend)):
            gather.GatherTask().run(game)
    score = pretend.finish()
    score.aimless = sum(t.aimless for t in visits)
    score.lost = len(left)
    if left and not score.left:
        score.false_alarms = 1
        score.story.append(f"given up on the field at ({pretend.x:.0f}, {pretend.z:.0f}) "
                           f"after {score.seconds:.0f} s")
    score.story = [f"seed {seed}: {line}" for line in score.story]
    return score


def _job(args) -> tuple[str, Score]:
    logging.disable(logging.WARNING)
    return args[0], run_trip(*args)


def run_fields(names: list[str] | None = None, cfg: Config | None = None,
               world: World | None = None, minutes: float = 3.0, trips: int = 4,
               seed: int = 0, workers: int = 1) -> dict[str, Score]:
    """``trips`` trips per field; the same seeds every time, so runs compare."""
    names = names or list(constants.FIELDS)
    jobs = [(n, cfg, world, minutes, seed + 1000 * i + k)
            for i, n in enumerate(names) for k in range(trips)]
    out = {n: Score() for n in names}
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(workers) as pool:
            results = list(pool.map(_job, jobs))
    else:
        results = [(j[0], run_trip(*j)) for j in jobs]
    for n, s in results:
        out[n].add(s)
    return out


def total(scores: dict[str, Score]) -> Score:
    out = Score()
    for s in scores.values():
        out.add(s)
    return out


def report(scores: dict[str, Score]) -> str:
    lines = [HEADER]
    lines += [f"{n:22s} {s.line()}" for n, s in scores.items()]
    t = total(scores)
    lines.append(f"{'all':22s} {t.line()}")
    n = sum(t.missed.values())
    if n:
        lines.append("Seen but not taken: " + ", ".join(
            f"{why} {100 * c / n:.0f}%" for why, c in t.missed.most_common()))
    return "\n".join(lines)


def gathering(scores: dict[str, Score]) -> str:
    """What it picked up, and how well it kept to the best of it. ``points``
    weighs every token by its priority."""
    lines = [f"{'':14s} points/min tokens/min  best aimless turns/min backs/min sets/min all three  mark avg stacks at ten"]
    for n, s in [*scores.items(), ("all", total(scores))]:
        lines.append(f"{n:14s} {s.purpose()}")
    return "\n".join(lines)


def ranking(scores: dict[str, Score]) -> str:
    """The traced fields, the ones that are lost most often first."""
    lines = [f"{'':14s} trips  left  given up  home astray  off field  walls/min  takes  still"]
    order = sorted(scores.items(), key=lambda k: (-(k[1].left + k[1].false_alarms + k[1].astray) / max(k[1].trips, 1),
                                                  -k[1].off_field_share))
    for n, s in [*order, ("all", total(scores))]:
        lines.append(f"{n:14s} {s.trips:5d} {s.left:5d} {s.false_alarms:9d} {s.astray:12d} {s.off_field_share:9.1f}% "
                     f"{s.walls_per_minute:10.2f} {s.takes:5.0f}% "
                     f"{s._share(s.standing, s.seconds):5.1f}%")
    lines += [f"  {n}, {what}" for n, s in order for what in s.story]
    return "\n".join(lines)
