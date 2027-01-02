"""Convert Natro Macro's AutoHotkey walk paths into Honeywise Macro route files.

Natro Macro (https://github.com/NatroTeam/NatroMacro, GPL-3.0) ships paths
that thousands of players have tested. This script translates the small
subset of AutoHotkey those paths use into Honeywise Macro's YAML route steps:

    nm_gotoramp()               -> {ramp: true}
    nm_Walk(n, K1[, K2])        -> {go: [k1, k2], tiles: n}
    Walk(n)                     -> {tiles: n}      (keys already held)
    send "{K down}{K up}{K 2}"  -> down / up / press / turn steps
    Sleep n, HyperSleep(n)      -> {sleep: n}      (milliseconds)
    if (...) {...} else {...}   -> resolved for walking, or {if: expr, ...}
    switch HiveSlot {case ..}   -> {if: "hive_slot == n", ...}
    loop n ...                  -> repeated inline
    Jump([5, K1], [2, K2])      -> {jump: 1400, steps: [go steps]} (gtc-nightmm's own:
                                   jump, walk, and be done 1400 ms after the jump at the earliest)

Paths with a cannon branch (or another way for those who use it) are converted twice: the walking branch becomes
``<route>`` and the cannon branch ``<route>_cannon``. nm_gotocannon() becomes
{cannon: true}, which Honeywise Macro plays by watching for the cannon's E prompt.

Some built-in routes were tuned by hand after live tests (look for comments
saying "tested live"); re-running this script overwrites them, so diff first.

Usage:  python tools/port_natro_paths.py <natro paths dir> <output dir>
"""

from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

import yaml

KEYS = {
    "fwdkey": "w", "backkey": "s", "leftkey": "a", "rightkey": "d",
    "rotleft": ",", "rotright": ".", "rotup": "pageup", "rotdown": "pagedown",
    "zoomin": "i", "zoomout": "o", "sc_e": "e", "sc_space": "space",
    "sc_lshift": "shift", "sc_r": "r", "sc_esc": "esc", "sc_enter": "enter",
    "sc_1": "1", "space": "space", "e": "e", "lshift": "shift",
}

FIELD_NAMES = {
    "bamboo": "bamboo", "blueflower": "blue flower", "cactus": "cactus",
    "clover": "clover", "coconut": "coconut", "dandelion": "dandelion",
    "mountaintop": "mountain top", "mushroom": "mushroom", "pepper": "pepper",
    "pinetree": "pine tree", "pineapple": "pineapple", "pumpkin": "pumpkin",
    "rose": "rose", "spider": "spider", "strawberry": "strawberry",
    "stump": "stump", "sunflower": "sunflower",
}
COLLECT_NAMES = {
    "clock": "dispenser_wealth clock", "gluedis": "dispenser_glue dispenser",
    "honeydis": "dispenser_honey dispenser", "treatdis": "dispenser_treat dispenser",
    "blueberrydis": "dispenser_blueberry dispenser",
    "strawberrydis": "dispenser_strawberry dispenser",
    "coconutdis": "dispenser_coconut dispenser",
    "royaljellydis": "dispenser_royal jelly dispenser",
    "antpass": "dispenser_ant pass dispenser",
    "stickerstack": "collect_sticker stack", "honeystorm": "collect_honeystorm",
    "blender": "collect_blender",
    "normalmm": "memory_normal", "megamm": "memory_mega",
    "nightmm": "memory_night", "extrememm": "memory_extreme",
    "wintermm": "memory_winter",
    "windshrine": "collect_wind shrine", "gummybeacon": "collect_gummy beacon",
    "robopass": "collect_robo pass", "stickerprinter": "collect_sticker printer",
    "rbpdelevel": "collect_robo party de-level", "honeylb": "collect_honey leaderboard",
    # Beesmas
    "stockings": "collect_stockings", "wreath": "collect_honey wreath",
    "feast": "collect_beesmas feast", "gingerbread": "collect_gingerbread house",
    "snowmachine": "collect_snow machine", "candles": "collect_candles",
    "samovar": "collect_samovar", "lidart": "collect_lid art",
}
BOOSTER_NAMES = {"blue": "booster_blue field booster", "red": "booster_red field booster",
                 "mountain": "booster_mountain top booster"}
