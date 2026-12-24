"""Built-in routes: they load, play cleanly for every hive slot, take the
times the tile math says, and the Natro converter reads AHK correctly."""

import importlib.util
import logging
from pathlib import Path

import pytest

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
             "walk", "hold", "wait", "timeline", "cannon", "prompt"}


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


# ---------------------------------------------------------------- coverage
def test_every_field_has_a_builtin_route_both_ways():
    for field in constants.FIELDS:
        assert BOOK.has(f"hive_to_{field}"), field
        assert BOOK.has(f"{field}_to_hive"), field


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
    from bssmacro.core.routes import RAMP_OVERSHOOT_TILES  # the ramp end stops it
    expected = [(["w"], 5), (["d"], 9.2 * 6 - 4 + RAMP_OVERSHOOT_TILES), (["s"], 10), (["a", "s"], 67.5),
                (["w"], 10), (["w"], 31),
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


def test_hive_slot_switch_in_return_route(control, clock):
    route = BOOK.get("pine tree_to_hive")
    lens = {}
    for slot in (3, 5):
        mover = Mover(FakeInput(), control, walkspeed=28)
        t0 = clock.t
        route.play(mover, 28, hive_slot=slot)
        lens[slot] = clock.t - t0
    # Slot 3 stops at the hive; others walk 35 more tiles to the ramp side.
    assert lens[5] - lens[3] == pytest.approx((1.5 + 35) * 4 / 28, abs=0.15)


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
    level = {"pct": 0}

    def frame():
        level["pct"] = min(100, level["pct"] + 4)
        return draw_backpack(blank_frame(), level["pct"])

    cfg = Config()
    cfg.gather.fields = [FieldSlot(name=field, max_backpack=90)]
    cfg.convert.balloon_wait = 0
    cfg.convert.convert_timeout = 3
    game = make_game(cfg, frame, builtin_routes=True)
    game._on_flowers = lambda name: True  # the blank test frames show no flowers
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


def test_ramp_exit_detour_only_before_a_back_left_diagonal():
    from bssmacro.core.routes import _clear_ramp_exit
    ramp = {"ramp": True}
    sa = {"go": ["s", "a"], "tiles": 39}
    a = {"go": ["a"], "tiles": 14}
    assert _clear_ramp_exit([ramp, sa, a]) == [
        ramp, {"go": ["s"], "tiles": 10.0}, sa, {"go": ["w"], "tiles": 10.0}, a]
    s9 = {"go": ["s"], "tiles": 9}
    assert _clear_ramp_exit([ramp, s9]) == [ramp, s9]
    assert _clear_ramp_exit([sa, a]) == [sa, a]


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


def _timed_flight(make_game, monkeypatch, clock, field, prompt=lambda t: True):
    """Each key of a flight with the seconds since E was last pressed."""
    game = _cannon_game(make_game, {"on": True})
    seen, fired = [], [0.0]
    raw = game.inp._raw_key

    def key(k, down):
        if k == "e" and down:
            fired[0] = clock.now()
            seen.clear()
        seen.append((k, down, round(clock.now() - fired[0], 2)))
        raw(k, down)
    monkeypatch.setattr(game.inp, "_raw_key", key)
    real = game.look
    monkeypatch.setattr(game, "look", lambda: real() if prompt(clock.now() - fired[0])
                        else blank_frame())
    monkeypatch.setattr(game, "go_to_cannon", lambda: None)
    assert game.travel(f"hive_to_{field}")
    return game, seen


def test_a_flight_keeps_natros_times(make_game, monkeypatch, clock):
    """Our two spaces took 0.2 s where Natro's are one instant, so gliders
    opened late (Spider's flight had been cut by 225 ms to land at all), and
    the wait for the throw comes off the first sleep."""
    _, seen = _timed_flight(make_game, monkeypatch, clock, "bamboo", lambda t: t < 0.4)
    spaces = [t for k, down, t in seen if k == "space" and down]
    assert spaces == pytest.approx([1.35, 1.35, 3.55], abs=0.03)
    a = [t for k, down, t in seen if k == "a"]
    assert a == pytest.approx([0.4, 2.35], abs=0.05)     # steers once thrown
    _, seen = _timed_flight(make_game, monkeypatch, clock, "stump", lambda t: t < 0.2)
    turns = [t for k, down, t in seen if k == "," and down]
    assert turns == pytest.approx([4.7, 4.7], abs=0.03)


def test_a_cannon_that_did_not_fire_gets_e_again(make_game, monkeypatch, clock, caplog):
    presses = []

    def prompt(t):
        if t < 0.05 and (not presses or clock.now() - presses[-1] > 0.5):
            presses.append(clock.now())
        return len(presses) < 2 or t < 0.3
    with caplog.at_level("INFO"):
        _, seen = _timed_flight(make_game, monkeypatch, clock, "bamboo", prompt)
    assert "didn't fire; pressing E again" in caplog.text
    spaces = [t for k, down, t in seen if k == "space" and down]
    assert spaces == pytest.approx([1.35, 1.35, 3.55], abs=0.03)


def test_cannon_miss_falls_back_to_walking(make_game):
    game = _cannon_game(make_game, {"on": False})
    assert game.travel("hive_to_pine tree")
    assert game.stats.counters["cannon misses"] == 1
    assert "e" not in game.inp.pressed_keys()        # never fired
    assert not game.inp.held


def test_the_cannon_is_never_given_up_for_the_session(make_game):
    game = _cannon_game(make_game, {"on": False})
    for _ in range(4):
        game.travel("hive_to_pine tree")
    assert game.stats.counters["cannon misses"] == 4        # tried it every time


def test_walk_setting_skips_the_cannon(make_game):
    game = _cannon_game(make_game, {"on": True})
    game.cfg.character.move_method = "walk"
    game.travel("hive_to_pine tree")
    assert "e" not in game.inp.pressed_keys()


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
        draw_backpack(blank_frame(), 0), claim=False))
    assert game.ensure_hive()
    assert "e" not in game.inp.pressed_keys()
    # Every pad here shows our own prompt, so the row walk finds it at the
    # first pad (since the empty-bag prompt counts as ours too).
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
        return vision.draw_hive_prompt(f, claim=False, make=True) if n > 20 else f
    game = _hive_game(make_game, frames)
    slot = game.cfg.reconnect.hive_slot
    assert game.ensure_hive()
    assert "e" not in game.inp.pressed_keys()
    assert 1 <= game.cfg.reconnect.hive_slot <= 6     # the slot it found, not the setting
    del slot
    assert (game.debug_dir / "hive_check.png").exists()


