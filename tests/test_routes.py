"""Built-in routes: they load, play cleanly for every hive slot, take the
times the tile math says, and the Natro converter reads AHK correctly."""

import importlib.util
import logging
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from bssmacro import constants
from bssmacro.config import Config, FieldSlot
from bssmacro.core.input import FakeInput
from bssmacro.core.movement import Mover
from bssmacro.core.routes import BUILTIN_ROUTE_DIR, Route, RouteBook, safe_eval
from bssmacro.tasks.gather import GatherTask

from .conftest import blank_frame, draw_backpack

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("port", ROOT / "tools" / "port_natro_paths.py")
port = importlib.util.module_from_spec(spec)
spec.loader.exec_module(port)

BOOK = RouteBook(directory=Path("/nonexistent"), builtin_dir=BUILTIN_ROUTE_DIR)
ALL_ROUTES = BOOK.builtin_names()
STEP_KEYS = {"ramp", "go", "tiles", "down", "up", "sleep", "if", "press", "turn",
             "walk", "hold", "wait", "timeline", "cannon", "prompt", "jump"}


class TimedInput(FakeInput):
    def __init__(self, clock):
        super().__init__()
        self.clock = clock

    def _raw_key(self, key, down):
        self.events.append(("key", key, down, self.clock.t))


def held_durations(events):
    """[(keys held together, seconds)] from timed key events."""
    out, held, last = [], set(), None
    for e in events:
        if e[0] != "key":
            continue
        _, key, down, t = e
        if held and last is not None and t > last:
            out.append((frozenset(held), t - last))
        (held.add if down else held.discard)(key)
        last = t
    return out


def walk_steps(steps):
    for s in steps:
        yield s
        if "if" in s:
            yield from walk_steps(s.get("then", []))
            yield from walk_steps(s.get("else", []))
        yield from walk_steps(s.get("steps", []))


# ---------------------------------------------------------------- coverage
def test_every_field_has_a_builtin_route_both_ways():
    for field in constants.FIELDS:
        assert BOOK.has(f"hive_to_{field}"), field
        assert BOOK.has(f"{field}_to_hive"), field


def test_every_place_natro_goes_to_has_a_builtin_route():
    """andrew, Dec 24: add the ones we didn't have, copied like the others."""
    names = [f"planter_{field}" for field in constants.FIELDS]
    names += [*port.COLLECT_NAMES.values(), *port.BOOSTER_NAMES.values(), *port.QUEST_NAMES.values()]
    assert len(names) == 17 + 31 + 3 + 6
    assert [n for n in names if not (BOOK.has(n) or BOOK.has(f"{n}_cannon"))] == []


def test_places_natro_goes_another_way_to_with_the_cannon_setting():
    """These two never call nm_gotocannon(), so for days we only had their other half."""
    for name in ("booster_red field booster", "pine tree_to_hive"):
        cannon = BOOK.get(f"{name}_cannon")
        assert cannon is not None and cannon.steps != BOOK.get(name).steps


def test_default_preset_needs_no_recording():
    from bssmacro.__main__ import required_routes

    cfg = Config()
    cfg.collect.dispensers = {k: True for k in cfg.collect.dispensers}
    cfg.collect.field_boosters = {k: True for k in cfg.collect.field_boosters}
    for giver in ("polar_bear", "bucko_bee", "riley_bee", "black_bear", "brown_bear",
                  "honey_bee"):
        setattr(cfg.quests, giver, True)
    missing = [n for n in required_routes(cfg)
               if not (BOOK.has(n) or BOOK.has(f"{n}_cannon"))]
    assert missing == []


@pytest.mark.parametrize("name", ALL_ROUTES)
def test_builtin_route_is_well_formed(name):
    route = BOOK.get(name)
    assert route.units == "tiles" and route.builtin
    assert route.steps
    for step in walk_steps(route.steps):
        assert set(step) & STEP_KEYS, step
        for k in ("go", "down", "up"):
            for key in step.get(k, []):
                assert key in {"w", "a", "s", "d", "space", "e", "shift"}, (name, step)


@pytest.mark.parametrize("name", ALL_ROUTES)
@pytest.mark.parametrize("slot", [1, 3, 6])
@pytest.mark.parametrize("bees", [10, 30, 50])
def test_builtin_route_plays_cleanly(name, slot, bees, control, clock, caplog):
    inp = FakeInput()
    mover = Mover(inp, control, walkspeed=28)
    route = BOOK.get(name)
    t0 = clock.t
    with caplog.at_level(logging.WARNING):
        route.play(mover, 28, hive_slot=slot, hive_bees=bees,
                   hooks={"cannon": lambda: None})
    assert "unknown step" not in caplog.text
    assert not inp.held                       # never leaves a key stuck down
    assert 0.3 < clock.t - t0 < 180           # plausible travel time


# ------------------------------------------------------------ tile timing
def test_pine_tree_route_timing_matches_tile_math(control, clock):
    inp = TimedInput(clock)
    mover = Mover(inp, control, walkspeed=28)
    BOOK.get("hive_to_pine tree").play(mover, 28, hive_slot=6)
    holds = [(sorted(k), round(t, 2)) for k, t in held_durations(inp.events)
             if k & {"w", "a", "s", "d"}]
    per_tile = 4 / 28
    expected = [(["w"], 5), (["d"], 9.2 * 6 - 4), (["a", "s"], 67.5), (["w"], 31),
                (["a"], 7.8), (["s"], 10), (["d"], 5), (["w"], 1.5), (["a"], 60),
                (["d"], 3.75), (["w"], 38), (["a", "w"], 33)]
    assert len(holds) == len(expected)
    for (keys, secs), (ekeys, tiles) in zip(holds, expected):
        assert keys == ekeys
        assert secs == pytest.approx(tiles * per_tile, abs=0.06)


def test_ramp_depends_on_hive_slot(control, clock):
    times = {}
    for slot in (1, 6):
        inp = TimedInput(clock)
        mover = Mover(inp, control, walkspeed=28)
        BOOK.get("hive_to_sunflower").play(mover, 28, hive_slot=slot)
        right = [t for k, t in held_durations(inp.events) if k == {"d"}]
        times[slot] = right[0]
    assert times[6] - times[1] == pytest.approx(9.2 * 5 * 4 / 28, abs=0.06)


def test_faster_walkspeed_shortens_routes(control, clock):
    durations = []
    for speed in (20, 40):
        mover = Mover(FakeInput(), control, walkspeed=speed)
        t0 = clock.t
        BOOK.get("hive_to_rose").play(mover, speed, hive_slot=6)
        durations.append(clock.t - t0)
    assert durations[0] > durations[1] * 1.6


def test_the_walk_home_is_the_same_for_hive_3(control, clock):
    route = BOOK.get("pine tree_to_hive")
    lens = {}
    for slot in (3, 5):
        mover = Mover(FakeInput(), control, walkspeed=28)
        t0 = clock.t
        route.play(mover, 28, hive_slot=slot)
        lens[slot] = clock.t - t0
    # Natro's stops at hive 3 without the 35 tiles to the ramp side; andrew chose those too.
    assert lens[5] == pytest.approx(lens[3], abs=0.01)


# -------------------------------------------------------------- safe eval
def test_safe_eval():
    assert safe_eval("9.2*(7-hive_slot) + 10", {"hive_slot": 6}) == pytest.approx(19.2)
    assert safe_eval("hive_slot == 3 or hive_bees < 12", {"hive_slot": 1, "hive_bees": 5})
    assert safe_eval(4.5, {}) == 4.5
    for bad in ("__import__('os')", "open('x')", "(1).__class__", "unknown + 1"):
        with pytest.raises(Exception):
            safe_eval(bad, {"hive_slot": 1})


