import math
from pathlib import Path

import numpy as np
import pytest

from bssmacro import constants
from bssmacro.config import Config, FieldSlot
from bssmacro.core import honey, vision
from bssmacro.core.control import Control, StopRequested
from bssmacro.core.input import FakeInput
from bssmacro.core.movement import Mover
from bssmacro.core.patterns import PATTERNS, build_pattern, pattern_length
from bssmacro.core.routes import Route, RouteBook, RouteRecorder
from bssmacro.core.tokens import CircleTokenDetector, Token, pick_target
from bssmacro.state import State

from .conftest import blank_frame, draw_backpack


# ------------------------------------------------------------------ config
def test_config_roundtrip(tmp_path):
    cfg = Config()
    cfg.gather.fields = [FieldSlot(name="rose", style="hop")]
    cfg.collect.dispensers["honey dispenser"] = True
    path = tmp_path / "p.yaml"
    cfg.save(path)
    loaded = Config.load(path)
    assert loaded.to_dict() == cfg.to_dict()
    assert loaded.gather.fields[0].name == "rose"


def test_partial_preset_keeps_defaults():
    cfg = Config.from_dict({"collect": {"dispensers": {"honey dispenser": True}},
                            "character": {"walkspeed": 30}, "bogus": 1})
    assert cfg.collect.dispensers["honey dispenser"] is True
    assert cfg.collect.dispensers["wealth clock"] is True   # default kept
    assert cfg.character.walkspeed == 30.0
    assert isinstance(cfg.character.walkspeed, float)


def test_validate_catches_bad_values():
    cfg = Config()
    cfg.gather.fields = [FieldSlot(name="moon", style="nope")]
    cfg.ai.style = "pattern"
    cfg.reconnect.hive_slot = 9
    problems = " ".join(cfg.validate())
    assert "moon" in problems and "nope" in problems
    assert "AI style must be smart or hop" in problems and "Hive slot" in problems
    assert Config().validate() == []


# ----------------------------------------------------------------- control
def test_control_stop_raises(clock):
    c = Control(clock=clock.now, sleeper=clock.sleep)
    c.sleep(1)
    assert clock.t == pytest.approx(1001)
    c.stop()
    with pytest.raises(StopRequested):
        c.sleep(1)


# ---------------------------------------------------------------- movement
def test_walk_diagonal_then_straight(control, clock):
    inp = FakeInput()
    mover = Mover(inp, control, walkspeed=20)
    t0 = clock.t
    mover.walk(10, 4)
    # 4 studs diagonal (4*sqrt2 / 20 s) then 6 studs right (6 / 20 s).
    assert clock.t - t0 == pytest.approx(4 * math.sqrt(2) / 20 + 6 / 20, abs=0.06)
    assert inp.pressed_keys() == ["w", "d", "d"]
    assert mover.offset == (10, 4)
    assert not inp.held


def test_walk_to_tracks_position(control):
    mover = Mover(FakeInput(), control, walkspeed=30)
    mover.walk_to(5, -5)
    mover.walk_to(-3, 2)
    assert mover.offset == pytest.approx((-3, 2))


# ---------------------------------------------------------------- patterns
@pytest.mark.parametrize("name", sorted(PATTERNS))
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_patterns_stay_in_field(name, rotation):
    size = constants.field_extent("pine tree")
    pts = build_pattern(name, size, size=1.5, width=4, rotation=rotation,
                        shift=(5, -5))
    assert pts
    hw, hd = size[0] / 2 - 2, size[1] / 2 - 2
    for x, z in pts:
        assert abs(x) <= hw + 1e-9 and abs(z) <= hd + 1e-9


