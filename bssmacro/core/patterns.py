"""Gather patterns.

Each pattern is a function that returns waypoints in a unit box, where x and
z run from -1 to 1 across the field's half width and half depth, and (0, 0)
is the field center where the sprinkler goes. :func:`build_pattern` scales,
rotates, mirrors and clamps the waypoints into studs for one field.

The patterns defined here are original. Natro Macro's patterns (CornerXSnake,
SuperCat, Auryn, e_lol...) are also registered, traced from their original
files by :mod:`natro_patterns`; those are measured in tiles rather than in
the unit box. Add your own by decorating a function with ``@pattern("name")``;
it shows up in the GUI and in config validation.
"""

from __future__ import annotations

import math
from typing import Callable

Point = tuple[float, float]
PATTERNS: dict[str, Callable[[int], list[Point]]] = {}


def pattern(name: str):
    def deco(fn):
        PATTERNS[name] = fn
        return fn
    return deco


@pattern("snake")
def snake(width: int) -> list[Point]:
    """Full-width lanes back and forth from the back edge to the front."""
    lanes = max(2, width * 2)
    pts: list[Point] = []
    for i in range(lanes + 1):
        z = -1 + 2 * i / lanes
        xs = (-1, 1) if i % 2 == 0 else (1, -1)
        pts += [(xs[0], z), (xs[1], z)]
    return pts + list(reversed(pts))[1:]


@pattern("cornersnake")
def cornersnake(width: int) -> list[Point]:
    """Snake lanes in each quadrant, finishing at the center each time."""
    pts: list[Point] = []
    lanes = max(2, width)
    for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        for i in range(lanes + 1):
            z = sz * i / lanes
            xs = (0, sx) if i % 2 == 0 else (sx, 0)
            pts += [(xs[0], z), (xs[1], z)]
        pts.append((0, 0))
    return pts


@pattern("spiral")
def spiral(width: int) -> list[Point]:
    """Square spiral out from the center and back in."""
    rings = max(2, width + 1)
    out: list[Point] = [(0, 0)]
    for r in range(1, rings + 1):
        a = r / rings
        out += [(-a, -a), (a, -a), (a, a), (-a, a), (-a, -a)]
    return out + list(reversed(out))[1:]


@pattern("squares")
def squares(width: int) -> list[Point]:
    """Growing squares around the center, returning to it between each."""
    n = max(2, width + 1)
    pts: list[Point] = []
    for i in range(1, n + 1):
        a = i / n
        pts += [(0, 0), (a, 0), (a, a), (-a, a), (-a, -a), (a, -a), (a, 0)]
    pts.append((0, 0))
    return pts


@pattern("zigzag")
def zigzag(width: int) -> list[Point]:
    """Diagonal teeth across the field, then back along the other diagonal."""
    teeth = max(2, width * 2)
    there = [(-1 + 2 * i / teeth, 1 if i % 2 else -1) for i in range(teeth + 1)]
    back = [(1 - 2 * i / teeth, -1 if i % 2 else 1) for i in range(teeth + 1)]
    return there + back


@pattern("diamond")
def diamond(width: int) -> list[Point]:
    """Nested diamonds, outer to inner."""
    rings = max(1, width)
    pts: list[Point] = []
    for r in range(rings, 0, -1):
        a = r / rings
        pts += [(0, -a), (a, 0), (0, a), (-a, 0), (0, -a)]
    pts.append((0, 0))
    return pts


@pattern("figure8")
def figure8(width: int) -> list[Point]:
    """A smooth figure eight sampled into short segments."""
    steps = 16 + 4 * max(1, width)
    return [(math.sin(2 * math.pi * t / steps),
             math.sin(4 * math.pi * t / steps)) for t in range(steps + 1)]


@pattern("lines")
def lines(width: int) -> list[Point]:
    """Long forward and back strokes across the field depth."""
    lanes = max(2, width * 2)
    pts: list[Point] = []
    for i in range(lanes + 1):
        x = -1 + 2 * i / lanes
        zs = (-1, 1) if i % 2 == 0 else (1, -1)
        pts += [(x, zs[0]), (x, zs[1])]
    return pts


@pattern("orbit")
def orbit(width: int) -> list[Point]:
    """Tight circles around the sprinkler; good for small hives."""
    steps = 12
    r = min(1.0, 0.25 + 0.15 * width)
    pts = [(r * math.cos(2 * math.pi * t / steps),
            r * math.sin(2 * math.pi * t / steps)) for t in range(steps + 1)]
    return pts + [(0, 0)]


@pattern("stationary")
def stationary(width: int) -> list[Point]:
    """Stay on the sprinkler with a small shuffle so tokens still collect."""
    d = 0.08
    return [(0, 0), (d, 0), (0, d), (-d, 0), (0, -d), (0, 0)]


def _register_natro() -> None:
    from . import natro_patterns

    for natro_name in natro_patterns.NATRO_NAMES:
        def fn(width: int, size: float = 1.0, _n=natro_name) -> list[Point]:
            return natro_patterns.trace(_n, size=size, reps=width)
        fn.absolute = True  # waypoints are studs, not the unit box
        fn.__doc__ = f"Natro Macro's {natro_patterns.NATRO_NAMES[natro_name]} pattern."
        PATTERNS[natro_name] = fn


_register_natro()


def _centered(points: list[Point]) -> list[Point]:
    """Shift points so their bounding box is centred on the sprinkler."""
    xs = [p[0] for p in points]
    zs = [p[1] for p in points]
    cx = (min(xs) + max(xs)) / 2
    cz = (min(zs) + max(zs)) / 2
    return [(x - cx, z - cz) for x, z in points]


def _rotate(p: Point, degrees: int) -> Point:
    x, z = p
    return {0: (x, z), 90: (z, -x), 180: (-x, -z), 270: (-z, x)}[degrees % 360]


def build_pattern(name: str, field_size: tuple[float, float], *, size: float = 1.0,
                  width: int = 3, rotation: int = 0, invert: bool = False,
                  shift: Point = (0.0, 0.0), margin: float = 2.0) -> list[Point]:
    """Return absolute waypoints in studs, relative to the field center.

    Waypoints are clamped to the field so the pattern never walks the player
    off the edge, whatever the size multiplier or shift.
    """
    if name not in PATTERNS:
        raise KeyError(f"Unknown pattern '{name}'")
    half_w = max(1.0, field_size[0] / 2 - margin)
    half_d = max(1.0, field_size[1] / 2 - margin)
    fn = PATTERNS[name]
    absolute = getattr(fn, "absolute", False)
    # Natro patterns are in studs already; ``size`` is Natro's size setting.
    raw = _centered(fn(width, size)) if absolute else fn(width)
    out: list[Point] = []
    for ux, uz in raw:
        if invert:
            ux = -ux
        rx, rz = _rotate((ux, uz), rotation)
        if absolute:
            x, z = rx + shift[0], rz + shift[1]
        else:
            x = rx * half_w * size + shift[0]
            z = rz * half_d * size + shift[1]
        out.append((max(-half_w, min(half_w, x)), max(-half_d, min(half_d, z))))
    return out


def pattern_length(points: list[Point], start: Point = (0.0, 0.0)) -> float:
    """Total walking distance of a waypoint list in studs."""
    total = 0.0
    prev = start
    for p in points:
        total += math.dist(prev, p)
        prev = p
    return total
