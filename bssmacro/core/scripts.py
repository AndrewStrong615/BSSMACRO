"""Fixed gathering patterns: scripts that say how to walk round a field.

An extra beside the AI, which stays the default. The calls and what they mean are
those of Revolution Macro's pattern API, from its public docs, so that a pattern
written for it runs here as it is; none of its code or patterns were copied. The
ready-made ones in ``builtin_patterns`` are Natro Macro's (GPL-3.0).

A script only gets to say *where* to walk. :meth:`Pattern.play` runs it from top to
bottom in one go and gives back a list of moves; walking them, inside the field and
round what stands in it, is the macro's business (:mod:`bssmacro.tasks.fixed`). So a
script from a stranger can't press keys, use items, or walk us off the field, and
one that never ends has to stop before a single step is taken.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .lua import LONGEST, Script, ScriptError, Table, fixed, number_of, text_of, true

if TYPE_CHECKING:
    from ..config import PatternCard

log = logging.getLogger(__name__)

BUILTIN_DIR = Path(__file__).resolve().parent.parent / "builtin_patterns"
KIND = ".lua"

MOST_MOVES = 4_000      # in one go through a script, and ...
MOST_SECONDS = 1_200.0  # ... this long: "while true do" is cut off there and begins anew
LEAST_SECONDS = 0.2     # less than this isn't a pattern
FAR = 400.0             # studs; no field is half as long

FORWARD, BACKWARD, LEFT, RIGHT = "Forward", "Backward", "Left", "Right"
WAYS = {FORWARD: (0, 1), BACKWARD: (0, -1), LEFT: (-1, 0), RIGHT: (1, 0)}
POSITIONS = ("center", "top", "bottom", "left", "right",
             "top-left", "top-right", "bottom-left", "bottom-right")
LANDING = "landing"     # ... or a sprinkler goes where the route leaves us, or with the pattern ("")
SPRINKLER_SPOTS = ("", LANDING, *POSITIONS)
TURNS = {"RotLeft": -1, "RotRight": 1}
JUMP = "Space"
# What Revolution's scripts may also press. Items are never a script's to use: that's
# what the hotbar page is for. The camera stays as the macro needs it to see.
ITEMS = ("One", "Two", "Three", "Four", "Five", "Six", "Seven", "Zero")
LEFT_OUT = ("ZoomIn", "ZoomOut", "Shift", "LShift")
KEYS = (*WAYS, *TURNS, JUMP, *ITEMS, *LEFT_OUT)


@dataclass
class Moves:
    """One go through a script."""

    # ("go", x, z) to a spot, ("wait", seconds), ("jump",) or ("say", text). Spots are in
    # studs from where it began, right and up as the script sees it.
    steps: list[tuple] = field(default_factory=list)
    seconds: float = 0.0
    position: str = "center"
    distance: float = 0.0           # studs to stay off the side or corner of ``position``
    said: dict[str, Any] = field(default_factory=dict)      # what it set about itself
    left_out: set[str] = field(default_factory=set)         # what it asked for and doesn't get

    @property
    def spots(self) -> list[tuple[float, float]]:
        """Where it goes, with where it begins."""
        return [(0.0, 0.0)] + [(s[1], s[2]) for s in self.steps if s[0] == "go"]

    @property
    def box(self) -> tuple[float, float, float, float]:
        """How far it goes to the left, down, right and up from where it begins."""
        xs, zs = zip(*self.spots)
        return min(xs), min(zs), max(xs), max(zs)

    @property
    def middle(self) -> tuple[float, float]:
        left, low, right, high = self.box
        return (left + right) / 2, (low + high) / 2

    def lap(self, speed: float) -> float:
        """Seconds that one go through it takes."""
        spots = self.spots
        return sum(map(math.dist, spots, spots[1:])) / max(1.0, speed) \
            + sum(s[1] for s in self.steps if s[0] == "wait")


class _Enough(Exception):
    """The script has said enough for one go."""


class _Player:
    """Keeps the time while a script runs, and turns what it holds down into a way."""

    def __init__(self, speed: float, up: int):
        self.speed = max(1.0, speed)
        self.up = up                    # which way SetYaw's 0 is from up on the screen, in 45°
        self.now = 0.0
        self.calls = 0
        self.held: dict[str, float] = {}                        # by KeyDown, since when
        self.legs: list[tuple[float, float, str]] = []          # from, until, which way
        self.yaws: list[tuple[float, int]] = [(0.0, 0)]         # since when we face where
        self.events: list[tuple[float, tuple]] = []
        self.left_out: set[str] = set()

    def count(self) -> None:
        self.calls += 1
        if self.calls > MOST_MOVES:
            raise _Enough

    def wait(self, seconds: float) -> None:
        self.count()
        left = MOST_SECONDS - self.now
        self.now += min(max(0.0, seconds), left)
        if seconds >= left:
            raise _Enough

    def walk(self, ways: tuple[str, ...], studs: float, wait: bool = True) -> None:
        self.count()
        seconds = min(max(0.0, studs), FAR) / self.speed
        self.legs += [(self.now, self.now + seconds, way) for way in ways]
        if wait:
            self.wait(seconds)

    def turn(self, yaw: int) -> None:
        self.count()
        self.yaws.append((self.now, yaw % 8))

    def hold(self, way: str, down: bool) -> None:
        self.count()
        if down:
            self.held.setdefault(way, self.now)
        elif way in self.held:
            self.legs.append((self.held.pop(way), self.now, way))

    def event(self, *what: Any) -> None:
        self.count()
        self.events.append((self.now, what))

    def finish(self) -> tuple[list[tuple], float]:
        """The moves, and how long they take. Two keys together walk a diagonal no
        faster than one walks straight, as in the game."""
        self.legs += [(since, self.now, way) for way, since in self.held.items()]
        end = max([self.now, *(leg[1] for leg in self.legs)])
        times = sorted({0.0, end, *(t for t, _y in self.yaws), *(t for t, _e in self.events),
                        *(t for leg in self.legs for t in leg[:2])})
        begins: dict[float, list[tuple[float, str]]] = {}
        for start, until, way in self.legs:
            begins.setdefault(start, []).append((until, way))
        events: dict[float, list[tuple]] = {}
        for t, what in self.events:
            events.setdefault(t, []).append(what)
        yaws, yaw = dict(self.yaws), 0
        steps: list[tuple] = []
        x = z = 0.0
        on: dict[str, float] = {}           # until when each way is held
        going: tuple[float, float] | None = None
        for t, then in zip(times, [*times[1:], end]):
            yaw = yaws.get(t, yaw)
            if t in events:
                steps += events[t]
                going = None
            for until, way in begins.get(t, ()):
                on[way] = max(on.get(way, 0.0), until)
            took = then - t
            if took <= 1e-9:
                continue
            keys = [way for way, until in on.items() if until > t]
            dx, dz = (sum(WAYS[k][i] for k in keys) for i in (0, 1))
            if not dx and not dz:
                if steps and steps[-1][0] == "wait":
                    took += steps.pop()[1]
                steps.append(("wait", took))
                going = None
                continue
            a, n = math.radians(45 * yaw), math.hypot(dx, dz)
            to = ((dx * math.cos(a) + dz * math.sin(a)) / n, (dz * math.cos(a) - dx * math.sin(a)) / n)
            x, z = x + to[0] * took * self.speed, z + to[1] * took * self.speed
            if going is not None and math.dist(going, to) < 1e-6:
                steps.pop()             # straight on
            steps.append(("go", x, z))
            going = to
        return steps, end


# ------------------------------------------------------------------ the calls
def _ways(value: Any, call: str) -> tuple[str, ...]:
    ways = [value[k] for k in sorted(k for k in value if isinstance(k, float))] \
        if isinstance(value, Table) else [value]
    if not ways or any(not isinstance(w, str) or w not in WAYS for w in ways):
        raise ScriptError(f"{call} needs a way to go: Forward, Backward, Left or Right.")
    return tuple(dict.fromkeys(ways))


def _amount(value: Any, call: str, what: str) -> float:
    n = number_of(value, f"The {what} of {call}")
    if not math.isfinite(n):
        raise ScriptError(f"the {what} of {call} isn't a number that can be used.")
    return n


def calls(player: _Player, card: "PatternCard", moves: Moves, turn: int) -> dict[str, Any]:
    """All that a script can do, by name."""
    p, said = player, moves.said
    values = {"Length": 4.0, "Width": 4.0, "Distance": 0.0, "Alignment": 0.0, "Repetitions": 1.0}
    ours = {"Length": card.length, "Width": card.width, "Repetitions": card.repetitions}
    values.update({k: float(v) for k, v in ours.items() if v})
    if card.distance >= 0:
        values["Distance"] = float(card.distance)
    info = fixed({**values, "Iteration": float(turn), "Interrupt": False})

    def setter(name: str, key: str = "") -> Callable:
        """The script's own value, which counts unless the field has one."""
        def set_it(value: Any = None, *_: Any) -> None:
            n = said[name] = _amount(value, f"Set{name}", "value")
            mine = ours.get(key) or (key == "Distance" and card.distance >= 0)
            if key and not mine:
                dict.__setitem__(info, key, n)
        return set_it

    def note(name: str) -> Callable:
        """What the macro does its own way: written down and left at that."""
        return lambda value=None, *_: said.__setitem__(name, value)

    def set_name(value: Any = None, *_: Any) -> None:
        said["Name"] = " ".join("".join(c if c.isprintable() else " " for c in text_of(value)).split())[:40]

    def set_position(value: Any = None, *_: Any) -> None:
        name = text_of(value).lower().replace("_", "-").replace(" ", "-").replace("centre", "center")
        if name not in POSITIONS:
            raise ScriptError(f"SetPosition takes one of: {', '.join(POSITIONS)}.")
        said["Position"] = name

    def walk(way: Any = None, studs: Any = None, *_: Any) -> None:
        p.walk(_ways(way, "Walk"), _amount(studs, "Walk", "distance"))

    def walk_async(way: Any = None, studs: Any = None, *_: Any) -> None:
        p.walk(_ways(way, "WalkAsync"), _amount(studs, "WalkAsync", "distance"), wait=False)

    def key(value: Any, call: str) -> str:
        if value not in KEYS:
            raise ScriptError(f"{call} doesn't know that key.")
        return value

    def refused(name: str) -> None:
        p.count()
        p.left_out.add("items from the hotbar" if name in ITEMS else "zoom and shift lock")

    def press(value: Any = None, *_: Any) -> None:
        name = key(value, "KeyPress")
        if name in TURNS:
            p.turn(p.yaws[-1][1] + TURNS[name])
        elif name == JUMP:
            p.event("jump")
        elif name in WAYS:
            p.walk((name,), 1.0)        # a tap
        else:
            refused(name)

    def down(value: Any = None, *_: Any) -> None:
        name = key(value, "KeyDown")
        p.hold(name, True) if name in WAYS else press(name)

    def up(value: Any = None, *_: Any) -> None:
        name = key(value, "KeyUp")
        if name in WAYS:
            p.hold(name, False)

    def set_yaw(value: Any = None, *_: Any) -> None:
        said["Yaw"] = n = _amount(value, "SetYaw", "way")
        p.turn(round(n) - p.up)

    def jump(what: Any = None, delay: Any = None, *_: Any) -> None:
        ways, wait, studs, before = (FORWARD,), 300.0, 4.0, 0.0
        if isinstance(what, Table):
            if "Direction" in what:
                ways = _ways(what["Direction"], "Jump")
            wait = _amount(what.get("Delay", wait), "Jump", "Delay")
            studs = _amount(what.get("Distance", studs), "Jump", "Distance")
            before = _amount(what.get("WalkBefore", before), "Jump", "WalkBefore")
        elif isinstance(what, float):
            wait = what
        elif what is not None:
            ways = _ways(what, "Jump")
            wait = wait if delay is None else _amount(delay, "Jump", "delay")
        if before > 0:
            p.walk(ways, before)
        p.event("jump")
        p.wait(wait / 1000)
        p.walk(ways, studs)

    def status(text: Any = "", *_: Any) -> None:
        shown = "".join(c if c.isprintable() else " " for c in text_of(text))
        p.event("say", shown[:80])

    def leave(*_: Any) -> None:
        raise _Enough

    ways = {k: k for k in WAYS}
    return {
        **ways, "Direction": fixed(ways), "Key": fixed({k: k for k in KEYS}), "Pattern": info,
        "SetName": set_name, "SetPosition": set_position,
        "SetLength": setter("Length", "Length"), "SetWidth": setter("Width", "Width"),
        "SetDistance": setter("Distance", "Distance"), "SetAlignment": setter("Alignment", "Alignment"),
        "SetRepetitions": setter("Repetitions", "Repetitions"),
        **{f"Set{name}": note(name) for name in ("BackpackPercent", "Seconds", "WalkReturn", "DriftComp",
                                                 "InvertFB", "InvertLR", "Zoom", "Pitch", "ShiftLock")},
        "SetYaw": set_yaw, "Walk": walk, "WalkAsync": walk_async,
        # Those go on into a wall to line up with it. The macro sees where it is.
        "WalkAlign": walk,
        "Sleep": lambda ms=None, *_: p.wait(_amount(ms, "Sleep", "time") / 1000),
        "SleepAlign": lambda ms=None, *_: p.wait(_amount(ms, "SleepAlign", "time") / 1000),
        "SleepStuds": lambda studs=None, *_: p.wait(_amount(studs, "SleepStuds", "distance") / p.speed),
        "KeyPress": press, "KeyDown": down, "KeyUp": up, "Jump": jump,
        "Status": status, "print": status, "Exit": leave,
    }