def test_old_fixed_pattern_presets_load_as_ai_gather(caplog):
    """Presets from before gathering became AI only still load, quietly."""
    cfg = Config.from_dict({
        "gather": {"fields": [{"name": "clover", "pattern": "snake", "size": 0.7,
                               "width": 3, "rotation": 90, "invert": True,
                               "shift_x": 1.0, "shift_z": 0.0, "drift_check": True}],
                   "drift_tilt": 1},
        "ai": {"style": "pattern", "base_pattern": "snake", "max_detour": 14.0,
               "max_detours_per_minute": 4},
        "training": {"tune_sizes": "0.5", "tune_patterns": "snake"}})
    assert cfg.gather.fields[0].name == "clover"
    assert cfg.gather.fields[0].style == ""
    assert cfg.ai.style == "smart"
    assert cfg.validate() == []
    assert "Ignoring unknown setting" not in caplog.text


def test_the_ai_gathers_unless_a_field_has_a_pattern():
    assert Config().gather.fields[0].walk.name == "" and FieldSlot(name="rose").walk.name == ""
    # The shapes for fights and loot are a thing of their own.
    assert sorted(PATTERNS) == ["orbit", "snake"]


def test_pattern_invert_mirrors():
    size = (30, 30)
    a = build_pattern("snake", size, width=2)
    b = build_pattern("snake", size, width=2, invert=True)
    assert len(a) == len(b)
    flat_a = [v for x, z in a for v in (-x, z)]
    flat_b = [v for p in b for v in p]
    assert flat_a == pytest.approx(flat_b)


def test_pattern_size_scales_length():
    size = (40, 40)
    small = pattern_length(build_pattern("snake", size, size=0.5))
    big = pattern_length(build_pattern("snake", size, size=1.0))
    assert big > small * 1.8


# ------------------------------------------------------------------ routes
def test_route_save_load_and_scaled_play(tmp_path, control, clock):
    route = Route(name="hive_to_rose", recorded_walkspeed=20, hive_slot=6, steps=[
        {"walk": [0, 10]}, {"hold": ["w", "space"], "seconds": 1.0},
        {"press": "e", "times": 2}, {"turn": -2}, {"wait": 0.5},
        {"timeline": [[0.0, "a", "down"], [1.0, "a", "up"]]},
    ])
    route.save(tmp_path)
    book = RouteBook(tmp_path, builtin_dir=None)
    assert book.names() == ["hive_to_rose"]
    loaded = book.get("hive_to_rose")
    inp = FakeInput()
    mover = Mover(inp, control, walkspeed=40)
    t0 = clock.t
    loaded.play(mover, walkspeed=40)
    # Hold and timeline are halved at double speed; the wait is not. Presses
    # and turns take no time.
    elapsed = clock.t - t0
    assert elapsed == pytest.approx(10 / 40 + 0.5 + 0.5 + 0.5, abs=0.01)
    keys = inp.pressed_keys()
    assert keys.count("e") == 2 and keys.count(",") == 2 and "a" in keys
    assert not inp.held


def test_route_shifts_for_other_hive(tmp_path, control):
    route = Route(name="r", hive_slot=6, steps=[])
    mover = Mover(FakeInput(), control, walkspeed=28)
    route.play(mover, 28, hive_slot=4, hive_spacing=9)
    assert mover.offset == (-18, 0)


def test_recorder_ignores_autorepeat_and_closes_keys():
    rec = RouteRecorder("x", 28, 6)
    rec.on_event("w", True, now=10.0)
    rec.on_event("w", True, now=10.2)     # auto-repeat
    rec.on_event("q", True, now=10.3)     # not a movement key
    rec.on_event("d", True, now=11.0)
    rec.on_event("w", False, now=12.0)
    route = rec.to_route()
    events = route.steps[0]["timeline"]
    assert events[0] == [0.0, "w", "down"]
    assert [e[1:] for e in events] == [["w", "down"], ["d", "down"], ["w", "up"],
                                       ["d", "up"]]


# ------------------------------------------------------------------ vision
@pytest.mark.parametrize("pct", range(0, 101, 5))
def test_backpack_percent(pct):
    frame = draw_backpack(blank_frame(), pct)
    assert vision.backpack_percent(frame) == pct


