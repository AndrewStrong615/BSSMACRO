"""The pretend field with the real map round it (see :mod:`.lands`).

Walking off an edge drops us onto the ground below, where there is no way
back up; walls and rocks stop us; what stands tall hides the ground beside it
and pushes the camera in when it comes between the camera and us, as Roblox
does. Flowers get used up where we walk, and key presses and pictures arrive
late.
"""

from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .. import constants
from ..config import Config
from ..core import vision
from ..core.tokens import Token
from . import lands
from .air import PretendAir
from .sim import ANCHOR, HIVE_DROPS, H, STUDS_PER_PIXEL, W, PretendField, World
from .sim import DROPS as sim_drops

cv2 = vision.cv2

# What bees drop with a Precise Bee among them. Its rings aren't tokens: they
# come with each Target Practice token taken.
DROPS = {**{k: n for k, n in sim_drops.items() if k != "precise mark"}, "target practice": 7}
RING = {"orange": (253, 201, 113), "purple": (253, 130, 253)}
ON_RING = 4.2                   # studs from a ring's middle that count as on it
BEAM = {"orange": (240, 190, 120), "purple": (205, 150, 255)}      # from the bee to each ring
COVERED = 0.5                   # seconds something in front of a ring stays there
SEE_THROUGH = 0.25              # how much of the ground shows through a balloon: at 0 the map took them for
                                # holes in the field, and saw an edge ahead in 5% of looks from its middle; live
                                # (41,530 looks, Dec 25) it was 0.3%, and with this it is 0.6%
PLAIN = ("honey", "treat")      # tokens that abilities don't collect
BEE_OFF = 25.0                  # studs from us to the Precise Bee (std dev each way)
STACK_SECONDS = 60.0            # Precision lasts this long after the last stack

TILE = 18                       # pixels a flower's tile is painted with
STUDS = 4.0                     # and how wide it is
REACH = 150                     # studs from the field's middle that the map goes
CAMERA = H / 2 * STUDS_PER_PIXEL / math.tan(math.radians(vision.OVERVIEW_FOV / 2))
STEP_UP, JUMP_UP = 2.2, 7.0     # studs we can walk and jump up
FALL = 3.0                      # a drop from which the field is lost
PETALS = {"white": (238, 240, 228), "red": (218, 45, 32), "blue": (62, 98, 218)}
LEAF_GREEN = (62, 152, 75)
USED_UP = (52, 98, 58)


def _flower(colour: str, how_many: int, turn: int) -> np.ndarray:
    """One tile with one, two or three flowers on it."""
    big = 8
    n = TILE * big
    img = np.empty((n, n, 3), np.uint8)
    img[:] = LEAF_GREEN
    spots = {1: [(0, 0)], 2: [(-.19, -.19), (.19, .19)],
             3: [(-.13, -.24), (-.13, .24), (.22, 0)]}[how_many]
    for sx, sy in spots:
        for _ in range(turn):
            sx, sy = -sy, sx
        cx, cy = n / 2 + sx * n, n / 2 + sy * n
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            cv2.circle(img, (int(cx + dx * .13 * n), int(cy + dy * .13 * n)), int(.115 * n),
                       PETALS[colour], -1)
        cv2.circle(img, (int(cx), int(cy)), int(.07 * n),
                   (230, 235, 250) if colour == "blue" else (235, 190, 60), -1)
    return cv2.resize(img, (TILE, TILE), interpolation=cv2.INTER_AREA)


class _Flowers:
    """A bed of flowers and its picture."""

    def __init__(self, bed: lands.Bed, wide: int, deep: int, rng: np.random.Generator):
        turns = int(rng.integers(0, 2)), int(rng.integers(0, 4))
        self.tiles = {(c, n): _flower(c, n, turns[0] if n == 2 else turns[1] if n == 3 else 0)
                      for c in PETALS for n in (1, 2, 3)}
        colours = np.array([bed.white, bed.red, bed.blue])
        self.colour = rng.choice(list(PETALS), (deep, wide), p=colours / colours.sum())
        self.full = rng.choice([1, 2, 3], (deep, wide), p=np.array(bed.sizes) / sum(bed.sizes))
        self.left = self.full.copy()
        self.goo = np.zeros((deep, wide), np.uint8)
        self.picture = np.zeros((deep * TILE, wide * TILE, 3), np.uint8)
        for i in range(deep):
            for j in range(wide):
                self.paint(i, j)

    def paint(self, i: int, j: int) -> None:
        if self.left[i, j]:
            tile = self.tiles[str(self.colour[i, j]), int(self.left[i, j])]
        else:
            tile = np.full((TILE, TILE, 3), USED_UP, np.uint8)
        if self.goo[i, j]:
            goo = (70, 250, 190) if self.goo[i, j] == 1 else (215, 130, 235)
            tile = (tile * 0.35 + np.array(goo) * 0.65).astype(np.uint8)
        self.picture[i * TILE:(i + 1) * TILE, j * TILE:(j + 1) * TILE] = tile


