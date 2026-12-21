"""Run Natro Macro's gather patterns (``bssmacro/builtin_patterns/*.ahk``).

Natro's patterns are small AutoHotkey scripts that hold keys and call
``Walk(tiles)``. Revolution users know them by name (CornerXSnake, SuperCat,
Auryn, e_lol...), so rather than re-draw them we read the original files
(GPL-3.0, credited in NOTICE.md) and trace them into waypoints.

Supported AHK subset, which is all the shipped patterns use:
``send "{" KEY " down}"``/``up``, ``Walk(expr[, ...])``, ``loop reps { }``
with ``A_Index``, ``name := expr``, ``if(facingcorner) { }``, ``Sleep`` and
``HyperSleep`` (ignored), ``Sqrt()`` and ``**``.

Key names follow Natro: TC = toward centre, AFC = away from centre,
FB = forward/back, LR = left/right. With no inversion TCFB is W (+z),
AFCFB is S, TCLR is A (-x) and AFCLR is D (+x). One tile is 4 studs.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

PATTERN_DIR = Path(__file__).resolve().parent.parent / "builtin_patterns"
TILE = 4.0

# Our name -> Natro file. Names that clash with our own patterns get a prefix.
NATRO_NAMES = {
    "cornerxsnake": "CornerXSnake",
    "xsnake": "XSnake",
    "natro_snake": "Snake",
    "natro_lines": "Lines",
    "natro_squares": "Squares",
    "natro_diamonds": "Diamonds",
    "fork": "Fork",
    "slimline": "Slimline",
    "auryn": "Auryn",
    "supercat": "SuperCat",
    "e_lol": "e_lol",
}

KEY_VECTORS = {
    "TCFBKey": (0.0, 1.0), "FwdKey": (0.0, 1.0),
    "AFCFBKey": (0.0, -1.0), "BackKey": (0.0, -1.0),
    "TCLRKey": (-1.0, 0.0), "LeftKey": (-1.0, 0.0),
    "AFCLRKey": (1.0, 0.0), "RightKey": (1.0, 0.0),
}

_SEND = re.compile(r'\{"\s*(\w+)\s*"\s*(down|up)\}')
_ASSIGN = re.compile(r"^(\w+)\s*:=\s*(.+)$")
_LOOP = re.compile(r"^loop\s+(.+?)\s*\{$", re.I)
_IF = re.compile(r"^if\s*\((.+)\)\s*\{$", re.I)


class PatternError(ValueError):
    pass


def _strip_comment(line: str) -> str:
    # AHK comments start with ';' at the line start or after whitespace.
    m = re.search(r"(^|\s);", line)
    return line[:m.start()] if m else line


@lru_cache(maxsize=None)
def _lines(name: str) -> tuple[str, ...]:
    path = PATTERN_DIR / f"{NATRO_NAMES[name]}.ahk"
    text = path.read_text(encoding="utf-8-sig")
    out = []
    for raw in text.splitlines():
        line = _strip_comment(raw).strip()
        if line:
            out.append(line)
    return tuple(out)


def _eval(expr: str, env: dict) -> float:
    expr = re.sub(r"\bSqrt\(", "sqrt(", expr)
    try:
        return float(eval(expr, {"__builtins__": {}, "sqrt": math.sqrt}, env))
    except Exception as exc:  # pragma: no cover - only bad pattern files
        raise PatternError(f"can't evaluate '{expr}': {exc}") from exc


def _first_arg(args: str) -> str:
    depth = 0
    for i, ch in enumerate(args):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            return args[:i]
    return args


def _block_end(lines, start: int) -> int:
    """Index of the '}' that closes the block opened on lines[start]."""
    depth = 0
    for i in range(start, len(lines)):
        if _LOOP.match(lines[i]) or _IF.match(lines[i]):
            depth += 1
        elif lines[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    raise PatternError("unclosed block")


def trace(name: str, *, size: float = 1.0, reps: int = 3,
          facing_corner: bool = False) -> list[tuple[float, float]]:
    """Waypoints in studs, starting from (0, 0), for one run of a pattern."""
    if name not in NATRO_NAMES:
        raise KeyError(name)
    lines = _lines(name)
    env = {"size": float(size), "reps": int(reps),
           "facingcorner": int(facing_corner), "A_Index": 0}
    held: list[str] = []
    pos = [0.0, 0.0]
    pts: list[tuple[float, float]] = [(0.0, 0.0)]

    def walk(tiles: float) -> None:
        vx = sum(KEY_VECTORS[k][0] for k in held)
        vz = sum(KEY_VECTORS[k][1] for k in held)
        norm = math.hypot(vx, vz)
        if norm < 1e-9 or tiles <= 0:
            return
        pos[0] += vx / norm * tiles * TILE
        pos[1] += vz / norm * tiles * TILE
        pts.append((pos[0], pos[1]))

    def run(lo: int, hi: int) -> None:
        i = lo
        while i < hi:
            line = lines[i]
            low = line.lower()
            if m := _LOOP.match(line):
                end = _block_end(lines, i)
                saved = env["A_Index"]
                for n in range(1, int(_eval(m.group(1), env)) + 1):
                    env["A_Index"] = n
                    run(i + 1, end)
                env["A_Index"] = saved
                i = end + 1
                continue
            if m := _IF.match(line):
                end = _block_end(lines, i)
                if _eval(m.group(1), env):
                    run(i + 1, end)
                i = end + 1
                continue
            if low.startswith("send"):
                for key, action in _SEND.findall(line):
                    if key not in KEY_VECTORS:
                        raise PatternError(f"unknown key {key}")
                    if action == "down" and key not in held:
                        held.append(key)
                    elif action == "up" and key in held:
                        held.remove(key)
            elif low.startswith("walk("):
                walk(_eval(_first_arg(line[5:line.rindex(")")]), env))
            elif m := _ASSIGN.match(line):
                env[m.group(1)] = _eval(m.group(2), env)
            elif low.startswith(("sleep", "hypersleep", "}")):
                pass
            else:
                raise PatternError(f"unsupported line: {line}")
            i += 1

    run(0, len(lines))
    return pts