def test_backpack_found_lower_when_ui_is_pushed_down():
    frame = draw_backpack(blank_frame(), 40, offset=(62, 42))
    assert vision.backpack_percent(frame) == 40


def test_backpack_accepts_float_offset():
    # The settings window used to save (62.0, 6.0); that crashed every read.
    frame = draw_backpack(blank_frame(), 35)
    assert vision.backpack_percent(frame, (62.0, 6.0)) == 35


def test_preset_tuple_floats_load_as_ints():
    cfg = Config.from_dict({"capture": {"backpack_offset": [62.0, 6.0]}})
    assert cfg.capture.backpack_offset == (62, 6)
    assert all(isinstance(v, int) for v in cfg.capture.backpack_offset)


def test_backpack_unreadable_returns_none():
    assert vision.backpack_percent(blank_frame(value=120)) is None
    assert vision.backpack_percent(blank_frame(value=0)) is None


def test_backpack_tolerates_slight_color_noise():
    frame = draw_backpack(blank_frame(), 70)
    noisy = np.clip(frame.astype(int) + 6, 0, 255).astype(np.uint8)
    assert vision.backpack_percent(noisy) == 70


def test_disconnect_detection():
    frame = blank_frame(value=150)
    assert not vision.is_disconnected(frame)
    h, w = frame.shape[:2]
    frame[int(h * 0.3):int(h * 0.7), int(w * 0.3):int(w * 0.7)] = (57, 59, 61)
    assert vision.is_disconnected(frame)


def test_night_detection():
    assert vision.is_night(blank_frame(value=40))
    assert not vision.is_night(blank_frame(value=180))


def test_hsv_matches_colorsys():
    import colorsys

    px = np.array([[[200, 30, 90], [10, 120, 250], [255, 255, 255]]], dtype=np.uint8)
    hsv = vision.to_hsv(px)[0]
    for (r, g, b), (h, s, v) in zip(px[0], hsv):
        eh, es, ev = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        assert h == pytest.approx(eh * 360, abs=0.5)
        assert s == pytest.approx(es, abs=1e-3) and v == pytest.approx(ev, abs=1e-3)


# ------------------------------------------------------------------ tokens
def test_pick_target_prefers_priority_and_respects_bounds():
    prios = {"blue boost": 100, "honey": 40, "generic": 10}
    frame = (1000, 1000)  # player anchor at (500, 550)
    tokens = [Token(560, 550, 10, "honey"),          # 6 studs right
              Token(500, 400, 10, "blue boost"),     # 15 studs ahead
              Token(900, 550, 10, "blue boost")]     # 40 studs right: off field
    t = pick_target(tokens, frame, prios, 0.1, position=(0, 0), bounds=(15, 15))
    assert t.token.kind == "blue boost" and t.token.x == 500
    assert t.dz == pytest.approx(15) and t.dx == pytest.approx(0)
    # Standing near the front edge, the ahead token is out of bounds.
    t2 = pick_target(tokens, frame, prios, 0.1, position=(0, 5), bounds=(15, 15))
    assert t2.token.kind == "honey"


def test_circle_detector_finds_tokens():
    cv2 = pytest.importorskip("cv2")
    frame = blank_frame(value=90)
    cv2.circle(frame, (500, 400), 18, (30, 90, 230), -1)
    cv2.circle(frame, (500, 400), 18, (255, 255, 255), 3)
    cv2.circle(frame, (800, 450), 18, (230, 40, 40), -1)
    cv2.circle(frame, (800, 450), 18, (255, 255, 255), 3)
    found = CircleTokenDetector().detect(frame)
    kinds = {(round(t.x / 50), round(t.y / 50)): t.kind for t in found}
    assert kinds.get((10, 8)) == "blue boost"
    assert kinds.get((16, 9)) == "red boost"


