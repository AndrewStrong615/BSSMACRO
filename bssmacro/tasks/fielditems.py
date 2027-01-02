"""Uses items from the hotbar while gathering, in any field or only in a boosted one.

We know how long each one's buff lasts (fielditems.ITEMS), so the next goes in once it's
over, for the items that may be used again. The others are used once: after Start, or in
each boost if it's only for those.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import numpy as np

from ..fielditems import ITEMS
from .fieldboost import DAY, LASTS, new_boosts

if TYPE_CHECKING:
    from ..config import FieldItem
    from ..game import Game

log = logging.getLogger(__name__)

EVERY = 2.0             # seconds between two looks
WORTH = 60.0            # s a boost must still last for an item, or as long as its buff if that's shorter
SAME = 3 * 60.0         # s without a boost until the next counts as a new one: it may be
                        # renewed while we're at the hive (about 2 minutes away from the field)


class FieldItems:
    def __init__(self, game: "Game"):
        self.game = game
        self._looked = float("-inf")
        self._seen: tuple[str | None, float] = None, 0.0    # a boost in the buff bar: where, until when
        self._until = float("-inf")     # the end of the last boost we knew of
        self._spent: set[str] = set()   # used since Start, or in this boost

    @property
    def _memory(self) -> dict:
        """What was used and when. It outlives a restart, as the buffs do."""
        return self.game.state.data.setdefault("field items", {})

    def _left(self, field: str, frame: np.ndarray) -> float:
        """For how many seconds items are worth it here: as long as this field is boosted, by us
        or anyone else, or always."""
        g, now = self.game, self.game.control.now()
        if not g.cfg.field_items.only_boosted:
            return float("inf")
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

    def _wants(self, line: "FieldItem", left: float) -> bool:
        item = ITEMS[line.item]
        return left >= min(WORTH, item.lasts) and self._since(line.item) >= item.again \
            and (line.again or line.item not in self._spent) \
            and (line.a_day <= 0 or self._used(line.item) < line.a_day)

    def _wasted(self, name: str, lines: list["FieldItem"], left: float) -> bool:
        """Whether one of the two would be lost: a Super Smoothie takes an extract's buff
        away. Then it waits, and so does an extract while a smoothie is waiting."""
        return any(self._since(other) < item.lasts for other, item in ITEMS.items()
                   if other in ITEMS[name].covers or name in item.covers) \
            or any(name in ITEMS[o.item].covers and self._wants(o, left) for o in lines)

    def in_field(self, field: str, frame: np.ndarray) -> None:
        """Every few seconds while gathering."""
        g, cfg = self.game, self.game.cfg.field_items
        now = g.control.now()
        if not cfg.enabled or now - self._looked < EVERY:
            return
        self._looked = now
        left = self._left(field, frame)
        if left <= 0:
            return
        if cfg.only_boosted:
            if now > self._until + SAME:
                self._spent.clear()
            self._until = now + left
        lines = sorted((i for i in cfg.items if i.item in ITEMS), key=lambda i: list(ITEMS).index(i.item))
        for line in lines:
            if self._wants(line, left) and not self._wasted(line.item, lines, left):
                self._use(line)

    def _use(self, line: "FieldItem") -> None:
        g, m, clock = self.game, self._memory, self.game.state.clock()
        g.inp.press(str(line.slot))
        count = self._used(line.item) + 1
        if not 0 <= clock - m.get("day", 0.0) < DAY:
            m["day"], m["used"] = clock, {}
        m["used"] = {**m.get("used", {}), line.item: count}
        m["at"] = {**m.get("at", {}), line.item: clock}
        self._spent.add(line.item)
        g.state.save()
        g.stats.add(f"used {line.item}")
        log.info("Used %s from slot %d, %d today.", line.item, line.slot, count)
