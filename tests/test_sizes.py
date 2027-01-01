"""Other people's windows: other sizes, a display scale, and a setup that can't work."""

import types

import numpy as np
import pytest

from bssmacro import checkup
from bssmacro.config import Config
from bssmacro.core import buffs, honey, layout, screen, vision
from bssmacro.proving import screens

from .test_buffs import DATA, _frame_with_haste
from .test_core import _counter_box

WINDOWS = [(1920, 1009), (1366, 689), (1280, 650), (2560, 1369), (3440, 1369)]


def in_window(size, middle=None, corner=None, ground=(80, 140, 55)):
    """A window of this size with the game's own parts where they are in every one:
    ``middle`` (from row 10, 320 left of the middle) and ``corner`` (the left one)."""
    wide, high = size
    layout.set_window(high)
    frame = np.full((high, wide, 3), ground, np.uint8)
    if middle is not None:
        x = wide // 2 - middle.shape[1] // 2
        frame[10:10 + middle.shape[0], x:x + middle.shape[1]] = middle
    if corner is not None:
        frame[:corner.shape[0], :corner.shape[1]] = corner
    return frame


@pytest.mark.parametrize("size", WINDOWS)
def test_the_bars_are_read_in_any_window(size):
    bars = screens.load(DATA / "update_bars_day.png")
    frame = in_window(size, bars)
    assert honey.honey_total(frame) == 431_355_864_236
    assert vision.backpack_percent(frame) == 0


@pytest.mark.parametrize("size", WINDOWS)
@pytest.mark.parametrize("stacks", [1, 4, 10])
def test_haste_is_read_in_any_window(size, stacks):
    corner = _frame_with_haste(stacks)[:buffs.BAR_ROWS, :600]
    assert buffs.read_speed_buffs(in_window(size, corner=corner)).haste == stacks


@pytest.mark.parametrize("wide, high", WINDOWS)
def test_the_counter_and_our_health_are_read_in_any_window(wide, high):
    counter = _counter_box()[10:70, 960:1600]
    frame = in_window((wide, high), counter, ground=(90, 165, 230))
    assert np.array_equal(vision.pollen_counter(frame),
                          vision.pollen_counter(in_window((2560, 1529), counter, ground=(90, 165, 230))))
    frame = in_window((wide, high), ground=(60, 100, 140))
    assert vision.health(frame) is None
    frame[28:42, wide - 135:wide - 19] = (45, 45, 50)
    frame[28:42, wide - 135:wide - 77] = (250, 240, 40)
    assert vision.health(frame) == pytest.approx(0.5, abs=0.06)


def test_a_wider_window_only_shows_more_to_the_sides():
    wide = np.zeros((1009, 2400, 3), np.uint8)
    at = 1200 + 300                                 # 300 right of the middle
    wide[500, at] = 255
    ground = layout.ground(wide)
    assert ground.shape[:2] == (1009, round(1009 * layout.SHAPE))
    x = int(np.argmax(ground[500, :, 0]))
    assert x - ground.shape[1] / 2 == pytest.approx(300, abs=1)
    assert layout.from_ground(x, (2400, 1009)) == pytest.approx(at, abs=1)


