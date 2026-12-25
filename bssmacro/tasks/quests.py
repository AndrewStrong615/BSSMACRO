"""Quest givers: visit, turn in finished quests and accept new ones.

This does not read quest text. It talks to each enabled quest giver on a
timer, which turns in anything you finished while gathering and picks up the
next quest. Pair it with gather fields that suit your quests.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .. import menus
from ..core import priority
from .base import Task
from .stops import arrive, press_e, reachable, wait_for_prompt

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)

GIVERS = ["polar_bear", "bucko_bee", "riley_bee", "black_bear", "brown_bear",
          "honey_bee"]


class QuestTask(Task):
    priority = 35

    def __init__(self, giver: str):
        self.giver = giver
        self.name = f"quest: {giver.replace('_', ' ')}"

    @property
    def route(self) -> str:
        return f"quest_{self.giver}"

    def enabled(self, game: "Game") -> bool:
        return bool(getattr(game.cfg.quests, self.giver, False)) and \
            reachable(game, self.route)

    def due(self, game: "Game") -> bool:
        return game.state.ready(f"quest:{self.giver}",
                                game.cfg.quests.visit_minutes * 60)

    def run(self, game: "Game") -> None:
        who = self.giver.replace("_", " ")
        found = arrive(game, self.route, who)
        game.state.mark(f"quest:{self.giver}")
        if found == "missed":
            return
        talks = 0
        # Twice, as Natro does: to hand in a finished quest, and for the next one.
        for _ in range(2):
            if not wait_for_prompt(game):
                break
            game.status(f"Talking to {who}")
            with priority.above_normal():
                press_e(game, 2.0)
                clicks = menus.talk(game)
            if clicks:
                talks += 1
                log.info("Talked to %s: %d clicks.", who, clicks)
            else:
                log.warning("Pressed E at %s, but no conversation started.", who)
        game.stats.add(f"quest visits {self.giver}" + ("" if talks else " (failed)"))
        menus.close_windows(game)
        game.reset_character()