def _trips(make_game, monkeypatch, has=lambda name: True):
    """A game that never arrives, and how each of its trips to a field went."""
    cfg = Config()
    cfg.character.move_method = "cannon"
    game, calls = make_game(cfg), []
    monkeypatch.setattr(game.routes, "get", lambda name: Route(name) if has(name) else None)
    monkeypatch.setattr(game, "travel",
                        lambda route, from_reset=True, walk=False: calls.append(walk) or True)
    monkeypatch.setattr(game, "field_colour", lambda name: False)
    monkeypatch.setattr(game, "reset_character", lambda: None)
    return game, calls


def test_a_missed_field_is_tried_by_cannon_again_and_walked_to_last(make_game, monkeypatch, caplog):
    """andrew, Dec 23: only travel to fields with the red cannon if possible."""
    game, calls = _trips(make_game, monkeypatch)
    assert not game.go_to_field("clover")
    assert calls == [False, False, True]
    assert "trying the cannon again" in caplog.text and "walking there instead" in caplog.text
    calls.clear()
    assert not game.go_to_field("clover")       # and the next visit starts by cannon too
    assert calls[0] is False


def test_the_35_bee_zone_is_walked_to(make_game, monkeypatch):
    book = RouteBook(directory="/nonexistent")
    for name in ("coconut", "pepper"):
        assert not book.has(f"hive_to_{name}_cannon")
        game, calls = _trips(make_game, monkeypatch, has=book.has)
        assert not game.go_to_field(name)
        assert len(calls) == 2


def test_late_landing_still_counts_as_arrived(make_game):
    """The glide can still be coming down at the first check: look again."""
    game = make_game()
    calls = []
    game.travel = lambda route, from_reset=True, walk=False: calls.append(walk) or True
    arrived = iter([False, True])
    game.in_a_field = lambda: next(arrived)
    game.reset_character = lambda: calls.append("reset")
    assert game.go_to_field("mountain top")
    assert calls == [False]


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


