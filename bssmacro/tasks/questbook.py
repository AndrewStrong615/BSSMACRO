"""Read the quest book and steer gathering to what the quests need.

Opens the quest book (top-left), finds the unfinished objectives by their red
boxes, reads them with Windows OCR and sets ``game.quest_field`` to the field
the first pollen objective names, or a field of the colour it wants. The
gather task goes there until the quest is done. Revolution Macro and Natro do
the same with their quest readers.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .. import constants
from ..core import vision
from .base import Task

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)

# Fields to use for a colour when none of your own gather fields has it.
COLOUR_FIELDS = {"red": "rose", "blue": "pine tree", "white": "pumpkin"}
# Quests to follow first (by the start of their header).
GIVER_ORDER = ["polar bear", "bucko bee", "riley bee", "black bear", "brown bear"]


class QuestBookTask(Task):
    name = "read quests"
    priority = 36

    def enabled(self, game: "Game") -> bool:
        return game.cfg.quests.follow_quests

    def due(self, game: "Game") -> bool:
        return game.state.ready("quest book", game.cfg.quests.read_minutes * 60)

    def _toggle(self, game: "Game") -> None:
        x, y = game.screen.rect.to_screen(*vision.QUEST_ICON)
        game.inp.click(x, y)
        game.control.sleep(1.2)

    def run(self, game: "Game") -> None:
        game.state.mark("quest book")
        frame = game.grab()
        opened = False
        if not vision.quest_book_open(frame):
            self._toggle(game)
            frame = game.grab()
            opened = True
        try:
            if not vision.quest_book_open(frame):
                log.info("Couldn't open the quest book.")
                return
            needs = self.read_needs(game, frame)
        finally:
            if opened:
                self._toggle(game)
        field = self.choose_field(game, needs)
        if field != game.quest_field:
            if field:
                log.info("Quests need %s: gathering there.", field)
            elif game.quest_field:
                log.info("No quest needs pollen now; back to your fields.")
        game.quest_field = field

    @staticmethod
    def read_needs(game: "Game", frame) -> list[tuple[str, str, str | None, str | None]]:
        """(quest header, objective text, field, colour) for unfinished ones."""
        needs = []
        header_rows: tuple[int, int] | None = None
        header = ""
        for kind, y0, y1 in vision.quest_rows(frame):
            if kind == "header":
                header_rows, header = (y0, y1), ""
            elif kind == "todo":
                if header_rows and not header:   # only read headers with work left
                    header = game.read_text(vision.quest_crop(frame, *header_rows)).strip()
                text = " ".join(game.read_text(vision.quest_crop(frame, y0, y1)).split())
                field, colour = vision.quest_need(text)
                needs.append((header, text, field, colour))
        return needs

    @staticmethod
    def choose_field(game: "Game", needs) -> str | None:
        def rank(need):
            head = need[0].lower()
            for i, giver in enumerate(GIVER_ORDER):
                if head.startswith(giver):
                    return i
            return len(GIVER_ORDER)

        own = [s.name for s in game.cfg.gather.fields]
        for header, _text, field, colour in sorted(needs, key=rank):
            if field and game.routes.has(f"hive_to_{field}"):
                return field
            if colour:
                mine = [f for f in own if constants.FIELDS.get(f, {}).get("color") == colour]
                pick = mine[0] if mine else COLOUR_FIELDS[colour]
                if game.routes.has(f"hive_to_{pick}"):
                    return pick
        return None
