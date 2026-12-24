"""Planters: place them on a rotation of fields, harvest when grown."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .. import constants
from .base import Task

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)


class PlanterTask(Task):
    priority = 25

    def __init__(self, index: int):
        self.index = index
        self.name = f"planter {index + 1}"

    def _slot(self, game: "Game"):
        return game.cfg.planters.planters[self.index]

    def _key(self, suffix: str) -> str:
        return f"planter:{self.index}:{suffix}"

    def enabled(self, game: "Game") -> bool:
        p = game.cfg.planters
        if not p.enabled or self.index >= len(p.planters):
            return False
        slot = self._slot(game)
        if not slot.enabled or not slot.fields:
            return False
        if slot.hotbar_slot <= 0:
            log.debug("%s needs a hotbar slot to be placed", self.name)
            return False
        return True

    def placed_field(self, game: "Game") -> str | None:
        return game.state.data.get(self._key("field"))

    def growth_seconds(self, game: "Game") -> float:
        slot = self._slot(game)
        hours = constants.PLANTER_GROWTH_HOURS.get(slot.planter, 4.0)
        return hours * 3600 * (1.0 if slot.harvest_full else 0.5)

    def due(self, game: "Game") -> bool:
        if self.placed_field(game) is None:
            return True
        return game.state.ready(self._key("placed"), self.growth_seconds(game))

    def next_field(self, game: "Game") -> str:
        slot = self._slot(game)
        i = int(game.state.data.get(self._key("cycle"), 0))
        return slot.fields[i % len(slot.fields)]

    def run(self, game: "Game") -> None:
        placed = self.placed_field(game)
        if placed is not None:
            self.harvest(game, placed)
        self.place(game, self.next_field(game))

    @staticmethod
    def _go_to(game: "Game", field_name: str) -> bool:
        """Natro has a path of its own to each field's planter spot, in a corner."""
        if not game.travel(f"planter_{field_name}"):
            return False
        game.current_field = field_name
        return True

    def harvest(self, game: "Game", field_name: str) -> None:
        if not self._go_to(game, field_name):
            return
        game.status(f"Harvesting {self.name} in {field_name}")
        for _ in range(3):
            game.inp.press("e")
            game.control.sleep(0.8)
        game.control.sleep(2)
        if game.cfg.planters.auto_loot:
            game.travel("planter_loot", from_reset=False)
        game.state.data.pop(self._key("field"), None)
        game.state.data[self._key("cycle")] = int(
            game.state.data.get(self._key("cycle"), 0)) + 1
        game.state.save()
        game.stats.add("planters harvested")

    def place(self, game: "Game", field_name: str) -> None:
        if not self._go_to(game, field_name):
            return
        slot = self._slot(game)
        game.status(f"Placing {slot.planter} planter in {field_name}")
        game.inp.press(str(slot.hotbar_slot))
        game.control.sleep(1.0)
        game.state.data[self._key("field")] = field_name
        game.state.mark(self._key("placed"))
        game.stats.add("planters placed")
        game.reset_character()
