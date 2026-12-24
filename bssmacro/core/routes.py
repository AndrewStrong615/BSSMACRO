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

Built-in routes (``bssmacro/builtin_routes``) use tile steps instead. One
tile is 4 studs, the size of a flower, and timing comes from your walk
speed. They start right after a reset, with the camera facing the hive
(W walks toward the hives, D toward the ramp)::

    units: tiles
    steps:
      - ramp: true              # walk from your hive slot to the ramp
      - go: [s, a]              # hold these keys...
        tiles: 67.5             # ...for as long as walking 67.5 tiles takes
      - down: [w]               # press and keep holding
      - tiles: 6                # keep holding for 6 tiles
      - go: [w]                 # ends against a wall: go on past the 36 tiles
        tiles: 36               # until something stops us (a short way at most)
        wall: true
      - up: [w]
      - sleep: 300              # milliseconds, never scaled
      - press: space
        times: 2
      - if: hive_slot == 3      # also hive_bees; then / else are step lists
        then: [...]
      - cannon: true            # from the ramp, walk onto the red cannon
                                # (needs the screen: checks for its E prompt)

Routes ported from Natro's cannon branches are named ``<route>_cannon``.
With ``character.move_method: cannon`` the macro plays those when they exist.

Your own routes in ``data/routes`` (recorded or written) override built-in
routes with the same name. Record one with
``python -m bssmacro record <route name>``.
"""

from __future__ import annotations

import ast
import logging
import operator
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

from ..config import ROUTE_DIR
from .blocked import MOVE_KEYS, Blocked
from .movement import Mover

log = logging.getLogger(__name__)

BUILTIN_ROUTE_DIR = Path(__file__).resolve().parent.parent / "builtin_routes"
STUDS_PER_TILE = 4.0
# Natro's ramp walk: forward 5 tiles, then right 9.2 tiles per hive slot - 4.
RAMP_FORWARD_TILES = 5.0
HIVE_SPACING_TILES = 9.2
# Many paths leave the ramp spot on a back-left diagonal. A wooden board now
# stands in front of hive 1 (checked live, December 2026) and stops that
# diagonal within a second. Stepping straight back first clears it; we step
# the same distance forward after the diagonal, so the path ends where
# Natro's does.
RAMP_EXIT_BACK_TILES = 10.0
RAMP_STEP_OFF_TILES = 3.0     # off the hive wall, round what blocks the walk to the ramp

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.USub: operator.neg, ast.UAdd: operator.pos,
        ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt,
        ast.GtE: operator.ge, ast.Eq: operator.eq, ast.NotEq: operator.ne}


def safe_eval(expr: Any, names: dict[str, float]) -> Any:
    """Evaluate a number or a small arithmetic / comparison expression.

    Only numbers, +-*/, comparisons, and/or/not and the given names are
    allowed, so a route file cannot run code.
    """
    if isinstance(expr, (int, float, bool)):
        return expr

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, bool)):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in names:
                return names[node.id]
            raise ValueError(f"unknown name {node.id!r}")
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return not ev(node.operand)
        if isinstance(node, ast.BoolOp):
            vals = [ev(v) for v in node.values]
            return all(vals) if isinstance(node.op, ast.And) else any(vals)
        if isinstance(node, ast.Compare):
            left = ev(node.left)
            for op, comp in zip(node.ops, node.comparators):
                right = ev(comp)
                if type(op) not in _OPS or not _OPS[type(op)](left, right):
                    return False
                left = right
            return True
        raise ValueError(f"unsupported expression {ast.dump(node)}")

    return ev(ast.parse(str(expr), mode="eval"))

RECORDED_KEYS = {"w", "a", "s", "d", "space", "e", ",", ".", "shift", "o", "i",
                 "pageup", "pagedown"}


RAMP_OVERSHOOT_TILES = 6.0   # past the computed ramp spot; the ramp end stops us
RAMP_END_SLACK_TILES = 2.0   # blocked this close to the computed spot is the ramp end


def walk_to_ramp(mover: Mover, walkspeed: float, hive_slot: int, watch=None) -> None:
    """Natro's ramp walk: into the hive wall, then along the row to the ramp.

    With ``watch`` (a BlockWatch factory): live (Dec 22) the walk along the
    row now and then stuck on the board in front of hive 1, short of the
    ramp, and the cannon try failed. Blocked with tiles still to go, step
    back off the wall, walk the rest, and press into the wall again.
    """
    tile = STUDS_PER_TILE / walkspeed
    mover.hold(["w"], RAMP_FORWARD_TILES * tile)
    expected = (HIVE_SPACING_TILES * hive_slot - 4) * tile
    # Overshoot: the ramp end stops us against the wall. Live (Dec 23) with
    # the hive really in slot 2, rounds walked 9.2*slot-4 tiles fell short of
    # the ramp (trips out from the cannon 12 of 16, then worse), while a
    # preset still at 5 (42 tiles, stopped by the ramp end) got 9 of 10. The
    # claim walk counts on the same stop.
    along = expected + RAMP_OVERSHOOT_TILES * tile
    if watch is None:
        mover.hold(["d"], along)
        return
    guard, before = watch(), mover.guard
    mover.guard = guard
    try:
        mover.hold(["d"], along)
        return
    except Blocked as stop:
        left = max(0.0, expected - mover.walked_before(stop.still))
    finally:
        mover.guard = before
    if left / tile < RAMP_END_SLACK_TILES:
        return          # stopped at (or near) the ramp end: where we wanted to be
    log.info("Blocked on the way to the ramp with %.1f tiles to go; stepping off the wall.",
             left / tile)
    mover.hold(["s"], RAMP_STEP_OFF_TILES * tile)
    mover.hold(["d"], left)
    mover.hold(["w"], RAMP_STEP_OFF_TILES * tile)


class RouteError(RuntimeError):
    """A route could not be played (for example, the cannon wasn't reached)."""


class RouteBlocked(RuntimeError):
    """A route to a field was stopped by something with much of a leg to go.

    Not a :class:`RouteError`, so a cannon route stopped this way isn't
    counted as a cannon miss and walked instead: the trip starts over.
    """


# A route out to a field (hive_to_*) stopped with at least this much of a leg
# left gives up. In 15 rounds' logs (Dec 22-23) all 7 such blocks, 16.5 to
# 28.6 tiles short and 33-83% of the leg, ended in a missed field, one of them
# (all11, mushroom) in 80 s of "gathering" somewhere else. Walks home press on:
# Natro's press into walls on purpose, and a reset would lose the pollen.
GIVE_UP_MIN_TILES = 10.0
GIVE_UP_SHARE = 1 / 3


# How much further a ``wall`` leg may go to feel its wall. The errors it takes
# up: haste believed 3 s too long (about 1.75 s of walking at x1.5), and a
# start a few tiles off.
WALL_EXTRA_SHARE = 0.4
WALL_EXTRA_SECONDS = (1.0, 4.0)     # at least, at most
WALL_FELT_SECONDS = 1.5             # pressed against it before the watch says so


def _wall_extra(secs: float) -> float:
    least, most = WALL_EXTRA_SECONDS
    return min(most, max(least, WALL_EXTRA_SHARE * secs)) + WALL_FELT_SECONDS


def _clear_ramp_exit(steps: list) -> list:
    """Detour round the board in front of hive 1 (see RAMP_EXIT_BACK_TILES)."""
    if len(steps) < 2 or not isinstance(steps[0], dict) or "ramp" not in steps[0]:
        return steps
    keys = steps[1].get("go") if isinstance(steps[1], dict) else None
    keys = [keys] if isinstance(keys, str) else list(keys or [])
    if sorted(keys) != ["a", "s"]:
        return steps
    return [steps[0], {"go": ["s"], "tiles": RAMP_EXIT_BACK_TILES}, steps[1],
            {"go": ["w"], "tiles": RAMP_EXIT_BACK_TILES}, *steps[2:]]


@dataclass
class Route:
    name: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    recorded_walkspeed: float = 28.0
    hive_slot: int | None = None
    notes: str = ""
    units: str = "studs"      # "tiles" for built-in routes
    start: str = "hive"       # "hive" (after a reset) or "field"
    builtin: bool = False
    # Steps played once where the route ended if the arrival check fails,
    # before the miss counts (live, bamboo's cannon glide lands short on the
    # Blue HQ pad about a third of the time).
    rescue: list[dict[str, Any]] = field(default_factory=list)

    # ---------------------------------------------------------------- io
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Route":
        return cls(name=data["name"], steps=list(data.get("steps") or []),
                   recorded_walkspeed=float(data.get("recorded_walkspeed", 28)),
                   hive_slot=data.get("hive_slot"), notes=data.get("notes", ""),
                   units=data.get("units", "studs"), start=data.get("start", "hive"),
                   rescue=list(data.get("rescue") or []))

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"name": self.name,
                             "recorded_walkspeed": self.recorded_walkspeed}
        if self.hive_slot is not None:
            d["hive_slot"] = self.hive_slot
        if self.notes:
            d["notes"] = self.notes
        if self.units != "studs":
            d["units"] = self.units
        if self.start != "hive":
            d["start"] = self.start
        d["steps"] = self.steps
        if self.rescue:
            d["rescue"] = self.rescue
        return d

    def save(self, directory: Path = ROUTE_DIR) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{route_filename(self.name)}.yaml"
        path.write_text(yaml.safe_dump(self.to_dict(), sort_keys=False))
        return path

    # ----------------------------------------------------------- playing
    def play(self, mover: Mover, walkspeed: float, hive_slot: int | None = None,
             hive_spacing: float = 9.0, hive_bees: int = 35,
             hooks: dict[str, Callable[[], None]] | None = None) -> None:
        if walkspeed <= 0:
            raise ValueError("walkspeed must be positive")
        scale = self.recorded_walkspeed / walkspeed
        names = {"hive_slot": hive_slot or 6, "hive_bees": hive_bees}
        self._hooks = hooks or {}

        # Shift sideways if a stud route was recorded from a different hive.
        # Tile routes handle the hive slot with their ramp step instead.
        if self.units != "tiles" and hive_slot and self.hive_slot \
                and hive_slot != self.hive_slot:
            mover.walk((hive_slot - self.hive_slot) * hive_spacing, 0)
        self._step_no = 0
        self._loaded = self._flying = False     # in the cannon; thrown by it
        self._steer, self._ahead = [], 0.0
        try:
            self._run_steps(_clear_ramp_exit(self.steps), mover, walkspeed, scale, names)
        finally:
            mover.inp.release_all()

    def _tile_seconds(self, tiles: Any, walkspeed: float, names: dict) -> float:
        return float(safe_eval(tiles, names)) * STUDS_PER_TILE / walkspeed

    def _go(self, keys: list[str], secs: float, mover: Mover, walkspeed: float,
            wall: bool = False, walk: Callable[[float], None] | None = None) -> None:
        """Hold ``keys`` for ``secs`` of walking, noting a wall in the way.

        With a ``watch`` hook (the game's :class:`~.blocked.BlockWatch`), a
        walk whose view stands still for a second is logged with the route,
        step and tiles left, then held on as before. Natro's routes press
        into walls on purpose with tens of tiles to spare (pine tree's walk
        home: 34 of 75 left; strawberry's: 61 of 95), and going round
        (round all3, 19:55) left strawberry's walk home on the wrong side of
        the fences by the shop: the routes stay as Natro wrote them.

        A ``wall`` leg is one that ends against a wall. The wall, not the
        clock, then says where we are, which is how Revolution Macro lines up
        on corners: if nothing has stopped us when the time is up, go on until
        something does (at most ``_wall_extra``). ``walk`` holds the keys for
        a time (default: press them, walk, let go).
        """
        hold = walk or (lambda s: mover.hold(keys, s))
        watch = getattr(self, "_hooks", {}).get("watch")
        if watch is None or not MOVE_KEYS & {k.lower() for k in keys}:
            hold(secs)
            return
        tile = STUDS_PER_TILE / walkspeed
        extra = _wall_extra(secs) if wall else 0.0
        guard, before = watch(), mover.guard

        def both() -> None:
            if before is not None:
                before()
            guard()

        mover.guard = both
        try:
            # In one hold: letting go at the planned end would slide us off
            # the line, and the watch would start counting afresh.
            hold(secs + extra)
            if wall:
                log.info("No wall felt on route %s step %d (%s) in %.1f tiles, %.1f past its end.",
                         self.name, self._step_no, "+".join(keys), (secs + extra) / tile,
                         extra / tile)
            return
        except Blocked as stop:
            left = max(0.0, secs - mover.walked_before(stop.still))
        finally:
            mover.guard = before
        if self.name.startswith("hive_to_") and left / tile >= GIVE_UP_MIN_TILES \
                and left >= GIVE_UP_SHARE * secs:
            raise RouteBlocked(
                f"Blocked on route {self.name} step {self._step_no} ({'+'.join(keys)}) "
                f"with {left / tile:.1f} of {secs / tile:.1f} tiles to go; starting over")
        if left <= 0.0:
            log.info("At the wall on route %s step %d (%s), past its planned end.",
                     self.name, self._step_no, "+".join(keys))
            return
        log.info("Blocked on route %s step %d (%s) with %.1f of %.1f tiles to go; pressing on.",
                 self.name, self._step_no, "+".join(keys), left / tile, secs / tile)
        hold(left)

    def _run_steps(self, steps: list, mover: Mover, walkspeed: float, scale: float,
                   names: dict) -> None:
        inp, control = mover.inp, mover.control
        for step in steps:
            control.check()
            self._step_no = getattr(self, "_step_no", 0) + 1
            if "ramp" in step:
                walk_to_ramp(mover, walkspeed, names["hive_slot"],
                             getattr(self, "_hooks", {}).get("watch"))
            elif "cannon" in step:
                hook = getattr(self, "_hooks", {}).get("cannon")
                if hook is None:
                    raise RouteError(f"Route {self.name} needs the cannon, "
                                     "which needs the game screen")
                hook()
                self._loaded = True
            elif "prompt" in step:
                self._seek_prompt(dict(step["prompt"]), mover, walkspeed, names)
            elif "go" in step:
                self._flying = False
                keys = step["go"]
                keys = [keys] if isinstance(keys, str) else list(keys)
                self._go(keys, self._tile_seconds(step.get("tiles", 1), walkspeed, names),
                         mover, walkspeed, bool(step.get("wall")))
            elif "tiles" in step:
                secs = self._tile_seconds(step["tiles"], walkspeed, names)
                held = sorted(MOVE_KEYS & inp.held)
                if held:
                    self._go(held, secs, mover, walkspeed, bool(step.get("wall")), mover.coast)
                else:
                    control.sleep(secs)
            elif "down" in step:
                keys = _as_list(step["down"])
                if self._loaded and "e" in keys:
                    # Steer only once we're off: until the cannon throws us
                    # these keys would walk us away from it.
                    self._steer = [k for k in keys if k != "e"]
                    keys = ["e"]
                inp.keys_down(keys)
            elif "up" in step:
                keys = _as_list(step["up"])
                inp.keys_up(keys)
                if self._loaded and "e" in keys:
                    thrown = getattr(self, "_hooks", {}).get("thrown")
                    self._ahead = thrown() if thrown else 0.0
                    inp.keys_down(self._steer)
                    self._loaded, self._flying, self._steer = False, True, []
            elif "sleep" in step:
                secs = float(step["sleep"]) / 1000.0
                used = min(secs, self._ahead)       # by the wait for the throw
                self._ahead -= used
                control.sleep(secs - used)
            elif "if" in step:
                branch = step.get("then", []) if safe_eval(step["if"], names) \
                    else step.get("else", [])
                self._run_steps(branch, mover, walkspeed, scale, names)
            elif "walk" in step:
                dx, dz = step["walk"]
                mover.walk(float(dx), float(dz))
            elif "hold" in step:
                mover.hold(_as_list(step["hold"]), float(step.get("seconds", 0.1)) * scale)
            elif self._flying and ("press" in step or "turn" in step):
                # Natro sends these in one instant. Spread out as below, the
                # two spaces that open the glider took 0.2 s: it opened late
                # and every later step came late (at up to 220 studs a second).
                if "press" in step:
                    inp.tap(str(step["press"]), int(step.get("times", 1)))
                else:
                    inp.tap("." if step["turn"] > 0 else ",", abs(int(step["turn"])))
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

    def _seek_prompt(self, spec: dict, mover: Mover, walkspeed: float, names: dict) -> None:
        """Walk until an "E" prompt with this text shows, then press its key.

        Dead reckoning alone missed the yellow cannon above the hive ramp on
        the way home from stump (live, Dec 21: the climb up the ramp ends a
        few tiles to one side or the other). Without the game screen (tests),
        walk the given distance and press, as the route used to.
        """
        keys = _as_list(spec.get("keys", ["d"]))
        tiles = float(spec.get("tiles", 4))
        press = str(spec.get("press", "e"))
        hook = getattr(self, "_hooks", {}).get("prompt")
        if hook is not None:
            hook(str(spec.get("text", "")), keys, _as_list(spec.get("back", [])), tiles, press)
            return
        mover.hold(keys, tiles * STUDS_PER_TILE / walkspeed)
        mover.inp.press(press)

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