# ---------------------------------------------------------- face the hive
@pytest.mark.parametrize("start_facing_hive", [True, False])
def test_reset_ends_facing_the_hive(make_game, start_facing_hive):
    turns = {"n": 0 if start_facing_hive else 4}

    def frame():
        f = draw_backpack(blank_frame(value=70), 0)
        if turns["n"] % 8 == 0:                      # looking at the hive
            f[int(f.shape[0] * 0.05):int(f.shape[0] * 0.3)] = (235, 175, 40)  # comb
        return f

    game = make_game(frame_fn=frame)
    orig = game.inp._raw_key

    def track(key, down):
        if down and key == ".":
            turns["n"] += 1
        orig(key, down)
    game.inp._raw_key = track
    game.reset_character()
    assert turns["n"] % 8 == 0                       # facing the hive
    assert game.inp.pressed_keys()[:3] == ["esc", "r", "enter"]


# ------------------------------------------------- end-to-end, every field
@pytest.mark.parametrize("field", sorted(constants.FIELDS))
def test_gather_trip_on_builtin_route(make_game, field):
    from bssmacro.core import vision

    level = {"pct": 0}

    def frame():
        level["pct"] = min(100, level["pct"] + 4)
        return vision.draw_cannon_prompt(draw_backpack(blank_frame(), level["pct"]))

    cfg = Config()
    cfg.gather.fields = [FieldSlot(name=field, max_backpack=90)]
    cfg.convert.balloon_wait = 0
    cfg.convert.convert_timeout = 3
    game = make_game(cfg, frame, builtin_routes=True)
    GatherTask().run(game)
    assert game.stats.counters["gather trips"] == 1
    assert game.stats.counters.get("missing routes", 0) == 0
    assert not game.inp.held


# --------------------------------------------------------------- converter
def test_converter_picks_walk_branch_and_parses_send():
    ahk = '''
    if (MoveMethod = "Cannon") {
        nm_gotoramp()
        nm_gotocannon()
    } else {
        nm_gotoramp()
        nm_Walk(67.5, BackKey, LeftKey) ; comment
        send "{" RotRight " 4}"
        Send "{space down}{" RightKey " down}"
        HyperSleep(300)
        Walk(2)
        send "{" RightKey " up}{space 2}"
    }
    nm_Walk(9.2*(7-HiveSlot) + 10, LeftKey)
    '''
    assert port.convert(ahk) == [
        {"ramp": True},
        {"go": ["s", "a"], "tiles": 67.5},
        {"turn": 4},
        {"down": ["space", "d"]},
        {"sleep": 300},
        {"tiles": 2},
        {"up": ["d"]},
        {"press": "space", "times": 2},
        {"go": ["a"], "tiles": "9.2*(7-hive_slot) + 10"},
    ]


def test_converter_sends_nothing_for_a_key_autohotkey_hasnt_got():
    """gtc-blueberrydis has "{FwdKey down}" inside the quotes. AutoHotkey sends
    nothing for it, so Natro jumps on the spot. We held W there and flew past
    the dispenser, live on Dec 24."""
    assert port.convert('send "{FwdKey down}{space down}"') == [{"down": ["space"]}]
    route = (ROOT / "bssmacro/builtin_routes/dispenser_blueberry_dispenser_cannon.yaml").read_text()
    assert "- down: [space]\n" in route and "w, space" not in route


def test_the_honey_dispensers_path_ends_on_its_pad(tmp_path):
    """Natro's two steps back took us off the pad, live on Dec 24."""
    src, out = tmp_path / "natro", tmp_path / "ours"
    src.mkdir()
    (src / "gtc-honeydis.ahk").write_text(
        "nm_Walk(1, FwdKey)\nnm_Walk(9.2*(7-HiveSlot) + 10, LeftKey)\n"
        "nm_Walk(2, BackKey, RightKey)\nnm_Walk(2, BackKey)\n")
    port.main(str(src), str(out))
    name = "dispenser_honey_dispenser.yaml"
    assert (out / name).read_text() == (ROOT / "bssmacro/builtin_routes" / name).read_text()
    assert BOOK.get("dispenser_honey dispenser").steps == [
        {"go": ["w"], "tiles": 1}, {"go": ["a"], "tiles": "9.2*(7-hive_slot) + 10"}]


def test_converter_switch_loop_and_conditions():
    ahk = '''
    If ((HiveBees < 25) || (MoveMethod = "Walk")) {
        loop 2
            send("{" RotLeft "}"), Sleep(50)
        switch HiveSlot
        {
        case 3:
        nm_Walk(2.7, BackKey)
        default:
        nm_Walk(35, RightKey)
        }
    }
    else {
        SendInput "{" SC_Space " down}"
    }
    if (HiveBees > 25) {
        nm_Walk(1, FwdKey)
    }
    '''
    steps = port.convert(ahk)
    assert steps[:4] == [{"turn": -1}, {"sleep": 50}, {"turn": -1}, {"sleep": 50}]
    assert steps[4] == {"if": "hive_slot == 3", "then": [{"go": ["s"], "tiles": 2.7}],
                        "else": [{"go": ["d"], "tiles": 35}]}
    assert steps[5]["if"] == "(hive_bees > 25)"


def test_a_flight_to_polar_bear_that_came_down_short_lands_inside(control, clock):
    """Live, Dec 31 to Jan 1: 40 of 72 flights missed. The pictures show them coming down
    on the front rail of his ledge, and the step back that should end against the rail
    then walked off it. Here the rail's inner side is at 0 and we glide 17 studs a second."""
    natro = [{"sleep": 800}, {"up": ["w"]}, {"press": "space", "times": 2},
             {"sleep": 2100}, {"press": "space"}, {"sleep": 1000}]
    longer = port.glide_longer(natro, port.LONGER_GLIDE["quest_polar_bear_cannon"])
    assert [(a, b) for a, b in zip(natro, longer) if a != b] == [({"sleep": 2100}, {"sleep": 2400})]

    inp = TimedInput(clock)
    BOOK.get("quest_polar_bear_cannon").play(
        Mover(inp, control, 32), 32, hive_slot=2, hooks={"cannon": lambda: None})
    taps = [t for _, key, down, t in inp.events if key == "space" and down][-3:]
    further = 17 * (taps[2] - taps[1] - 2.1)
    walk = held_durations(e for e in inp.events if e[3] >= taps[2] + 0.9)

    def ends(at, depth=25.0):
        """How far in from the rail the walk after the landing ends, or None if it fell off."""
        if at < 0:
            return None
        for keys, secs in walk:
            way = ("w" in keys) - ("s" in keys)
            at += way * 32 * secs * (0.5 ** 0.5 if len(keys) == 2 else 1)
            at = min(max(at, 0.0), depth)
        return at

    short = -2.0                                # on top of the rail
    assert ends(short) is None
    assert ends(short + further) is not None
    # A flight that was long enough before ends where it did, up to 14 studs further in.
    assert ends(0.0) == pytest.approx(ends(14.0 + further), abs=0.01)