def test_the_walk_to_the_ramp_overshoots_and_stops_at_the_ramp_end(clock, control, caplog):
    """Live (Dec 23) from hive 2 the computed 14.4 tiles fell short of the
    ramp; walk past it and let the ramp end stop us, with no step-off there."""
    from bssmacro.core.routes import HIVE_SPACING_TILES, RAMP_OVERSHOOT_TILES, walk_to_ramp

    mover = Mover(FakeInput(), control, walkspeed=32)
    t0 = clock.t
    walk_to_ramp(mover, 32, 2)                      # no watch: the whole overshoot
    tiles = (clock.t - t0) * 32 / 4.0
    expected = HIVE_SPACING_TILES * 2 - 4
    assert tiles >= expected + RAMP_OVERSHOOT_TILES - 0.5
    inp = FakeInput()
    downs = []
    real_down = inp.keys_down
    inp.keys_down = lambda keys: (downs.append(tuple(keys)), real_down(keys))[1]
    mover = Mover(inp, control, walkspeed=32)
    stand = (5 * 4 + expected * 4) / 32 + 0.3        # still just after the computed spot
    with caplog.at_level(logging.INFO):
        walk_to_ramp(mover, 32, 2, _watch_that_stands_still_after(clock, stand))
    assert "Blocked on the way to the ramp" not in caplog.text
    assert ("s",) not in downs
    assert not inp.held


def test_stuck_on_the_way_up_to_the_cannon_jumps(make_game, clock):
    import numpy as np

    game = make_game(frame_fn=lambda: np.zeros((720, 1280, 3), np.uint8))
    game.watch_blocks = True
    pressed = []
    game.inp.press = lambda key: pressed.append(key)
    check = game._cannon_prompt_or_jump()
    for _ in range(8):
        assert not check(game.grab())
        clock.sleep(0.25)
    assert "space" in pressed


def test_the_same_prompt_is_read_only_once(make_game):
    """Live (round all5) the hive search read the Black Bear's prompt at
    every step and ran out of time; the same prompt box is read once."""
    from bssmacro.core import vision
    f = vision.draw_hive_prompt(blank_frame(w=2560, h=1529, value=60), claim=True)
    game = make_game(frame_fn=lambda: f)
    reads = []
    game.read_text = lambda img: reads.append(1) or "Talk to Black Bear"
    assert not game.at_own_hive(f)
    assert not game.at_own_hive(f.copy())
    assert len(reads) == 1
    # The same words over other scenery are the same prompt.
    g = vision.draw_hive_prompt(blank_frame(w=2560, h=1529, value=200), claim=True)
    assert not game.at_own_hive(g)
    assert len(reads) == 1


def test_a_new_prompt_over_the_same_scenery_is_read(make_game, monkeypatch):
    """A small grey copy of the box can't tell "Claim Hive" from "Make
    Honey" over the same hive wall; a cache keyed on it would walk past our
    own hive when the template misses."""
    from bssmacro.core import vision
    monkeypatch.setattr(vision, "make_honey_prompt_visible", lambda f: False)
    claim = vision.draw_hive_prompt(blank_frame(w=2560, h=1529, value=60), claim=True)
    make = vision.draw_hive_prompt(blank_frame(w=2560, h=1529, value=60), claim=False, make=True)
    game = make_game(frame_fn=lambda: claim)
    frames = []
    game.read_text = lambda img: frames.pop()
    frames.append("Claim Hive")
    assert not game.at_own_hive(claim)
    frames.append("Make Honey")
    assert game.at_own_hive(make)
    assert not frames


def test_a_search_stuck_against_a_wall_steps_off_it(make_game):
    """Live (round all6, pineapple) the pad search pressed against a block
    by the end hive until its time ran out."""
    game = make_game()
    game.watch_blocks = True
    tiles = lambda n: n * 4.0 / game.cfg.character.walkspeed
    for _ in range(3):
        game._scan_step("a", tiles)
    assert "s" not in game.inp.pressed_keys()
    game._scan_step("a", tiles)
    keys = game.inp.pressed_keys()
    assert "s" in keys
    # Live (round all10, spider) stepping out and staying out walked across
    # our pad in front of "Make Honey": round the obstacle and back in.
    after = keys[keys.index("s"):]
    assert after[:3] == ["s", "a", "w"]