# ------------------------------------------------------------------- patterns
class Pattern:
    """A script, ready to play."""

    def __init__(self, source: str, key: str = ""):
        self.key = key
        self.script = Script(source)

    def play(self, card: "PatternCard", speed: float = 28.0, up: int = 0, turn: int = 1) -> Moves:
        """Go through the script once. ``up`` is the way we look, as SetYaw counts them
        (0 is away from the hives), and ``turn`` how many times it has been played."""
        moves, player = Moves(), _Player(speed, up)
        try:
            self.script.run(calls(player, card, moves, turn))
        except _Enough:
            pass
        moves.steps, moves.seconds = player.finish()
        moves.left_out = player.left_out
        if moves.seconds < LEAST_SECONDS:
            raise ScriptError("it neither walks nor waits.")
        said = moves.said
        lr = bool(card.flip_sides) != true(said.get("InvertLR"))
        fb = bool(card.flip_ends) != true(said.get("InvertFB"))
        moves.steps = [_turned(s, lr, fb, card.rotation, card.size) if s[0] == "go" else s
                       for s in moves.steps]
        moves.position = card.position or said.get("Position", "center")
        moves.distance = max(0.0, float(card.distance if card.distance >= 0 else said.get("Distance", 0.0)))
        return moves


def _turned(step: tuple, lr: bool, fb: bool, rotation: int, size: float) -> tuple:
    _go, x, z = step
    x, z = size * (-x if lr else x), size * (-z if fb else z)
    a = math.radians(45 * rotation)
    return "go", x * math.cos(a) + z * math.sin(a), z * math.cos(a) - x * math.sin(a)


