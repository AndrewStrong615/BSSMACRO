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
from .questdata import digits

if TYPE_CHECKING:
    from .game import Game

log = logging.getLogger(__name__)

TOP = 21        # the game's own top edge, under Roblox's bar (Natro's GetYOffset; live)
TABS = {"itemmenu": 30, "questlog": 85, "beemenu": 140, "badgelist": 195,
        "settingsmenu": 250, "shopmenu": 305}       # across, in pixels
TAB_Y = 130                                         # their middle, live at 2560x1529
TAB_REGION = (0, 72, 350, 200)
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
        if other != tab:
            for _ in range(10):
                if not is_open(game.grab(), other):
                    break
                click(game, TABS[other], TAB_Y)
                game.park_mouse()
                game.control.sleep(0.5)
    if tab is None:
        return True
    for _ in range(10):
        if is_open(game.grab(), tab):
            return True
        click(game, TABS[tab], TAB_Y)
        game.park_mouse()
        game.control.sleep(0.5)
    log.warning("The %s didn't open.", tab)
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


def _feed_button(frame: np.ndarray) -> tuple[int, int] | None:
    h, w = frame.shape[:2]
    x, y = 54 * w // 100 - 300, TOP + 46 * h // 100 - 59
    return pictures.alike(frame, "feed", (x, y, x + 250, y + 100))


def cancel_feeding(game: "Game", tries: int = 3) -> bool:
    """Close the window that asks how many to feed, by its Cancel, 64 under Feed
    (nm_Feed), if it's open. Never by Feed. False if it won't close."""
    for _ in range(tries):
        at = _feed_button(game.grab())
        if at is None:
            return True
        w, h = pictures.size("feed")
        click(game, at[0] + w // 2, at[1] + h // 2 + 64)
        game.park_mouse()
        game.control.sleep(0.5)
    if _feed_button(game.grab()) is None:
        return True
    log.warning("The window to feed the bees won't close.")
    return False


def feed(game: "Game", name: str, many: int) -> bool:
    """Feed so many of a fruit to the bee in the middle of the window, standing
    in front of our hive (nm_Feed). Not Natro's: only if the window says that number,
    since what's fed is gone."""
    if find_item(game, name) is None:
        return False
    at = None
    for attempt in range(10):
        at = _feed_button(game.grab())
        if at or not drag_item(game, name, 0.41 - 10 * attempt / game.screen.rect.height):
            break
        game.control.sleep(0.5)
    for _ in range(20):
        at = at or _feed_button(game.grab())
        if at:
            break
        game.control.sleep(0.1)
    if at is None:
        log.warning("No window to feed the bees %s showed.", name)
        game._save_debug_frame(game.grab(), "feed")
        return False
    click(game, at[0] + 140, at[1] + 5)         # how many
    game.control.sleep(0.1)
    for digit in str(many):
        game.inp.press(digit)
    game.control.sleep(1.0)
    frame = game.grab()
    says = game.read_text(frame[max(0, at[1] - 15):at[1] + 30, at[0] + 70:at[0] + 230])
    if re.findall(r"\d+", digits(says)) != [str(many)]:
        log.warning("The window to feed the bees says '%s', not %d %s: feeding none.",
                    " ".join(says.split()), many, name)
        game._save_debug_frame(frame, "feed")
        cancel_feeding(game)
        return False
    w, h = pictures.size("feed")
    click(game, at[0] + w // 2, at[1] + h // 2)
    game.control.sleep(0.5)
    game.park_mouse()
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
