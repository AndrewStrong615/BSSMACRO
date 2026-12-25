"""The game's new look since its update of Dec 25, 2026."""

import numpy as np
import pytest

from bssmacro import menus
from bssmacro.core import nectar, pictures, vision
from bssmacro.proving import screens

from .conftest import blank_frame, draw_backpack
from .test_menus import DATA, Bag, window
from .window import H, W

QUESTS = DATA.parent / "questlog_new_end.png"       # the left of the window, with the menu open


def updated(ground=(80, 140, 55)):
    """A whole window with the left of a live one."""
    left = screens.load(QUESTS)
    frame = np.full((left.shape[0], 2560, 3), ground, np.uint8)
    frame[:, :left.shape[1]] = left
    icons = screens.load(DATA.parent / "update_top_left.png")       # the same moment
    frame[:icons.shape[0], :icons.shape[1]] = icons
    return frame


def test_the_top_left_is_read_as_before():
    frame = updated()
    assert menus.is_open(frame, "questlog")
    assert not any(menus.is_open(frame, tab) for tab in menus.TABS if tab != "questlog")
    levels = nectar.read_nectars(frame)
    assert levels["motivating"] == 50.0 and 86 < levels["satisfying"] < 88


@pytest.mark.parametrize("when,honey", [("day", 431_355_864_236), ("night", 431_356_957_380)])
def test_the_honey_and_pollen_bars_are_read_as_before(when, honey):
    frame = np.zeros((1529, 2560, 3), np.uint8)
    frame[10:70, 960:1600] = screens.load(DATA.parent / f"update_bars_{when}.png")
    found = reads(frame)
    assert found["honey"].result == f"{honey:,}" and found["pollen bar"].result == "0%"


@pytest.mark.parametrize("tab", menus.TABS)
def test_a_red_mark_on_an_open_menus_icon(tab):
    mark = updated()[105:125, 151:171]              # the "!" on the bees' icon, 140 across
    frame = blank_frame(W, H)
    w, h = pictures.size(tab)
    x, y = menus.TABS[tab], menus.TAB_Y
    pictures.draw(frame, tab, x - w // 2, y - h // 2)
    frame[y - 25:y - 5, x + 11:x + 31] = mark
    assert menus.is_open(frame, tab)


# ----------------------------------------------------- a bag that isn't a list
class Grid(Bag):
    """The Grid View: pictures of the items, without their names."""

    def paint(self, frame):
        if self.open:
            pictures.draw(frame, "itemmenu", 10, 108)
            frame[menus.BAG_TOP:, :306] = (212, 221, 218)


def new_bag():
    frame = np.zeros((1529, 2560, 3), np.uint8)
    left = screens.load(DATA.parent / "update_bag.png")
    frame[95:95 + left.shape[0], :left.shape[1]] = left
    return frame


def test_the_new_bag_is_read_as_before():
    frame = new_bag()
    assert reads(frame)["bag"].result == "5 items, of which we know: Gumdrops"
    x, y = menus._grid_view(frame)
    assert abs(x - 47) <= 3 and abs(y - 274) <= 3
    assert menus._grid_view(window("bag_planters", 0, 0)) is None       # it scrolls out of view


def test_a_grid_is_switched_to_the_list(make_game):
    class Switch(Bag):
        grid = True

        def paint(self, frame):
            if not self.grid:
                super().paint(frame)
            elif self.open:
                left = new_bag()[95:290, :306]          # no names, but the words Grid View
                frame[95:290, :306] = left

        def clicked(self, x, y):
            super().clicked(x, y)
            if self.open and abs(x - 47) < 8 and abs(y - 274) < 8:
                self.grid = not self.grid

    bag = Switch(make_game)
    assert menus.find_item(bag.game, "Gumdrops") and not bag.grid


def test_a_bag_we_cant_read_isnt_empty(make_game, caplog):
    grid = Grid(make_game)
    before = grid.game.control.now()
    assert menus.find_item(grid.game, "Gumdrops") is None
    assert menus.bag_unreadable(grid.game)
    assert "Grid View" in caplog.text and grid.game.control.now() - before < 20
    assert (grid.game.debug_dir / "bag_unreadable.png").exists()

    bag = Bag(make_game, item=99)
    assert menus.find_item(bag.game, "Gumdrops", tries=30) is None
    assert not menus.bag_unreadable(bag.game)
    menus.close_menus(bag.game)
    assert not menus.bag_unreadable(bag.game)           # closed, not unreadable


# --------------------------------------------- quests that stay on the screen
def test_pinned_quests_are_no_flowers():
    frame = updated()
    left = slice(0, vision.QUESTS_WIDE)
    rows = vision.pinned_quests(frame)
    assert rows.start < 200 and rows.stop > 1400
    vision.set_view("overview")
    try:
        ground, xs, _ = vision.ground_grid(vision.flatten(frame))[:3]
    finally:
        vision.set_view("tilted")
    assert not (ground[:, xs < 300] > 0).any()          # nor grass: unknown
    assert (ground[:, xs > 400] < 0).any()
    frame[:, left] = (80, 140, 55)
    assert vision.pinned_quests(frame) == slice(0, 0)


def test_a_field_is_no_pinned_quest():
    for name in ("above", "covered", "edge"):
        frame = screens.load(DATA.parent / "beams" / f"{name}.jpg")
        assert vision.pinned_quests(frame) == slice(0, 0)


# --------------------------------------------------------------- the check
def reads(frame):
    return {r.what: r for r in screens.read(frame)}


def test_says_what_it_can_read():
    found = reads(updated())
    assert found["quest log"].ok and found["quest log"].result == "3 quests with 19 bars"
    assert not found["honey"].ok and not found["pollen bar"].ok         # not in this picture
    assert "motivating 50%" in found["buffs"].result
    assert "BAD  honey" in screens.report(list(found.values()))

    frame = window("bag_planters", 0, 0)
    pictures.draw(frame, "itemmenu", 9, 103)
    assert "TackyPlanter" in reads(frame)["bag"].result
    assert "question" in reads(window("question", 1050, 654))


def test_looks_at_the_live_game_and_leaves_it_as_it_was(make_game):
    class Game(Grid):
        def paint(self, frame):
            super().paint(frame)
            draw_backpack(frame, 40)

    game = Game(make_game)
    found = {r.what: r for r in screens.look(game.game)}
    assert found["pollen bar"].result == "40%"
    assert not found["bag"].ok and "Grid View" in found["bag"].result
    assert found["quest log"].result == "it didn't open"
    game.frame()
    assert not game.open
    assert (game.game.debug_dir / "screens_itemmenu.png").exists()
