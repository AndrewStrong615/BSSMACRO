"""Walks end where they should, however long a look at the screen takes.

Live (rounds all19 and all20, Dec 23) the walks home took seconds longer than
their legs add up to: the haste reader, the wall watch and the look-out for our
hive each took a screenshot while a key was down, and the leg ran on meanwhile.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from bssmacro.config import Config
from bssmacro.core import buffs, priority
from bssmacro.core.blocked import BlockWatch
from bssmacro.core.control import Control
from bssmacro.core.glance import Glance
from bssmacro.core.input import FakeInput
from bssmacro.core.movement import Mover
from bssmacro.core.routes import RouteBook, _wall_extra
from bssmacro.core.screen import FakeScreen, Rect
from bssmacro.game import ROUTE_LOOK_GAP, TRAIL_SIZE, Game
from bssmacro.state import State
from bssmacro.tasks.gather import GatherTask
from bssmacro.tasks.roam import Roamer

from .test_routes import TimedInput, _watch_that_stands_still_after


class StampedInput(FakeInput):
    """Remembers how long each key was really held."""

    def __init__(self):
        super().__init__()
        self.down, self.holds = {}, []

    def _raw_key(self, key, down):
        if down:
            self.down[key] = time.monotonic()
        else:
            self.holds.append((key, time.monotonic() - self.down.pop(key)))


def _real_time_game(tmp_path, grab) -> Game:
    cfg = Config()
    cfg.character.walkspeed = 32.0          # 8 tiles a second
    cfg.character.haste_compensation = True
    control = Control()
    assert control.real_time
    return Game(cfg=cfg, inp=StampedInput(), screen=FakeScreen(grab, (640, 360)), control=control,
                state=State(tmp_path / "state.json"), debug_dir=tmp_path / "debug",
                routes=RouteBook(tmp_path / "routes", None))


def _route(*steps, name="somewhere_to_hive"):
    from bssmacro.core.routes import Route
    return Route.from_dict({"name": name, "units": "tiles", "start": "field", "steps": list(steps)})


def test_a_slow_screenshot_doesnt_stretch_a_leg(tmp_path):
    pictures = [np.random.default_rng(n).integers(0, 255, (360, 640, 3), np.uint8)
                for n in range(6)]

    def grab():
        time.sleep(0.25)                    # a slow PC
        return random.choice(pictures)

    game = _real_time_game(tmp_path, grab)
    # What ends a walk home, after the hive wall: off it, along the pads, out.
    legs = [("s", 1.5), ("d", 6.0), ("s", 2.7)]
    game._play(_route(*({"go": [k], "tiles": n} for k, n in legs)))
    assert [k for k, _ in game.inp.holds] == [k for k, _ in legs]
    for (key, held), (_, tiles) in zip(game.inp.holds, legs):
        assert held * 8 == pytest.approx(tiles, abs=0.5), key      # tiles
    assert not game._glancing
    assert game.mover.speed.grab == game.grab and not game.mover.speed.newest_only


def test_a_route_plays_at_a_higher_priority_as_natros_do(tmp_path, monkeypatch):
    game = _real_time_game(tmp_path, lambda: np.zeros((360, 640, 3), np.uint8))
    had = [0x20]

    def change(to):
        before = had[-1]
        if to:
            had.append(to)
        return before
    monkeypatch.setattr(priority, "_set", change)
    down = game.inp.key_down
    at = []
    monkeypatch.setattr(game.inp, "key_down", lambda key: (at.append(had[-1]), down(key))[1])
    game._play(_route({"go": ["w"], "tiles": 0.5}))
    assert at == [priority.ABOVE_NORMAL] and had[-1] == 0x20


def test_the_whole_trip_runs_at_a_higher_priority(tmp_path, monkeypatch):
    # Walks had it and saw the screen 30 times a second; in the field we stood
    # still for want of a picture up to 214 s in 17 short trips (lap 24, Dec 24).
    game = _real_time_game(tmp_path, lambda: np.zeros((360, 640, 3), np.uint8))
    had, during = [0x20], []

    def change(to):
        before = had[-1]
        if to:
            had.append(to)
        return before
    monkeypatch.setattr(priority, "_set", change)
    monkeypatch.setattr(GatherTask, "_trip", lambda self, game: during.append(had[-1]))
    GatherTask().run(game)
    assert during == [priority.ABOVE_NORMAL] and had[-1] == 0x20


def test_keys_are_let_go_when_the_walk_hangs(tmp_path, caplog):
    # Live (Dec 24) it hung up to 4 s in the field with the keys down, and we ran off it.
    caplog.set_level("INFO")
    game = _real_time_game(tmp_path, lambda: np.zeros((360, 640, 3), np.uint8))
    trip = SimpleNamespace(aimless=0.0, idle=0.0, stayed=0.0)
    r = Roamer(game, trip, "pineapple", None, looker=object(), eyes=object())
    done = threading.Event()
    guard = threading.Thread(target=r._let_go_if_stuck, args=(done,), daemon=True)
    guard.start()
    try:
        for _ in range(8):                  # walking as usual: nothing is let go
            r._keys({"w"})
            time.sleep(0.1)
        assert game.inp.held == {"w"} and not game.inp.holds
        x, z = game.mover.offset
        time.sleep(1.2)                     # it hangs
        r._keys({"d"})                      # decided on before that: not any more
    finally:
        done.set()
        guard.join(5)
    assert not game.inp.held and not r.held and r.replan
    (key, held), = game.inp.holds
    assert key == "w" and held < 0.8 + 0.9
    # The way we ran on is counted, and no more than that.
    assert 0.4 * 32 < game.mover.z - z < 0.61 * 32 and game.mover.x == x
    assert "hung with keys down" in caplog.text


def test_a_walk_copies_only_the_buff_bar(tmp_path):
    # Copying the whole window over and over, pictures took up to 1.6 s (lap 13).
    # Once a second its middle is kept as well, to look back at a miss.
    game = _real_time_game(tmp_path, lambda: np.zeros((1529, 2560, 3), np.uint8))
    game.screen.rect = Rect(0, 0, 2560, 1529)
    asked, grab = [], game.screen.grab

    def note(rect=None):
        asked.append(rect)
        return grab(rect)
    game.screen.grab = note
    route = _route({"go": ["w"], "tiles": 4})
    route.builtin = True                # a player's own is also watched for walls
    game._play(route)
    assert len(asked) > 3
    assert game.mover.every == 0.1      # only while walking a route
    sizes = [r and (r.width, r.height) for r in asked]
    assert sizes.count(TRAIL_SIZE) == 1     # the walk takes about half a second
    assert set(sizes) == {TRAIL_SIZE, (2560, buffs.BAR_ROWS)}


@pytest.mark.parametrize("changes_at", [0.31, 0.55, 0.98, 1.27])
def test_a_route_walks_the_same_way_when_our_speed_changes(clock, control, changes_at):
    """Natro asks for our speed over and over, so it knows of new haste at once.
    We asked every 0.1 s, which left us up to a tile off."""
    mover = Mover(FakeInput(), control, walkspeed=32,
                  speed=lambda: 1.3 if clock.now() - start > changes_at else 1.0)
    mover.every = ROUTE_LOOK_GAP
    start = clock.now()
    mover.hold(["a"], 2.0)
    assert clock.now() - start == pytest.approx(changes_at + (2.0 - changes_at) / 1.3, abs=0.005)


def test_no_look_in_the_last_stretch_of_a_walk(clock, control):
    looks = []

    def guard():
        looks.append(clock.now())
        clock.sleep(0.3)

    mover = Mover(FakeInput(), control, walkspeed=32)
    mover.guard = guard
    start = clock.now()
    mover.hold(["s"], 0.14)
    assert not looks and clock.now() - start == pytest.approx(0.14)
    mover.hold(["w"], 2.0)          # a longer one ends on time when its last look fits
    assert looks


def test_a_glance_never_waits_and_hands_out_the_newest():
    go, taken = threading.Event(), []

    def grab():
        go.wait(5)
        taken.append(1)
        return np.full((2, 2, 3), len(taken), np.uint8)

    glance = Glance(grab, time.monotonic)
    start = time.monotonic()
    assert glance.newest() is None
    assert time.monotonic() - start < 0.1
    go.set()
    end = time.monotonic() + 5
    while (first := glance.newest()) is None and time.monotonic() < end:
        time.sleep(0.01)
    assert first is not None
    while glance.newest() is first and time.monotonic() < end:
        time.sleep(0.01)
    assert glance.newest() is not first


def test_a_glance_survives_a_failed_screenshot():
    calls = []

    def grab():
        calls.append(1)
        if len(calls) == 1:
            raise OSError("screen grab failed")
        return np.zeros((2, 2, 3), np.uint8)

    glance, end = Glance(grab, time.monotonic), time.monotonic() + 5
    while glance.newest() is None and time.monotonic() < end:
        time.sleep(0.01)
    assert len(calls) >= 2


def test_the_same_picture_twice_isnt_standing_still(clock):
    # While a screenshot is late the newest picture stays the same one.
    frame = np.zeros((36, 64, 3), np.uint8)
    watch = BlockWatch(lambda: frame, clock.now)
    for _ in range(20):
        watch()                     # would raise Blocked after a second
        clock.sleep(0.25)


def test_the_haste_reader_waits_for_a_new_picture(clock, control, monkeypatch):
    read = []
    monkeypatch.setattr(buffs, "read_speed_buffs",
                        lambda f: (read.append(1), buffs.SpeedBuffs(haste=int(f[0, 0, 0])))[1])
    shown = [None]
    reader = buffs.SpeedReader(lambda: shown[0], control, 32)
    reader.newest_only = True
    assert reader() == 1.0 and not read
    shown[0] = np.full((2, 2, 3), 3, np.uint8)
    assert reader() == pytest.approx(1.3)
    # One look without the icon isn't believed; the same picture again is
    # still that one look.
    shown[0] = np.zeros((2, 2, 3), np.uint8)
    for _ in range(4):
        clock.sleep(0.6)
        assert reader() == pytest.approx(1.3)
    assert len(read) == 2
    shown[0] = np.zeros((2, 2, 3), np.uint8)
    clock.sleep(0.6)
    assert reader() == 1.0


@pytest.mark.parametrize("wall_at", [2.0, 2.4, 2.8])
def test_a_wall_leg_goes_on_until_it_feels_the_wall(clock, control, caplog, wall_at):
    # 16 tiles take 2 s; the wall is up to 0.8 s further than reckoned.
    inp = TimedInput(clock)
    with caplog.at_level(logging.INFO):
        _route({"go": ["w"], "tiles": 16, "wall": True}, {"go": ["s"], "tiles": 1.5}).play(
            Mover(inp, control, walkspeed=32), 32,
            hooks={"watch": _watch_that_stands_still_after(clock, wall_at)})
    assert "At the wall on route somewhere_to_hive step 1 (w), past its planned end." in caplog.text
    assert not inp.held


def test_a_wall_leg_with_no_wall_ends_a_little_later(clock, control, caplog):
    start = clock.now()
    with caplog.at_level(logging.INFO):
        _route({"go": ["w"], "tiles": 16, "wall": True}).play(
            Mover(FakeInput(), control, walkspeed=32), 32,
            hooks={"watch": _watch_that_stands_still_after(clock, 60)})
    assert "No wall felt on route somewhere_to_hive step 1 (w)" in caplog.text
    assert clock.now() - start == pytest.approx(2.0 + _wall_extra(2.0), abs=0.05)
    assert _wall_extra(2.0) == 2.5 and _wall_extra(8.0) == pytest.approx(4.7) and _wall_extra(20.0) == 5.5


def test_keys_held_over_a_tiles_step_count_haste_and_stay_down(clock, control):
    # Pine tree's walk home runs and jumps with w down all the way.
    inp = FakeInput()
    mover = Mover(inp, control, walkspeed=32, speed=lambda: 2.0)
    start = clock.now()
    _route({"down": ["w"]}, {"tiles": 16}, {"press": "space"}, {"tiles": 16, "wall": True},
           {"up": ["w"]}).play(mover, 32)
    # 32 tiles are 4 s at walkspeed, 2 s at twice that (the jump takes none).
    assert clock.now() - start == pytest.approx(2.0, abs=0.02)
    assert [e for e in inp.events if e[1] == "w"] == [("key", "w", True), ("key", "w", False)]


def test_under_haste_the_ramp_end_is_still_the_ramp_end(clock, control, caplog):
    # At x1.5 we're at the ramp end in two thirds of the time. Counting the
    # clock said 5 tiles were missing, and we stepped off the wall for them.
    from bssmacro.core.routes import walk_to_ramp

    inp, pressed = FakeInput(), []
    down = inp.keys_down
    inp.keys_down = lambda keys: (pressed.append(tuple(keys)), down(keys))[1]
    mover = Mover(inp, control, walkspeed=32, speed=lambda: 1.5)
    along = (9.2 * 3 - 4) / 8 / 1.5                 # s to the ramp end from hive 3
    into_wall = 5 / 8 / 1.5
    with caplog.at_level(logging.INFO):
        walk_to_ramp(mover, 32, 3, _watch_that_stands_still_after(clock, into_wall + along))
    assert pressed == [("w",), ("d",)]
    assert "stepping off" not in caplog.text


def test_a_block_under_haste_leaves_the_right_rest(clock, control, caplog):
    mover = Mover(FakeInput(), control, walkspeed=32, speed=lambda: 2.0)
    start = clock.now()
    with caplog.at_level(logging.INFO):
        _route({"go": ["w"], "tiles": 64}).play(
            mover, 32, hooks={"watch": _watch_that_stands_still_after(clock, 1.0)})
    rest = float(caplog.text.split(" with ")[1].split(" of ")[0])
    assert rest == pytest.approx(64 - 16, abs=5)        # 1 s at twice 8 tiles a second
    assert clock.now() - start < 64 / 16 + 1.7          # and the time against the wall


def test_a_late_haste_drop_isnt_paid_back_in_another_direction(clock, control, monkeypatch):
    haste = [5]
    monkeypatch.setattr(buffs, "read_speed_buffs", lambda f: buffs.SpeedBuffs(haste=haste[0]))
    inp = TimedInput(clock)
    reader = buffs.SpeedReader(lambda: 0, control, 32)
    mover = Mover(inp, control, walkspeed=32, speed=reader)
    reader()
    reader.patience, reader.repay = 3.0, True
    reader.start_route()
    haste[0] = 0                                    # it ran out as we set off
    mover.hold(["w"], 3.0)                          # 2 s at x1.5, in doubt all the way
    start = clock.now()
    mover.hold(["d"], 4.0)                          # believed 1 s into this one
    # That second counted for 1.5: only its own half second is walked back.
    assert clock.now() - start == pytest.approx(4.0, abs=0.35)


# Blue HQ, missed (andrew, Dec 29, 5:04 PM): the trip took as long as it should, and he
# stood in Blue Flower, tiles off. No log said that he paused or used another window.
def _walked(game, clock, away=(0.0, 0.0)):
    """Where Bucko Bee's way takes him, in tiles from where he lands, with another
    window in front from ``away[0]`` to ``away[1]`` s after the cannon."""
    start, at, last = clock.t, [0.0, 0.0], [clock.t]

    def front():
        return not away[0] <= clock.t - start < away[1]

    def sleep(seconds, real=clock.sleep):
        keys = game.inp.held if front() else ()
        x, z = ("d" in keys) - ("a" in keys), ("w" in keys) - ("s" in keys)
        far = seconds * 8.0 / (np.hypot(x, z) or 1.0)
        if clock.t - start > 6.2:               # till then he flies
            at[0] += x * far
            at[1] += z * far
        last[0] = clock.t
        real(seconds)

    game.control._sleeper = sleep
    game.screen.is_foreground = front
    game.go_to_cannon = lambda: None
    game.mover.speed = lambda: 1.0              # any reader: routes always have one
    game.mover.attend, game.mover.every = getattr(game, "wait_for_front", None), ROUTE_LOOK_GAP
    route = game.routes.get("quest_bucko_bee_cannon")
    route.steps = route.steps[1:]               # the ramp is before the flight
    game._play(route)
    return at


def _bucko(make_game, clock, **way):
    cfg = Config()
    cfg.character.walkspeed = 32.0
    return _walked(make_game(cfg, builtin_routes=True), clock, **way)


@pytest.mark.parametrize("since, until", [(11.0, 12.0), (17.5, 19.0), (18.0, 28.0)])
def test_another_window_in_front_doesnt_shorten_the_way_to_blue_hq(make_game, clock, since, until, caplog):
    caplog.set_level(logging.INFO)
    right = _bucko(make_game, clock)
    there = _bucko(make_game, clock, away=(since, until))
    assert there == pytest.approx(right, abs=0.4)       # tiles; the door is 5 wide
    assert "Another window was in front of Roblox" in caplog.text


def test_roblox_is_brought_back_when_the_other_window_stays(make_game, clock):
    game = make_game()
    front = [False]
    game.screen.is_foreground = lambda: front[0]
    game.screen.activate = lambda: front.__setitem__(0, True) or True
    game.inp.keys_down(["w"])
    began = clock.t
    game.wait_for_front()
    assert front[0] and 3.0 <= clock.t - began < 4.0 and game.inp.held == {"w"}
    assert game.control.waited == pytest.approx(clock.t - began)


def test_a_window_that_wont_give_way_doesnt_stop_the_walk(make_game, clock):
    game = make_game()
    game.screen.is_foreground = game.screen.activate = lambda: False
    game.wait_for_front()
    began = clock.t
    game.wait_for_front()
    assert clock.t == began and not game.away()


@pytest.mark.parametrize("speed", [None, lambda: 1.0])
def test_a_pause_doesnt_shorten_a_leg(speed):
    control, inp = Control(), StampedInput()
    control.on_pause = lambda paused: inp.suspend() if paused else inp.restore()
    threading.Timer(0.2, control.pause).start()
    threading.Timer(0.6, control.resume).start()
    Mover(inp, control, 32.0, speed).hold(["w"], 0.8)
    assert sum(held for _, held in inp.holds) == pytest.approx(0.8, abs=0.1)


def test_a_missed_stop_says_how_the_way_went(make_game, clock, caplog):
    from bssmacro.tasks import stops

    caplog.set_level(logging.INFO)
    cfg = Config()
    cfg.character.walkspeed = 32.0
    game = make_game(cfg, builtin_routes=True)
    assert stops.arrive(game, "dispenser_ant pass dispenser", "ant pass dispenser", tries=1) == "missed"
    assert "at walk speed 32, haste x1.00 to x1.00" in caplog.text and "stood waiting 0.0 s" in caplog.text
