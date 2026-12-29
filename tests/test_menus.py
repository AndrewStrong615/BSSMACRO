"""Finding the game's buttons and clicking through its windows."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from bssmacro import menus
from bssmacro.core import bag, pictures

from .conftest import blank_frame
from .window import H, W, Window

DATA = Path(__file__).parent / "data" / "prompts"
PITCH = 90          # from one item in the bag to the next


def live(name):
    return np.array(Image.open(DATA / f"{name}.png").convert("RGB"))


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


def window(name, x, y, w=2560, h=1529):
    """A live crop back in its place in andrew's window."""
    frame, crop = np.zeros((h, w, 3), np.uint8), live(name)
    frame[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
    return frame


@pytest.mark.parametrize("name", ["cooldown_sky", "cooldown_grey", "cooldown_gold"])
def test_a_red_prompt_means_wait(name):
    frame = window(name, 1280 - 450 + 260, 60)
    assert menus.prompt_refuses(frame) and not menus.prompt_shows(frame)


@pytest.mark.parametrize("box,text,no_pass", [
    (True, "", True),                                       # the red box, words unread
    (True, "You need an Ant Pass", True), (False, "You need an Ant Pass", True),
    (True, "Use the Free Ant Pass Dispenser (29:42)", False),
    (True, "Use the Free Ant Pass Dispenser", False),       # its time unread (live, Dec 28)
    (True, "You Already Have 10 or More Ant Passes", False),
    (False, "Honey 3,975,618 Pollen", False)])
def test_knows_that_the_ant_challenge_wants_a_pass(box, text, no_pass):
    frame = window("cooldown_grey", 1280 - 450 + 260, 60)
    assert menus.says_no_pass(frame if box else np.zeros_like(frame), text) == no_pass


def test_only_red_boxes_with_words_refuse():
    for colour in ((68, 124, 197), (190, 40, 30), (255, 255, 255), (0, 0, 0)):
        assert not menus.prompt_refuses(np.full((200, 900, 3), colour, np.uint8))


@pytest.mark.parametrize("text,wait", [
    ("Use the Wealth Clock (59:59)", True), ("Ant Pass Dispenser (1:59:07)", True),
    ("Cooldown", True), ("Use the Wealth Clock", False), ("", False)])
def test_reads_that_a_stop_must_wait(text, wait):
    assert menus.says_wait(text) is wait


@pytest.mark.parametrize("text,seconds", [
    ("Use the Wealth Clock (59:59)", 3599), ("(Cooldown: 12:31)", 751), ("0:07", 7),
    ("Spend 25,000 Honey to Play Memory Match (1:59:49)", 7189), ("(1:75:20)", None),
    ("Spend 25,000 Honey to Play Memory Match", None), ("", None)])
def test_reads_how_long_a_stop_must_wait(text, seconds):
    assert menus.time_left(text) == seconds


def test_a_live_question():
    frame = window("question", 730 + 320, 314 + 340)
    for answer, x in (("yes", 1177), ("no", 1382)):
        at = menus.question(frame, answer)
        assert abs(at[0] - x) <= 3 and abs(at[1] - 817) <= 3
    frame = window("no_question", 730 + 320, 314 + 340)
    assert menus.question(frame, "yes") is menus.question(frame, "no") is None


def test_the_live_sticker_stack_window():
    from bssmacro.tasks.machines import StickerStackTask

    frame = window("sticker_stack", 730 + 260, 314 + 120)
    assert menus.way_out(frame) in ((1036, 477), (1037, 478))
    assert StickerStackTask().boost_seconds(frame) == 30 * 60 + 50
    assert menus.way_out(window("question", 1050, 654)) is None


def test_the_live_wind_shrine_window():
    from bssmacro.constants import SHRINE_ITEMS
    from bssmacro.tasks.machines import ALIKE

    frame = window("wind_shrine_oil", 930 + 165, 464 + 160)
    x, y = menus.way_out(frame)
    assert abs(x - 1396) < 40 and abs(y - 944) < 15         # on Cancel, which is 123 x 50
    region = (1068, 718, 1568, 1018)
    assert [i for i, name in SHRINE_ITEMS.items()
            if pictures.alike(frame, f"shrine_{name}", region, ALIKE)] == ["oil"]


def test_the_live_blender_window():
    from bssmacro.constants import BLENDER_ITEMS
    from bssmacro.tasks.machines import ALIKE

    frame = window("blender_swirled_wax", 930 + 65, 464 + 50)
    assert menus.way_out(frame) is not None
    region = (1005, 513, 1175, 758)
    assert [i for i, name in BLENDER_ITEMS.items()
            if pictures.alike(frame, f"blender_{name}", region, ALIKE)] == ["swirled wax"]


@pytest.mark.parametrize("egg,can", [("silver", True), ("gold", False)])
def test_the_live_sticker_printer_window(make_game, egg, can):
    from bssmacro.core.screen import FakeScreen
    from bssmacro.tasks.machines import StickerPrinterTask

    frame = window(f"printer_{egg}", 730 + 265, 314 + 120)
    assert menus.way_out(frame) is not None
    game = make_game()
    game.screen = FakeScreen(lambda: frame, (2560, 1529))
    assert StickerPrinterTask()._button(game, "stickerprinterConfirm") is can


def test_reads_every_small_digit():
    for n in "0123456789":
        frame = np.full((40, 40, 3), (33, 87, 168), np.uint8)
        pictures.draw(frame, f"digit_{n}", 15, 12)
        assert pictures.digit(frame, 15, 12) == n


def test_buttons_with_letters_are_told_apart():
    """Half a pixel to the side and a little narrower, as the game draws them now."""
    names = ["CloseGUI", "EndCraftR", "EndCraftG", "CancelCraft", "NoItems"]
    for name in names:
        rgb, _ = pictures.load(name)
        frame = np.full((90, 130, 3), rgb[0, 0], np.uint8)
        pictures.draw(frame, name, 20, 20)
        moved = np.array(Image.fromarray(frame).transform(
            (130, 90), Image.Transform.AFFINE, (1.03, 0, 0.4, 0, 1, 0.4), Image.Resampling.BICUBIC))
        assert pictures.find(moved, name, 5) is None
        assert [n for n in names if pictures.alike(moved, n)] == [name]


def test_says_so_when_a_window_wont_close(make_game):
    class Stuck(Window):
        clicks = 0

        def paint(self, frame):
            pictures.draw(frame, "CloseGUI", W // 2 - 255, 4 * H // 10 - 149)

        def clicked(self, x, y):
            self.clicks += 1

    stuck = Stuck(make_game)
    assert menus.close_windows(stuck.game) is False and stuck.clicks >= 3


def test_a_window_left_open_is_closed_when_the_hive_wont_show(make_game):
    """Live, Dec 24: one hid the hive through nineteen resets."""
    class Left(Window):
        open = True

        def paint(self, frame):
            if self.open:
                pictures.draw(frame, "CloseGUI", W // 2 - 255, 4 * H // 10 - 149)

        def clicked(self, x, y):
            self.open = self.open and not (abs(x - W // 2 + 243) < 15 and abs(y - 154) < 15)

    left = Left(make_game)
    left.game.reset_tries = left.game._resets = 2
    left.game.reset_character()
    left.frame()
    assert not left.open


def test_reads_the_names_in_a_live_bag():
    frame = live("bag_planters")
    names = [p.stem.removeprefix("bag_") for p in pictures.PICTURE_DIR.glob("bag_*.png")]
    found = {name: bag.find(frame, name) for name in names}
    assert {n: y for n, y in found.items() if y is not None} == {
        "PaperPlanter": 335, "TicketPlanter": 425, "PlasticPlanter": 515, "RedClayPlanter": 605,
        "BlueClayPlanter": 695, "TackyPlanter": 785, "PesticidePlanter": 875}
    assert len(bag.rows(frame)) == 14       # the one cut off at the top doesn't count


def test_glitter_is_told_from_the_rest_of_the_bag():
    names = [p.stem for p in Path(pictures.__file__).parent.glob("pictures/bag_*.png")]
    found = []
    for name in names:
        frame = blank_frame(W, H)
        frame[300:332, 96:306] = bag.HEAD
        pictures.draw(frame, name, 98, 302)
        if bag.find(frame, "Glitter") is not None:
            found.append(name)
    assert found == ["bag_Glitter"] and len(names) > 12


# ------------------------------------------------------------------- menus
class Bag(Window):
    """A bag of ``rows`` items, one of them the one we look for."""

    NAME = "bag_Gumdrops"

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
        for row in range(self.rows):
            y = menus.BAG_TOP + row * PITCH - self.top
            if y < menus.BAG_TOP or y + 80 > H - menus.BAG_BOTTOM:
                continue
            frame[y:y + 32, 96:306] = bag.HEAD
            pictures.draw(frame, self.NAME if row == self.item else "bag_CandyPlanter",
                          98, y + 2)

    def clicked(self, x, y):
        if y < 200 and abs(x - menus.TABS["itemmenu"]) < 25:
            self.open = not self.open

    def scrolled(self, clicks):
        self.top = max(0, min(self.rows * PITCH - 400, self.top - clicks * menus.CLICK))

    def dragged(self, start, end):
        row = (start[1] - menus.BAG_TOP + self.top) // PITCH
        if row == self.item and end == (W // 2, H // 2):
            self.used += 1
            self.asking = self.asks and self.used >= 2


def test_finds_an_item_far_down_the_bag_and_drags_it_out(make_game):
    window = Bag(make_game)
    assert menus.find_item(window.game, "Gumdrops")
    assert menus.drag_item(window.game, "Gumdrops")
    menus.close_menus(window.game)
    assert window.used == 1 and not window.open
    assert not window.game.inp.mouse_held


def test_an_item_we_dont_have(make_game):
    window = Bag(make_game, item=99)
    assert menus.find_item(window.game, "Gumdrops", tries=30) is None


def test_drags_until_the_game_asks(make_game):
    window = Bag(make_game, asks=True)
    assert menus.find_item(window.game, "Gumdrops", direction="up", prescroll=4)
    assert menus.drag_until_asked(window.game, "Gumdrops")
    assert window.used == 2


class Fruit(Bag):
    """Dropping a fruit on a bee opens the window with Feed and how many: andrew's own
    (Dec 26), which says 1 when it opens."""

    NAME = "bag_Blueberry"
    LOOK = np.array(Image.open(Path(__file__).parent / "data" / "feed_window.png").convert("RGB"))
    AT = 459, 201
    FEED = 459 + 28, 201 + 111

    def __init__(self, make_game, feeds=True, wipes=True, listens=True, **k):
        self.feeds, self.feeding, self.fed, self.number = feeds, False, [], "1"
        self.wipes, self.listens, self.typing, self.stray = wipes, listens, False, ""
        super().__init__(make_game, **k)
        self.game.read_text = lambda image, **_: f"Feed: {self.number}"

    def paint(self, frame):
        super().paint(frame)
        if self.feeding:
            (x, y), (h, w) = self.AT, self.LOOK.shape[:2]
            frame[y:y + h, x:x + w] = self.LOOK
            if self.number != "1":
                x, y = self.FEED
                frame[y + 8:y + 42, x + 140:x + 390] = menus.NUMBER
                for i in range(len(self.number)):
                    frame[y + 14:y + 36, x + 250 + 20 * i:x + 262 + 20 * i] = 255

    def dragged(self, start, end):
        if (start[1] - menus.BAG_TOP + self.top) // PITCH == self.item \
                and abs(end[1] - 0.41 * H) < 20:
            self.used += 1
            self.feeding = self.feeds and self.used >= 2

    def clicked(self, x, y):
        super().clicked(x, y)
        if not self.feeding:
            return
        x, y = x - self.FEED[0], y - self.FEED[1]
        self.typing = self.listens and 132 < x < 396 and 0 < y < 50
        if self.typing and self.wipes:
            self.number = ""
        elif 0 < x < 124 and 0 < y < 51:
            self.fed.append(self.number)
            self.feeding = False
        elif 0 < x < 124 and 63 < y < 114:
            self.feeding = False
        assert not (136 < x < 260 and 60 < y < 116), "All"

    def pressed(self, key):
        if not self.typing:
            self.stray += key
        elif key == "backspace":
            self.number = self.number[:-1]
        else:
            self.number += key


@pytest.mark.parametrize("wipes", [True, False])
def test_feeds_as_many_as_asked(make_game, wipes):
    window = Fruit(make_game, wipes=wipes)
    assert menus.feed(window.game, "Blueberry", 25)
    assert window.used == 2 and window.fed == ["25"] and not window.stray


@pytest.mark.parametrize("says", ["Feed: 125", "", "Feed: 2", "Feed: 25 1"])
def test_feeds_none_unless_the_window_says_that_many(make_game, says):
    """andrew, Dec 26: "only the exact amount"."""
    window = Fruit(make_game)
    window.game.read_text = lambda image, **_: says
    assert not menus.feed(window.game, "Blueberry", 25)
    window.frame()
    assert window.fed == [] and not window.feeding


def test_types_nothing_if_the_window_doesnt_listen(make_game):
    """Digits typed into the game itself use what's in the hotbar."""
    window = Fruit(make_game, listens=False)
    assert not menus.feed(window.game, "Blueberry", 25)
    window.frame()
    assert not set(window.stray) & set("0123456789") and window.fed == [] and not window.feeding


@pytest.mark.parametrize("text,number", [("Feed: 30", 30), ("Feed: 3O", 30), ("Feed: l", 1),
                                         ("Feed: I2", 12), ("Feed:\nII", 11), ("Feed: 30 l", None),
                                         ("Feed: 3x", None), ("Feed:", None)])
def test_the_number_in_the_window(text, number):
    assert menus.says_number(text) == number


def test_the_window_to_feed_in_andrews_window():
    frame = np.zeros((1529, 2560, 3), np.uint8)
    assert menus.feed_window(frame) is None
    frame[566:812, 1146:1600] = Fruit.LOOK
    assert menus.feed_window(frame) == (1174, 677)
    picture, one = menus.feed_number(frame, (1174, 677))
    ink = picture[..., 0] < 100
    assert one                                      # what it says when it opens
    frame[685:720, 1306:1570] = menus.NUMBER
    assert not menus.feed_number(frame, (1174, 677))[1]
    frame[690:714, 1438:1441] = 255                 # the text cursor
    assert not menus.feed_number(frame, (1174, 677))[1]
    assert 0.01 < ink.mean() < 0.25                 # only its words
    frame[740:790, 1174:1297] = 0                   # no Cancel
    assert menus.feed_window(frame) is None


def test_a_window_to_feed_that_nobody_asked_for_is_cancelled(make_game):
    window = Fruit(make_game)
    window.feeding = True
    menus.close_windows(window.game)
    window.frame()
    assert not window.feeding and window.fed == []


def test_no_window_to_feed_is_said(make_game):
    window = Fruit(make_game, feeds=False)
    assert not menus.feed(window.game, "Blueberry", 25) and window.number == "1"
    assert not menus.feed(Fruit(make_game, item=99).game, "Blueberry", 25)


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


def test_a_bees_window_is_closed_by_its_red_x(make_game):
    class Card(Window):
        def __init__(self, make_game):
            self.open, self.clicks = True, []
            super().__init__(make_game)

        def paint(self, frame):
            if self.open:
                frame[228:249, 563:727] = (255, 232, 100)
                frame[228:249, 563:584] = (225, 60, 45)

        def clicked(self, x, y):
            self.clicks.append((x, y))
            self.open = False

    for close in (menus.close_card, menus.close_windows):
        window = Card(make_game)
        close(window.game)
        window.frame()
        close(window.game)          # nothing open: no click
        window.frame()
        assert len(window.clicks) == 1
        assert abs(window.clicks[0][0] - 573) < 4 and abs(window.clicks[0][1] - 238) < 4


@pytest.mark.parametrize("claiming", [False, True])
def test_a_reset_during_a_conversation_is_done_again_after_it(make_game, monkeypatch, claiming):
    """Live, Dec 28: Bucko was still talking, so four resets did nothing, and then it
    looked for a free hive for two minutes with his words still on the screen."""
    bear = Bear(make_game, 3)
    game = bear.game
    at_hive = []

    def press(key, *_a, real=game.inp.press, **_k):
        if key == "enter":
            at_hive[:] = [not bear.lines]
        return real(key, *_a, **_k)
    monkeypatch.setattr(game.inp, "press", press)
    monkeypatch.setattr(game, "face_hive", lambda: at_hive[-1])
    monkeypatch.setattr(game, "_wait_for", lambda *a, **k: at_hive[-1])
    monkeypatch.setattr(game, "ensure_hive", lambda: pytest.fail("we have a hive"))
    game.reset_tries = game._resets = 1
    game._promptless, game._claiming = 3, claiming
    game.reset_character()
    assert bear.lines == 0 and at_hive == [True]
    assert game.inp.pressed_keys().count("enter") == 2
