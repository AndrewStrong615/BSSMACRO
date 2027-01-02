"""Auto Field Boost: keep one field boosted with Field Dice, Glitter and the free booster.

As Natro Macro does it (nm_AutoFieldBoost, GPL-3.0), with Revolution Macro's rules for
what the same item needs. A boost lasts 15 minutes. One from another item stacks on it,
so a while before it's over the next comes on top: the free booster if it's ready, else
dice and glitter in turn. A dice boosts any field, so they're rolled until ours comes up;
Glitter boosts the field we stand in.

Whether a boost took is seen in the buff bar: its tile shows the field on yellow, and
drains from the top, so Natro's picture of the tile's upper part only fits a new one.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import numpy as np

from .. import constants, materials
from ..core import buffbar, pictures
from ..core.buffs import TILE, TILE_TOP
from ..team import MAIN
from .stops import reachable

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)

LASTS = 15 * 60
GLITTER_AGAIN = 15.5 * 60       # Glitter's own cooldown, as Revolution counts it
NEARLY = 60.0                   # s before it's time for Glitter: don't leave the field any more
EVERY = 2.0                     # seconds between two rolls or looks (Natro's)
DAY = 24 * 60 * 60
# Every dice boosts some field. After this many without a new boost on any field there
# are none left, the slot is wrong, or we can't read the tiles: no more before it's a waste.
BLIND_ROLLS = 5
GLITTER_TRIES, GLITTER_MISSES = 3, 2
VARIATION = 35                  # Natro's, for a tile's upper part
YELLOW = np.array([[0xB8, 0xA4, 0x3A], [0xE1, 0xCD, 0x63]])     # winds boost on grey instead


def new_boosts(frame: np.ndarray, fields=tuple(constants.FIELDS)) -> set[str]:
    """Which of these fields got a boost in the last minute or so, by the buff bar."""
    found = set()
    area = (0, buffbar.TOP, frame.shape[1], buffbar.TOP + buffbar.BOTTOM)
    for name in fields:
        for x, _ in pictures.find_all(frame, f"boost_{name.replace(' ', '')}", VARIATION, area):
            left, bottom = x // TILE * TILE, TILE_TOP + TILE
            corner = frame[bottom - 2:bottom + 1, left:left + 2, :3]
            if ((corner >= YELLOW[0]) & (corner <= YELLOW[1])).all(axis=-1).any():
                found.add(name)
    return found


def glitter_ready(state) -> bool:
    """Whether Glitter can be used again. Planters use it too (tasks/planters.py)."""
    last = state.data.get("field boost", {}).get("glitter", 0.0)
    return not 0 <= state.clock() - last < GLITTER_AGAIN


def glitter_used(state) -> None:
    state.data.setdefault("field boost", {})["glitter"] = state.clock()


class FieldBoost:
    def __init__(self, game: "Game"):
        self.game = game
        self.began = game.control.now()
        self.stopped = ""               # why, once its hours are over
        self.off: set[str] = set()      # items that did nothing, until the next Start
        self._looked = float("-inf")
        self._rolled = False
        self._blind = 0                 # rolls in a row that boosted nothing
        self._tries = self._misses = 0  # of Glitter

    # ------------------------------------------------------------- memory
    @property
    def _memory(self) -> dict:
        """What we did last and used up today. It outlives a restart."""
        return self.game.state.data.setdefault("field boost", {})

    def _last(self) -> tuple[float, str | None]:
        """Seconds since our field's last boost, and what gave it (None: it's over)."""
        m = self._memory
        since = self.game.state.clock() - m.get("at", 0.0)
        if m.get("field") != self.field() or not 0 <= since < LASTS:
            return float("inf"), None
        return since, m.get("by")

    def _used(self, item: str) -> int:
        m = self._memory
        if not 0 <= self.game.state.clock() - m.get("day", 0.0) < DAY:
            return 0
        return m.get("used", {}).get(item, 0)

    def _count(self, item: str) -> None:
        used = {"dice": self._used("dice"), "glitter": self._used("glitter")}
        if not any(used.values()):
            self._memory["day"] = self.game.state.clock()
        used[item] += 1
        self._memory["used"] = used
        self.game.state.save()
        self.game.stats.add("field dice used" if item == "dice" else "glitter used")
        if not self._has(item):
            what = "Field Dice" if item == "dice" else "Glitter"
            log.info("Auto Field Boost used its %d %s for today.", used[item], what)
            self.game.notify("Auto Field Boost", f"Used its {used[item]} {what} for today.")

    def _has(self, item: str) -> bool:
        """Whether an item is switched on, and not used up for today."""
        c = self.game.cfg.field_boost
        slot, limit = (c.dice_slot, c.dice_limit) if item == "dice" else \
            (c.glitter_slot, c.glitter_limit)
        return bool(slot) and item not in self.off and (limit <= 0 or self._used(item) < limit)

    # ----------------------------------------------------------- deciding
    def field(self) -> str | None:
        """The field to keep boosted (the first on the list, as Revolution), or None
        while it's off."""
        cfg, now = self.game.cfg, self.game.control.now()
        if not cfg.field_boost.enabled or self.stopped \
                or cfg.gather.disable_gathering or not cfg.gather.fields:
            return None
        hours = cfg.field_boost.stop_after_hours
        if hours > 0 and now - self.began >= hours * 3600:
            self.stopped = f"The {hours:g} hours you gave it are over."
            self._tell(self.stopped)
            return None
        return cfg.gather.fields[0].name

    def on(self, field: str) -> bool:
        return field == self.field() and self._last()[1] is not None

    def _booster(self) -> str | None:
        """The free booster for our field, if it's ready and can be reached."""
        field, game = self.field(), self.game
        for name, fields in constants.BOOSTER_FIELDS.items():
            if field in fields and game.cfg.field_boost.use_booster \
                    and game.state.ready(f"booster:{name}", constants.FIELD_BOOSTERS[name]) \
                    and reachable(game, f"booster_{name}"):
                return name
        return None

    def due(self) -> str | None:
        """What to boost our field with now: "booster", "dice", "glitter" or None."""
        if self.field() is None:
            return None
        since, last = self._last()
        if since < self.game.cfg.field_boost.reboost_minutes * 60:
            return None
        if self._booster():
            return "booster"
        # The same item again only starts its boost afresh, so that waits until it's over.
        if last != "dice" and self._has("dice"):
            return "dice"
        if last != "glitter" and self._has("glitter") and glitter_ready(self.game.state):
            return "glitter"
        return None

    def wants(self, booster: str) -> bool:
        return self.due() == "booster" and self._booster() == booster

    def left(self) -> tuple[str | None, float]:
        """Our field and for how many seconds it's still boosted, or (None, 0)."""
        since, by = self._last()
        return (self.field(), LASTS - since) if by and self.field() else (None, 0.0)

    def _extends_in(self, field: str) -> float | None:
        """Seconds until a boost that a booster gave this field is to be extended with
        Glitter, as Revolution's Tad Sync does for the main account. None if it won't be."""
        g, c = self.game, self.game.cfg.tad_sync
        left = g.boost_until - g.control.now()
        if g.team.role("tad sync") != MAIN or not c.glitter_extend or field == self.field() \
                or field != g.boosted_field or left <= 0 \
                or c.glitter_fields and field not in c.glitter_fields \
                or not self._has("glitter") or not glitter_ready(g.state):
            return None
        return max(0.0, left - c.glitter_before)

    def keeps_us(self, field: str) -> bool:
        """Whether to stay in this field because it's nearly time for Glitter."""
        soon = self._extends_in(field) if self.game.cfg.tad_sync.glitter_stay else None
        return soon is not None and soon <= NEARLY

    # -------------------------------------------------------------- doing
    def in_field(self, field: str, frame: np.ndarray) -> None:
        """Every few seconds while gathering."""
        if field == self.field():
            self._step(self.due(), frame)
        elif self._extends_in(field) == 0 and self.game.control.now() - self._looked >= EVERY:
            self._looked = self.game.control.now()
            self._sprinkle(new_boosts(frame), field)

    def at_hive(self, frame: np.ndarray) -> bool:
        """Every second while making honey. True when our field needs us now."""
        due = self.due()
        if due is None or not self._ours_next():
            return False
        if due == "dice":
            self._step(due, frame)
            return False
        return True

    def _ours_next(self) -> bool:
        """Whether we gather in our field next: elsewhere its boost is wasted."""
        g, field = self.game, self.field()
        others = {g.field_override, g.quest_field, *materials.where(g.cfg)} - {None, field}
        return not others and (len(g.cfg.gather.fields) == 1 or not g.cfg.gather.rotate_fields)

    def _step(self, due: str | None, frame: np.ndarray) -> None:
        now = self.game.control.now()
        if due not in ("dice", "glitter") or now - self._looked < EVERY:
            return
        self._looked = now
        new = new_boosts(frame)
        if due == "dice":
            self._roll(new)
        else:
            self._sprinkle(new, self.field())

    def _roll(self, new: set[str]) -> None:
        if self.field() in new:
            self._rolled, self._blind = False, 0
            self._boosted("dice")
            return
        self._blind = self._blind + 1 if self._rolled and not new else 0
        if self._blind >= BLIND_ROLLS:
            self.off.add("dice")
            self._tell(f"{BLIND_ROLLS} Field Dice in a row boosted nothing that we could see: no "
                       "more until the next start. Are there any left in slot "
                       f"{self.game.cfg.field_boost.dice_slot}?")
            return
        if not self._rolled:
            self.game.status(f"Rolling dice for {self.field()}")
        self._rolled = True
        self.game.inp.press(str(self.game.cfg.field_boost.dice_slot))
        self._count("dice")

    def _sprinkle(self, new: set[str], field: str) -> None:
        took = self._tries > 0 and field in new
        if not took and self._tries < GLITTER_TRIES:
            self._tries += 1
            self.game.inp.press(str(self.game.cfg.field_boost.glitter_slot))
            return
        self._tries, self._misses = 0, 0 if took else self._misses + 1
        glitter_used(self.game.state)
        self._count("glitter")          # maybe it did work, and we couldn't see it
        if took and field == self.field():
            self._boosted("glitter")
        elif took:
            self.game.boost_until = self.game.control.now() + LASTS
            self.game.stats.add("field boosts")
            log.info("Glitter keeps %s boosted.", field)
        elif self._misses >= GLITTER_MISSES:
            self.off.add("glitter")
            self._tell("Glitter boosted nothing that we could see, twice: no more until the next "
                       f"start. Is there any left in slot {self.game.cfg.field_boost.glitter_slot}?")
        else:
            log.info("Glitter didn't boost %s; trying again once it can be used again.", field)

    def used_booster(self, booster: str, boosted: str | None) -> None:
        """A free booster was used, and said it boosted this field (None: unread)."""
        ours = self.field()
        if ours and (boosted == ours or boosted is None and ours in new_boosts(self.game.grab())):
            self._boosted(booster)
        else:
            log.info("The %s boosted %s, not %s.", booster, boosted or "a field we couldn't read",
                     ours)

    def _boosted(self, by: str) -> None:
        self._memory.update(field=self.field(), at=self.game.state.clock(), by=by)
        self.game.state.save()
        self.game.stats.add("field boosts")
        log.info("%s is boosted (%s). Today: %d dice, %d glitter.", self.field(), by,
                 self._used("dice"), self._used("glitter"))

    def _tell(self, what: str) -> None:
        log.warning("Auto Field Boost: %s", what)
        self.game.notify("Auto Field Boost", what, "warn")