# ------------------------------------------------------------------- state
def test_state_persists(tmp_path, clock):
    s = State(tmp_path / "s.json", clock=clock.now)
    s.mark("dispenser:wealth clock")
    s.data["x"] = 1
    s.save()
    clock.t += 100
    s2 = State(tmp_path / "s.json", clock=clock.now)
    assert s2.since("dispenser:wealth clock") == pytest.approx(100)
    assert not s2.ready("dispenser:wealth clock", 3600)
    assert s2.ready("never", 10)
    assert s2.data["x"] == 1


def test_shipped_preset_has_no_unknown_settings(caplog):
    from pathlib import Path
    preset = Path(__file__).resolve().parent.parent / "data" / "presets" / "default.yaml"
    with caplog.at_level("WARNING"):
        Config.load(preset)
    assert "Ignoring unknown setting" not in caplog.text


def test_one_choice_sets_everything_for_a_blue_hive():
    cfg = Config.from_dict({"convert": {"balloon_wait": 20, "max_backpack": 80},
                            "gather": {"fields": [{"name": "pineapple"}]}})
    assert cfg.convert.balloon_wait == 600          # saved before the balloon mattered
    assert Config.from_dict({"convert": {"balloon_wait": 45}}).convert.balloon_wait == 45
    cfg.use_hive("white")
    assert [f.name for f in cfg.gather.fields] == ["pineapple"]
    assert cfg.planters.goals[0].nectar == "satisfying" and cfg.convert.max_backpack == 80
    cfg.use_hive("blue")
    (field,) = cfg.gather.fields
    assert (field.name, field.gather_minutes, field.max_backpack) == ("pine tree", 10, 95)
    assert cfg.planters.goals[0].nectar == "comforting" and cfg.convert.max_backpack == 95
    cfg.gather.fields[0].name = "bamboo"
    cfg.use_hive("blue")
    assert cfg.gather.fields[0].name == "bamboo"    # blue already: kept
    assert not cfg.validate()


@pytest.mark.parametrize("bees, field", [(50, "pepper"), (35, "pepper"), (30, "rose"), (10, "strawberry"),
                                         (3, "mushroom")])
def test_a_red_hive_gets_the_best_red_field_it_can_enter(bees, field):
    cfg = Config()
    cfg.character.hive_bees = bees
    cfg.use_hive("red")
    (slot,) = cfg.gather.fields
    assert slot.name == field and slot.max_backpack == 95 and not cfg.validate()
    assert slot.gather_minutes == (10 if field == "pepper" else 15)
    assert cfg.convert.max_backpack == 95 and cfg.planters.goals[0].nectar == "invigorating"
    cfg.gather.fields[0].name = "mushroom"
    cfg.use_hive("red")
    assert cfg.gather.fields[0].name == "mushroom"      # red already: kept


def test_a_mixed_hive_keeps_its_fields_and_nectars():
    cfg = Config()
    before = Config().to_dict()
    cfg.use_hive("mixed")
    after = cfg.to_dict()
    assert after["ai"].pop("hive_color") == "mixed" and before["ai"].pop("hive_color") == "blue"
    assert after["convert"].pop("max_backpack") == 80 and before["convert"].pop("max_backpack") == 95
    assert after == before


def test_nothing_changed_for_a_blue_hive():
    """andrew plays one: what the other colours got must not touch his."""
    from bssmacro.core.tokens import priorities_for
    from bssmacro.tasks.roam import Roamer

    cfg = Config()
    was = cfg.to_dict()
    cfg.use_hive("blue")
    now = cfg.to_dict()
    assert now["gather"]["fields"][0].pop("gather_minutes") == 10
    was["gather"]["fields"][0].pop("gather_minutes")
    assert now == was
    prio = priorities_for(cfg.ai)
    assert {k: prio[k] for k in ("inflate balloons", "blue boost", "bubble", "flame", "generic")} == {
        "inflate balloons": 130, "blue boost": 100, "bubble": 80, "flame": 20, "generic": 60}
    assert Roamer.BY_BALLOONS["blue"] == 1 and "blue" not in Roamer.IN_THE_MIDDLE


