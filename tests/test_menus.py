"""Finding the game's buttons and clicking through its windows."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from bssmacro import menus
from bssmacro.core import pictures

from .conftest import blank_frame

DATA = Path(__file__).parent / "data" / "prompts"
W, H = 1280, 720


def live(name):
    return np.array(Image.open(DATA / f"{name}.png").convert("RGB"))


class Window:
    """A pretend game window: ``paint`` draws it, ``clicked`` hears the clicks."""

    def __init__(self, make_game):
        self.seen = 0
        self.game = make_game(frame_fn=self.frame)
        self.game.stats.counters.clear()

    def handle(self):
        """Pass on what was clicked, dragged and scrolled since the last look."""
        at = down = None
        events = self.game.inp.events
        for i, e in enumerate(events):
            if e[0] == "move":
                at = e[1:]
            if i < self.seen:
                down = at if e == ("mouse", True) else down
                continue
            if e == ("mouse", True):
                down = at
            elif e == ("mouse", False) and down:
                if abs(down[0] - at[0]) + abs(down[1] - at[1]) > 5:
                    self.dragged(down, at)
                else:
                    self.clicked(*at)
                down = None
            elif e[0] == "scroll":
                self.scrolled(e[1])
            elif e[0] == "key" and e[2]:
                self.pressed(e[1])
        self.seen = len(events)

    def frame(self):
        self.handle()
        frame = blank_frame(W, H)
        self.paint(frame)
        return frame

    def paint(self, frame): ...
    def clicked(self, x, y): ...
    def dragged(self, start, end): ...
    def scrolled(self, clicks): ...
    def pressed(self, key): ...


# ---------------------------------------------------------------- pictures
def test_finds_a_picture_within_its_variation():
    frame = blank_frame(W, H)
    pictures.draw(frame, "yes", 600, 400)
    pictures.draw(frame, "yes", 640, 300)
    assert pictures.find(frame, "yes") == (640, 300)
    assert pictures.find(frame, "yes", order=2) == (600, 400)       # from the bottom
    assert pictures.find(frame, "yes", order=5) == (600, 400)       # from the left
    assert pictures.find(frame, "yes", region=(0, 0, 660, 320)) is None    # not all of it fits
    frame[400:415, 600:629] = np.clip(frame[400:415, 600:629].astype(int) - 5, 0, 255)
    assert pictures.find_all(frame, "yes", 4) == [(640, 300)]
    assert len(pictures.find_all(frame, "yes", 5)) == 2


def test_every_picture_loads_and_finds_itself():
    for path in pictures.PICTURE_DIR.glob("*.png"):
        frame = blank_frame(500, 100)
        pictures.draw(frame, path.stem, 40, 20)
        assert (40, 20) in pictures.find_all(frame, path.stem), path.stem


def test_e_prompts_on_live_pictures():
    assert menus.prompt_shows(live("harvest_planter"))
    assert not menus.prompt_shows(live("empty_bag"))        # an orange box: nothing to press


# ------------------------------------------------------------------- menus
class Bag(Window):
    """A bag of ``rows`` items, one of them the one we look for."""

    def __init__(self, make_game, rows=30, item=20, asks=False):
        self.open, self.rows, self.item, self.asks = False, rows, item, asks
        self.top, self.used, self.asking = 0, 0, False
        super().__init__(make_game)

    def paint(self, frame):
        if self.asking:
            pictures.draw(frame, "yes", W // 2 - 60, H // 2 + 20)
        if not self.open:
            return
        pictures.draw(frame, "itemmenu", 10, 108)
        for i in range(7):
            y = menus.BAG_TOP + i * 80 - self.top % 80
            row = self.top // 80 + i
            if row >= self.rows or y + 80 > H or y < menus.BAG_TOP:
                continue
            pictures.draw(frame, "item", 0, y + 60)
            if row == self.item:
                pictures.draw(frame, "bag_Gumdrops", 60, y + 4)

    def clicked(self, x, y):
        if y < 200 and abs(x - menus.TABS["itemmenu"]) < 25:
            self.open = not self.open

    def scrolled(self, clicks):
        self.top = max(0, min(self.rows * 80 - 400, self.top - clicks * 60))

    def dragged(self, start, end):
        row = (start[1] - menus.BAG_TOP + self.top) // 80
        if row == self.item and end == (W // 2, H // 2):
            self.used += 1
            self.asking = self.asks and self.used >= 2


def test_finds_an_item_far_down_the_bag_and_drags_it_out(make_game):
    bag = Bag(make_game)
    assert menus.find_item(bag.game, "Gumdrops")
    assert menus.drag_item(bag.game, "Gumdrops")
    menus.close_menus(bag.game)
    assert bag.used == 1 and not bag.open
    assert not bag.game.inp.mouse_held


def test_an_item_we_dont_have(make_game):
    bag = Bag(make_game, item=99)
    assert menus.find_item(bag.game, "Gumdrops", tries=30) is None


def test_drags_until_the_game_asks(make_game):
    bag = Bag(make_game, asks=True)
    assert menus.find_item(bag.game, "Gumdrops", direction="up", prescroll=4)
    assert menus.drag_until_asked(bag.game, "Gumdrops")
    assert bag.used == 2


class Asks(Window):
    def __init__(self, make_game, questions):
        self.left, self.answers = questions, []
        super().__init__(make_game)

    def paint(self, frame):
        if self.left:
            pictures.draw(frame, "yes", W // 2 - 100, H // 2 + 30)
            pictures.draw(frame, "no", W // 2 + 70, H // 2 + 30)

    def clicked(self, x, y):
        if self.left and abs(y - H // 2 - 37) < 12:
            self.answers.append("yes" if x < W // 2 else "no")
            self.left -= 1


def test_answers_questions(make_game):
    asks = Asks(make_game, 2)
    assert menus.press_no(asks.game) and menus.press_yes(asks.game)
    asks.frame()
    assert asks.answers == ["no", "yes"]
    assert not menus.press_yes(asks.game, 0.2)


def test_a_question_that_keeps_coming_back_is_left(make_game):
    asks = Asks(make_game, 50)
    assert menus.yes_to_all(asks.game, most=4) == 4


class Bear(Window):
    def __init__(self, make_game, lines=5):
        self.lines = lines
        super().__init__(make_game)

    def paint(self, frame):
        if self.lines:
            pictures.draw(frame, "dialog", W // 2 - 10, 600)

    def clicked(self, x, y):
        if self.lines and abs(x - W // 2) < 100 and 540 < y < 610:
            self.lines -= 1


@pytest.mark.parametrize("lines", [0, 1, 7])
def test_talks_to_the_end(make_game, lines):
    bear = Bear(make_game, lines)
    assert menus.talk(bear.game) == lines
    assert bear.lines == 0
