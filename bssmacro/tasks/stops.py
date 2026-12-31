"""Getting to a stop that isn't a field and pressing its E, as Natro does."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .. import constants, menus
from ..core import priority
from .base import Task

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)

PROMPT_SECONDS = 1.5        # the box slides in


def reachable(game: "Game", route: str) -> bool:
    """Whether there's a way there; some places can only be reached by cannon."""
    by_cannon = (game.cfg.character.move_method == "cannon"
                 or route in constants.ALWAYS_BY_CANNON)
    return game.routes.has(route) or (by_cannon and game.routes.has(f"{route}_cannon"))


def wait_for_prompt(game: "Game", seconds: float = PROMPT_SECONDS) -> bool:
    end = game.control.now() + seconds
    while not menus.prompt_shows(game.grab()):
        if game.control.now() >= end:
            return False
        game.control.sleep(0.1)
    return True


def arrive(game: "Game", route: str, what: str, tries: int = 2, always_open: bool = False) -> str:
    """Go to a stop, with a second try if its E isn't there.

    "ready" when E can be pressed. "cooldown", "full" (ten passes) or "none"
    (no pass left) when we're there but it can't. "missed" when we aren't.
    ``always_open``: someone who has no cooldown, so a red box means we aren't where we should be. Live, Dec 31: 4 of 7 visits to
    Polar Bear ended at one. It was taken for his cooldown, without a second try or a
    picture (so whose it was isn't known), and we gathered on with his quest done.
    """
    game.told_to_wait = None
    for attempt in range(1, tries + 1):
        if not game.travel(route):
            return "missed"
        if wait_for_prompt(game):
            return "ready"
        frame = game.grab()
        note = menus.prompt_note(frame)
        text = "" if note in ("full", "none") else menus.read_prompt(game)
        if menus.says_full(text):
            note = "full"
        elif not note and (menus.says_wait(text) or menus.prompt_refuses(frame)):
            note = "cooldown"
        if note and not always_open:
            if note == "cooldown":
                game.told_to_wait = menus.time_left(text)
            log.info("At the %s, but nothing to do there: %s%s.", what, note,
                     "" if game.told_to_wait is None else f", {game.told_to_wait} s left")
            log.debug("The game says: '%s'", text)
            return note
        log.info("No E to press at the %s (try %d of %d). The game says: '%s'",
                 what, attempt, tries, text)
        name = "missed_giver" if always_open else "missed_stop"
        game._save_debug_frame(game.grab(), name)
        game.note_the_way(name)
    game.stats.add("missed stops")
    return "missed"


def press_e(game: "Game", wait: float = 0.5) -> None:
    game.inp.press("e", hold=0.1)
    game.control.sleep(wait)


def take(game: "Game", what: str, tries: int = 3) -> bool:
    """Press E until the game stops offering it, which it does once it's used."""
    for _ in range(tries):
        press_e(game, 1.0)
        if not menus.prompt_shows(game.grab()):
            log.info("Used the %s.", what)
            return True
    log.warning("Pressed E at the %s, but it still offers it.", what)
    return False


class TimedRouteTask(Task):
    """Go somewhere, use what's there, and wait out its cooldown."""

    priority = 30
    kind = "dispenser"
    cooldowns: dict[str, int] = {}

    def __init__(self, item: str):
        self.item = item
        self.name = item
        self._missing_logged = False

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.item}"

    @property
    def route(self) -> str:
        return f"{self.kind}_{self.item}"

    def wanted(self, game: "Game") -> bool:
        """Whether it's switched on."""
        raise NotImplementedError

    def enabled(self, game: "Game") -> bool:
        if not self.wanted(game) and self.item not in game.only_look:
            return False
        if not reachable(game, self.route):
            if not self._missing_logged:
                log.warning("%s is on but has no route '%s'", self.item, self.route)
                self._missing_logged = True
            return False
        return True

    def cooldown(self, game: "Game") -> float:
        return self.cooldowns[self.item]

    def due(self, game: "Game") -> bool:
        return self.item in game.only_look or game.state.ready(self.key, self.cooldown(game))

    def again_in(self, game: "Game", seconds: float) -> None:
        """Be due again in ``seconds``, whatever the cooldown."""
        game.state.mark(self.key, game.state.clock() - self.cooldown(game) + seconds)

    def run(self, game: "Game") -> None:
        if self.item in game.only_look:
            self._visit(game)
            return
        found = arrive(game, self.route, self.name)
        game.state.mark(self.key)       # like Natro, also when we missed it
        if game.told_to_wait is not None:
            self.again_in(game, game.told_to_wait + 5)
        if found == "ready":
            game.status(f"Using the {self.name}")
            with priority.above_normal():       # looks took seconds without (live)
                used = self.use(game)
            game.stats.add(f"{self.kind} {self.item}" + ("" if used else " (failed)"))
        self.after(game, found)
        if found != "missed":
            game.reset_character()

    def _visit(self, game: "Game") -> None:
        game.only_look.discard(self.item)
        if arrive(game, self.route, self.name) == "ready":
            with priority.above_normal():
                press_e(game, 2.0)
                game._save_debug_frame(game.grab(), f"look_{self.item}")
                self.look(game)
                closed = menus.close_windows(game)
            game.stats.add(f"looked at {self.item}" + ("" if closed else " (failed)"))
            game.reset_character()

    def look(self, game: "Game") -> None:
        """Leaf through the window E opened, for pictures, without using anything."""

    def use(self, game: "Game") -> bool:
        """What to do in front of it. Whether that worked."""
        return take(game, self.name)

    def after(self, game: "Game", found: str) -> None:
        """What to do next, having got there or not (see :func:`arrive`)."""