QUEST_NAMES = {"polar": "quest_polar_bear", "black": "quest_black_bear",
               "brown": "quest_brown_bear", "bucko": "quest_bucko_bee",
               "riley": "quest_riley_bee", "honey": "quest_honey_bee"}


# One of three places where we differ from Natro, and how many of the path's last steps
# we leave out. The whole path missed the honey dispenser 5 times of 5 on Dec 24. The
# one try filmed had its prompt up after the walk left, and Natro's two steps back
# then walked off its pad. andrew agreed to leave those out.
LEFT_OUT = {"dispenser_honey dispenser": 2}
# The second: with hive 3 Natro ends a walk home without "d 35". Live (Dec 31), 4 of 31 such
# walks ended left of the hive and missed it, 0 of 71 to other hives. andrew agreed to end
# it like those.
HIVE_3 = {"if": "hive_slot == 3", "then": [{"go": ["s"], "tiles": 2.7}]}

# The third: how many ms longer a path's glide lasts. Live (Dec 31 to Jan 1, app 0.5.6) 40
# of 72 flights to Polar Bear missed: they came down on the rail at the front of his ledge,
# and the next step, back against that rail from inside, walked off it. By the pictures of
# the way we glide very roughly 17 studs a second, so this lands some 5 further in. Natro's
# flight to the Feast on the same ledge goes further too: it holds W all through the glide.
# andrew agreed (decision card, Jan 1).
LONGER_GLIDE = {"quest_polar_bear_cannon": 300}


def glide_longer(steps: list, ms: int) -> list:
    """The path with ``ms`` more between opening the glider and closing it."""
    opened = next(i for i, step in enumerate(steps) if step.get("press") == "space")
    glide = next(i for i in range(opened, len(steps)) if "sleep" in steps[i])
    return [*steps[:glide], {"sleep": steps[glide]["sleep"] + ms}, *steps[glide + 1:]]


def same_for_hive_3(steps: list) -> list:
    """A walk home whose end is the same for every hive."""
    out = []
    for step in steps:
        if HIVE_3.items() <= step.items():
            out += step["else"]
        else:
            out.append({k: same_for_hive_3(v) if k in ("then", "else") else v
                        for k, v in step.items()})
    return out


class PortError(Exception):
    pass


MOVE_METHOD = "walk"   # which branch of MoveMethod checks to keep
# Names only Natro's scripts know. Inside a string AutoHotkey reads them as keys
# it hasn't got, and sends nothing: "{FwdKey down}" in gtc-blueberrydis.ahk.
NOT_A_KEY = {k for k in KEYS if k not in ("space", "e", "lshift")}
JUMP_MS = 1400         # how long gtc-nightmm's Jump() lasts at least


# --------------------------------------------------------------- lexing
def strip_comments(text: str) -> str:
    out = []
    for line in text.replace("\r", "").lstrip("\ufeff").split("\n"):
        in_q = False
        for i, ch in enumerate(line):
            if ch == '"':
                in_q = not in_q
            elif ch == ";" and not in_q:
                line = line[:i]
                break
        out.append(line)
    return "\n".join(out)


def split_structure(text: str) -> list[str]:
    """One statement or structural brace per line."""
    lines: list[str] = []
    for raw in text.split("\n"):
        buf, in_q = "", False
        for ch in raw:
            if ch == '"':
                in_q = not in_q
            if ch in "{}" and not in_q:
                if buf.strip():
                    lines.append(buf.strip())
                lines.append(ch)
                buf = ""
            else:
                buf += ch
        if buf.strip():
            lines.append(buf.strip())
    return lines


def split_commas(stmt: str) -> list[str]:
    parts, buf, depth, in_q = [], "", 0, False
    for ch in stmt:
        if ch == '"':
            in_q = not in_q
        elif not in_q and ch == "(":
            depth += 1
        elif not in_q and ch == ")":
            depth -= 1
        if ch == "," and depth == 0 and not in_q:
            parts.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if buf.strip():
        parts.append(buf.strip())
    return parts