def _live_topbar(w=2560, h=1529):
    """The top of andrew's real window: Roblox bar, then an empty meter."""
    f = np.full((h, w, 3), 90, dtype=np.uint8)
    f[0:21] = (118, 119, 119)                 # Roblox top bar
    cx = w // 2
    f[21:57, cx:cx + 292] = (228, 228, 228)   # pollen box frame
    f[25:54, cx + 58:cx + 278] = (107, 107, 107)  # empty meter field
    return f


def test_empty_meter_reads_zero():
    assert vision.backpack_percent(_live_topbar()) == 0


def test_empty_meter_over_the_hive_wall_reads_zero():
    """Live after a reset: the see-through field over the gold hive wall."""
    f = _live_topbar()
    cx = f.shape[1] // 2
    f[25:54, cx + 58:cx + 278] = (108, 107, 99)
    assert vision.backpack_percent(f) == 0


def test_top_bar_alone_is_not_an_empty_meter():
    f = np.full((720, 1280, 3), 90, dtype=np.uint8)
    f[0:21] = (118, 119, 119)
    assert vision.backpack_percent(f) is None


def test_filled_meter_on_live_layout():
    f = _live_topbar()
    cx = f.shape[1] // 2
    color = dict(vision.BACKPACK_COLORS)[50]
    f[25:54, cx + 58:cx + 168] = color
    assert vision.backpack_percent(f) == 50


def test_hive_score_sees_comb_at_top():
    f = np.full((765, 1280, 3), 40, dtype=np.uint8)
    away = vision.hive_score(f)
    f[30:230] = (181, 150, 35)                # honeycomb wall, top of screen
    assert vision.hive_score(f) > 0.5 > away


def test_follow_keeps_keys_held_between_segments(control):
    inp = FakeInput()
    mover = Mover(inp, control, walkspeed=28)
    mover.follow([(0, 10), (0, 20), (5, 25)])
    downs = [e[1] for e in inp.events if e[0] == "key" and e[2]]
    assert downs.count("w") == 1            # never let go between segments
    assert not inp.held
    assert (mover.x, mover.z) == (5, 25)


def test_follow_runs_checks_while_walking(control, clock):
    inp = FakeInput()
    mover = Mover(inp, control, walkspeed=20)
    calls = []
    t0 = clock.t

    def during():
        calls.append(set(inp.held))
        control.sleep(0.2)                  # a slow screen read
    mover.follow([(0, 20), (0, 40)], during=during)
    assert calls and all("w" in held for held in calls)
    assert clock.t - t0 == pytest.approx(2.0, abs=0.05)   # check time not added


def test_follow_releases_keys_when_interrupted(control):
    inp = FakeInput()
    mover = Mover(inp, control, walkspeed=28)

    def boom():
        raise RuntimeError("leave field")
    with pytest.raises(RuntimeError):
        mover.follow([(0, 10)], during=boom)
    assert not inp.held


def _counter_box(sky=(90, 165, 230)):
    f = np.full((1529, 2560, 3), sky, dtype=np.uint8)
    cx = 1280
    f[25:54, cx + 40:cx + 290] = (90, 90, 90)          # the counter's grey box
    f[32:46, cx + 60:cx + 200:6] = 255                 # white "digits"
    return f


def test_sky_round_the_counter_is_not_a_prompt():
    """Mountain Top: blue sky round the counter must not hide the digits."""
    m = vision.pollen_counter(_counter_box())
    assert (m == vision.COUNTER_HIDDEN).mean() < 0.1
    assert (m == 1).sum() > 40


def test_prompt_box_over_the_counter_hides_it():
    f = _counter_box()
    f[20:60, 1280 + 120:1280 + 260] = (68, 124, 197)
    m = vision.pollen_counter(f)
    assert (m == vision.COUNTER_HIDDEN).any()


_HONEY_DIR = Path(__file__).parent / "data" / "honey"


