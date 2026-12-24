"""Quest givers: visit, turn in finished quests and accept new ones.

This does not read quest text. It talks to each enabled quest giver on a
timer, which turns in anything you finished while gathering and picks up the
next quest. Pair it with gather fields that suit your quests.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import Task

if TYPE_CHECKING:
    from ..game import Game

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
            game.routes.has(self.route)

    def due(self, game: "Game") -> bool:
        return game.state.ready(f"quest:{self.giver}",
                                game.cfg.quests.visit_minutes * 60)

    def run(self, game: "Game") -> None:
        if not game.travel(self.route):
            game.state.mark(f"quest:{self.giver}")
            return
        game.status(f"Talking to {self.giver.replace('_', ' ')}")
        game.inp.press("e")
        game.control.sleep(1.0)
        # Click through the dialog boxes at the bottom of the screen.
        x, y = game.screen.rect.to_screen(0.5, 0.82)
        for _ in range(12):
            game.inp.click(x, y)
            game.control.sleep(0.45)
        game.state.mark(f"quest:{self.giver}")
        game.stats.add(f"quest visits {self.giver}")
        game.reset_character()