def test_a_narrow_window_is_black_at_the_sides():
    tall = np.full((1000, 1300, 3), 90, np.uint8)
    ground = layout.ground(tall)
    assert ground.shape[1] == round(1000 * layout.SHAPE)
    assert not ground[:, 0].any() and ground[500, ground.shape[1] // 2, 0] == 90
    assert layout.from_ground(ground.shape[1] / 2, (1300, 1000)) == pytest.approx(650, abs=1)


def test_the_window_it_was_measured_in_is_left_alone():
    frame = np.zeros((1529, 2560, 3), np.uint8)
    assert layout.ground(frame) is frame and layout.scale(frame) == 1


# ---------------------------------------------------------------- which window
def test_a_folder_called_roblox_is_not_the_game():
    assert screen.pick_window([(1, "explorer.exe"), (2, "robloxplayerbeta.exe")]) == 2
    assert screen.pick_window([(1, "explorer.exe")]) is None
    assert screen.pick_window([(1, ""), (2, "applicationframehost.exe")]) == 2
    assert screen.pick_window([(7, "")]) == 7       # Windows wouldn't say whose it is


def test_a_minimized_window_keeps_its_size(monkeypatch):
    monkeypatch.setattr(screen.sys, "platform", "win32")
    monkeypatch.setattr(screen, "_real_pixels", lambda: None)
    found = [(screen.Rect(0, 23, 1920, 1009), 5)]
    monkeypatch.setattr(screen, "_find_window_win32", lambda title: found[0])
    s = screen.Screen(backend="mss")
    assert s.locate() and layout._window == 1009
    found[0] = (screen.Rect(-32000, -32000, 0, 0), 5)
    assert s.locate() and s.rect.height == 1009 and layout._window == 1009


# ----------------------------------------------------------- Check my setup
def fake(size=(1920, 1009), scale=100, open_=True, frame=None, on_screen=1.0):
    return types.SimpleNamespace(
        rect=screen.Rect(0, 0, *size), locate=lambda: open_, scale=lambda: scale,
        activate=lambda: True, on_screen=lambda: on_screen, minimized=False,
        grab=lambda: frame if frame is not None else np.zeros((size[1], size[0], 3), np.uint8))


def wrong(checks):
    return [c.name for c in checks if not c.ok]


def test_says_what_is_wrong_with_the_window():
    assert wrong(checkup.window(fake())) == []
    assert wrong(checkup.window(fake(scale=125))) == ["Display scale"]
    assert wrong(checkup.window(fake(size=(1024, 700)))) == ["Window size"]
    assert wrong(checkup.window(fake(open_=False))) == ["Bee Swarm Simulator"]
    assert wrong(checkup.window(fake(on_screen=0.9))) == ["Window place"]
    for check in checkup.window(fake((800, 600), 150)):
        assert check.ok or check.fix


@pytest.mark.parametrize("size", WINDOWS)
def test_the_whole_check_on_a_good_and_a_bad_picture(size, monkeypatch):
    monkeypatch.setattr(checkup, "tokens", lambda: checkup.Check("Finding tokens", True, ""))
    good = in_window(size, screens.load(DATA / "update_bars_day.png"))
    assert wrong(checkup.look_over(Config(), fake(size, frame=good), wait=0)) == []
    assert wrong(checkup.look_over(Config(), fake(size), wait=0)) == ["The game's bars"]


def test_a_check_that_breaks_is_said_too(monkeypatch):
    def broken():
        raise RuntimeError("no such device")

    monkeypatch.setattr(checkup, "tokens", broken)
    assert "Finding tokens" in wrong(checkup.look_over(Config(), fake(open_=False), wait=0))


def test_start_looks_whether_the_bars_can_be_read():
    """Roblox's own menu or another game is a window of the right size too."""
    good = in_window((1920, 1009), screens.load(DATA / "update_bars_day.png"))
    assert checkup.before_start(Config(), fake(frame=good), wait=0) == []
    found = checkup.before_start(Config(), fake(), wait=0)
    assert wrong(found) == ["The game's bars"] and "Join Bee Swarm Simulator" in found[0].fix


def test_a_minimized_game_is_opened_before_its_size_is_judged():
    """It has no size then, and a tiny one went by unnoticed."""
    game = fake()
    game.minimized = True

    def activate():
        game.minimized, game.rect = False, screen.Rect(0, 0, 800, 600)
        return True

    game.activate = activate
    assert wrong(checkup.before_start(Config(), game, wait=0)) == ["Window size"]


def test_how_much_of_the_window_is_on_a_monitor(monkeypatch):
    monitors = [None, {"left": 0, "top": 0, "width": 1920, "height": 1080},
                {"left": 1920, "top": 0, "width": 1920, "height": 1080}]
    s = screen.Screen()
    monkeypatch.setattr(s, "_call", lambda fn: fn(types.SimpleNamespace(monitors=monitors)))
    for rect, share in (((0, 23, 1920, 1009), 1), ((960, 0, 1920, 1080), 1), ((0, 540, 1920, 1080), 0.5),
                        ((-100, 0, 1000, 700), 0.9)):
        s.rect = screen.Rect(*rect)
        assert s.on_screen() == pytest.approx(share)


def test_the_settings_are_looked_over_too():
    cfg = Config()
    assert checkup.settings(cfg).ok and "Walk speed 28," in checkup.settings(cfg).says
    for speed in (285.0, 2.8, float("nan")):        # a decimal point that went missing
        cfg.character.walkspeed = speed
        assert "walk speed can't be" in checkup.settings(cfg).fix
