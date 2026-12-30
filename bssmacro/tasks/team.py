"""What an account does because of the player's others (``team.py``): a helper follows the
main one to its server, and for Robo Bear the main one reads the quests for the helpers.
Which field a helper goes to is GatherTask's to ask."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .. import constants, questdata
from ..core import pinned
from ..core.control import StopRequested
from ..team import MAIN
from .base import Task
from .quests import LogReader

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)

JOIN_SECONDS = 60.0
TRY_AGAIN = 300.0               # s after we couldn't get to the main account's server
LOOK_EVERY, READ_EVERY = 2.0, 30.0


class FollowTask(Task):
    """A helper: on to the main account's server, and a reset if it says so."""

    name = "helper account"
    priority = 6
    interrupts_gather = True

    def __init__(self) -> None:
        self._again = float("-inf")

    def enabled(self, game: "Game") -> bool:
        return bool(game.team.job())

    def due(self, game: "Game") -> bool:
        return game.team.told_to_reset() or (
            game.control.now() >= self._again and game.team.server_wanted() is not None)

    def run(self, game: "Game") -> None:
        if game.team.told_to_reset():
            game.team.was_reset()
            game.reset_character()
            return
        server = game.team.server_wanted()
        if server is None:                  # it has come back meanwhile
            return
        log.info("Following the main account to its server.")
        if "id" in server:
            came = game.join_server(server["id"], JOIN_SECONDS) and game.ensure_hive()
            if not came:
                game.rejoin()               # or we'd be nowhere
        else:
            came = game.rejoin()
        if came:
            game.stats.add("followed the main account")
            return
        self._again = game.control.now() + TRY_AGAIN
        game.stats.add("followed the main account (failed)")
        game.notify("Helper accounts", "Couldn't get to the main account's server, or found no free "
                    "hive there. It tries again in 5 minutes.", "warn")


class RoboBearTask(Task):
    """The main account in Robo Bear's challenge, which you play yourself: only look at the
    quests pinned to the edge of the window, and send the helpers to their fields. It never
    touches a key, so nothing else may run meanwhile."""

    name = "robo bear"
    priority = 1

    def __init__(self) -> None:
        self.reader = LogReader()
        self._shape: list[int] = []         # how many bars each pinned quest had
        self._read_at = float("-inf")
        self._asks: list[list[questdata.Objective]] = []
        self._told = self._failed = ""

    def enabled(self, game: "Game") -> bool:
        return game.team.role(self.name) == MAIN

    def due(self, game: "Game") -> bool:
        return True

    def run(self, game: "Game") -> None:
        by_hand = game.cfg.robo_bear.order == "by hand"
        doing = "Leading the helpers for Robo Bear" + (", by hand" if by_hand else "")
        if game.stats.current_task != doing:
            game.status(doing)
        if not by_hand:
            try:
                self.look(game)
                game.team.lead()
            except StopRequested:
                raise
            except Exception as exc:  # noqa: BLE001 - it'd reset the character you play with
                if str(exc) != self._failed:
                    self._failed = str(exc)
                    log.warning("Couldn't read Robo Bear's quests: %s", exc)
        game.control.sleep(LOOK_EVERY)

    def look(self, game: "Game") -> None:
        frame = game.grab()
        pins = pinned.find(frame)
        shape, now = [len(p.bars) for p in pins], game.control.now()
        if shape != self._shape or now - self._read_at >= READ_EVERY:
            self._shape, self._read_at = shape, now
            self._asks = [self._read(game, frame, pin) for pin in pins]
        game.team.robo_quests = fields = self.fields(game, [
            (ask, bar.part) for pin, asks in zip(pins, self._asks) for ask, bar in zip(asks, pin.bars)])
        told = ", ".join(f"{f} {part:.0%}" for f, part in fields)
        if self._names(told) != self._names(self._told):
            log.info("Robo Bear's quests: %s.", told or "none that are pinned and ask for a field")
        self._told = told

    @staticmethod
    def _names(told: str) -> set[str]:
        return {part.rsplit(" ", 1)[0] for part in told.split(", ")}

    def _read(self, game: "Game", frame, pin: pinned.Pin) -> list[questdata.Objective]:
        """What each bar of a quest asks. Nothing, for the quests of the usual givers."""
        title, words = self.reader._read_pin(game, frame, pin)
        return [] if title else [questdata.from_words(text) for text in words]

    @staticmethod
    def fields(game: "Game", asks: list[tuple[questdata.Objective, float]]) -> list[tuple[str, float]]:
        """The fields that quests want pollen or goo from. Those that take any pollen only
        count while none asks for more than that (Revolution)."""
        c = game.cfg.robo_bear
        by_colour = {"white": c.white_field, "red": c.red_field, "blue": c.blue_field}
        named, anywhere = [], []
        for ask, part in asks:
            if ask.do != "collect" or ask.tokens:
                continue
            if ask.what in constants.FIELDS or ask.what in by_colour:
                named.append((by_colour.get(ask.what, ask.what), part))
            else:
                anywhere.append((c.any_field, part))
        return named or anywhere