def place(moves: Moves, half: tuple[float, float]) -> tuple[float, float]:
    """Where in a field to begin, in studs from its middle, so that the whole pattern
    lies in the middle, or up against the side or corner it's for. ``half`` is how far
    it is from the field's middle to where we may walk, across and up."""
    return _against(moves.position, moves.distance, moves.box, half)


def sprinkler(moves: Moves, card: "PatternCard", half: tuple[float, float]) -> tuple[float, float] | None:
    """Where the sprinkler goes, in studs from the field's middle. None: where we land."""
    if card.sprinkler == LANDING:
        return None
    if card.sprinkler:
        return _against(card.sprinkler, card.sprinkler_distance, (0.0, 0.0, 0.0, 0.0), half)
    at, middle = place(moves, half), moves.middle
    return tuple(min(h, max(-h, a + m)) for a, m, h in zip(at, middle, half))


def _against(position: str, off: float, box: tuple, half: tuple[float, float]) -> tuple[float, float]:
    out = []
    for i, (low, high) in enumerate((("left", "right"), ("bottom", "top"))):
        least, most = box[i], box[i + 2]
        parts = position.split("-")
        if low in parts:
            out.append(-half[i] + off - least)
        elif high in parts:
            out.append(half[i] - off - most)
        else:
            out.append(-(least + most) / 2)
    return out[0], out[1]