def test_hive_3_ends_like_the_others():
    """Live, Dec 31: 4 of 31 walks home to hive 3 missed it, 0 of 71 to the others."""
    end = [{"go": ["s"], "tiles": 1.5}, {"go": ["d"], "tiles": 35}, {"go": ["s"], "tiles": 2.7}]
    steps = [{"if": "hive_slot == 3", "then": [{"go": ["s"], "tiles": 2.7}], "else": end}]
    assert port.same_for_hive_3(steps) == end
    nested = [{"if": "hive_bees < 25", "then": steps, "else": []}]
    assert port.same_for_hive_3(nested) == [{"if": "hive_bees < 25", "then": end, "else": []}]
    home = sorted(BUILTIN_ROUTE_DIR.glob("*_to_hive*.yaml"))
    assert home and not [p.name for p in home if "hive_slot == 3" in p.read_text()]


def test_converter_and_player_know_night_memory_matchs_jumps(control, clock):
    steps = port.convert('''
    Jump([2.5, FwdKey], [2, FwdKey, LeftKey])
    nm_Walk(2, FwdKey)
    ; jump function
    Jump(movements*) {
        send "{" SC_Space " down}"
        for params in movements
            nm_Walk(params*)
        Sleep Max(1400-(current-jumped)//10000, -1)
    }
    ''')
    assert steps == [{"jump": 1400, "steps": [{"go": ["w"], "tiles": 2.5},
                                              {"go": ["w", "a"], "tiles": 2}]},
                     {"go": ["w"], "tiles": 2}]
    inp = TimedInput(clock)
    t0 = clock.t
    Route("moon", steps, units="tiles").play(Mover(inp, control, walkspeed=28), 28)
    keys = [(k, down, round(t - t0, 2)) for _, k, down, t in inp.events]
    assert keys[:2] == [("space", True, 0.0), ("space", False, 0.1)]
    assert ("w", True, 0.1) in keys                 # it walks in the air
    assert keys[-2] == ("w", True, 1.4)             # and walks on when Natro does


def test_converter_rejects_cannon_only_paths():
    with pytest.raises(port.PortError):
        port.convert("nm_gotoramp()\nnm_gotocannon()\n")


def test_reset_turn_offset_flips_the_camera(make_game):
    cfg = Config()
    cfg.character.reset_turn_offset = 4
    game = make_game(cfg)
    game.reset_character()
    # 4 turns to compare both ways (+4 back if needed) plus the 4 offset turns.
    assert game.inp.pressed_keys().count(".") in (8, 12)


def test_natro_orientation_forward_is_toward_hives():
    """Natro's return paths end by walking forward into the hives and right
    to the ramp in the standard orientation, which is why we face the hive."""
    steps = BOOK.get("sunflower_to_hive").steps
    assert steps[0] == {"turn": -2}                  # undo the field turn
    assert steps[-2]["go"] == ["d"]                  # right to the ramp


# ----------------------------------------------------------------- cannon
def test_cannon_prompt_detection():
    from bssmacro.core import vision
    f = blank_frame(w=2560, h=1529, value=60)
    assert not vision.cannon_prompt_visible(f)
    f[:200] = (255, 255, 255)                 # bright sky is not prompt text
    assert not vision.cannon_prompt_visible(f)
    vision.draw_cannon_prompt(f, x=37, y=31)
    assert vision.cannon_prompt_visible(f)


def _cannon_game(make_game, prompt):
    from bssmacro.core import vision
    cfg = Config()
    cfg.character.move_method = "cannon"

    def frame():
        f = draw_backpack(blank_frame(), 0)
        return vision.draw_cannon_prompt(f) if prompt["on"] else f
    return make_game(cfg, frame_fn=frame, builtin_routes=True)


def test_cannon_route_played_when_prompt_shows(make_game):
    game = _cannon_game(make_game, {"on": True})
    assert game.travel("hive_to_pine tree")
    keys = game.inp.pressed_keys()
    assert "e" in keys and keys.count("space") >= 3   # jump, fire, glide
    assert not game.inp.held


def test_a_flight_keeps_natros_times(make_game, monkeypatch, clock):
    """Our two spaces took 0.2 s where Natro's are one instant, so gliders
    opened late: Spider's flight had been cut by 225 ms to land at all."""
    game = _cannon_game(make_game, {"on": True})
    seen, fired, raw = [], [0.0], game.inp._raw_key

    def key(k, down):
        if k == "e" and down:
            fired[0] = clock.now()
            seen.clear()
        seen.append((k, down, round(clock.now() - fired[0], 3)))
        raw(k, down)
    monkeypatch.setattr(game.inp, "_raw_key", key)
    assert game.travel("hive_to_stump")
    assert seen == [
        ("e", True, 0.0), ("e", False, 0.1), ("a", True, 0.1),
        ("space", True, 1.95), ("space", False, 1.95), ("space", True, 1.95), ("space", False, 1.95),
        ("a", False, 4.7), (",", True, 4.7), (",", False, 4.7), (",", True, 4.7), (",", False, 4.7),
        ("w", True, 4.7), ("a", True, 4.7), ("a", False, 5.6),
        ("w", False, 7.25), ("space", True, 7.25), ("space", False, 7.25)]


def test_a_missed_cannon_is_reset_and_tried_again_like_natro(make_game, caplog):
    """Natro resets and walks to the cannon again, up to ten times, and never
    walks to the field instead."""
    game = _cannon_game(make_game, {"on": False})
    resets, reset = [], game.reset_character
    game.reset_character = lambda: resets.append(1) or reset()
    with caplog.at_level(logging.INFO):
        assert not game.travel("hive_to_pine tree")
    assert "Didn't reach the cannon (try 10 of 10)" in caplog.text
    assert len(resets) == 10                         # before the trip, then after each miss but the last
    assert game.stats.counters["cannon misses"] == 1
    assert "e" not in game.inp.pressed_keys()        # never fired
    assert not game.inp.held


def test_a_cannon_reached_on_a_later_try_is_taken(make_game):
    prompt = {"on": False}
    game = _cannon_game(make_game, prompt)
    resets, reset = [], game.reset_character

    def count():
        resets.append(1)
        prompt["on"] = len(resets) >= 4
        reset()
    game.reset_character = count
    assert game.travel("hive_to_pine tree")
    assert len(resets) == 4 and "e" in game.inp.pressed_keys()


def test_walk_setting_skips_the_cannon(make_game):
    game = _cannon_game(make_game, {"on": True})
    game.cfg.character.move_method = "walk"
    game.travel("hive_to_pine tree")
    assert "e" not in game.inp.pressed_keys()


def test_brown_bear_goes_by_cannon_on_the_walk_setting_too(make_game):
    game = _cannon_game(make_game, {"on": True})
    game.cfg.character.move_method = "walk"
    assert game.travel("quest_brown_bear")
    assert "e" in game.inp.pressed_keys()


def test_home_from_pine_tree_goes_on_foot_on_the_cannon_setting_too(make_game):
    """Live (Dec 25) the Blue Cannon missed our hive 5 times in 8, and each miss
    cost the bag. On foot, by Natro's other path, 19 of 21 laps got home."""
    def keys(method):
        game = make_game(builtin_routes=True)
        game.cfg.character.move_method = method
        game.cfg.character.hive_bees = 50
        assert game.travel("pine tree_to_hive", from_reset=False)
        return game.inp.pressed_keys()
    assert "e" not in keys("cannon")
    assert keys("cannon") == keys("walk")