# ----------------------------------------------------------- conditions
def translate_cond(cond: str):
    """Return True/False if the condition is decided for walking, else an
    expression string over hive_slot / hive_bees."""
    c = cond
    c = re.sub(r'MoveMethod\s*=\s*"(\w+)"',
               lambda m: "True" if m.group(1).lower() == MOVE_METHOD else "False", c, flags=re.I)
    c = re.sub(r"\bHiveBees\b", "hive_bees", c, flags=re.I)
    c = re.sub(r"\bHiveSlot\b", "hive_slot", c, flags=re.I)
    c = c.replace("||", " or ").replace("&&", " and ")
    c = re.sub(r"(?<![<>!=])=(?!=)", "==", c)
    c = " ".join(c.split())
    # Decided if it gives the same answer for every hive slot and bee count.
    results = {bool(eval(c, {"__builtins__": {}}, {"hive_slot": slot, "hive_bees": bees}))
               for slot in range(1, 7) for bees in range(0, 61)}
    if len(results) == 1:
        return results.pop()
    return c


def translate_expr(expr: str):
    e = re.sub(r"\bHiveSlot\b", "hive_slot", expr, flags=re.I)
    e = re.sub(r"\bHiveBees\b", "hive_bees", e, flags=re.I)
    e = " ".join(e.split())
    try:
        v = float(eval(e, {"__builtins__": {}}, {}))
        return int(v) if v.is_integer() else v
    except NameError:
        return e


def key_of(name: str) -> str:
    k = KEYS.get(name.strip().lower())
    if k is None:
        raise PortError(f"unknown key variable {name!r}")
    return k


# ----------------------------------------------------------- send parse
def eval_send_string(arg: str) -> str:
    """Join AHK string concatenation: "{" RotRight " 2}" -> "{. 2}"."""
    out, i = "", 0
    while i < len(arg):
        ch = arg[i]
        if ch == '"':
            j = arg.index('"', i + 1)
            out += arg[i + 1:j]
            i = j + 1
        elif ch.isspace():
            i += 1
        else:
            m = re.match(r"\w+", arg[i:])
            if not m:
                raise PortError(f"cannot read send argument {arg!r}")
            out += key_of(m.group(0))
            i += len(m.group(0))
    return out


def send_steps(text: str) -> list[dict]:
    steps: list[dict] = []
    for token in re.findall(r"\{([^}]*)\}", text):
        parts = token.split()
        key = parts[0].lower()
        if key in NOT_A_KEY:
            continue
        key = KEYS.get(key, key)
        arg = parts[1].lower() if len(parts) > 1 else "1"
        if key in (",", "."):
            n = int(arg) if arg.isdigit() else 1
            steps.append({"turn": n if key == "." else -n})
        elif arg == "down":
            steps.append({"down": [key]})
        elif arg == "up":
            steps.append({"up": [key]})
        elif arg.isdigit():
            steps.append({"press": key, "times": int(arg)} if int(arg) > 1 else {"press": key})
        else:
            raise PortError(f"unknown send token {{{token}}}")
    return merge_keys(steps)


def merge_keys(steps: list[dict]) -> list[dict]:
    out: list[dict] = []
    for s in steps:
        if out and len(s) == 1 and ("down" in s or "up" in s):
            k = next(iter(s))
            if k in out[-1] and len(out[-1]) == 1:
                out[-1][k] = out[-1][k] + s[k]
                continue
        out.append(s)
    return out


# ----------------------------------------------------------- statements
def statement(stmt: str) -> list[dict]:
    steps: list[dict] = []
    for part in split_commas(stmt):
        p = part.strip()
        low = p.lower()
        if not p:
            continue
        if re.fullmatch(r"nm_gotoramp\(\)", low):
            steps.append({"ramp": True})
        elif low.startswith("nm_gotocannon"):
            if MOVE_METHOD != "cannon":
                raise PortError("cannon in walking branch")
            steps.append({"cannon": True})
        elif low.startswith("nm_walk("):
            args = split_commas(p[p.index("(") + 1:p.rindex(")")])
            keys = [key_of(a) for a in args[1:]]
            steps.append({"go": keys, "tiles": translate_expr(args[0])})
        elif low.startswith("jump("):
            moves = [split_commas(m) for m in re.findall(r"\[([^\]]*)\]", p)]
            steps.append({"jump": JUMP_MS, "steps": [
                {"go": [key_of(k) for k in keys], "tiles": translate_expr(n)} for n, *keys in moves]})
        elif low.startswith("walk("):
            steps.append({"tiles": translate_expr(p[5:p.rindex(")")])})
        elif m := re.fullmatch(r"(?:hyper)?sleep\s*\(?\s*([\d.]+)\s*\)?", low):
            steps.append({"sleep": float(m.group(1)) if "." in m.group(1) else int(m.group(1))})
        elif m := re.fullmatch(r"(sendinput|sendevent|send)\s*\(?(.*?)\)?", p, flags=re.I | re.S):
            arg = m.group(2).strip()
            if arg.startswith("(") and arg.endswith(")"):
                arg = arg[1:-1]
            steps += send_steps(eval_send_string(arg))
        elif low.startswith(("setkeydelay", "nm_setshiftlock")):
            continue
        else:
            raise PortError(f"unsupported statement {p!r}")
    return steps