def _honey_frame(name):
    """A live picture of the honey counter's box, back in its place."""
    cv2 = pytest.importorskip("cv2")
    box = cv2.imread(str(_HONEY_DIR / f"{name}.png"))[..., ::-1]
    size = {40: (1529, 2560), 30: (1146, 1920)}[box.shape[0]]
    f = np.zeros((*size, 3), dtype=np.uint8)
    honey.honey_box(f)[:] = box
    return f


@pytest.mark.parametrize("name", ["136782923759", "95583484504", "101975983550",
                                  "111996348279", "103356203702",
                                  # a yellow speck shines in left of these
                                  "179017666441", "182317549297",
                                  # so many digits that the game writes them smaller
                                  "4184617408804"])
def test_honey_counter_reads_live_pictures(name):
    assert honey.honey_total(_honey_frame(name)) == int(name)


def test_honey_counter_partly_hidden_is_not_a_smaller_number():
    assert honey.honey_total(_honey_frame("hidden")) is None
    f = _honey_frame("136782923759")
    honey.honey_box(f)[:, :25] = 90                    # the first two digits covered
    assert honey.honey_total(f) is None
    f = _honey_frame("136782923759")
    honey.honey_box(f)[:, 68:101] = 90                 # a whole group in the middle
    assert honey.honey_total(f) is None
    assert honey.honey_total(np.zeros((1529, 2560, 3), dtype=np.uint8)) is None


_METER_DIR = Path(__file__).parent / "data" / "meter"


@pytest.mark.parametrize("name, pct", [
    ("mushroom_cap_empty", 0),           # red cap above the box read 100%
    ("mountain_top_flowers_empty", 0),   # red flowers below the box read 95%
    ("hive_empty", 0),                   # read 85%: "Backpack stuck at 85%"
    ("cactus_empty", 0),
    ("overfull", 100),
    ("red_field_89pct", 90),
    ("green_45pct", 45),
])
def test_backpack_on_live_frames(name, pct):
    """The top of the screen (Dec 22, round 11, 2560x1529), around the meter."""
    from PIL import Image

    frame = np.asarray(Image.open(_METER_DIR / f"{name}.png").convert("RGB"))
    assert vision.backpack_percent(frame) == pct


def test_pineapple_sky_round_the_counter_is_not_a_prompt():
    """Live (Dec 22): pollen 612 -> 140,836 after the cannon to pineapple."""
    from PIL import Image

    d = Path(__file__).parent / "data" / "counter"
    a, b = (np.asarray(Image.open(d / f"pineapple_{k}.png").convert("RGB")) for k in "ab")
    full = np.zeros((1529, 2560, 3), np.uint8)
    masks = []
    for top in (a, b):
        f = full.copy()
        f[:80] = top
        masks.append(vision.pollen_counter(f))
    assert not (masks[0] == vision.COUNTER_HIDDEN).any()
    assert vision.counter_changed(masks[0], masks[1])


def test_a_leg_whose_speed_changes_is_shortened_and_logged(control, clock, caplog):
    """Live (pine tree, rounds all11/all16) haste built 0->3 during the long
    w legs of the walk home. The leg counts distance as it goes and says so."""
    import logging

    t0 = clock.t
    mover = Mover(FakeInput(), control, walkspeed=28,
                  speed=lambda: 1.0 if clock.t - t0 < 5.0 else 1.3)
    with caplog.at_level(logging.INFO):
        mover.hold(["w"], 10.0)
    held = clock.t - t0
    assert 5.0 + 5.0 / 1.3 - 0.2 <= held <= 5.0 + 5.0 / 1.3 + 0.2
    assert "Speed changed during a 10.0 s leg (x1.00 to x1.30)" in caplog.text


def test_a_steady_leg_says_nothing(control, caplog):
    import logging

    mover = Mover(FakeInput(), control, walkspeed=28, speed=lambda: 1.2)
    with caplog.at_level(logging.INFO):
        mover.hold(["w"], 6.0)
    assert "Speed changed" not in caplog.text
