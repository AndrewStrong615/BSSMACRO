"""Routes: how to get from the hive to a field, dispenser or NPC.

A route is a YAML file in ``data/routes`` with a list of steps::

    name: hive_to_pine tree
    recorded_walkspeed: 28      # speed the route was written or recorded at
    hive_slot: 6                # hive the route starts from
    steps:
      - walk: [0, 40]           # studs, camera-relative (x right, z forward)
      - turn: 2                 # 45 degree camera steps, + is clockwise
      - press: e
      - hold: [w, space]        # hold keys together...
        seconds: 1.2            # ...for this long at recorded_walkspeed
      - wait: 0.5               # fixed wait, never scaled
      - timeline:               # what the route recorder writes
          - [0.00, w, down]
          - [1.35, w, up]

Holds and timelines are time-scaled by ``recorded_walkspeed / walkspeed``, so
a route recorded at one speed still lands in the same spot at another.

Routes are personal: map layout, hive slot and gear all change them. Record
your own with ``python -m bssmacro record <route name>``.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ..config import ROUTE_DIR
from .movement import Mover

log = logging.getLogger(__name__)

RECORDED_KEYS = {"w", "a", "s", "d", "space", "e", ",", ".", "shift", "o", "i",
                 "pageup", "pagedown"}


@dataclass
class Route:
    name: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    recorded_walkspeed: float = 28.0
    hive_slot: int | None = None
    notes: str = ""

    # ---------------------------------------------------------------- io
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Route":
        return cls(name=data["name"], steps=list(data.get("steps") or []),
                   recorded_walkspeed=float(data.get("recorded_walkspeed", 28)),
                   hive_slot=data.get("hive_slot"), notes=data.get("notes", ""))

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"name": self.name,
                             "recorded_walkspeed": self.recorded_walkspeed}
        if self.hive_slot is not None:
            d["hive_slot"] = self.hive_slot
        if self.notes:
            d["notes"] = self.notes
        d["steps"] = self.steps
        return d

    def save(self, directory: Path = ROUTE_DIR) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{route_filename(self.name)}.yaml"
        path.write_text(yaml.safe_dump(self.to_dict(), sort_keys=False))
        return path

    # ----------------------------------------------------------- playing
    def play(self, mover: Mover, walkspeed: float, hive_slot: int | None = None,
             hive_spacing: float = 9.0) -> None:
        scale = self.recorded_walkspeed / walkspeed if walkspeed > 0 else 1.0
        inp, control = mover.inp, mover.control

        # Shift sideways if this route was recorded from a different hive.
        if hive_slot and self.hive_slot and hive_slot != self.hive_slot:
            mover.walk((hive_slot - self.hive_slot) * hive_spacing, 0)

        for step in self.steps:
            control.check()
            if "walk" in step:
                dx, dz = step["walk"]
                mover.walk(float(dx), float(dz))
            elif "hold" in step:
                keys = step["hold"]
                keys = [keys] if isinstance(keys, str) else list(keys)
                mover.hold(keys, float(step.get("seconds", 0.1)) * scale)
            elif "press" in step:
                for _ in range(int(step.get("times", 1))):
                    inp.press(str(step["press"]))
                    control.sleep(float(step.get("gap", 0.05)))
            elif "turn" in step:
                mover.turn(int(step["turn"]))
            elif "wait" in step:
                control.sleep(float(step["wait"]))
            elif "timeline" in step:
                self._play_timeline(step["timeline"], mover, scale)
            else:
                log.warning("Route %s: unknown step %r", self.name, step)

    @staticmethod
    def _play_timeline(events: list, mover: Mover, scale: float) -> None:
        inp, control = mover.inp, mover.control
        start = control.now()
        try:
            for t, key, action in events:
                target = start + float(t) * scale
                delay = target - control.now()
                if delay > 0:
                    control.sleep(delay)
                if action == "down":
                    inp.key_down(key)
                else:
                    inp.key_up(key)
        finally:
            inp.release_all()


def route_filename(name: str) -> str:
    return name.strip().lower().replace(" ", "_")


class RouteBook:
    """Loads routes lazily from a directory and reports which are missing."""

    def __init__(self, directory: Path = ROUTE_DIR):
        self.directory = Path(directory)
        self._cache: dict[str, Route] = {}

    def get(self, name: str) -> Route | None:
        key = route_filename(name)
        if key in self._cache:
            return self._cache[key]
        path = self.directory / f"{key}.yaml"
        if not path.exists():
            return None
        route = Route.from_dict(yaml.safe_load(path.read_text()))
        self._cache[key] = route
        return route

    def has(self, name: str) -> bool:
        return self.get(name) is not None

    def names(self) -> list[str]:
        if not self.directory.exists():
            return []
        return sorted(p.stem for p in self.directory.glob("*.yaml"))

    def reload(self) -> None:
        self._cache.clear()


class RouteRecorder:
    """Records your own key presses into a timeline route.

    Start it standing where the route begins (normally right after a reset
    at your hive), walk the route by hand, then press the stop key.
    """

    def __init__(self, name: str, walkspeed: float, hive_slot: int | None,
                 stop_key: str = "f4"):
        self.name = name
        self.walkspeed = walkspeed
        self.hive_slot = hive_slot
        self.stop_key = stop_key
        self.events: list[list] = []
        self._t0: float | None = None
        self._down: set[str] = set()

    def _norm(self, key) -> str | None:
        char = getattr(key, "char", None)
        if char:
            return char.lower()
        name = getattr(key, "name", None)
        return {"page_up": "pageup", "page_down": "pagedown",
                "shift_l": "shift", "shift_r": "shift"}.get(name, name)

    def on_event(self, key: str | None, down: bool, now: float | None = None) -> None:
        if key not in RECORDED_KEYS:
            return
        if down and key in self._down:
            return  # auto-repeat
        if not down and key not in self._down:
            return
        now = time.monotonic() if now is None else now
        if self._t0 is None:
            self._t0 = now
        (self._down.add if down else self._down.discard)(key)
        self.events.append([round(now - self._t0, 3), key, "down" if down else "up"])

    def to_route(self) -> Route:
        events = list(self.events)
        end = events[-1][0] if events else 0.0
        for key in sorted(self._down):
            events.append([end, key, "up"])
        return Route(name=self.name, recorded_walkspeed=self.walkspeed,
                     hive_slot=self.hive_slot, steps=[{"timeline": events}],
                     notes="Recorded with bssmacro record")

    def run(self) -> Route:  # pragma: no cover - needs a real keyboard
        from pynput import keyboard

        def on_press(k):
            name = self._norm(k)
            if name == self.stop_key:
                return False
            self.on_event(name, True)

        def on_release(k):
            self.on_event(self._norm(k), False)

        print(f"Recording '{self.name}'. Walk the route, then press "
              f"{self.stop_key.upper()} to finish.")
        with keyboard.Listener(on_press=on_press, on_release=on_release) as listener:
            listener.join()
        return self.to_route()