@dataclass
class _Ring:
    x: float
    z: float
    colour: str
    born: float
    dies: float
    on: bool = False
    hidden: list[bool] = field(default_factory=list)    # by half seconds from when it landed

    def shows(self, t: float) -> bool:
        n = int((t - self.born) / COVERED)
        return self.born <= t < self.dies and not self.on and not (0 <= n < len(self.hidden) and self.hidden[n])


@dataclass
class _Set:
    rings: list[_Ring] = field(default_factory=list)
    bee: tuple[float, float] = (0.0, 0.0)       # where the Precise Bee hovers


class LandField(PretendField):
    DROPS = DROPS

    def __init__(self, name: str, cfg: Config, world: World, seed: int):
        self.name, self.land = name, lands.LANDS[name]
        if world.hive or not world.precise:
            self.DROPS = HIVE_DROPS.get(world.hive, sim_drops)
        super().__init__(name, cfg, world, seed)
        rng, e = self.rng, world.arrival_error
        self.hx, self.hz = lands.half_size(name)
        sx, sz = self.land.start
        for _ in range(50):
            self.home = sx + rng.uniform(-e, e), sz + rng.uniform(-e, e)
            if self.on_field(*self.home):
                break
        if world.beside:
            self.home = self._landing(rng, world.beside, world.about)
        self.arrived = self.on_field(*self.home)
        self.x, self.z = self.home
        self.walls = []
        self.dark = 0.45 if rng.random() < world.night else 1.0
        start = self.t + rng.uniform(5, 60)
        self.hazy = (start, start + 25.0) if rng.random() < world.storm else (0.0, 0.0)
        self.level = float(self._at(self.high, *self.home))
        self.jumped = -9.0
        self.keys: deque = deque([(self.t, frozenset())], maxlen=200)
        self.been: deque = deque([(self.t, self.x, self.z, 0.0)], maxlen=80)
        self.trail: list[tuple[float, float, float]] = []       # once a second or so, for reports
        self.next_use = self.t
        self.air = PretendAir(self, seed)
        self.thrown: list[_Set] = []
        self.strays: list[_Ring] = []
        self.balloons: list[tuple[float, float, float]] = []    # (x, z, until)
        self.chance = random.Random(seed)       # its own, so that strays change nothing else
        self.stacks, self.stacked_at = 0, -math.inf
        self.rings = [(rng.uniform(-30, 30), rng.uniform(-25, 25), rng.uniform(8, 18)) for _ in range(3)]

    # --------------------------------------------------------- the map
    def _paint(self, seed: int) -> np.ndarray:
        rng = np.random.default_rng(seed)
        self.hx, self.hz = lands.half_size(self.name)
        land = self.land
        self.ours = _Flowers(land.bed, round(2 * self.hx / STUDS), round(2 * self.hz / STUDS), rng)
        self.patches = []           # (x0, z1, picture, how much of each pixel counts, level)
        for p in land.patches:
            wide, deep = max(1, round((p.x1 - p.x0) / STUDS)), max(1, round((p.z1 - p.z0) / STUDS))
            if isinstance(p.what, lands.Bed):
                img = _Flowers(p.what, wide, deep, rng).picture
                scale = STUDS / TILE
            else:
                img = np.empty((deep * 4, wide * 4, 3), np.uint8)
                img[:] = p.what
                img = np.clip(img + rng.integers(-1, 2, img.shape), 0, 255).astype(np.uint8)
                scale = STUDS / 4
            mask = np.full(img.shape[:2], 255, np.uint8)
            if p.round:
                mask[:] = 0
                cv2.ellipse(mask, (mask.shape[1] // 2, mask.shape[0] // 2),
                            (mask.shape[1] // 2, mask.shape[0] // 2), 0, 0, 360, 255, -1)
            self.patches.append((p.x0, p.z1, img, mask, scale, p.level))
        self.patches.sort(key=lambda p: p[5])
        self.mask = np.full(self.ours.picture.shape[:2], 255, np.uint8)
        if land.disc:
            for i in range(self.ours.full.shape[0]):
                for j in range(self.ours.full.shape[1]):
                    x, z = (j + .5) * STUDS - self.hx, self.hz - (i + .5) * STUDS
                    if math.hypot(x, z) > self.hx + 1:
                        self.mask[i * TILE:(i + 1) * TILE, j * TILE:(j + 1) * TILE] = 0
        self.things = sorted(land.things + land.solid, key=lambda t: t.top)
        self._levels()
        return self.ours.picture

    def _levels(self) -> None:
        """How high the ground is and what's solid, every stud."""
        n = 2 * REACH
        self.high = np.full((n, n), self.land.level, np.float32)
        xs = np.arange(n) - REACH + 0.5
        xx, zz = np.meshgrid(xs, xs)
        for p in self.land.patches:
            inside = (xx >= p.x0) & (xx <= p.x1) & (zz >= p.z0) & (zz <= p.z1)
            if p.round:
                inside &= ((xx - (p.x0 + p.x1) / 2) / ((p.x1 - p.x0) / 2)) ** 2 \
                    + ((zz - (p.z0 + p.z1) / 2) / ((p.z1 - p.z0) / 2)) ** 2 <= 1
            self.high[inside] = p.level
        ours = (np.abs(xx) <= self.hx) & (np.abs(zz) <= self.hz)
        if self.land.disc:
            ours &= np.hypot(xx, zz) <= self.hx + 1
        self.high[ours] = 0.0
        self.solid_at = np.zeros((n, n), bool)
        for t in self.things:
            if t.bottom < 3.0:
                self.solid_at |= self._inside(t, xx, zz, 1.5) & (self.high < t.top - 2)

    @staticmethod
    def _inside(t: lands.Thing, x, z, grow: float = 0.0):
        cx, cz = (t.x0 + t.x1) / 2, (t.z0 + t.z1) / 2
        rx, rz = (t.x1 - t.x0) / 2 + grow, (t.z1 - t.z0) / 2 + grow
        dx, dz = x - cx, z - cz
        if t.turn:
            a = math.radians(t.turn)
            dx, dz = dx * math.cos(a) + dz * math.sin(a), dz * math.cos(a) - dx * math.sin(a)
        if t.round:
            return (dx / rx) ** 2 + (dz / rz) ** 2 <= 1
        return (abs(dx) <= rx) & (abs(dz) <= rz)

    def _at(self, grid: np.ndarray, x: float, z: float):
        i, j = int(z + REACH), int(x + REACH)
        n = 2 * REACH
        return grid[min(n - 1, max(0, i)), min(n - 1, max(0, j))]

    BRINK = 5       # studs from a drop that a landing beside the field keeps

    def _landing(self, rng, beside: float, about: float = 0.0) -> tuple[float, float]:
        """A spot up to ``beside`` studs outside the field from which we can
        walk or jump onto it, ``about`` studs from where the route usually
        ends or, if all are farther off, among the nearest."""
        n = 2 * REACH
        xs = np.arange(n) - REACH + 0.5
        xx, zz = np.meshgrid(xs, xs)
        ours = (np.abs(xx) <= self.hx) & (np.abs(zz) <= self.hz)
        if self.land.disc:
            ours = np.hypot(xx, zz) <= self.hx + 1
        ok = ours.copy()
        high = np.where(self.solid_at & ~ours, 999.0, self.high)
        for _ in range(int(beside) + 1):        # a stud farther out each time
            wide = ok.copy()
            for dj, di in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                there = np.roll(ok, (di, dj), (0, 1)) & (np.roll(high, (di, dj), (0, 1)) - high <= JUMP_UP)
                wide |= there & (high < 100)
            ok = wide
        ok &= ~ours & (np.hypot(np.maximum(np.abs(xx) - self.hx, 0),
                                np.maximum(np.abs(zz) - self.hz, 0)) >= 4)
        # Nor on the very brink: at the end the walk home starts from there.
        r = self.BRINK
        for dj, di in ((dj, di) for dj in range(-r, r + 1) for di in range(-r, r + 1)):
            ok &= np.roll(self.high, (di, dj), (0, 1)) > self.high - JUMP_UP
        spots = np.argwhere(ok)
        if not len(spots):
            return self.home
        usual = constants.FIELDS.get(self.name, {}).get("arrive")
        if about and usual:
            off = np.hypot(xs[spots[:, 1]] - usual[0], xs[spots[:, 0]] - usual[1])
            spots = spots[off <= max(about, off.min() + 10.0)]
        i, j = spots[rng.randrange(len(spots))]
        return float(xs[j]), float(xs[i])

    def on_field(self, x: float, z: float) -> bool:
        if self.land.disc:
            return math.hypot(x, z) <= self.hx + 1
        return super().on_field(x, z)

    # --------------------------------------------------------- walking
    def pressed(self, key: str, down: bool) -> None:
        held = set(self.keys[-1][1])
        held.add(key) if down else held.discard(key)
        self.keys.append((self.t, frozenset(held)))
        if key == "space" and down:
            self.jumped = self.t

    def _held(self) -> frozenset:
        """The game moves us by the keys as they were a moment ago."""
        return next((keys for t, keys in reversed(self.keys) if t <= self.t - self.world.key_lag),
                    self.keys[0][1])

    def _step(self, dt: float) -> None:
        was = self.level
        super()._step(dt)
        if "o" in self._held():
            self.near = max(1.0, self.near - dt)
        self.been.append((self.t, self.x, self.z, self.level))
        if not self.trail or self.t - self.trail[-1][0] >= 0.5:
            self.trail.append((self.t, self.x, self.z))
        if self.gathering:
            if not self.arrived and self.on_field(self.x, self.z):
                self.arrived = True
            if was - self.level > FALL and not self.on_field(self.x, self.z):
                self.went_off(f"fell {was - self.level:.0f} studs")
            self._use_up()
            self._abilities()
            if self.world.precise:
                self._precision(dt)
            if self.world.strays:
                self._stray(dt)
            if self.world.balloons:
                self._float(dt)
            self.air.step(dt)

    def _walk(self, dx: int, dz: int, dt: float) -> bool:
        """Walk, unless something is in the way; then slide along it."""
        if not (dx or dz):
            return False
        step = self.cfg.character.walkspeed * self.speed * dt / math.hypot(dx, dz)
        climb = JUMP_UP if self.t - self.jumped < 0.7 else STEP_UP
        shut_in = self._at(self.solid_at, self.x, self.z)       # never for good
        for mx, mz in ((dx * step, dz * step), (dx * step, 0.0), (0.0, dz * step)):
            x, z = self.x + mx, self.z + mz
            high = float(self._at(self.high, x, z))
            if (mx or mz) and high - self.level <= climb \
                    and (shut_in or not self._at(self.solid_at, x, z)):
                self.x, self.z, self.level = x, z, high
                return (mx, mz) != (dx * step, dz * step)
        return True

    def _use_up(self) -> None:
        """The flowers round us get smaller as we gather them, and grow back."""
        rng, f = self.rng, self.ours
        while self.t >= self.next_use:
            self.next_use += 0.1
            deep, wide = f.full.shape
            for _ in range(rng.random() < 0.8):      # live, blue flower keeps 3/4 of its flowers
                x, z = self.x + rng.gauss(0, 6), self.z + rng.gauss(0, 6)
                i, j = int((self.hz - z) / STUDS), int((x + self.hx) / STUDS)
                if self.on_field(x, z) and 0 <= i < deep and 0 <= j < wide and f.left[i, j]:
                    f.left[i, j] -= 1
                    f.paint(i, j)
            i, j = rng.randrange(deep), rng.randrange(wide)
            if f.left[i, j] < f.full[i, j] or f.goo[i, j]:
                f.left[i, j] = min(f.full[i, j], f.left[i, j] + 1)
                f.goo[i, j] = 0
                f.paint(i, j)
            if rng.random() < 0.02:         # a gumdrop: a square of goo
                x, z = self.x + rng.gauss(0, 10), self.z + rng.gauss(0, 10)
                i0, j0, kind = int((self.hz - z) / STUDS), int((x + self.hx) / STUDS), rng.randint(1, 2)
                for i in range(max(0, i0 - 1), min(deep, i0 + 3)):
                    for j in range(max(0, j0 - 1), min(wide, j0 + 3)):
                        f.goo[i, j] = kind
                        f.paint(i, j)

    # -------------------------------------------------- the Precise Bee
    def _throw(self) -> None:
        """Three rings, the nearest first; the farthest is the purple one."""
        rng, world, spots = self.rng, self.world, []
        mx, mz = self.x + rng.gauss(0, world.ring_throw), self.z + rng.gauss(0, world.ring_throw)
        for _ in range(200):
            if len(spots) == 3:
                break
            x, z = mx + rng.gauss(0, world.ring_apart), mz + rng.gauss(0, world.ring_apart)
            # They land on stump's brown rim as well, the purple one most of all.
            if self.on_field(x, z) or self.land.disc \
                    and self._at(self.high, x, z) >= self._at(self.high, *self.home) - 2:
                spots.append((math.hypot(x - self.x, z - self.z), x, z))
        if len(spots) < 3:
            return
        self.thrown.append(_Set([
            _Ring(x, z, "purple" if n == 2 else "orange", self.t + 0.3 + n * world.ring_gap,
                  self.t + 0.3 + n * world.ring_gap + world.ring_life,
                  hidden=[rng.random() < world.ring_hidden for _ in range(int(world.ring_life / COVERED) + 1)])
            for n, (_d, x, z) in enumerate(sorted(spots))],
            (self.x + rng.gauss(0, BEE_OFF), self.z + rng.gauss(0, BEE_OFF))))
        self.score.sets += 1

    def _float(self, dt: float) -> None:
        """Balloons come up round us, where the bees are, and stay there."""
        self.balloons = [b for b in self.balloons if self.t < b[2]]
        if len(self.balloons) < self.world.balloons:
            x, z = self.x + self.chance.gauss(0, 18), self.z + self.chance.gauss(0, 18)
            if self.on_field(x, z):
                self.balloons.append((x, z, self.t + self.chance.uniform(20, 40)))
        by = sum(math.dist((self.x, self.z), b[:2]) <= 20.0 for b in self.balloons)
        self.score.shade += dt * min(3, by)

    def _stray(self, dt: float) -> None:
        """Rings of other players' bees, or what looks like one: a single orange one."""
        rng, far = self.chance, self.world.ring_throw
        if rng.random() < self.world.strays * dt / 60:
            x, z = self.x + rng.gauss(0, far), self.z + rng.gauss(0, far)
            if self.on_field(x, z):
                self.strays.append(_Ring(x, z, "orange", self.t, self.t + self.world.ring_life))
        for r in self.strays:
            if not r.on and math.hypot(r.x - self.x, r.z - self.z) <= ON_RING:
                r.on = True
                self.score.strays += 1
        self.strays = [r for r in self.strays if self.t < r.dies]

    def _abilities(self) -> None:
        """What the tokens just taken set off: rings, and what a link collects."""
        for d in list(self.drops):
            if d.taken and d.dies < math.inf:
                d.dies = math.inf
                if d.kind == "target practice" and self.world.precise:
                    self._throw()
                elif d.kind == "token link":
                    self._collect()

    def _precision(self, dt: float) -> None:
        for s in list(self.thrown):
            for r in s.rings:
                if not r.on and r.born <= self.t < r.dies \
                        and math.hypot(r.x - self.x, r.z - self.z) <= ON_RING:
                    r.on = True
                    self.score.rings += 1
                    if all(o.on for o in s.rings):
                        self._collect()
            if self.t < s.rings[-1].dies:
                continue
            self.thrown.remove(s)
            on = [r.on for r in s.rings]
            if all(on):
                self.score.full_sets += 1
                self.stacks, self.stacked_at = min(10, self.stacks + 1), self.t
            self.score.marks += on == [False, False, True]
        if self.t - self.stacked_at > STACK_SECONDS:
            self.stacks = 0
        self.score.stack_seconds += self.stacks * dt
        self.score.ten_seconds += dt * (self.stacks == 10)

    def _collect(self) -> None:
        """A Token Link, or the third ring of a set, takes every ability token
        on the field (the game's wiki, Dec 2026), but no other links."""
        for d in self.drops:
            if not d.taken and d.born <= self.t < d.dies and d.kind not in (*PLAIN, "token link"):
                d.taken = d.collected = True

    def _lying(self) -> list[_Ring]:
        """The rings still in their own colours: they turn green when we're on them."""
        return [r for s in self.thrown for r in s.rings if r.shows(self.t)] \
            + [r for r in self.strays if r.shows(self.t)]

    def detect(self, frame):
        """The token finder takes the rings for tokens that lie on the ground."""
        out = super().detect(frame) + self.air.tokens()
        for r in self._lying():
            sx, sy = self._on_screen((r.x - self.x) * self.zoom / STUDS_PER_PIXEL + ANCHOR[0] * W,
                                     ANCHOR[1] * H - (r.z - self.z) * self.zoom / STUDS_PER_PIXEL)
            if 0.03 * W < sx < 0.97 * W and 0.12 * H < sy < 0.9 * H \
                    and self.rng.random() < self.world.recall:
                out.append(Token(int(sx), int(sy), 18, "precise mark", 0.8))
        return out

    # ------------------------------------------------------ the camera
    def _closer(self, x: float, z: float, level: float) -> float:
        """How many times closer the camera gets because something stands
        between it and us."""
        for k in np.arange(0.06, 1.0, 0.04):
            high = level + 3 + k * CAMERA
            for t in self.things:
                if t.bottom < high < t.top and self._inside(t, x, z - k * CAMERA * vision.OVERVIEW_TILT):
                    return min(5.0, 1.0 / k)
        return 1.0

    def _picture(self):
        # The screenshot shows a moment ago.
        _t, x, z, level = next((b for b in reversed(self.been)
                                if b[0] <= self.t - self.world.picture_lag), self.been[0])
        self.zoom = zoom = max(self.near, self._closer(x, z, level))
        cam = CAMERA / zoom
        fx, fz = x, z - cam * vision.OVERVIEW_TILT      # what's right below the camera
        ox, oy = ANCHOR[0] * W, ANCHOR[1] * H

        def scale(high: float) -> float:
            return cam / max(2.0, cam - (high - level))

        def at(px, pz, high):
            k = scale(high)
            return (ox + (fx + (px - fx) * k - x) * zoom / STUDS_PER_PIXEL,
                    oy - (fz + (pz - fz) * k - z) * zoom / STUDS_PER_PIXEL)

        out = np.empty((H, W, 3), np.uint8)
        out[:] = self.land.ground

        def lay(x0, z1, img, mask, studs, high):
            u, v = at(x0, z1, high)
            k = scale(high) * zoom * studs / STUDS_PER_PIXEL
            if u > W or v > H or u + img.shape[1] * k < 0 or v + img.shape[0] * k < 0:
                return
            m = np.array([[k, 0, u], [0, k, v]], np.float32)
            how = cv2.INTER_AREA if k < 0.7 else cv2.INTER_LINEAR
            there = cv2.warpAffine(mask, m, (W, H), flags=cv2.INTER_NEAREST)
            drawn = cv2.warpAffine(img, m, (W, H), flags=how, borderMode=cv2.BORDER_REPLICATE)
            cv2.copyTo(drawn, there, out)

        def rim(x0, z0, x1, z1, high):
            (u0, v0), (u1, v1) = at(x0 - .6, z1 + .6, high - 1), at(x1 + .6, z0 - 1.2, high - 1)
            cv2.rectangle(out, (int(u0), int(v0)), (int(u1), int(v1)), (18, 62, 34), -1)

        for patch in self.patches:
            lay(*patch)
        if not self.land.disc:
            rim(-self.hx, -self.hz, self.hx, self.hz, 0.0)
        lay(-self.hx, self.hz, self.ours.picture, self.mask, STUDS / TILE, 0.0)
        self._clutter(out, at, zoom, x, z)
        for t in self.things:
            top = min(t.top, level + 0.9 * cam)
            if top <= t.bottom:
                continue
            if t.round:
                a = np.linspace(0, math.tau, 14, endpoint=False)
                px = (t.x0 + t.x1) / 2 + np.cos(a) * (t.x1 - t.x0) / 2
                pz = (t.z0 + t.z1) / 2 + np.sin(a) * (t.z1 - t.z0) / 2
            else:
                px, pz = np.array([t.x0, t.x1, t.x1, t.x0]), np.array([t.z0, t.z0, t.z1, t.z1])
                if t.turn:
                    a, cx, cz = math.radians(t.turn), (t.x0 + t.x1) / 2, (t.z0 + t.z1) / 2
                    dx, dz = px - cx, pz - cz
                    px, pz = cx + dx * math.cos(a) - dz * math.sin(a), cz + dx * math.sin(a) + dz * math.cos(a)
            roof = np.array([at(p, q, top) for p, q in zip(px, pz)])
            foot = np.array([at(p, q, max(t.bottom, level - 1)) for p, q in zip(px, pz)])
            both = np.clip(np.vstack([roof, foot]), -5000, 5000).astype(np.float32)
            side = tuple(int(c * 0.6) for c in t.colour)
            cv2.fillConvexPoly(out, cv2.convexHull(both).astype(np.int32), side)
            cv2.fillConvexPoly(out, cv2.convexHull(both[:len(roof)]).astype(np.int32), t.colour)
        cv2.circle(out, (int(ox), int(oy)), int(2.2 * zoom / STUDS_PER_PIXEL), (95, 65, 50), -1)
        if self.dark < 1:
            lit = [(c, cv2.inRange(out, c, c)) for c in RING.values()]
            out = cv2.convertScaleAbs(out, alpha=self.dark)
            for c, there in lit:            # they glow: live they're as bright at night
                out[there > 0] = c
        if self.hazy[0] <= self.t <= self.hazy[1]:
            out = cv2.convertScaleAbs(out, alpha=0.5)
            out = cv2.add(out, np.full_like(out, (118, 106, 65)))
        if vision.view() is vision.VIEWS["overview"]:
            out = vision.unflatten(out, fill=(0, 0, 0))
        return out, x, z

    def _clutter(self, out, at, zoom, x, z) -> None:
        """The saturator, tokens, bees and rings of light on the ground."""
        def dot(px, pz, r, colour, high=0.0, line=-1):
            u, v = at(px, pz, high)
            if -200 < u < W + 200 and -200 < v < H + 200:
                cv2.circle(out, (int(u), int(v)), max(1, int(r * zoom / STUDS_PER_PIXEL)), colour, line,
                           cv2.LINE_AA)

        for dx, dz, r in self.rings:
            a = self.t * 0.15
            dot(self.home[0] + dx + 8 * math.cos(a + dx), self.home[1] + dz + 8 * math.sin(a + dz), r,
                (225, 240, 225), line=1)
        stands = self.saturators[-1:] or ([] if self.bare else [self.home])
        for high in (0.0, 2.0, 4.0) if stands else ():
            dot(*stands[0], 1.6, vision.SATURATOR_RGB, high)
        for s in self.thrown:
            for r in s.rings:
                if r.born <= self.t < r.dies and not r.on:
                    (a, b), (u, v) = at(*s.bee, 0.0), at(r.x, r.z, 0.0)
                    cv2.line(out, (int(a), int(b)), (int(u), int(v)), BEAM[r.colour],
                             max(2, int(0.45 * zoom / STUDS_PER_PIXEL)), cv2.LINE_AA)
        for r in self._lying():
            u, v = at(r.x, r.z, 0.0)
            if -50 < u < W + 50 and -50 < v < H + 50:
                size = int(3.45 * zoom / STUDS_PER_PIXEL)
                for n in range(4):
                    cv2.ellipse(out, (int(u), int(v)), (size, size), self.t * 60 + n * 90, 0, 62,
                                RING[r.colour],
                                max(2, int(1.5 * zoom / STUDS_PER_PIXEL)))
        for d in self.drops:
            if not d.taken and d.born <= self.t < d.dies:
                dot(d.x, d.z, 1.7, (235, 190, 60) if d.kind == "honey" else (240, 240, 240), 2.0)
                dot(d.x, d.z, 0.9, (40, 40, 40), 2.0)
        self.air.draw(out, at)
        clear = out.copy() if self.balloons else out
        for bx, bz, _until in self.balloons:
            dot(bx, bz, 7.0, (50, 75, 190), 5.0)
        if self.balloons:
            cv2.addWeighted(clear, SEE_THROUGH, out, 1 - SEE_THROUGH, 0, dst=out)
        for bx, bz, _until in self.balloons:
            u, v = at(bx, bz, 5.0)      # its bar is as big however close the camera is
            if 0 <= u < W and 0 <= v < H:
                cv2.rectangle(out, (int(u) - 14, int(v) - 3), (int(u) + 14, int(v) + 3), (22, 105, 35), -1)
        for n in range(12):
            bx = x + 22 * math.sin(self.t * (0.9 + 0.13 * n) + n * 1.7)
            bz = z + 16 * math.sin(self.t * (1.1 + 0.11 * n) + n * 2.9)
            dot(bx, bz, 0.8, ((250, 220, 60), (60, 60, 60), (240, 240, 240))[n % 3], 4.0)

