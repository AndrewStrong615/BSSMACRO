"""Walking shapes for tasks that aren't gathering.

Gathering doesn't use these: in a field the AI picks every step itself (see
:mod:`bssmacro.tasks.gather`), or a script does if the field has one
(:mod:`bssmacro.core.scripts`). These shapes are only for other jobs,
such as sweeping the honeystorm area, circling a mob in a fight and picking
up its loot (:mod:`bssmacro.tasks.collect`).

Each shape is a function that returns waypoints in a unit box, where x and z
run from -1 to 1 across the area's half width and half depth, and (0, 0) is
its centre. :func:`build_pattern` scales, rotates, mirrors and clamps them
into studs.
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


@pattern("orbit")
def orbit(width: int) -> list[Point]:
    """Tight circles around the sprinkler; good for small hives."""
    steps = 12
    r = min(1.0, 0.25 + 0.15 * width)
    pts = [(r * math.cos(2 * math.pi * t / steps),
            r * math.sin(2 * math.pi * t / steps)) for t in range(steps + 1)]
    return pts + [(0, 0)]


def _rotate(p: Point, degrees: int) -> Point:
    x, z = p
    return {0: (x, z), 90: (z, -x), 180: (-x, -z), 270: (-z, x)}[degrees % 360]


def build_pattern(name: str, field_size: tuple[float, float], *, size: float = 1.0,
                  width: int = 3, rotation: int = 0, invert: bool = False,
                  shift: Point = (0.0, 0.0), margin: float = 2.0) -> list[Point]:
    """Return absolute waypoints in studs, relative to the field center.

    Waypoints are clamped to the area so the shape never walks the player
    off its edge, whatever the size multiplier or shift.
    """
    if name not in PATTERNS:
        raise KeyError(f"Unknown pattern '{name}'")
    half_w = max(1.0, field_size[0] / 2 - margin)
    half_d = max(1.0, field_size[1] / 2 - margin)
    out: list[Point] = []
    for ux, uz in PATTERNS[name](width):
        if invert:
            ux = -ux
        rx, rz = _rotate((ux, uz), rotation)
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