# ------------------------------------------------------------------- hive
def test_hive_prompt_detection():
    from bssmacro.core import vision
    f = blank_frame(w=2560, h=1529, value=60)
    assert not vision.prompt_box_visible(f) and not vision.claim_prompt_visible(f)
    f[:160] = (113, 112, 202)                  # purple-blue dusk sky, no prompt
    f[40:130:9, 1000:1500] = vision.PROMPT_TEXT_RGB
    assert not vision.prompt_box_visible(f)
    f = vision.draw_hive_prompt(blank_frame(w=2560, h=1529, value=60), claim=True)
    assert vision.prompt_box_visible(f) and vision.claim_prompt_visible(f)
    f = vision.draw_hive_prompt(blank_frame(w=2560, h=1529, value=60), claim=False)
    assert vision.prompt_box_visible(f) and not vision.claim_prompt_visible(f)


def _hive_game(make_game, frames):
    """A game whose screen shows ``frames(n)`` on the n-th grab."""
    count = {"n": 0}

    def frame():
        count["n"] += 1
        return frames(count["n"])
    return make_game(Config(), frame_fn=frame, builtin_routes=True)


def test_ensure_hive_keeps_an_owned_hive(make_game):
    from bssmacro.core import vision
    game = _hive_game(make_game, lambda n: vision.draw_hive_prompt(
        draw_backpack(blank_frame(), 0), claim=False, collect=True))
    assert game.ensure_hive()
    assert "e" not in game.inp.pressed_keys()
    # Every pad here shows our own prompt, so the row walk finds it at the
    # first pad.
    assert game.cfg.reconnect.hive_slot == 1
    assert not game.inp.held


def test_ensure_hive_claims_the_first_free_hive(make_game):
    from bssmacro.core import vision
    state = {"claimed": False}

    def frames(n):
        f = draw_backpack(blank_frame(), 0)
        if state["claimed"] or n < 40:
            return f
        return vision.draw_hive_prompt(f, claim=True)
    game = _hive_game(make_game, frames)
    press = game.inp.press

    def press_and_claim(key, *a, **kw):
        if key == "e":
            state["claimed"] = True
        return press(key, *a, **kw)
    game.inp.press = press_and_claim
    assert game.ensure_hive()
    assert "e" in game.inp.pressed_keys()
    assert 1 <= game.cfg.reconnect.hive_slot <= 6
    assert not game.inp.held


class _HiveRow:
    """The spawn pad and the six hives, in tiles: 9.2 apart, hive 3 straight ahead
    of the pad and its wall 16 tiles in. The ramp stops us right of hive 1, 3.8
    tiles before its prompt comes up (live, laps 17 and 18)."""

    WALL, RAMP = 16.0, 24.7

    def __init__(self, free=(), own=None, spawn=(0.0, 0.0)):
        self.free, self.own, self.spawn = set(free), own, spawn
        self.x, self.z = spawn
        self.haste = 1.0
        self.empty_bag = True
        self.others = set()             # hives with another player on their pad

    def walk(self, keys, tiles):
        step = tiles / (2 ** 0.5 if len(keys) == 2 else 1)
        self.x += step * (("d" in keys) - ("a" in keys))
        self.z += step * (("w" in keys) - ("s" in keys))
        self.x, self.z = min(self.x, self.RAMP), min(self.z, self.WALL)

    def here(self):
        """The hive whose pad we're on, if any."""
        slot = round(3 - self.x / 9.2)
        on = abs(self.x - (3 - slot) * 9.2) < 2.5 and self.z >= self.WALL - 5
        return slot if on and 1 <= slot <= 6 else None

    def frame(self, n):
        from bssmacro.core import vision
        f, slot = draw_backpack(blank_frame(), 0), self.here()
        if slot is not None and slot == self.own:
            return vision.draw_hive_prompt(f, claim=False, collect=self.empty_bag,
                                           make=not self.empty_bag)
        if slot in self.others:
            return vision.draw_hive_prompt(f, claim=False)
        if self.own is None and slot in self.free:
            return vision.draw_hive_prompt(f, claim=True)
        return f

    def play(self, make_game, wanted):
        """A game played on it."""
        game = _hive_game(make_game, self.frame)
        game.cfg.reconnect.hive_slot = wanted
        speed, press = game.cfg.character.walkspeed / 4, game.inp.press
        sleep = game.control._sleeper

        def pass_time(secs):
            if held := game.inp.held & {"w", "a", "s", "d"}:
                self.walk(held, secs * speed * self.haste)
            sleep(secs)
        game.control._sleeper = pass_time

        def press_key(key, *a, **k):
            if key == "e" and self.here() in self.free:
                self.own = self.here()
                self.free.discard(self.own)
            if key == "r":              # back to our hive, or without one to the pad
                self.x, self.z = self.spawn if self.own is None \
                    else ((3 - self.own) * 9.2, self.WALL - 2)
            return press(key, *a, **k)
        game.inp.press = press_key
        return game


@pytest.mark.parametrize("wanted, free, claimed", [
    *((slot, {1, 2, 3, 4, 5, 6}, slot) for slot in range(1, 7)),    # each way there
    (3, {1, 3, 5}, 3),      # the setting's hive is free
    (3, {2, 5}, 2),         # taken: back to the free one nearest the ramp
    (6, {4}, 4),            # the same from the end of the row
    (2, {5, 6}, 5),         # nothing free up to it: the next free one
])
def test_the_hive_of_the_setting_is_claimed_when_free(make_game, wanted, free, claimed):
    """Natro's nm_claimHiveSlot, walked from the spawn pad. Live (lap 12, Dec 24)
    our own walk came by no prompt at all with three hives free."""
    row = _HiveRow(free)
    game = row.play(make_game, wanted)
    assert game.ensure_hive()
    assert row.own == claimed == game.cfg.reconnect.hive_slot
    assert game.inp.pressed_keys().count("e") == 1
    assert not game.inp.held


@pytest.mark.parametrize("own", range(1, 7))
@pytest.mark.parametrize("haste", [1.0, 1.2, 1.5])
def test_our_hive_is_found_with_haste_and_slow_looks(make_game, own, haste):
    """Live (laps 15 and 16, Dec 24) hive 3 was read as 2 with haste on: each
    look at our speed takes a while, and a is held all that time."""
    row = _HiveRow(own=own)
    row.haste = haste
    game = row.play(make_game, 7 - own)

    def slow_look():
        game.control._sleeper(0.15)
        return haste
    game.mover.speed = slow_look
    assert game.ensure_hive()
    assert game.cfg.reconnect.hive_slot == own
    assert not game.inp.held


@pytest.mark.parametrize("readings, slot, walks", [
    ([45.7, 39.0], 5, 2),           # live, Dec 25: 45.7 alone was taken for hive 6
    ([39.0], 5, 1),
    ([45.7, 46.0], 6, 2),           # twice the same: believed
    ([45.7, 44.0, None], 5, 3),     # never sure: the one nearest to a hive
])
def test_a_reading_between_two_hives_is_walked_again(make_game, monkeypatch, readings, slot, walks):
    game = _HiveRow(own=5).play(make_game, 2)
    left = list(readings)
    monkeypatch.setattr(game, "_tiles_to_our_prompt", lambda: left.pop(0))
    assert game.ensure_hive()
    assert game.cfg.reconnect.hive_slot == slot
    assert len(readings) - len(left) == walks


@pytest.mark.parametrize("walkspeed, readings, says", [
    (33.35, [45.7, 46.8], "29 would fit"),      # live, Dec 25: no gifted Hasty Bee any more
    (29.0, [35.4, 35.3], "33.35 would fit"),    # and one that's new
    (29.0, [40.7], None),
])
def test_prompts_between_the_hives_put_the_walk_speed_in_doubt(
        make_game, monkeypatch, caplog, walkspeed, readings, says):
    game = _HiveRow(own=5).play(make_game, 5)
    game.cfg.character.walkspeed = walkspeed
    left = list(readings)
    monkeypatch.setattr(game, "_tiles_to_our_prompt", lambda: left.pop(0))
    assert game.ensure_hive()
    warned = [r.getMessage() for r in caplog.records if "Walk speed" in r.getMessage()]
    assert (says is None and not warned) or (len(warned) == 1 and says in warned[0])