def _as_list(keys: Any) -> list[str]:
    return [keys] if isinstance(keys, str) else [str(k) for k in keys]


def route_filename(name: str) -> str:
    return name.strip().lower().replace(" ", "_")


class RouteBook:
    """Loads routes lazily. Your own routes override the built-in ones."""

    def __init__(self, directory: Path = ROUTE_DIR,
                 builtin_dir: Path | None = BUILTIN_ROUTE_DIR):
        self.directory = Path(directory)
        self.builtin_dir = Path(builtin_dir) if builtin_dir else None
        self._cache: dict[str, Route] = {}

    def _path(self, key: str) -> tuple[Path, bool] | None:
        own = self.directory / f"{key}.yaml"
        if own.exists():
            return own, False
        if self.builtin_dir:
            builtin = self.builtin_dir / f"{key}.yaml"
            if builtin.exists():
                return builtin, True
        return None

    def get(self, name: str) -> Route | None:
        key = route_filename(name)
        if key in self._cache:
            return self._cache[key]
        found = self._path(key)
        if found is None:
            return None
        path, builtin = found
        route = Route.from_dict(yaml.safe_load(path.read_text()))
        route.builtin = builtin
        self._cache[key] = route
        return route

    def has(self, name: str) -> bool:
        return self.get(name) is not None

    def own_names(self) -> list[str]:
        if not self.directory.exists():
            return []
        return sorted(p.stem for p in self.directory.glob("*.yaml"))

    def builtin_names(self) -> list[str]:
        if not self.builtin_dir or not self.builtin_dir.exists():
            return []
        return sorted(p.stem for p in self.builtin_dir.glob("*.yaml"))

    def names(self) -> list[str]:
        return sorted(set(self.own_names()) | set(self.builtin_names()))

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
