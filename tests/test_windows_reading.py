"""What only Windows can tell: its own text reader on real pictures, and a window's size.
Only on Windows, in ``package``."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from bssmacro import menus, questdata
from bssmacro.config import Config
from bssmacro.core import bugtimer, ocr, pinned
from bssmacro.tasks.quests import LogReader

pytestmark = pytest.mark.skipif(not ocr.available(), reason="needs Windows")
DATA = Path(__file__).parent / "data"


class Game:
    cfg = Config()

    @staticmethod
    def read_text(image, scale=3, **_):
        text = ocr.read_text(image, scale=scale, timeout=60)
        print(image.shape, repr(text))
        return text


def box(name: str, x: int = 0) -> np.ndarray:
    crop = np.asarray(Image.open(DATA / f"{name}.png").convert("RGB"))[:, x:x + 270]
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[160:160 + crop.shape[0], :270] = crop
    return frame


@pytest.mark.parametrize("name,x,title,asks,so_far", [
    *(("pinned_quest", 270 * i, "pollen", ("collect", "blue"), "") for i in range(4)),
    ("pinned_quest_bugs", 0, "bombard", ("kill", "rhino beetle"), "4/10")])
def test_the_pinned_quest_is_read(name, x, title, asks, so_far):
    frame = box(name, x)
    (pin,) = pinned.find(frame)
    who, words = LogReader._read_pin(LogReader(), Game, frame, pin)
    assert who == ("bucko_bee", title)
    said = questdata.from_words(words[0])
    assert (said.do, said.what) == asks and questdata.so_far(words[0]).endswith(so_far)


def test_the_pinned_quest_with_something_blue_behind_it_is_read():
    frame = box("pinned_quest_picnic")
    (pin,) = pinned.find(frame)
    who, words = LogReader._read_pin(LogReader(), Game, frame, pin)
    assert who == ("bucko_bee", "picnic") and len(words) == 3
    assert questdata.from_words(words[0]).what == "blue flower"
    assert questdata.amount(words[2], pin.bars[2].part) == 5


def test_a_pinned_quest_whose_words_take_all_the_width_is_read():
    frame = box("pinned_quest_medley")
    (pin,) = pinned.find(frame)
    who, words = LogReader._read_pin(LogReader(), Game, frame, pin)
    said = [questdata.from_words(text) for text in words]
    assert who == ("bucko_bee", "medley") and said[0].tokens == "ability"
    assert [ask.what for ask in said] == ["any", "bamboo", "pine tree"]


def test_the_pinned_quest_over_a_bright_field_is_read():
    frame = box("pinned_quest_petals")
    (pin,) = pinned.find(frame)
    who, words = LogReader._read_pin(LogReader(), Game, frame, pin)
    assert who == ("bucko_bee", "petals") and len(words) == 3 and "380" in words[0]
    assert [questdata.from_words(text).what for text in words[1:]] == ["clover", "pineapple"]


def test_the_pinned_quest_over_white_is_read():
    """In Clover, Dec 26: its title had no edge, so "it isn't pinned"."""
    frame = box("pinned_quest_white")
    (pin,) = pinned.find(frame)
    who, words = LogReader._read_pin(LogReader(), Game, frame, pin)
    assert who == ("bucko_bee", "petals") and len(words) == 3
    assert questdata.still_going(words[0], pin.bars[0].part) == 377 / 380
    assert [questdata.from_words(text).what for text in words[1:]] == ["clover", "pineapple"]


def test_the_pinned_quest_that_is_done_is_read():
    frame = box("pinned_quest_done")
    (pin,) = pinned.find(frame)
    who, words = LogReader._read_pin(LogReader(), Game, frame, pin)
    assert who == ("bucko_bee", "pine trees") and pin.bars[0].part == 1
    assert len(words) == 1 and questdata.says_complete(words[0])


def digit(which: int) -> np.ndarray:
    """One of the digits of the button that says "All (1709)", on the number's blue."""
    look = np.asarray(Image.open(DATA / "feed_window.png").convert("RGB")).astype(int)
    left, right = ((218, 226), (226, 241), (241, 256), (256, 271))[which]
    share = np.clip((look[184:212, left:right].min(axis=-1) - 27) / 220, 0, 1)[..., None]
    return (share * 255 + (1 - share) * np.array(menus.NUMBER)).astype(np.uint8)


@pytest.mark.parametrize("mob,left", [("spider", 102), ("ladybug", 25)])
def test_when_a_bug_is_back_is_read(mob, left):
    look = np.array(Image.open(DATA / f"bug_sign_{mob}.png").convert("RGB"))
    frame = np.full((1529, 2560, 3), (20, 90, 20), np.uint8)
    frame[490:490 + look.shape[0], 1160:1160 + look.shape[1]] = look
    (sign,) = bugtimer.blocks(frame)
    assert bugtimer.seconds(Game.read_text(sign, scale=1), mob) == left


@pytest.mark.parametrize("digits,number", [((), 1), ((0, 2), 10), ((1, 2), 70), ((3,), 9), ((0,), 1),
                                           ((0, 1), 17), ((0, 0), 11)])
def test_how_many_to_feed_is_read(digits, number):
    look = np.array(Image.open(DATA / "feed_window.png").convert("RGB"))
    frame = np.zeros((1529, 2560, 3), np.uint8)
    frame[566:812, 1146:1600] = look
    at = menus.feed_window(frame)
    if digits:
        frame[684:722, 1320:1560] = menus.NUMBER
        x = 1430
        for one in map(digit, digits):
            frame[688:688 + one.shape[0], x:x + one.shape[1]] = one
            x += one.shape[1]
    assert menus.read_number(Game, frame, at)[0] == number


def test_the_games_window_is_found_with_its_size_and_scale():
    """At any display scale the size has to be in real pixels, and a folder that's called
    Roblox too isn't the game."""
    import tkinter

    from bssmacro import checkup, report
    from bssmacro.core import layout, screen

    root = tkinter.Tk()
    try:
        root.title("Roblox")
        root.geometry("800x600+10+10")
        root.update()
        found = screen.Screen("Roblox")
        assert found.locate()
        assert (found.rect.width, found.rect.height) == (800, 600) and layout._window == 600
        assert found.scale() in range(100, 301, 25)
        assert screen._program(found._hwnd).startswith("python")
        assert [c.name for c in checkup.window(found) if c.name == "Window size" and not c.ok]
        assert found.grab().shape == (600, 800, 3)
    finally:
        root.destroy()
        layout.set_window(layout.HIGH)
    assert "GB" in report.this_pc()
    assert checkup.reading().ok
    assert checkup.tokens().says.endswith(".")
