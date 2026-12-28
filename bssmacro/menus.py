"""Clicking through the game's own windows: menus, the bag, questions, talks.

Ported from Natro Macro (GPL-3.0). Places are in pixels of the Roblox window
at 100% display scale, from its left, middle or a share of its height, which is
how Roblox lays these windows out.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

import numpy as np

from .core import bag, pictures, vision

if TYPE_CHECKING:
    from .game import Game

log = logging.getLogger(__name__)

TOP = 21        # the game's own top edge, under Roblox's bar (Natro's GetYOffset; live)
TABS = {"itemmenu": 30, "questlog": 85, "beemenu": 140, "badgelist": 195,
        "settingsmenu": 250, "shopmenu": 305}       # across, in pixels
TAB_Y = 130                                         # their middle, live at 2560x1529
TAB_REGION = (0, 72, 350, 200)
MENU_CLICKS = 4                 # on an icon until we give up
BAG_TOP = TOP + 150
BAG_BOTTOM = 80                 # the bag ends this far above the window's bottom (live)
BAG_X, BAG_GRAB_Y = 30, 24      # where to take hold of an item, from its row's top
CLICK = 100                     # pixels the bag moves per click of the wheel (live)


def click(game: "Game", x: float, y: float, settle: float = 0.15, times: int = 1,
          gap: float = 0.03) -> None:
    """Point at a spot in the window, let the game notice, and click."""
    r = game.screen.rect
    game.inp.move_mouse(r.left + int(x), r.top + int(y))
    game.control.sleep(settle)
    for i in range(times):
        if i:
            game.control.sleep(gap)
        game.inp.click()


# ---------------------------------------------------------------- E prompts
def prompt_shows(frame: np.ndarray) -> bool:
    """Whether the game offers to press E (the light E key at the top). A stop on
    cooldown, or one we can't use, has a box without it. Below the honey and
    pollen bars: with a white cloud behind them they have the E's colour (live)."""
    w = frame.shape[1]
    return pictures.find(frame, "e_button", 2, (w // 2 - 200, TOP + 36, w // 2, 177)) is not None


def prompt_note(frame: np.ndarray) -> str | None:
    """Why the box at the top has no E: "full" (ten passes), "none" (no pass left)
    or "cooldown"."""
    w = frame.shape[1]
    for note in ("full", "cooldown", "none"):
        if pictures.find(frame, f"pass{note}", 2,
                         (w // 2 - 200, TOP + 36, w // 2 + 200, 177)):
            return note
    return None


def prompt_refuses(frame: np.ndarray) -> bool:
    """Whether the box at the top is the red one: we're there, but can't use it now.
    It's see-through; live over grey, sky and gold it is at least this red."""
    middle = frame.shape[1] // 2
    box = frame[64:119, middle - 174:middle + 174, :3].astype(np.int16)
    if not box.size:
        return False
    r, g, b = box[..., 0], box[..., 1], box[..., 2]
    red = (r > 120) & (r - g > 70) & (r - b > 60)
    white = box.min(axis=-1) > 215          # its words
    return red.mean() > 0.6 and 0.03 < white.mean() < 0.35


TIME_LEFT = re.compile(r"(?:(\d{1,2})\s*[:.]\s*)?(\d{1,2})\s*[:.]\s*(\d\d)(?!\d)")


def says_full(text: str) -> bool:
    """"You Already Have 10 or More Ant Passes" (live; red like a cooldown)."""
    text = text.lower()
    return "already have" in text or "or more" in text


def says_no_pass(frame: np.ndarray, text: str) -> bool:
    """Whether the Ant Challenge asks for a pass that we don't have. Natro's picture of
    that ("passnone") has never matched here, and so no pass was ever bought (live, Dec
    28). So also by its words, or by its red box, if that isn't the dispenser's."""
    words = text.lower()
    if "dispenser" in words or says_wait(text) or says_full(text):
        return False
    return prompt_note(frame) == "none" or "need" in words or bool(prompt_refuses(frame))


def says_wait(text: str) -> bool:
    """"Use the Wealth Clock (59:59)" (live), or the word itself."""
    return "cooldown" in text.lower() or time_left(text) is not None


def time_left(text: str) -> int | None:
    """The seconds in "(59:59)" or "(1:59:49)", None if there's no such time."""
    found = TIME_LEFT.search(text)
    if not found:
        return None
    hours, minutes, seconds = (int(part or 0) for part in found.groups())
    if minutes > 59 and hours or seconds > 59:
        return None
    return 3600 * hours + 60 * minutes + seconds


# ------------------------------------------------------------- menus and bag
def is_open(frame: np.ndarray, tab: str) -> bool:
    """Whether a menu is open: its icon is white then. A red "!" may cover the
    icon's upper right (live, Dec 25)."""
    return pictures.find(frame, tab, 2, TAB_REGION, badge=True) is not None


def open_menu(game: "Game", tab: str | None = None) -> bool:
    """Open one of the menus at the top left; with no ``tab``, close them all."""
    for other in TABS:
        if other != tab and not _set_menu(game, other, False):
            log.warning("The %s didn't close.", other)
    if tab is None or _set_menu(game, tab, True):
        return True
    log.warning("The %s didn't open.", tab)
    return False


def _set_menu(game: "Game", tab: str, wanted: bool) -> bool:
    """Click a menu's icon until it's open, or shut. The same click does both, so a slow
    game gets a moment before the next one, and there are only a few."""
    for _ in range(MENU_CLICKS):
        if is_open(game.grab(), tab) == wanted:
            return True
        click(game, TABS[tab], TAB_Y)
        game.park_mouse()
        for _ in range(4):
            game.control.sleep(0.5)
            if is_open(game.grab(), tab) == wanted:
                return True
    return False


def close_menus(game: "Game") -> None:
    open_menu(game, None)


def bag_unreadable(game: "Game") -> bool:
    """Whether the bag is open and shows no item we could read the name of, for 2 s.
    Then nobody can say what isn't in it. Since the game's update of Dec 25 it
    has a Grid View, which is no list of names."""
    for _ in range(40):
        frame = game.grab()
        if not is_open(frame, "itemmenu") or bag.rows(frame, BAG_TOP):
            return False
        game.control.sleep(0.05)
    return True


def _grid_view(frame: np.ndarray) -> tuple[int, int] | None:
    """Where the box is that switches the bag between a list and a grid. It's
    left of its words, above the first item (live, Dec 25)."""
    at = pictures.alike(frame, "grid_view", (0, BAG_TOP, 320, BAG_TOP + 160))
    return at and (at[0] - 17, at[1] + 6)


def show_list(game: "Game") -> bool:
    """Switch an open bag that shows no names from the grid back to the list."""
    r = game.screen.rect
    game.inp.move_mouse(r.left + BAG_X, r.top + BAG_TOP + 50)
    for _ in range(100):
        game.inp.scroll(1)
        game.control.sleep(0.05)
    game.park_mouse()
    game.control.sleep(0.5)
    box = _grid_view(game.grab())
    if box is None:
        return False
    log.info("The bag shows no names; switching its Grid View off.")
    click(game, *box)
    game.park_mouse()
    game.control.sleep(0.5)
    return not bag_unreadable(game)


def _in_view(game: "Game", name: str) -> tuple[int, int] | None:
    """Where to grab an item, if it shows. The red rim when we're hurt hides the
    rows, so give it 2 s."""
    for _ in range(40):
        frame = game.grab()
        if bag.rows(frame, BAG_TOP):
            y = bag.find(frame, name, BAG_TOP)
            return None if y is None else (BAG_X, y + BAG_GRAB_Y)
        game.control.sleep(0.05)
    return None


def find_item(game: "Game", name: str, direction: str = "down", prescroll: int = 0,
              tries: int = 70) -> tuple[int, int] | None:
    """Open the bag and scroll until an item shows. Where to grab it, or None.

    ``prescroll`` scrolls that far first, for something likely near where the
    bag was left; then it goes to the other end and through the whole bag, up to
    ``tries`` clicks of the wheel, half of what shows at a time. Names are
    Natro's: "Gumdrops", "PaperPlanter", "ThePlanterOfPlenty". None can also
    mean :func:`bag_unreadable`. A bag shown as a grid is switched to the list.
    """
    if not open_menu(game, "itemmenu"):
        return None
    way = -1 if direction == "down" else 1
    r = game.screen.rect
    step = max(1, (r.height - BAG_BOTTOM - BAG_TOP) // 2 // CLICK)
    gone, turned, switched = 0, False, False
    while gone < tries:
        at = _in_view(game, name)
        if at:
            return at
        if bag_unreadable(game):
            if not switched and show_list(game):
                switched = True
                continue
            log.warning("Can't read the bag. If it shows a grid of pictures, switch off Grid "
                        "View at its top to get the list back.")
            game._save_debug_frame(game.grab(), "bag_unreadable")
            return None
        game.inp.move_mouse(r.left + BAG_X, r.top + BAG_TOP + 50)
        if gone >= prescroll and not turned:
            turned, clicks = True, [-way] * 100
        else:
            clicks = [way] * (step if turned else min(step, prescroll - gone))
            gone += len(clicks)
        for click_ in clicks:
            game.inp.scroll(click_)
            game.control.sleep(0.05)
        game.control.sleep(0.5)
    log.info("No %s in the bag.", name)
    return None


def drag_item(game: "Game", name: str, down: float = 0.5) -> bool:
    """Drag an item that is in view onto the middle of the window, which uses it.
    ``down`` is how far down the window to let go, as a share of its height."""
    at = _in_view(game, name)
    if at is None:
        return False
    r = game.screen.rect
    to = r.width // 2, int(r.height * down)
    game.inp.mouse_up()
    game.inp.move_mouse(r.left + at[0], r.top + at[1])
    game.control.sleep(0.05)
    game.inp.mouse_down()
    try:
        steps = 10
        for i in range(1, steps + 1):
            game.control.sleep(0.02)
            game.inp.move_mouse(r.left + at[0] + (to[0] - at[0]) * i // steps,
                                r.top + at[1] + (to[1] - at[1]) * i // steps)
        game.control.sleep(0.05)
    finally:
        game.inp.mouse_up()
    game.control.sleep(0.2)
    return True


def drag_until_asked(game: "Game", name: str, tries: int = 10) -> bool:
    """Drag an item again until the game asks Yes or No, or it's gone from the bag."""
    dragged = False
    for _ in range(tries):
        if question(game.grab(), "yes") or not drag_item(game, name):
            break
        dragged = True
    return dragged or question(game.grab(), "yes") is not None


# The window that asks how many to feed, since the update of Dec 25 (andrew's screen,
# feed_2127): Feed with the number right of it, under those Cancel and "All (1709)".
FEED, CANCEL, NUMBER = (27, 119, 43), (201, 39, 28), (34, 87, 168)     # their colours
FEED_SIZE = 124, 51             # of Feed and Cancel
CANCEL_UNDER = 63               # rows from Feed to Cancel
NUMBER_AT = 132, 2, 396, 50     # the number's box from Feed's corner


def _painted(frame: np.ndarray, colour: tuple[int, int, int]) -> np.ndarray:
    return (np.abs(frame[..., :3].astype(np.int16) - colour) <= 14).all(axis=-1)


def _runs(on: np.ndarray, size: int) -> list[int]:
    """Where stretches of about this size start."""
    edges = np.flatnonzero(np.diff(np.r_[False, on, False].astype(np.int8)))
    return [int(a) for a, b in zip(edges[::2], edges[1::2]) if abs(b - a - size) <= 6]


def feed_window(frame: np.ndarray) -> tuple[int, int] | None:
    """The corner of the Feed button if the game asks how many to feed. Goes by the
    three coloured blocks: the letters changed with the update, so Natro's picture of
    "Feed" fits no more, and nothing was ever fed (live, Dec 26)."""
    h, w = frame.shape[:2]
    x0, y0 = max(0, 54 * w // 100 - 350), max(0, 45 * h // 100 - 200)
    area = frame[y0:y0 + 400, x0:x0 + 700]
    red = _painted(area, CANCEL)
    wide, high = FEED_SIZE
    for x in _runs(red.sum(axis=0) > high // 2, wide):
        for y in _runs(red[:, x:x + wide].mean(axis=1) > 0.4, high):
            top = y - CANCEL_UNDER
            if top < 0:
                continue
            left, up, right, down = NUMBER_AT
            number = area[top + up:top + down, x + left:x + right]
            if _painted(area[top:top + high, x:x + wide], FEED).mean() > 0.6 \
                    and number.size and _painted(number, NUMBER).mean() > 0.6:
                return x + x0, top + y0
    return None


def _is_one(ink: np.ndarray) -> bool:
    """Whether it's a "1" and nothing else, by its shape: a stem of 2 to 4 columns with
    a flag to the left of its top, which the text cursor doesn't have."""
    ys, xs = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    if not xs.size:
        return False
    ink = ink[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]
    h, w = ink.shape
    stem = ink.mean(axis=0) > 0.9
    return bool(18 <= h <= 32 and 5 <= w <= 11 and 2 <= stem.sum() <= 4 and stem[-1]
                and ink[:h // 3, ~stem].any(axis=0).all() and not ink[h // 3:, ~stem].any())


def feed_number(frame: np.ndarray, at: tuple[int, int]) -> tuple[np.ndarray, bool]:
    """ "Feed: 30" as dark words on white, the number close behind its word, and
    whether that is a lone "1", which Windows doesn't see."""
    crop = frame[at[1] + 4:at[1] + 47, at[0] + 8:at[0] + NUMBER_AT[2] - 4, :3].min(axis=-1)
    grey = 255 - np.clip((crop.astype(np.int32) - 60) * 255 // 160, 0, 255).astype(np.uint8)
    gap = np.full((grey.shape[0], 10), 255, np.uint8)
    line, right = [gap], grey[:, NUMBER_AT[0]:]
    for part in grey[:, :FEED_SIZE[0] - 16], right:
        ink = np.flatnonzero((part < 128).any(axis=0))
        if ink.size:
            line += [part[:, max(0, ink[0] - 1):ink[-1] + 2], gap]
    return np.repeat(np.hstack(line)[..., None], 3, axis=-1), _is_one(right < 100)


def says_number(text: str) -> int | None:
    """The number in "Feed: 30", if that's all it says. Windows reads "10" as "IO"."""
    said = re.sub(r"(?i)^\W*feed\W*", "", text or "").split()
    if len(said) != 1 or not re.fullmatch(r"[\dOolI]+", said[0]):
        return None
    return int(re.sub("[lI]", "1", re.sub("[Oo]", "0", said[0])))


def read_number(game: "Game", frame: np.ndarray, at: tuple[int, int]) -> tuple[int | None, str]:
    """How many the window says to feed, None if in doubt, and what was read."""
    picture, one = feed_number(frame, at)
    if one:
        return 1, "1"
    says = game.read_text(picture)
    return says_number(says), " ".join(says.split())


def cancel_feeding(game: "Game", tries: int = 3) -> bool:
    """Close the window that asks how many to feed by its Cancel, if it's open.
    False if it won't close."""
    for _ in range(tries):
        at = feed_window(game.grab())
        if at is None:
            return True
        click(game, at[0] + FEED_SIZE[0] // 2, at[1] + CANCEL_UNDER + FEED_SIZE[1] // 2)
        game.park_mouse()
        game.control.sleep(0.5)
    if feed_window(game.grab()) is None:
        return True
    log.warning("The window to feed the bees won't close.")
    return False


def _type_number(game: "Game", at: tuple[int, int], many: int) -> bool:
    """Put this number in the window, and make sure it's there."""
    left, up, right, down = (at[i % 2] + n for i, n in enumerate(NUMBER_AT))
    before = game.grab()[up:down, left:right].copy()
    click(game, right - 40, (up + down) // 2)       # behind the number, to wipe it
    game.park_mouse()
    for _ in range(6):
        game.inp.press("backspace")
    # Digits typed anywhere else use what's in the hotbar.
    for _ in range(10):
        game.control.sleep(0.1)
        now = game.grab()[up:down, left:right]
        if (np.abs(now[..., :3].astype(np.int16) - before[..., :3]) > 60).any(axis=-1).sum() >= 8:
            break
    else:
        log.warning("Can't type how many to feed.")
        return False
    for digit in str(many):
        game.inp.press(digit)
    says = ""
    for _ in range(5):              # the text cursor blinks beside it
        game.control.sleep(0.3)
        number, says = read_number(game, game.grab(), at)
        if number == many:
            return True
    log.warning("The window to feed the bees says '%s', not %d.", says, many)
    return False


def feed(game: "Game", name: str, many: int) -> bool:
    """Feed so many of a fruit to the bee in the middle of the window, standing
    in front of our hive (nm_Feed). Not Natro's: only if the window says that number,
    since what's fed is gone."""
    if find_item(game, name) is None:
        return False
    at = None
    for attempt in range(10):
        at = feed_window(game.grab())
        if at or not drag_item(game, name, 0.41 - 10 * attempt / game.screen.rect.height):
            break
        game.control.sleep(0.5)
    for _ in range(20):
        at = at or feed_window(game.grab())
        if at:
            break
        game.control.sleep(0.1)
    if at is None:
        log.warning("No window to feed the bees %s showed.", name)
        game._save_debug_frame(game.grab(), "feed")
        return False
    if not (_type_number(game, at, many) or _type_number(game, at, many)):
        log.warning("Feeding no %s.", name)
        game._save_debug_frame(game.grab(), "feed")
        cancel_feeding(game)
        return False
    click(game, at[0] + FEED_SIZE[0] // 2, at[1] + FEED_SIZE[1] // 2)
    game.park_mouse()
    game.control.sleep(0.5)
    if feed_window(game.grab()):
        log.warning("Pressed Feed, but its window is still there.")
        game._save_debug_frame(game.grab(), "feed")
        cancel_feeding(game)
        return False
    return True


# ----------------------------------------------------------- questions, talks
def question(frame: np.ndarray, answer: str = "yes") -> tuple[int, int] | None:
    """Where the "yes" or "no" button of a question in mid-screen is."""
    h, w = frame.shape[:2]
    x, y = w // 2 - 250, h // 2 - 52
    at = pictures.alike(frame, answer, (x, y, x + 500, y + 150))
    if at is None:
        return None
    pw, ph = pictures.size(answer)
    # The button left of its word is one even colour; white flowers aren't.
    button = frame[at[1]:at[1] + ph, max(0, at[0] - 22):max(0, at[0] - 6), :3]
    if not button.size or button.std(axis=(0, 1)).max() > 6 or button.min() > 200:
        return None
    return at[0] + pw // 2, at[1] + ph // 2


def _answer(game: "Game", answer: str, seconds: float) -> bool:
    end = game.control.now() + seconds
    while True:
        at = question(game.grab(), answer)
        if at:
            click(game, *at)
            game.control.sleep(0.1)
            game.park_mouse()
            return True
        if game.control.now() >= end:
            return False
        game.control.sleep(0.05)


def press_yes(game: "Game", seconds: float = 1.0) -> bool:
    """Answer Yes if a question shows within ``seconds``; False if none did."""
    return _answer(game, "yes", seconds)


def press_no(game: "Game", seconds: float = 1.0) -> bool:
    return _answer(game, "no", seconds)


def yes_to_all(game: "Game", seconds: float = 4.0, most: int = 4) -> int:
    """Answer Yes until no question is left. How many there were; more than
    ``most`` isn't normal, so then it stops with the question still up."""
    count = 0
    while count < most and press_yes(game, seconds if not count else 0.5):
        count += 1
        game.control.sleep(0.25)
    return count


def talk(game: "Game", most: int = 300) -> int:
    """Click through a conversation to its end. How many clicks it took."""
    clicks = 0
    while clicks < most:
        frame = game.grab()
        h, w = frame.shape[:2]
        at = pictures.find(frame, "dialog", 10, (w // 2 - 50, 2 * h // 3, w // 2 + 50, h),
                           order=3)
        if at is None:
            break
        click(game, w // 2, at[1] - 15, settle=0.03)
        clicks += 1
        game.control.sleep(0.15)
    if clicks:
        game.park_mouse()
    return clicks


def way_out(frame: np.ndarray) -> tuple[int, int] | None:
    """The middle of what closes a machine's window or a bee's info card, if one
    is open: its X, or the wind shrine's Cancel."""
    h, w = frame.shape[:2]
    x, y = int(0.515 * w), int(0.535 * h)
    at = pictures.alike(frame, "CancelCraft", (x + 10, y + 85, x + 150, y + 170))
    if at:
        return at[0] + 31, at[1] + 14
    for middle, top in ((0.48, 220), (0.40, 178)):      # the machines', the stickers'
        x, y = w // 2 - 275, int(middle * h) - top
        at = pictures.alike(frame, "CloseGUI", (x - 15, y - 15, x + 85, y + 85))
        if at:
            return at[0] + 12, at[1] + 15
    return vision.info_card(frame)


def close_card(game: "Game") -> None:
    """Close a bee's info card, which a click that lands on a bee opens. Only its
    X is clicked: the rest of the card can change the bee."""
    at = vision.info_card(game.grab())
    if at:
        log.info("A bee's window was open; closing it.")
        game.click_in_window(*at)
        game.control.sleep(0.3)


def close_windows(game: "Game", tries: int = 4) -> bool:
    """Leave no conversation, question, machine window or menu open, as Natro
    makes sure of before a reset. False if one won't close."""
    talk(game)
    if press_no(game, 0):
        game.control.sleep(0.3)
    cancel_feeding(game)
    out = way_out(game.grab())
    while out and tries:
        click(game, *out)
        game.park_mouse()
        game.control.sleep(0.5)
        talk(game)          # the wind shrine may have a last word
        out, tries = way_out(game.grab()), tries - 1
    if out:
        log.warning("A window won't close.")
    game.close_reward_popup()
    close_menus(game)
    game.park_mouse()
    return out is None


def read_prompt(game: "Game") -> str:
    """The words of the box at the top, for the log."""
    frame = game.grab()
    h, w = frame.shape[:2]
    return " ".join(game.read_text(frame[:max(1, int(h * 0.10)),
                                         int(w * 0.30):int(w * 0.70)]).split())
