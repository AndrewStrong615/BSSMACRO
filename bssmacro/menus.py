"""Clicking through the game's own windows: menus, the bag, questions, talks.

Ported from Natro Macro (GPL-3.0). Places are in pixels of the Roblox window
at 100% display scale, from its left, middle or a share of its height, which is
how Roblox lays these windows out.
"""

from __future__ import annotations

import logging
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
BAG_TOP = TOP + 150
BAG_BOTTOM = 80                 # the bag ends this far above the window's bottom (live)
BAG_X, BAG_GRAB_Y = 30, 24      # where to take hold of an item, from its row's top
CLICK = 100                     # pixels the bag moves per click of the wheel (live)
TEXT_VARIATION = 6              # some white pixels come out a shade darker (live)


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


# ------------------------------------------------------------- menus and bag
def _tab_open(frame: np.ndarray, tab: str) -> bool:
    return pictures.find(frame, tab, 2, TAB_REGION) is not None


def open_menu(game: "Game", tab: str | None = None) -> bool:
    """Open one of the menus at the top left; with no ``tab``, close them all."""
    for other in TABS:
        if other != tab:
            for _ in range(10):
                if not _tab_open(game.grab(), other):
                    break
                click(game, TABS[other], TAB_Y)
                game.park_mouse()
                game.control.sleep(0.5)
    if tab is None:
        return True
    for _ in range(10):
        if _tab_open(game.grab(), tab):
            return True
        click(game, TABS[tab], TAB_Y)
        game.park_mouse()
        game.control.sleep(0.5)
    log.warning("The %s didn't open.", tab)
    return False


def close_menus(game: "Game") -> None:
    open_menu(game, None)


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
    Natro's: "Gumdrops", "PaperPlanter", "ThePlanterOfPlenty".
    """
    if not open_menu(game, "itemmenu"):
        return None
    way = -1 if direction == "down" else 1
    r = game.screen.rect
    step = max(1, (r.height - BAG_BOTTOM - BAG_TOP) // 2 // CLICK)
    gone, turned = 0, False
    while gone < tries:
        at = _in_view(game, name)
        if at:
            return at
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


def drag_item(game: "Game", name: str) -> bool:
    """Drag an item that is in view onto the middle of the window, which uses it."""
    at = _in_view(game, name)
    if at is None:
        return False
    r = game.screen.rect
    to = r.width // 2, r.height // 2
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


# ----------------------------------------------------------- questions, talks
def question(frame: np.ndarray, answer: str = "yes") -> tuple[int, int] | None:
    """Where the "yes" or "no" button of a question in mid-screen is."""
    h, w = frame.shape[:2]
    x, y = w // 2 - 250, h // 2 - 52
    at = pictures.find(frame, answer, TEXT_VARIATION, (x, y, x + 500, y + 150),
                       order=2 if answer == "yes" else 3)
    if at is None:
        return None
    pw, ph = pictures.size(answer)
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


def close_windows(game: "Game") -> None:
    """Leave no conversation, question, machine window or menu open, as Natro
    makes sure of before a reset."""
    talk(game)
    if press_no(game, 0):
        game.control.sleep(0.3)
    for middle, top in ((0.48, 220), (0.40, 178)):      # the machines', the stickers'
        frame = game.grab()
        h, w = frame.shape[:2]
        x, y = w // 2 - 275, int(middle * h) - top
        at = pictures.find(frame, "CloseGUI", 5, (x, y, x + 70, y + 70))
        if at:
            click(game, at[0] + 12, at[1] + 15)
            game.control.sleep(0.3)
    game.close_reward_popup()
    close_menus(game)
    game.park_mouse()


def read_prompt(game: "Game") -> str:
    """The words of the box at the top, for the log."""
    frame = game.grab()
    if not vision.prompt_box_visible(frame):
        return ""
    h, w = frame.shape[:2]
    return " ".join(game.read_text(frame[:max(1, int(h * 0.10)),
                                         int(w * 0.30):int(w * 0.70)]).split())