def test_a_search_that_moves_slowly_is_not_stuck(make_game):
    """Live (round all8) comparing one 0.1 s step's before and after called
    every walk home stuck. Small changes a step that add up are moving."""
    shade = [60.0]

    def frame():
        shade[0] += 1.0                     # each look a little different
        return blank_frame(w=2560, h=1529, value=int(shade[0]))

    game = make_game(frame_fn=frame)
    game.watch_blocks = True
    tiles = lambda n: n * 4.0 / game.cfg.character.walkspeed
    for _ in range(12):
        game._scan_step("a", tiles)
    assert "s" not in game.inp.pressed_keys()

def test_the_pad_sweep_lines_up_on_the_hive_wall_again(make_game, monkeypatch):
    """Live (round all11, spider) the first line-up was against the red
    cannon's platform, some 10 studs out from the hive wall, and the whole
    sweep then ran clear of the pads, past our hive. It lines up again a
    little way in and then every hive."""
    from bssmacro import game as game_mod
    game = make_game()
    monkeypatch.setattr(game, "at_own_hive", lambda frame=None: False)
    holds = []
    real = game.mover.hold
    monkeypatch.setattr(game.mover, "hold", lambda keys, s: holds.append(tuple(keys)) or real(keys, s))
    assert not game._sweep_row_from_ramp_end()
    walls = holds.count(("w",))
    row = game_mod.HIVE_SPACING_TILES * game_mod.HIVE_COUNT + 3.0
    # Each sweep lines up along the row only; live (round all13) a line-up
    # past hive 1, by the red cannon, walked into the passage behind it.
    per_sweep = int((row - game_mod.HIVE_REALIGN_FIRST_TILES) // game_mod.HIVE_SPACING_TILES) + 1
    assert 1 + 2 * per_sweep - 2 <= walls <= 1 + 2 * per_sweep   # a sweeps only


def _sweep_holds(make_game, monkeypatch):
    game = make_game()
    monkeypatch.setattr(game, "at_own_hive", lambda frame=None: False)
    holds = []
    real = game.mover.hold
    monkeypatch.setattr(game.mover, "hold", lambda keys, s: holds.append((tuple(keys), s)) or real(keys, s))
    game._sweep_row_from_ramp_end()
    return game, holds


def test_the_d_sweep_never_lines_up(make_game, monkeypatch):
    """Live (round all13) the d sweep overshot the ramp end and a line-up by
    the red cannon walked into the passage behind it."""
    _, holds = _sweep_holds(make_game, monkeypatch)
    keys = [k for k, _ in holds]
    first_s = keys.index(("s",))
    first_a = keys.index(("a",))
    assert ("w",) not in keys[first_s:first_a]


def test_the_a_sweep_stops_lining_up_past_the_row(make_game, monkeypatch):
    from bssmacro import game as game_mod
    game, holds = _sweep_holds(make_game, monkeypatch)
    keys = [k for k, _ in holds]
    first_a = keys.index(("a",))
    step = holds[first_a][1]
    walked, last_wall = 0.0, None
    for k, _ in holds[first_a:]:
        if k == ("a",):
            walked += game_mod.HIVE_SCAN_STEP_TILES
        elif k == ("w",):
            last_wall = walked
        if k == ("d",):
            break
    row = game_mod.HIVE_SPACING_TILES * game_mod.HIVE_COUNT + 3.0
    assert step > 0 and last_wall is not None and last_wall <= row + game_mod.HIVE_SCAN_STEP_TILES


def test_the_pad_sweep_finds_our_hive_right_after_lining_up(make_game, monkeypatch):
    game = make_game()
    state = {"walls": 0}
    real = game.mover.hold

    def hold(keys, s):
        if tuple(keys) == ("w",):
            state["walls"] += 1
        return real(keys, s)

    monkeypatch.setattr(game.mover, "hold", hold)
    # On our pad once we have lined up for the third time (the first is the
    # line-up before the sweeps), as if the first two were in the wrong lane.
    monkeypatch.setattr(game, "at_own_hive", lambda frame=None: state["walls"] >= 3)
    assert game._sweep_row_from_ramp_end()
    assert state["walls"] == 3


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
    from bssmacro.core.routes import RouteBlocked
    game = make_game()
    calls = []

    def travel(route, walk=False):
        calls.append(route)
        if len(calls) == 1:
            raise RouteBlocked("Blocked on route hive_to_clover step 3 (w) with 20.0 of 30.0 "
                               "tiles to go; starting over")
        return True

    monkeypatch.setattr(game, "travel", travel)
    monkeypatch.setattr(game, "field_colour", lambda f: True)
    with caplog.at_level(logging.WARNING):
        assert game.go_to_field("clover")
    assert calls == ["hive_to_clover", "hive_to_clover"]
    assert "starting over" in caplog.text


def test_a_search_stuck_again_and_again_escalates(make_game):
    """Live (round all13, pine tree) one corner caught the search 21 times in
    2.5 min: the same step round walked straight back into it. A second
    stuck soon after jumps and goes round wider; a third in 30 s gives up on
    the corner and lines up on the hive wall further along."""
    game = make_game()
    game.watch_blocks = True
    tiles = lambda n: n * 4.0 / game.cfg.character.walkspeed

    def stuck_once():
        game.inp.reset() if hasattr(game.inp, "reset") else None
        start = len(game.inp.pressed_keys())
        for _ in range(4):
            game._scan_step("a", tiles)
        return game.inp.pressed_keys()[start:]

    first = stuck_once()
    assert "space" not in first
    second = stuck_once()
    assert "space" in second
    assert not getattr(game, "_scan_realign", False)
    stuck_once()
    assert game._scan_realign is True


def _cannon_on_call(game, monkeypatch, n, walk_ok):
    calls = {"look": 0, "walk": 0}

    def at_own_hive(frame=None):
        calls["look"] += 1
        if calls["look"] >= n:
            game._saw_cannon = True
        return False

    def walk():
        calls["walk"] += 1
        return walk_ok

    monkeypatch.setattr(game, "at_own_hive", at_own_hive)
    game._from_cannon_to_hive = walk   # gone (round all14, rose): must not be called
    return calls


def test_at_the_cannon_the_sweep_restarts_from_the_ramp_end(make_game, monkeypatch, caplog):
    """Live (round all13, pine tree) the sweep climbed onto the red cannon's
    platform and wandered behind it; (all14, rose) the old cannon-to-hive
    walk from there ended in the shop. Back off, line up and sweep instead,
    once a search."""
    import logging

    game = make_game()
    calls = _cannon_on_call(game, monkeypatch, 4, True)
    with caplog.at_level(logging.INFO):
        game.find_own_hive()
    assert calls["walk"] == 0
    assert caplog.text.count("sweeping the row from the ramp end") == 1


def test_our_pad_name_in_view_starts_a_slow_look_round(make_game, monkeypatch):
    """Live (round all13, sunflower) the sweep stood by our pad, its name in
    plain view, and moved on before "Make Honey" showed."""
    game = make_game()
    monkeypatch.setattr(game, "at_own_hive", lambda frame=None: len(game.inp.pressed_keys()) > 40
                        and seen["n"] > 0)
    seen = {"n": 0}

    def in_view():
        seen["n"] += 1
        return True

    monkeypatch.setattr(game, "_own_pad_in_view", in_view)
    assert game._sweep_row_from_ramp_end() is True
    assert seen["n"] >= 1


def test_no_pad_template_means_no_hint(make_game):
    game = make_game()
    game.watch_blocks = True
    game._pad_tpl = None
    assert game._own_pad_in_view() is False


def test_the_pad_hint_finds_a_cut_name_and_not_a_blank(make_game):
    import numpy as np

    rng = np.random.default_rng(1)
    tpl = rng.integers(0, 255, (24, 194), dtype=np.uint8)
    game = make_game(frame_fn=lambda: blank_frame(w=2560, h=1529, value=60))
    game.watch_blocks = True
    game._pad_tpl = tpl
    assert game._own_pad_in_view() is False
    frame = blank_frame(w=2560, h=1529, value=60).copy()
    big = np.kron(tpl, np.ones((2, 2), dtype=np.uint8))
    frame[800:848, 1000:1388] = big[..., None]
    game.grab = lambda: frame
    assert game._own_pad_in_view() is True


def test_blocked_on_the_d_sweep_means_the_end_of_the_row(make_game, monkeypatch, caplog):
    """Live (round all14, spider) the d sweep reached hive 1's side by the
    red cannon, and stepping round it led into the passage behind it."""
    import logging

    game = make_game()          # a still view: every few steps look stuck
    game.watch_blocks = True
    monkeypatch.setattr(game, "at_own_hive", lambda frame=None: False)
    monkeypatch.setattr(game, "_off_the_hive_row", lambda: False)
    holds = []
    real = game.mover.hold
    monkeypatch.setattr(game.mover, "hold", lambda keys, s: holds.append(tuple(keys)) or real(keys, s))
    with caplog.at_level(logging.INFO):
        game._sweep_row_from_ramp_end()
    assert "reached the end of the row" in caplog.text
    first_a = holds.index(("a",))
    assert holds[:first_a].count(("d",)) <= 4
    assert ("d", "space") not in holds[:first_a]


def test_blocked_past_the_row_on_the_a_sweep_ends_it(make_game, monkeypatch):
    """Past the row the a sweep is at the shop end: stop there, don't step round."""
    from bssmacro import game as game_mod
    game = make_game()
    game.watch_blocks = True
    monkeypatch.setattr(game, "at_own_hive", lambda frame=None: False)
    row = game_mod.HIVE_SPACING_TILES * game_mod.HIVE_COUNT + 3.0
    calls = []
    real = game._scan_step

    def scan(key, tiles, end_of_row=False):
        calls.append((key, end_of_row))
        return False

    monkeypatch.setattr(game, "_scan_step", scan)
    game._sweep_row_from_ramp_end()
    a_calls = [e for k, e in calls if k == "a"]
    steps_on_row = int(row // game_mod.HIVE_SCAN_STEP_TILES) + 1
    first = a_calls[:int(2 * row // game_mod.HIVE_SCAN_STEP_TILES)]
    assert not any(first[:steps_on_row - 1]) and all(first[steps_on_row + 1:])
    assert real


def test_a_blocked_walk_after_a_cannon_miss_gets_one_more_try(make_game, monkeypatch):
    """Live (round all14, pine tree) the cannon missed, the walk was blocked,
    and the field was given up with no further walk."""
    from bssmacro.core.routes import RouteBlocked
    game = make_game()
    calls = []

    def travel(route, walk=False):
        calls.append(walk)
        if len(calls) == 2:
            raise RouteBlocked("Blocked on route hive_to_pine_tree step 11 (a) with 25.4 of "
                               "60.0 tiles to go; starting over")
        return True

    arrived = iter([False, True])
    monkeypatch.setattr(game, "travel", travel)
    monkeypatch.setattr(game, "field_colour", lambda f: next(arrived))
    assert game.go_to_field("clover")
    assert len(calls) == 3


def test_two_plain_misses_still_give_up(make_game, monkeypatch):
    game = make_game()
    calls = []
    monkeypatch.setattr(game, "travel", lambda route, walk=False: calls.append(1) or True)
    monkeypatch.setattr(game, "field_colour", lambda f: False)
    assert not game.go_to_field("clover")
    assert len(calls) == 2


def _bamboo_rescue_game(make_game, monkeypatch, in_field_after_rescue):
    game = _cannon_game(make_game, {"on": True})
    played = []
    real_play = game._play

    def play(route):
        played.append(route.name)
        return real_play(route)

    monkeypatch.setattr(game, "_play", play)
    monkeypatch.setattr(game, "field_colour", lambda name: None)
    monkeypatch.setattr(game, "_on_flowers", lambda name: True)
    monkeypatch.setattr(game, "_in_a_field_after_landing", lambda: False)
    monkeypatch.setattr(game, "in_a_field",
                        lambda: in_field_after_rescue and any(n.endswith("_rescue") for n in played))
    resets = []
    monkeypatch.setattr(game, "reset_character", lambda *a, **k: resets.append(1))
    return game, played, resets


def test_a_short_bamboo_cannon_landing_is_rescued(make_game, monkeypatch):
    """Live (rounds all7, all12, all15) bamboo's glide landed short on the
    Blue HQ pad; a step off the pad reaches the field without a reset."""
    game, played, resets = _bamboo_rescue_game(make_game, monkeypatch, True)
    assert game.go_to_field("bamboo") is True
    assert played == ["hive_to_bamboo_cannon", "hive_to_bamboo_cannon_rescue"]
    assert len(resets) <= 1     # only the reset before the trip


def test_the_landing_rescue_is_played_once_then_the_walk(make_game, monkeypatch):
    game, played, resets = _bamboo_rescue_game(make_game, monkeypatch, False)
    assert game.go_to_field("bamboo") is False
    assert played.count("hive_to_bamboo_cannon_rescue") == 1
    assert "hive_to_bamboo" in played


@pytest.mark.parametrize("empty_bag", [False, True])
def test_an_owned_hive_in_another_slot_is_found_and_used(make_game, empty_bag):
    """Live (Dec 23) a new server put our hive in slot 2 while the preset
    said 5: start-up now walks the row and takes the slot it finds. With an
    empty bag our pad says "To Make Honey, Collect Pollen..." (lap1 walked
    past it and kept slot 5)."""
    from bssmacro.core import vision
    from bssmacro.game import (
        HIVE_FIRST_STEP_TILES,
        HIVE_SCAN_STEP_TILES,
        HIVE_SPACING_TILES,
    )

    own = {"at": None}
    steps = {"n": 0}

    def frames(n):
        f = draw_backpack(blank_frame(), 0)
        walked = steps["n"] * HIVE_SCAN_STEP_TILES
        here = round((walked - HIVE_FIRST_STEP_TILES) / HIVE_SPACING_TILES) + 1
        if own["at"] is None or here == 2:      # the reset check, then hive 2's pad
            return vision.draw_hive_prompt(f, claim=False, make=not empty_bag)
        return vision.draw_hive_prompt(f, claim=True)   # free hives: never claim
    game = _hive_game(make_game, frames)
    game.cfg.reconnect.hive_slot = 5
    hold = game.mover.hold

    def counting_hold(keys, secs):
        if keys == ["a"] and own["at"] is not None:
            steps["n"] += 1
        return hold(keys, secs)
    game.mover.hold = counting_hold
    owns = game.owns_hive_here

    def owns_once(*a, **k):
        r = owns(*a, **k)
        own["at"] = True
        return r
    game.owns_hive_here = owns_once
    assert game.ensure_hive()
    assert game.cfg.reconnect.hive_slot == 2
    assert "e" not in game.inp.pressed_keys()
    assert not game.inp.held


@pytest.mark.parametrize("slot", [1, 2, 3, 4, 5, 6])
def test_the_walk_home_goes_straight_to_our_pad_from_any_slot(make_game, slot, caplog):
    """andrew (Dec 23): the hive's position must not change how well the
    macro does. From the ramp end the search walks straight to our slot's
    pad; the fake row shows "Make Honey" only on that pad."""
    import logging

    from bssmacro.core import vision
    from bssmacro.core.routes import HIVE_SPACING_TILES
    from bssmacro.game import HIVE_FIRST_STEP_TILES

    world = {"ref": None}
    centre = (HIVE_FIRST_STEP_TILES + HIVE_SPACING_TILES * (slot - 1)) * 4.0

    def frames(n):
        f = draw_backpack(blank_frame(), 50)
        if world["ref"] is not None and abs(world["ref"] - game.mover.x - centre) <= 4.0:
            return vision.draw_hive_prompt(f, claim=False, make=True)
        return f
    game = _hive_game(make_game, frames)
    game.watch_blocks = True                    # a still view ends the d sweep at the ramp end
    game.cfg.reconnect.hive_slot = slot
    hold = game.mover.hold

    def watching_hold(keys, secs):
        if keys == ["a"] and world["ref"] is None and secs * game.cfg.character.walkspeed > 4.0:
            world["ref"] = game.mover.x            # the ramp end, where the d sweep stopped
        return hold(keys, secs)
    game.mover.hold = watching_hold
    with caplog.at_level(logging.INFO):
        assert game._sweep_row_from_ramp_end()
    assert f"walking straight to hive {slot}'s pad" in caplog.text
    assert "Found our hive walking the pads." in caplog.text
    assert abs(world["ref"] - game.mover.x - centre) <= 4.0
    assert not game.inp.held