# ---------------------------------------------------------------- parse
class Parser:
    def __init__(self, lines: list[str]):
        self.lines = lines
        self.i = 0

    def peek(self) -> str | None:
        return self.lines[self.i] if self.i < len(self.lines) else None

    def take(self) -> str:
        line = self.lines[self.i]
        self.i += 1
        return line

    def branch(self):
        """Parse a branch, keeping a PortError for later: a branch with
        cannon code is fine as long as the walking route never takes it."""
        try:
            return self.block_or_statement()
        except PortError as exc:
            self.skip_branch()
            return exc

    def skip_branch(self) -> None:
        # Resynchronise after an error inside a braced block.
        depth = 0
        while self.peek() is not None:
            line = self.take()
            if line == "{":
                depth += 1
            elif line == "}":
                if depth == 0:
                    return
                depth -= 1

    def block_or_statement(self) -> list[dict]:
        if self.peek() == "{":
            self.take()
            body = self.parse(until_brace=True)
            return body
        return self.one()

    def parse(self, until_brace: bool = False) -> list[dict]:
        steps: list[dict] = []
        while self.peek() is not None:
            if self.peek() == "}":
                if until_brace:
                    self.take()
                    return steps
                raise PortError("unexpected }")
            steps += self.one()
        if until_brace:
            raise PortError("missing }")
        return steps

    def one(self) -> list[dict]:
        line = self.take()
        low = line.lower()
        if low == "jump(movements*)" and self.peek() == "{":    # its definition: see ``statement``
            self.take()
            self.skip_branch()
            return []
        if re.match(r"if\b", low):
            cond = line[2:].strip()
            then = self.branch()
            other: list[dict] | PortError = []
            if self.peek() and self.peek().lower().startswith("else"):
                rest = self.take()[4:].strip()
                if rest:
                    self.lines.insert(self.i, rest)
                other = self.branch()
            decided = translate_cond(cond)
            if decided is True:
                other = []
            elif decided is False:
                then = []
            for b in (then, other):
                if isinstance(b, PortError):
                    raise b
            if decided is True:
                return then
            if decided is False:
                return other
            step: dict = {"if": decided, "then": then}
            if other:
                step["else"] = other
            return [step]
        if re.match(r"switch\b", low):
            var = line[6:].strip()
            if self.take() != "{":
                raise PortError("switch without {")
            return [self.switch(var)]
        if m := re.match(r"loop\s+(\d+)\s*(.*)", low):
            n, rest = int(m.group(1)), line[m.end(1):].strip()
            if rest:
                self.lines.insert(self.i, rest)
            body = self.block_or_statement()
            return [copy.deepcopy(step) for _ in range(n) for step in body]
        return statement(line)

    def switch(self, var: str) -> dict:
        cases: list[tuple[str | None, list[dict]]] = []
        current: list[dict] | None = None
        while True:
            line = self.peek()
            if line is None:
                raise PortError("unterminated switch")
            if line == "}":
                self.take()
                break
            if m := re.match(r"case\s+(.+?):\s*(.*)", line, flags=re.I):
                self.take()
                current = []
                cases.append((m.group(1), current))
                if m.group(2):
                    self.lines.insert(self.i, m.group(2))
                continue
            if m := re.match(r"default:\s*(.*)", line, flags=re.I):
                self.take()
                current = []
                cases.append((None, current))
                if m.group(1):
                    self.lines.insert(self.i, m.group(1))
                continue
            if current is None:
                raise PortError("statement before case")
            current += self.one()
        name = translate_expr(var)
        default = next((body for v, body in cases if v is None), [])
        result: list[dict] = default
        for value, body in reversed([c for c in cases if c[0] is not None]):
            conds = " or ".join(f"{name} == {v.strip()}" for v in value.split(","))
            result = [{"if": conds, "then": body, **({"else": result} if result else {})}]
        return result[0] if result else {"sleep": 0}