# --------------------------------------------------------------------- files
def own_dir() -> Path:
    from .. import config
    return config.PATTERN_DIR


def files() -> dict[str, Path]:
    """Every pattern's file by its key, the ready-made ones first."""
    out: dict[str, Path] = {}
    for folder in (BUILTIN_DIR, own_dir()):
        try:
            found = sorted((p for p in folder.glob("*" + KIND) if p.is_file()), key=lambda p: p.stem.lower())
        except OSError:
            continue
        for path in found:
            out.setdefault(path.stem.lower(), path)
    return out


def is_own(key: str) -> bool:
    path = files().get(key)
    return path is not None and path.parent != BUILTIN_DIR


def read(path: Path) -> str:
    """The text of a script. ScriptError if it can't be one."""
    try:
        if path.stat().st_size > 4 * LONGEST:
            raise ScriptError(f"it's longer than {LONGEST:,} letters.")
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        raise ScriptError("the file can't be read as text.") from None


def load(key: str) -> Pattern:
    """A pattern by its key, as its file is now. ScriptError says what's wrong. Always a
    new one: the window draws them while the macro walks one."""
    path = files().get(key.lower())
    if path is None:
        raise ScriptError("its file is gone.")
    return Pattern(read(path), key.lower())


def title(key: str) -> str:
    """What it calls itself, or else its file's name."""
    from ..config import PatternCard
    try:
        return load(key).play(PatternCard()).said.get("Name") or key
    except ScriptError:
        return key


def add(path: Path) -> str:
    """Put a script from elsewhere with the player's own ones; its key. ScriptError says
    what's wrong with it, and then nothing is copied."""
    from ..config import PatternCard

    text = read(path)
    Pattern(text).play(PatternCard())
    plain = " ".join(re.sub(r"[^\w\- ]+", " ", path.stem).split())[:36] or "pattern"
    name, n, taken = plain, 1, files()
    while name.lower() in taken:
        n += 1
        name = f"{plain} {n}"
    folder = own_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}{KIND}").write_text(text, encoding="utf-8")
    except OSError as exc:
        raise ScriptError(f"it can't be copied: {exc.strerror}.") from None
    return name.lower()