@pytest.mark.parametrize("own, tiles", [(5, 40.7), (3, 22.0)])
def test_where_our_prompt_came_up_live_gives_our_hive(make_game, monkeypatch, own, tiles):
    """Measured live in laps 18 and 17 (Dec 24). A third of a hive either way must
    still give the same hive."""
    for off in (-3.5, 0.0, 3.5):
        game = _HiveRow(own=own).play(make_game, 1)
        monkeypatch.setattr(game, "_tiles_to_our_prompt", lambda at=tiles + off: at)
        assert game.ensure_hive()
        assert game.cfg.reconnect.hive_slot == own


@pytest.fixture
def at_our_hive(make_game, monkeypatch):
    """A game that owns hive 2, sees it after a reset, and has a route from it."""
    from bssmacro.core import vision
    row = _HiveRow(own=2)
    game = row.play(make_game, 2)
    monkeypatch.setattr(vision, "hive_score", lambda f: 0.44)
    monkeypatch.setattr(game, "go_to_cannon", lambda: None)
    return game


def _resets(game):
    return game.inp.pressed_keys().count("r")


def test_a_start_resets_twice_not_four_times(at_our_hive):
    """Live (Dec 24, every start) it reset before looking for our hive, before
    walking along the row, after finding it, and before the first trip."""
    game = at_our_hive
    assert game.ensure_hive() and game.cfg.reconnect.hive_slot == 2
    assert _resets(game) == 2       # to see the pad, and to get back from the walk
    assert game.travel("hive_to_clover")
    assert _resets(game) == 2
    assert game.travel("hive_to_clover")
    assert _resets(game) == 3       # we've walked away since


def test_making_honey_does_not_need_another_reset(at_our_hive):
    game = at_our_hive
    game.reset_character()
    game.convert()
    game.start_from_hive()
    assert _resets(game) == 1


@pytest.mark.parametrize("moved", [
    lambda game: game.mover.hold(["w"], 0.1),
    lambda game: game.mover.turn(1),
    lambda game: game.mover.jump(),
    lambda game: (game.inp.suspend(), game.inp.restore()),      # paused: the player may have walked
    lambda game: setattr(game, "grab_prompt", blank_frame),     # our prompt is gone
])
def test_it_resets_again_unless_we_surely_stand_there(at_our_hive, moved):
    game = at_our_hive
    game.reset_character()
    moved(game)
    game.start_from_hive()
    assert _resets(game) == 2


def test_a_reset_that_showed_no_hive_is_not_trusted(at_our_hive, monkeypatch):
    from bssmacro.core import vision
    game = at_our_hive
    monkeypatch.setattr(vision, "hive_score", lambda f: 0.0)
    with monkeypatch.context() as gone:
        gone.setattr(game, "grab_hive_signs", blank_frame)
        game.reset_character()
    before = _resets(game)
    game.start_from_hive()
    assert _resets(game) > before


def test_rejoining_claims_a_free_hive_when_the_settings_is_taken(make_game, monkeypatch):
    # Live (lap 12, Dec 24) we rejoined with another player at the setting's
    # hive: E did nothing there and we played on without a hive.
    row = _HiveRow({3, 5})
    game = row.play(make_game, 4)
    monkeypatch.setattr(game, "close_roblox", lambda: None)
    monkeypatch.setattr(game, "launch_url", lambda url: None)
    monkeypatch.setattr(game, "disconnected", lambda: False)
    assert game.rejoin()
    assert row.own == 3 == game.cfg.reconnect.hive_slot


