"""Blooms, their petals and lobs in the pretend field.

What the films of Dec 21-23 show is copied: a bloom's 20 seconds, the size and
colours of its petals, that they burst out within half a second, some 12 to 22
studs, then come down nearly on the spot and are gone 2 to 3 seconds after the
pop. (Four pops, a look every 0.4 s, so roughly.) How high up we touch one, how
a lob flies (no picture of one yet: they came with the update of Dec 25) and how
much pollen a bloom takes are guesses. So compare versions with it; don't quote
its rates.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import numpy as np

from ..core import blooms, vision
from ..core.tokens import Token

cv2 = vision.cv2

COLOURS = {0: (235, 30, 28), 131: (62, 26, 138), 96: (18, 150, 190), 113: (30, 50, 215), 58: (40, 225, 25)}
CAUGHT, REACH = 3.0, 8.0        # studs aside, and up, that we touch things in the air
BESIDE = 8.0                    # studs from a bloom that our pollen counts for it
CHAIN = 60.0                    # seconds after the first that new ones still grow
FLIGHT = 2.7                    # seconds a petal flies
FLUNG = 0.25                    # ... in which it covers two thirds of its way out
OUT = 12.0, 22.0                # studs from the bloom that it comes down
HOPS = (1.3, 14.0), (0.9, 7.0), (0.6, 3.0)      # seconds and studs up of a lob's throw and two bounces


@dataclass
class _Bloom:
    x: float
    z: float
    level: int
    born: float
    first: float
    hue: int
    needs: float                # seconds of gathering beside it
    got: float = 0.0


@dataclass
class _Thing:
    x: float
    z: float
    vx: float
    vz: float
    born: float
    hops: tuple                 # (seconds, studs up) of each arc
    hue: int | None = None      # a petal's; None for a lob
    turn: float = 0.0

    @property
    def lasts(self) -> float:
        return sum(h[0] for h in self.hops)

    def at(self, t: float) -> tuple[float, float, float]:
        t = max(0.0, t - self.born)
        out = t if self.hue is None else FLUNG * (1 - math.exp(-t / FLUNG))
        x, z = self.x + self.vx * out, self.z + self.vz * out
        for long, up in self.hops:
            u = t / long
            if u < 1 and self.hue is not None:
                return x, z, 6.75 * up * u * (1 - u) ** 2       # a leaf comes down slower than it went up
            if u < 1:
                return x, z, 4 * up * u * (1 - u)
            t -= long
        return x, z, 0.0


class PretendAir:
    def __init__(self, land, seed: int):
        self.land, self.world = land, land.world
        self.rng = random.Random(f"air {seed}")     # its own, so that trips without stay as they were
        self.blooms: list[_Bloom] = []
        self.things: list[_Thing] = []
        self.next = land.t + (self.rng.expovariate(self.world.blooms / 60) if self.world.blooms else math.inf)
        self.lobbed: set[int] = set()

    def _grow(self, level: int, first: float, hue: int | None = None) -> None:
        land, rng = self.land, self.rng
        for _ in range(50):
            x, z = rng.uniform(-land.hx + 4, land.hx - 4), rng.uniform(-land.hz + 4, land.hz - 4)
            if land.on_field(x, z):
                self.blooms.append(_Bloom(x, z, level, land.t, first, self._hue() if hue is None else hue,
                                          rng.uniform(0.3, 2.5)))
                land.score.blooms += 1
                return

    def _hue(self) -> int:
        hues, quest = list(COLOURS), self.world.quest
        if not quest.endswith("petal"):
            return self.rng.choice(hues)
        wanted = {"red": 0, "blue": 113}.get(quest.split()[0], 58)
        return wanted if self.rng.random() < self.world.counting else self.rng.choice([h for h in hues if h != wanted])

    def step(self, dt: float) -> None:
        land, rng, t = self.land, self.rng, self.land.t
        while t >= self.next:
            self.next += rng.expovariate(self.world.blooms / 60)
            self._grow(rng.randint(1, 3), t)
        for b in list(self.blooms):
            b.got += dt * (math.hypot(b.x - land.x, b.z - land.z) <= BESIDE)
            if b.got < b.needs and t - b.born < blooms.LASTS:
                continue
            self.blooms.remove(b)
            if b.got < b.needs:
                continue
            land.score.popped += 1
            # 3 at level 1, 11 at level 20 (bssdirectory.com/tool/bloom-guide)
            n, a = 3 + round(8 * min(19, b.level - 1) / 19), rng.uniform(0, math.tau)
            for k in range(n):
                far, way = rng.uniform(*OUT), a + math.tau * k / n
                self.things.append(_Thing(b.x, b.z, math.cos(way) * far / FLUNG, math.sin(way) * far / FLUNG, t,
                                          ((FLIGHT, rng.uniform(8, 22)),), b.hue, rng.uniform(0, 6)))
            land.score.petals += n
            if t - b.first < CHAIN:
                self._grow(b.level + 1, b.first, b.hue)         # of the same colour (the guides)
        for d in land.drops if self.world.lobs else ():
            if d.taken and not d.collected and id(d) not in self.lobbed:
                self.lobbed.add(id(d))
                if rng.random() < self.world.lobs:
                    a, v = rng.uniform(0, math.tau), rng.uniform(6, 16)
                    self.things.append(_Thing(d.x, d.z, v * math.cos(a), v * math.sin(a), t, HOPS))
                    land.score.lobs += 1
        for o in list(self.things):
            x, z, up = o.at(t)
            # What we threw ourselves has to get away from us first.
            if up <= REACH and t - o.born > 0.4 and math.hypot(x - land.x, z - land.z) <= CAUGHT:
                self.things.remove(o)
                if o.hue is None:
                    land.score.lobs_caught += 1
                else:
                    land.score.petals_caught += 1
                    land.score.petals_counted += o.hue == {"red petal": 0, "blue petal": 113}.get(self.world.quest)
            elif t - o.born >= o.lasts:
                self.things.remove(o)

    # -------------------------------------------------------- how it looks
    def _pixel(self, x: float, z: float, up: float, zoom: float) -> tuple[float, float]:
        from .land import CAMERA
        from .sim import ANCHOR, STUDS_PER_PIXEL, H, W

        k = 1 / max(0.2, 1 - up * zoom / CAMERA) * zoom / STUDS_PER_PIXEL
        return self.land._on_screen(ANCHOR[0] * W + (x - self.land.x) * k, ANCHOR[1] * H - (z - self.land.z) * k)

    def tokens(self) -> list[Token]:
        """Lobs, as the token finder sees them."""
        from .sim import H, W

        out = []
        for o in self.things:
            if o.hue is None and self.rng.random() < self.world.recall:
                x, z, up = o.at(self.land.t)
                e = self.world.aim_error
                sx, sy = self._pixel(x + self.rng.gauss(0, e), z + self.rng.gauss(0, e), up, self.land.zoom)
                if 0.03 * W < sx < 0.97 * W and 0.12 * H < sy < 0.9 * H:
                    out.append(Token(int(sx), int(sy), 8, "bomb", self.rng.uniform(0.5, 0.95)))
        return out

    def signs(self, frame: np.ndarray) -> list[blooms.Bloom]:
        """What core/blooms.py would read in this picture: it's too small for letters."""
        from .sim import H, W

        land, out = self.land, []
        for shot, x, z, zoom in land.shots:
            if shot is not frame:
                continue
            here, (land.x, land.z) = (land.x, land.z), (x, z)
            for b in self.blooms:
                sx, sy = self._pixel(b.x + self.rng.gauss(0, 0.5), b.z + self.rng.gauss(0, 0.5), 0.0, zoom)
                if 0.02 * W < sx < 0.98 * W and 0.12 * H < sy < 0.88 * H and self.rng.random() < 0.86:
                    out.append(blooms.Bloom(sx, sy, max(0.0, blooms.LASTS - land.t + b.born), b.got / b.needs,
                                            [(b.hue, 200, 200, 0.6)]))
            land.x, land.z = here
        return out

    def draw(self, out: np.ndarray, at) -> None:
        def leaf(u, v, long, turn, colour):
            wide = long * 0.72
            a = np.linspace(0, math.tau, 24, endpoint=False)
            px, py = np.cos(a) * long / 2, np.sin(a) * wide / 2
            py *= np.where(px < 0, 1 - (np.abs(px) / (long / 2)) ** 2 * 0.4, 1.0)       # one end is pointed
            c, s = math.cos(turn), math.sin(turn)
            pts = np.stack([u + px * c - py * s, v + px * s + py * c], 1)
            cv2.fillPoly(out, [pts.round().astype(np.int32)], colour, cv2.LINE_AA)

        size = blooms.LENGTH * vision.VIEWS["overview"]["studs_per_pixel"]
        for b in self.blooms:
            (u, v), (u1, _v) = at(b.x, b.z, 0.0), at(b.x + 1.0, b.z, 0.0)
            for k in range(3):
                a = 0.5 + math.tau * k / 3
                leaf(u + math.cos(a) * 2.6 * (u1 - u), v + math.sin(a) * 2.6 * (u1 - u), 3.6 * (u1 - u), a,
                     COLOURS[b.hue])
            cv2.circle(out, (int(u), int(v)), max(1, int(1.3 * (u1 - u))), (250, 205, 130), -1, cv2.LINE_AA)
        for o in self.things:
            x, z, up = o.at(self.land.t)
            (u, v), (u1, _v) = at(x, z, up), at(x + 1.0, z, up)
            if o.hue is not None:
                # Edge on to us now and then, never quite.
                k = 0.75 + 0.25 * math.cos(o.turn + 3 * (self.land.t - o.born))
                leaf(u, v, size * (u1 - u) * k, o.turn, COLOURS[o.hue])
            else:
                cv2.circle(out, (int(u), int(v)), max(1, int(1.7 * (u1 - u))), (240, 240, 240), -1, cv2.LINE_AA)