def convert(text: str, move_method: str = "walk") -> list[dict]:
    global MOVE_METHOD
    MOVE_METHOD = move_method
    try:
        lines = split_structure(strip_comments(text))
        return Parser(lines).parse()
    finally:
        MOVE_METHOD = "walk"


def route_name(prefix: str, key: str) -> str | None:
    if prefix == "gtf":
        return f"hive_to_{FIELD_NAMES[key]}" if key in FIELD_NAMES else None
    if prefix == "wf":
        return f"{FIELD_NAMES[key]}_to_hive" if key in FIELD_NAMES else None
    if prefix == "gtp":
        return f"planter_{FIELD_NAMES[key]}" if key in FIELD_NAMES else None
    if prefix == "gtc":
        return COLLECT_NAMES.get(key.lower())
    if prefix == "gtb":
        return BOOSTER_NAMES.get(key)
    if prefix == "gtq":
        return QUEST_NAMES.get(key)
    return None


class NoAliasDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


HEADER = """\
# Ported from Natro Macro's path "{src}"
# https://github.com/NatroTeam/NatroMacro (GPL-3.0) by the Natro Team and
# path contributors. Converted by tools/port_natro_paths.py; edit freely.
"""


# Paths Natro has in natro_macro.ahk itself, not in a file: (where, text, start).
FROM_SCRIPT = {
    "collect_stockings from clock": ("nm_Stockings", """
Send "{" FwdKey " down}"
Walk(6.5)
Send "{space down}"
Sleep 100
Send "{space up}"
Walk(6.5)
Send "{" FwdKey " up}"
nm_Walk(24.5, RightKey)
nm_Walk(3, FwdKey)
""", "wealth clock"),
}


def main(src_dir: str, out_dir: str) -> int:
    src, out = Path(src_dir), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    ok, failed = 0, []
    for path in sorted(src.glob("*.ahk")):
        prefix, _, key = path.stem.partition("-")
        name = route_name(prefix, key)
        if not name:
            continue
        text = path.read_text(encoding="utf-8-sig")
        variants = [("walk", name)]
        # The way to the red booster and the one home from pine tree go another way
        # too when Natro is set to cannon, though they never call nm_gotocannon().
        if re.search("gotocannon|movemethod", text, flags=re.I):
            variants.append(("cannon", f"{name}_cannon"))
        for method, rname in variants:
            try:
                steps = convert(text, method)
            except PortError as exc:
                failed.append(f"{path.name} ({method}): {exc}")
                continue
            header = HEADER
            if left_out := LEFT_OUT.get(rname):
                steps = steps[:-left_out]
                header += f"# Natro's last {left_out} steps are left out: see LEFT_OUT there.\n"
            if "_to_hive" in rname and (same := same_for_hive_3(steps)) != steps:
                steps = same
                header += "# Hive 3 ends like the others, not as in Natro: see HIVE_3 there.\n"
            if longer := LONGER_GLIDE.get(rname):
                steps = glide_longer(steps, longer)
                header += f"# The glide lasts {longer} ms longer than Natro's: see LONGER_GLIDE there.\n"
            start = "field" if prefix == "wf" else "hive"
            doc = {"name": rname, "units": "tiles", "start": start, "steps": steps}
            target = out / (rname.replace(" ", "_") + ".yaml")
            target.write_text(header.format(src=path.name)
                              + yaml.dump(doc, Dumper=NoAliasDumper, sort_keys=False,
                                          default_flow_style=None, width=100))
            ok += 1
    for rname, (where, text, start) in FROM_SCRIPT.items():
        doc = {"name": rname, "units": "tiles", "start": start, "steps": convert(text, "walk")}
        (out / (rname.replace(" ", "_") + ".yaml")).write_text(
            HEADER.format(src=f"natro_macro.ahk, {where}")
            + yaml.dump(doc, Dumper=NoAliasDumper, sort_keys=False,
                        default_flow_style=None, width=100))
        ok += 1
    print(f"Converted {ok} paths")
    for f in failed:
        print("  skipped", f)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