def test_a_missed_prompt_leaves_a_picture_and_how_often_we_looked(make_game, caplog):
    from bssmacro.core import vision
    game = make_game(Config(), frame_fn=lambda: draw_backpack(blank_frame(), 0))
    game.current_field = "clover"
    game._travel_home = lambda field: True
    with caplog.at_level(logging.DEBUG, logger="bssmacro"):
        game.return_to_hive()
    assert (game.debug_dir / "missed_hive_from_clover.png").exists()
    assert any(r.getMessage().startswith("Not seen in") for r in caplog.records)
    # ... and one sheet of the way along the hives, ten looks a second, eight to a row.
    looks = Image.open(game.debug_dir / "missed_hive_from_clover_looks.png")
    h, w = vision.prompt_region(blank_frame()).shape[:2]
    assert looks.size[0] == 8 * -(-w // 2)
    assert 15 <= looks.size[1] // -(-h // 2) <= 20


def test_every_look_with_a_prompt_in_it_is_kept(make_game):
    """Live (lap 22, Dec 24) a prompt stood just where ours should be and wasn't
    taken for ours, and no picture told what it said."""
    from bssmacro.core import vision
    trade = vision.draw_hive_prompt(draw_backpack(blank_frame(), 0), claim=False)
    clear = draw_backpack(blank_frame(), 0)
    begun = []

    def frame():
        now = game.control.now()
        begun.append(now)
        return trade if 1.3 <= now - begun[0] < 1.8 else clear
    game = make_game(Config(), frame_fn=lambda: clear)
    game.screen.frame_fn = frame
    assert not game.find_own_hive()
    at = [t for t, _ in game._hive_looks]
    assert at[0] < 0.1 and at[-1] > 14
    assert sum(1.3 <= t < 1.8 for t in at) > 20 and len(at) < 250


def test_how_soon_the_cannon_fires_is_noted(make_game):
    """Live (Dec 29 to 31) flights came down short several times in a row, then hit as often:
    the log has to tell whether the cannon fired later then."""
    from bssmacro.core.trail import Launch
    begin = time.perf_counter()

    def since():
        return time.perf_counter() - begin
    launch = Launch(lambda: since() < 0.3, lambda: np.full((4, 4, 3), 90 if since() > 0.3 else 10, np.uint8),
                    time.perf_counter)
    launch.SECONDS = 0.6
    launch.start().thread.join(5)
    assert 0.3 <= launch.gone < 0.5 and "went away 0.3" in str(launch).replace("0.4", "0.3")
    assert str(launch).split("; ")[1].endswith(": 80")

    fired, game = [], make_game(builtin_routes=True)
    game.go_to_cannon, game._watch_launch = lambda: None, lambda: fired.append(set(game.inp.held))
    for name in ("quest_bucko_bee", "hive_to_spider", "hive_to_clover"):
        game.travel(name)
    assert len(fired) == 3 and all("e" in held for held in fired)


def test_a_miss_leaves_pictures_of_the_way_there(make_game):
    """Live (lap 20, Dec 24) Cactus' walk home ended at a shop by the sunflowers,
    and the one picture of the end couldn't tell which leg had gone wrong."""
    game = make_game(Config(), frame_fn=lambda: draw_backpack(blank_frame(), 0))
    game.current_field = "cactus"

    def walk(field):
        game._trail.looks = [(at, game.grab_middle()) for at in (0.0, 1.0, 2.0)]
        return False
    game._travel_home = walk
    game.return_to_hive()
    way = Image.open(game.debug_dir / "missed_hive_from_cactus_way.png")
    assert way.size == (8 * 320, 200)       # a third of the window's middle
    assert not (game.debug_dir / "missed_hive_from_cactus_looks.png").exists()


def test_the_trail_never_holds_up_a_walk():
    import time

    from bssmacro.core.trail import Trail
    busy = threading.Event()

    def slow():
        busy.set()
        time.sleep(0.5)
        return blank_frame()
    trail = Trail(slow, time.perf_counter, every=0.01)
    start = time.perf_counter()
    with trail.following():
        assert busy.wait(5)
    assert time.perf_counter() - start < 0.4        # didn't wait for the picture

    def broken():
        raise OSError("no screen")
    trail.grab, busy = broken, None
    with trail.following():
        time.sleep(0.05)
    assert trail.looks == []


def test_an_own_hive_seen_only_on_the_way_is_kept(make_game):
    # Nothing on the pad we respawn on, though hive 2 is ours.
    row = _HiveRow({3, 4}, own=2)
    game = row.play(make_game, 5)
    game.owns_hive_here = lambda: False
    assert game.ensure_hive()
    assert game.cfg.reconnect.hive_slot == 2 and "e" not in game.inp.pressed_keys()


def test_ensure_hive_gives_up_without_a_free_hive(make_game):
    game = _hive_game(make_game, lambda n: draw_backpack(blank_frame(), 0))
    assert not game.ensure_hive()
    assert "e" not in game.inp.pressed_keys()
    assert not game.inp.held


def test_make_honey_prompt_detection():
    from bssmacro.core import vision
    make = vision.draw_hive_prompt(draw_backpack(blank_frame(), 50), claim=False, make=True)
    claim = vision.draw_hive_prompt(draw_backpack(blank_frame(), 50), claim=True)
    other = vision.draw_hive_prompt(draw_backpack(blank_frame(), 50), claim=False)
    assert vision.make_honey_prompt_visible(make)
    assert not vision.claim_prompt_visible(make)
    assert not vision.make_honey_prompt_visible(claim)
    assert not vision.make_honey_prompt_visible(other)
    assert not vision.make_honey_prompt_visible(blank_frame())


def test_a_reset_that_shows_no_hive_is_done_again(make_game):
    """Live (lap 10, Dec 24) the game froze during a reset: no hive either
    way we looked (0.09 and 0.10), and the walk out went into the hives."""
    seen = {"hive": True}

    def frame():
        f = blank_frame()
        if seen["hive"] and game.inp.pressed_keys().count("r") != 2:
            f[30:230] = (181, 150, 35)
        return f
    game = make_game(frame_fn=frame)
    game.reset_tries = 10

    def resets():
        before = game.inp.pressed_keys().count("r")
        game.reset_character()
        return game.inp.pressed_keys().count("r") - before
    assert resets() == 1
    assert resets() == 2            # the second reset shows none, the third does
    seen["hive"] = False
    assert resets() == 10


@pytest.mark.parametrize("facing, away, resets", [
    (0.14, 0.10, 1), (0.12, 0.11, 1),       # laps 23 and 17: our hive, in poor light
    (0.09, 0.10, 3), (0.00, 0.10, 3)])      # laps 10 and 14: no hive either way
def test_a_hive_in_poor_light_is_still_seen(make_game, monkeypatch, facing, away, resets):
    """Live (lap 23, Dec 24) it reset eight times in front of our own hive."""
    from bssmacro.core import vision
    game = make_game()
    game.reset_tries = 10
    looks = []
    monkeypatch.setattr(vision, "hive_score", lambda f: (
        looks.append(1), facing if len(looks) % 2 else away)[1])
    game.reset_character()
    assert game.inp.pressed_keys().count("r") == resets


def test_our_prompt_will_do_while_the_hives_hardly_show(make_game, monkeypatch):
    """Live (Dec 27) our own hive had less gold (0.08 to 0.12) than we asked for, and it
    reset up to ten times in a row on our own pad."""
    from bssmacro.core import vision
    game, light = make_game(), [0.24]
    game.reset_tries = 10
    ours = vision.draw_hive_prompt(blank_frame(), claim=False, make=True)
    monkeypatch.setattr(game, "grab_hive_signs", lambda: ours)
    monkeypatch.setattr(vision, "hive_score", lambda f: light[0])

    def resets():
        before = game.inp.pressed_keys().count("r")
        game.reset_character()
        return game.inp.pressed_keys().count("r") - before
    assert resets() == 1
    light[0] = 0.10
    assert [resets(), resets(), resets()] == [1, 1, 1]
    light[0] = 0.24
    assert resets() == 1
    light[0] = 0.10
    monkeypatch.setattr(game, "grab_hive_signs", blank_frame)
    assert resets() == 10


def test_the_view_hive_sign_tells_our_pad():
    """andrew, Dec 28: go by "View Hive", which is there whatever is in the bag."""
    from bssmacro.core import vision
    real = np.asarray(Image.open(ROOT / "tests/data/prompts/view_hive.png").convert("RGB"))

    def screen(w=2560, h=1529, **k):
        f = np.full((h, w, 3), 120, np.uint8)
        f[72:150, w // 2 - 300:w // 2 + 460] = real
        return f
    for f in (screen(), screen(1920, 1080)):
        assert vision.view_hive_visible(f) and vision.own_hive_prompt_visible(f)
        f[:, :f.shape[1] // 2 + 100] = 120              # only that sign
        assert vision.our_pad_visible(f) and not vision.own_hive_prompt_visible(f)
        f[:, f.shape[1] // 2 + 100:] = 120
        assert not vision.our_pad_visible(f)
    trade = vision.draw_hive_prompt(blank_frame(), claim=False)
    assert not vision.our_pad_visible(trade)


@pytest.mark.parametrize("ahead, behind, turns", [
    (0.24, 0.08, False), (0.06, 0.24, True),        # plain: ahead, or behind us
    (0.05, 0.08, False), (0.02, 0.12, False), (0.08, 0.09, False)])     # missed the cannon
def test_with_little_gold_we_keep_the_way_we_respawned(make_game, monkeypatch, ahead, behind,
                                                       turns):
    """Live (Dec 27): 0.08 of gold behind us and 0.05 ahead, at our own hive."""
    from bssmacro.core import vision
    game, looks, turned = make_game(), iter((ahead, behind)), []
    monkeypatch.setattr(vision, "hive_score", lambda f: next(looks))
    monkeypatch.setattr(game.mover, "turn", turned.append)
    assert game.face_hive() == (max(ahead, behind) == 0.24)
    assert (sum(turned) % 8 == 4) == turns


@pytest.mark.parametrize("gold", [0.0, 0.13, 0.37])     # what the spawn pad shows of the hives
def test_on_another_server_a_free_hive_is_claimed(make_game, monkeypatch, gold):
    """Live (Dec 27, 5:17 PM) andrew changed servers mid-run, which leaves us without a
    hive, and it went on resetting: only a start claimed one."""
    from bssmacro.core import vision
    row = _HiveRow({2, 5}, own=3)
    game = row.play(make_game, 3)
    game.reset_tries = 10
    monkeypatch.setattr(vision, "hive_score",
                        lambda f: 0.24 if row.own and row.here() == row.own else gold)
    assert game.ensure_hive() and row.own == 3
    row.own, (row.x, row.z) = None, row.spawn
    before = _resets(game)
    for _ in range(4):
        game.reset_character()
    assert row.own == 2 == game.cfg.reconnect.hive_slot
    assert _resets(game) - before <= 10
    assert row.here() == 2 and game.at_hive


def test_a_hive_taken_by_hand_on_another_server_is_found(make_game, monkeypatch):
    """Live (Dec 27) andrew changed servers mid-run and took hive 2 there. Our prompt
    showed after every reset, but the walk to the cannon still began as from hive 4."""
    from bssmacro.core import vision
    from bssmacro.core.routes import RouteError
    row = _HiveRow(own=4)
    game = row.play(make_game, 4)
    monkeypatch.setattr(vision, "hive_score", lambda f: 0.10)
    assert game.ensure_hive()
    row.own = 2
    game.reset_character()
    before = _resets(game)
    with pytest.raises(RouteError):             # there's no cannon on this screen
        game.go_to_cannon(tries=4)
    assert game.cfg.reconnect.hive_slot == 2
    assert _resets(game) - before <= 5


def test_without_a_free_hive_it_looks_again_later(make_game, monkeypatch):
    """One that no one had left yet, or that we walked past."""
    from bssmacro.core import vision
    row = _HiveRow()
    game = row.play(make_game, 3)
    game.reset_tries = 10
    monkeypatch.setattr(vision, "hive_score", lambda f: 0.24 if row.here() == row.own else 0.0)
    assert not game.ensure_hive()
    row.free = {4}
    for _ in range(4):
        game.reset_character()
    assert row.own == 4 == game.cfg.reconnect.hive_slot


def test_a_hive_we_never_recognise_costs_few_resets(make_game):
    game = make_game()
    game.reset_tries = 10
    game.reset_character()
    assert game.inp.pressed_keys().count("r") == 3
    game.reset_character()
    assert game.inp.pressed_keys().count("r") == 4


def test_our_pads_empty_bag_prompt_is_ours_and_others_are_not():
    from bssmacro.core import vision

    def pad(**k):
        return vision.draw_hive_prompt(draw_backpack(blank_frame(), 0), **k)
    assert vision.own_hive_prompt_visible(pad(claim=False, make=True))
    assert vision.own_hive_prompt_visible(pad(claim=False, collect=True))
    assert not vision.own_hive_prompt_visible(pad(claim=False))     # a trade request
    assert not vision.own_hive_prompt_visible(pad(claim=True))
    assert not vision.own_hive_prompt_visible(np.full((1080, 1920, 3), 255, np.uint8))


def test_our_prompt_is_seen_before_it_is_all_there():
    """It slides in from the top. Live (lap 18, Dec 24) the walk home from
    Pineapple had one look at ours, on its way in, and ran on past our hive."""
    from bssmacro.core import vision

    def pad(up, **k):
        f = vision.draw_hive_prompt(draw_backpack(blank_frame(), 50), **k)
        return np.concatenate([f[up:], f[:up] * 0])
    for up in (0, 22, 44, 88):      # at 88 the top of the words is still off the screen
        assert vision.own_hive_prompt_visible(pad(up, claim=False, make=True)), up
        assert not vision.own_hive_prompt_visible(pad(up, claim=True)), up
        assert not vision.own_hive_prompt_visible(pad(up, claim=False)), up
    assert not vision.make_honey_prompt_visible(pad(88, claim=False, make=True))


def test_the_check_for_our_own_hive_takes_no_step(make_game):
    """Live (Dec 24, laps 6 to 8) a step toward the wall first took us off the
    pad, no prompt showed, and the slot stayed 5 though our hive was 2."""
    from bssmacro.core import vision
    game = _hive_game(make_game, lambda n: vision.draw_hive_prompt(
        draw_backpack(blank_frame(), 0), claim=False, collect=True))
    held = []
    game.mover.hold = lambda keys, secs: held.append(keys)
    assert game.owns_hive_here() and not held


def test_walk_home_finds_own_hive_along_the_row(make_game):
    from bssmacro.core import vision

    def frames(n):
        f = draw_backpack(blank_frame(), 50)
        return vision.draw_hive_prompt(f, claim=False, make=True) if n >= 30 else f
    game = _hive_game(make_game, frames)
    game.current_field = "sunflower"
    resets = []
    game.reset_character = lambda *a, **k: resets.append(1)
    game.return_to_hive("walk")
    assert not resets
    assert game.at_hive and game.current_field is None
    assert not game.inp.held


def test_walk_home_resets_when_the_hive_is_not_found(make_game):
    game = _hive_game(make_game, lambda n: draw_backpack(blank_frame(), 50))
    game.current_field = "sunflower"
    resets = []
    game.reset_character = lambda *a, **k: resets.append(1)
    game.return_to_hive("walk")
    assert resets == [1]
    assert game.current_field is None
    assert not game.inp.held


def test_ensure_hive_finds_own_hive_on_a_second_look(make_game):
    from bssmacro.core import vision

    def frames(n):
        f = draw_backpack(blank_frame(), 0)
        return f if n == 1 else vision.draw_hive_prompt(f, claim=False, make=True)
    game = _hive_game(make_game, frames)
    slot = game.cfg.reconnect.hive_slot
    assert game.ensure_hive()
    assert game.inp.pressed_keys().count("e") == 0
    assert 1 <= game.cfg.reconnect.hive_slot <= 6     # the slot it found, not the setting
    del slot


def test_ensure_hive_stops_at_own_hive_during_the_scan(make_game):
    from bssmacro.core import vision

    def frames(n):           # missed at the start, seen once walking the row
        f = draw_backpack(blank_frame(), 0)
        return vision.draw_hive_prompt(f, claim=False, make=True) if n > 40 else f
    game = _hive_game(make_game, frames)
    slot = game.cfg.reconnect.hive_slot
    assert game.ensure_hive()
    assert "e" not in game.inp.pressed_keys()
    assert 1 <= game.cfg.reconnect.hive_slot <= 6     # the slot it found, not the setting
    del slot
    assert (game.debug_dir / "hive_check.png").exists()


def _trips(make_game, monkeypatch, has=lambda name: True):
    """A test round's game that never lands in the field, its trips and resets."""
    cfg = Config()
    cfg.character.move_method = "cannon"
    game, played, resets = make_game(cfg), [], []
    game.check_arrival = True
    monkeypatch.setattr(game.routes, "get", lambda name: Route(name) if has(name) else None)
    monkeypatch.setattr(game, "_play", lambda route: played.append(route.name))
    monkeypatch.setattr(game, "field_colour", lambda name: False)
    monkeypatch.setattr(game, "reset_character", lambda: resets.append(1))
    return game, played, resets


def test_a_test_round_scores_a_missed_field_and_goes_on(make_game, monkeypatch, caplog):
    """No second try and no walk instead: Natro has neither (andrew, Dec 24)."""
    game, played, resets = _trips(make_game, monkeypatch)
    assert not game.go_to_field("clover")
    assert played == ["hive_to_clover_cannon"] and len(resets) == 2
    assert "Didn't reach clover (the flowers here aren't clover's); resetting." in caplog.text


def test_a_real_trip_trusts_natros_path(make_game, monkeypatch):
    game, played, resets = _trips(make_game, monkeypatch)
    game.check_arrival = False
    assert game.go_to_field("clover")
    assert played == ["hive_to_clover_cannon"] and len(resets) == 1
    assert game.current_field == "clover"


def test_the_35_bee_zone_is_walked_to(make_game, monkeypatch):
    book = RouteBook(directory="/nonexistent")
    for name in ("coconut", "pepper"):
        assert not book.has(f"hive_to_{name}_cannon")
        game, played, _ = _trips(make_game, monkeypatch, has=book.has)
        assert not game.go_to_field(name)
        assert played == [f"hive_to_{name}"]


def test_late_landing_still_counts_as_arrived(make_game):
    """The glide can still be coming down at the first check: look again."""
    game = make_game()
    game.check_arrival = True
    game.travel = lambda route, **k: True
    arrived = iter([False, True])
    game.in_a_field = lambda: next(arrived)
    resets = []
    game.reset_character = lambda: resets.append(1)
    assert game.go_to_field("mountain top")
    assert not resets


# ------------------------------------------------------------- blocked
def _blocking_route(tmp_path, tiles, name="into_a_wall"):
    from bssmacro.core.routes import Route
    return Route.from_dict({"name": name, "units": "tiles",
                            "steps": [{"go": ["w"], "tiles": tiles}, {"go": ["d"], "tiles": 2}]})


def _watch_that_stands_still_after(clock, seconds):
    import numpy as np

    from bssmacro.core.blocked import BlockWatch

    start = clock.now()

    def grab():
        t = clock.now() - start
        frame = np.zeros((36, 64, 3), np.uint8)
        if t < seconds:                       # walking: the view keeps changing
            frame[:] = int(t * 40) % 250
        return frame
    return lambda: BlockWatch(grab, clock.now)


def test_a_wall_in_the_way_is_logged_and_pressed_on(tmp_path, clock, control, caplog):
    route = _blocking_route(tmp_path, 24)
    inp = FakeInput()
    mover = Mover(inp, control, walkspeed=32)
    started = clock.now()
    with caplog.at_level(logging.INFO):
        route.play(mover, 32, hooks={"watch": _watch_that_stands_still_after(clock, 0.9)})
    assert "Blocked on route into_a_wall step 1 (w) with 14.0 of 24.0 tiles to go" in caplog.text
    assert "step 2" not in caplog.text
    # the whole step is held as Natro wrote it, then the next step
    assert clock.now() - started >= 3.0 + 0.25
    assert not inp.held


def test_block_watch_tells_walking_from_standing(clock):
    import numpy as np

    from bssmacro.core.blocked import Blocked, BlockWatch

    frames = iter([np.full((36, 64), v, np.uint8) for v in (0, 40, 80, 120, 160, 200)])
    watch = BlockWatch(lambda: next(frames), clock.now)
    for _ in range(6):
        watch()
        clock.sleep(0.25)
    still = BlockWatch(lambda: np.zeros((36, 64), np.uint8), clock.now)
    with pytest.raises(Blocked):
        for _ in range(8):
            still()
            clock.sleep(0.25)


def test_the_walk_to_the_ramp_steps_round_the_board_in_front_of_hive_1(clock, control, caplog):
    from bssmacro.core.routes import walk_to_ramp

    inp = FakeInput()
    downs = []
    real_down = inp.keys_down
    inp.keys_down = lambda keys: (downs.append(tuple(keys)), real_down(keys))[1]
    mover = Mover(inp, control, walkspeed=32)
    with caplog.at_level(logging.INFO):
        walk_to_ramp(mover, 32, 5, _watch_that_stands_still_after(clock, 2.0))
    assert "Blocked on the way to the ramp" in caplog.text
    assert downs[-3:] == [("s",), ("d",), ("w",)]
    assert not inp.held


@pytest.mark.parametrize("slot", range(1, 7))
def test_the_walk_to_the_ramp_is_natros_from_every_hive(clock, control, caplog, slot):
    """Round 21 walked 6 tiles more: hive 2's missed trips looked like a walk
    short of the ramp, but it had reached the cannon in 33 of 34 first tries
    and film showed the flights missing."""
    from bssmacro.core.routes import walk_to_ramp

    mover, start = Mover(FakeInput(), control, walkspeed=32), clock.now()
    walk_to_ramp(mover, 32, slot)
    along = 9.2 * slot - 4
    assert (clock.now() - start) * 32 / 4 == pytest.approx(5 + along, abs=0.05)
    # Stopped just short of the end: that's the ramp's end, nothing to go round.
    inp, start = FakeInput(), clock.now()
    with caplog.at_level(logging.INFO):
        walk_to_ramp(Mover(inp, control, walkspeed=32), 32, slot,
                     _watch_that_stands_still_after(clock, (5 + along - 1) * 4 / 32))
    assert "Blocked on the way to the ramp" not in caplog.text and not inp.held


def test_a_route_out_to_a_field_blocked_far_short_starts_over(tmp_path, clock, control):
    """In 15 rounds' logs every block on a hive_to_ route with much of a leg
    to go ended in a missed field (all11: 80 s "gathering" outside mushroom)."""
    from bssmacro.core.routes import RouteBlocked
    route = _blocking_route(tmp_path, 24, name="hive_to_mushroom")
    inp = FakeInput()
    mover = Mover(inp, control, walkspeed=32)
    with pytest.raises(RouteBlocked, match="14.0 of 24.0 tiles to go; starting over"):
        route.play(mover, 32, hooks={"watch": _watch_that_stands_still_after(clock, 0.9)})
    assert not inp.held


def test_a_route_out_blocked_near_the_end_presses_on(tmp_path, clock, control, caplog):
    route = _blocking_route(tmp_path, 40, name="hive_to_mushroom")
    inp = FakeInput()
    mover = Mover(inp, control, walkspeed=32)
    with caplog.at_level(logging.INFO):
        # stopped about 11 tiles short of 40: under a third of the leg
        route.play(mover, 32, hooks={"watch": _watch_that_stands_still_after(clock, 3.4)})
    assert "pressing on" in caplog.text


def test_a_walk_home_blocked_far_short_still_presses_on(tmp_path, clock, control, caplog):
    route = _blocking_route(tmp_path, 24, name="mushroom_to_hive")
    inp = FakeInput()
    mover = Mover(inp, control, walkspeed=32)
    with caplog.at_level(logging.INFO):
        route.play(mover, 32, hooks={"watch": _watch_that_stands_still_after(clock, 0.9)})
    assert "pressing on" in caplog.text


def test_go_to_field_starts_over_after_a_blocked_route(make_game, monkeypatch, caplog):
    """Only a player's own route notices a wall; it gets one more go."""
    from bssmacro.core.routes import RouteBlocked
    game = make_game()
    calls = []

    def travel(route, blocked=1, **k):
        calls.append(route)
        if len(calls) <= blocked:
            raise RouteBlocked("Blocked on route hive_to_clover step 3 (w) with 20.0 of 30.0 "
                               "tiles to go; starting over")
        return True

    monkeypatch.setattr(game, "travel", travel)
    with caplog.at_level(logging.WARNING):
        assert game.go_to_field("clover")
    assert calls == ["hive_to_clover", "hive_to_clover"]
    assert "starting over" in caplog.text
    calls.clear()
    monkeypatch.setattr(game, "travel", lambda route, **k: travel(route, blocked=9))
    assert not game.go_to_field("clover") and len(calls) == 2


@pytest.mark.parametrize("empty_bag", [False, True])
def test_an_owned_hive_in_another_slot_is_found_and_used(make_game, empty_bag):
    """Live (Dec 23) a new server put our hive in slot 2 while the preset
    said 5: start-up now walks the row and takes the slot it finds. With an
    empty bag our pad says "To Make Honey, Collect Pollen..." (lap1 walked
    past it and kept slot 5)."""
    row = _HiveRow(own=2)
    row.others, row.empty_bag = {1, 3}, empty_bag
    game = row.play(make_game, 5)
    row.x, row.z = 9.2, row.WALL - 2
    assert game.ensure_hive()
    assert game.cfg.reconnect.hive_slot == 2
    assert "e" not in game.inp.pressed_keys()
    assert not game.inp.held

