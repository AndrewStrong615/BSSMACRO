"""Uses items from the hotbar while the field we gather in is boosted.

We know how long each one's buff lasts (boostitems.ITEMS), so the next goes in once it's
over, for the items that may be used again. The others are used once in a boost.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import numpy as np

from ..boostitems import ITEMS
from .fieldboost import DAY, LASTS, new_boosts

if TYPE_CHECKING:
    from ..config import BoostItem
    from ..game import Game

log = logging.getLogger(__name__)

EVERY = 2.0             # seconds between two looks
WORTH = 60.0            # s a boost must still last for an item, or as long as its buff if that's shorter
SAME = 3 * 60.0         # s without a boost until the next counts as a new one: it may be
                        # renewed while we're at the hive (about 2 minutes away from the field)


class BoostItems:
    def __init__(self, game: "Game"):
        self.game = game
        self._looked = float("-inf")
        self._seen: tuple[str | None, float] = None, 0.0    # a boost in the buff bar: where, until when

    @property
    def _memory(self) -> dict:
        """What was used and when. It outlives a restart, as the buffs do."""
        return self.game.state.data.setdefault("boost items", {})

    def _left(self, field: str, frame: np.ndarray) -> float:
        """For how many seconds this field is still boosted, by us or anyone else."""
        g, now = self.game, self.game.control.now()
        if field in new_boosts(frame, (field,)):
            self._seen = field, now + LASTS
        ours, left = g.field_boost.left()
        # It may be set to gather on in the field after the boost is over.
        longer = max(0.0, g.cfg.collect.boost_minutes * 60 - LASTS)
        return max(left if ours == field else 0.0,
                   g.boost_until - longer - now if g.boosted_field == field else 0.0,
                   self._seen[1] - now if self._seen[0] == field else 0.0)

    def _since(self, name: str) -> float:
        since = self.game.state.clock() - self._memory.get("at", {}).get(name, float("-inf"))
        return since if since >= 0 else float("inf")        # the PC's clock was put back

    def _used(self, name: str) -> int:
        m = self._memory
        return m.get("used", {}).get(name, 0) \
            if 0 <= self.game.state.clock() - m.get("day", 0.0) < DAY else 0

    def _wants(self, line: "BoostItem", left: float) -> bool:
        item = ITEMS[line.item]
        return left >= min(WORTH, item.lasts) and self._since(line.item) >= item.again \
            and (line.again or line.item not in self._memory.get("spent", ())) \
            and (line.a_day <= 0 or self._used(line.item) < line.a_day)

    def _wasted(self, name: str, lines: list["BoostItem"], left: float) -> bool:
        """Whether one of the two would be lost: a Super Smoothie takes an extract's buff
        away. Then it waits, and so does an extract while a smoothie is waiting."""
        return any(self._since(other) < item.lasts for other, item in ITEMS.items()
                   if other in ITEMS[name].covers or name in item.covers) \
            or any(name in ITEMS[o.item].covers and self._wants(o, left) for o in lines)

    def in_field(self, field: str, frame: np.ndarray) -> None:
        """Every few seconds while gathering."""
        g, cfg = self.game, self.game.cfg.boost_items
        now = g.control.now()
        if not cfg.enabled or now - self._looked < EVERY:
            return
        self._looked = now
        left = self._left(field, frame)
        if left <= 0:
            return
        m, clock = self._memory, g.state.clock()
        if not clock - SAME <= m.get("until", 0.0) <= clock + DAY:
            m["spent"] = []
        m["until"] = clock + left
        lines = sorted((i for i in cfg.items if i.item in ITEMS), key=lambda i: list(ITEMS).index(i.item))
        for line in lines:
            if self._wants(line, left) and not self._wasted(line.item, lines, left):
                self._use(line, left)

    def _use(self, line: "BoostItem", left: float) -> None:
        g, m, clock = self.game, self._memory, self.game.state.clock()
        g.inp.press(str(line.slot))
        count = self._used(line.item) + 1
        if not 0 <= clock - m.get("day", 0.0) < DAY:
            m["day"], m["used"] = clock, {}
        m["used"] = {**m.get("used", {}), line.item: count}
        m["at"] = {**m.get("at", {}), line.item: clock}
        m["spent"] = sorted({*m.get("spent", ()), line.item})
        g.state.save()
        g.stats.add(f"used {line.item}")
        log.info("Used %s from slot %d, %d today. The boost lasts %.0f more seconds.", line.item,
                 line.slot, count, left)
