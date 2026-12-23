"""Plays the pictures saved from a live round through the real gatherer.

A film can't answer to what the gatherer decides now, so it isn't a rerun of
the trip. At every picture the gatherer is put where the log says it was and
looks at that picture; a test then checks what it makes of it: where it thinks
it is safe to walk, whether it notices a mob, whether it gives up the trip.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from bssmacro.core import vision
from bssmacro.proving import cases
from bssmacro.tasks.gather import Coverage
from bssmacro.tasks.roam import Roamer

_ROAM = re.compile(r"^(\d\d):(\d\d):(\d\d) \w+\s+Roam at \((-?[\d.]+), (-?[\d.]+)\)")


def frames(folder: str) -> list[str]:
    names = cases.frame_names(folder)
    if not names:
        pytest.skip(f"no pictures in {folder}: git fetch origin claude/live-frames")
    return names


def stamp(name: str) -> str:
    """``064012_076`` from ``cactus_fall_064012_076.png``: when it was taken."""
    return re.search(r"(\d{6}_\d{3})\.\w+$", name)[1]


def taken(name: str) -> float:
    """The same in seconds since midnight."""
    t = stamp(name)
    return int(t[:2]) * 3600 + int(t[2:4]) * 60 + int(t[4:6]) + int(t[7:]) / 1000


def places(log: str) -> list[tuple[float, float, float]]:
    """(when, x, z) of every look in a log. It only gives whole seconds, so
    the looks of one second are spread over it."""
    seconds: dict[int, list[tuple[float, float]]] = {}
    for line in cases.text(log).splitlines():
        if m := _ROAM.match(line):
            when = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
            seconds.setdefault(when, []).append((float(m[4]), float(m[5])))
    return [(when + (i + 0.5) / len(at), *spot) for when, at in seconds.items()
            for i, spot in enumerate(at)]


def studs(px: float, py: float, wide: int = 1280) -> tuple[float, float]:
    """Studs right of and up from the player, for a spot in a picture from above
    (levelled by ``vision.flatten``, 2560 x 1529 shrunk to ``wide``)."""
    v = vision.VIEWS["overview"]
    k = v["studs_per_pixel"] * 2560 / wide
    ax, ay = v["player"]
    return (px - ax * wide) * k, (ay * wide * 1529 / 2560 - py) * k / v["vscale"]


def play(game, clock, field: str, folder: str, log: str,
         until: str = "999999", since: str = "000000",
         real: dict[str, tuple[float, float]] | None = None) -> Iterator[tuple[str, Roamer]]:
    """The gatherer after each picture taken before ``until`` (HHMMSS), with
    the picture's time. Films can begin before the camera looks down from
    above: those are left out with ``since``. ``real`` says where a picture was
    taken if the log had that wrong. A trip it gives up raises
    LeaveField."""
    names, spots = [n for n in frames(folder) if since <= stamp(n) < until], places(log)
    trip = SimpleNamespace(tokens=Counter(), seen=Counter(), skipped=Counter(), backpack=0, idle=0.0)
    before = next(name for name, view in vision.VIEWS.items() if view is vision.view())
    vision.set_view("overview")
    try:
        clock.t = taken(names[0])
        r = Roamer(game, trip, field, Coverage((60.0, 60.0)), looker=SimpleNamespace(idle=False))
        for n, name in enumerate(names):
            now = taken(name)
            _when, x, z = min(spots, key=lambda s: abs(s[0] - now))
            x, z = (real or {}).get(stamp(name), (x, z))
            clock.t = now
            game.mover.x, game.mover.z = x, z
            if n == 0:
                r.map.home = r.map.cell(x, z)       # films seldom begin at the saturator
            picture = cases.frame(name)
            game.screen.frame_fn = lambda picture=picture: picture
            r._seen(r._see())
            yield stamp(name), r
    finally:
        vision.set_view(before)
