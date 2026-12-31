"""Walks a fixed pattern (core/scripts.py) in a field, in place of the AI's plan.

Only the *where to next* is the pattern's. The walk itself is the AI's
(:class:`~bssmacro.tasks.roam.Roamer`): it sees where we are from the flowers, stays
off the edge, goes round what stands in the way, finds back when it's lost, and walks
home. So a pattern doesn't drift as it does with keys held for a time, and can't leave
the field whatever it says. Spots past the edge become the nearest ones inside it.
"""

from __future__ import annotations

import logging
import math
from collections import deque
from typing import TYPE_CHECKING

from .. import constants, materials
from ..core import scripts
from ..core.fieldmap import CELL
from ..core.lua import ScriptError

if TYPE_CHECKING:
    from ..config import FieldSlot
    from ..game import Game
    from .roam import Roamer

log = logging.getLogger(__name__)

AHEAD = 3               # spots planned at a time, so it turns corners without a stop
SLACK = 3.0             # seconds to get to a spot on top of three times what it should take:
                        # past that something's in the way, and we go for the next one
NEXT_ONE = 1.0          # seconds the game wants between two sprinklers (wiki)
SAY_EVERY = 5.0         # seconds between lines a script writes to the log


class Follower:
    """One trip's walk by a pattern."""

    def __init__(self, pattern: scripts.Pattern, slot: "FieldSlot", speed: float,
                 sprinklers: list[tuple[float, float]] | None = None):
        """``sprinklers``: where each of them goes, from the middle of them. They aren't
        down yet: the first thing it does is put them in the middle of the pattern."""
        self.pattern, self.slot, self.speed = pattern, slot, max(1.0, speed)
        # The way we look, as SetYaw counts: 0 is away from the hives.
        self.up = (constants.FIELDS.get(slot.name, {}).get("looks", 0) + slot.turn_camera) % 8
        self.turn = 0                                   # goes through it so far
        self.steps: deque = deque()                     # what's left of this one,
        self.start = 0.0, 0.0                           # ... and where it began in the field
        self.ahead: list[tuple[float, float]] = []      # spots we're walking to
        self.path: list[tuple[float, float]] = []       # the way there, which the walk uses up
        self.rest: list[int] = []                       # how much of it is left at each spot
        self.until = -math.inf                          # standing still, as it says
        self.late = math.inf                            # when to give up on the next spot
        self.said = -math.inf
        self.sprinklers = list(sprinklers or ())
        self.next: scripts.Moves | None = self._play()  # a script that doesn't work fails here

    @property
    def name(self) -> str:
        return self.pattern.key

    def _play(self) -> scripts.Moves:
        self.turn += 1
        moves = self.pattern.play(self.slot.walk, self.speed, self.up, self.turn)
        if self.turn == 1 and moves.left_out:
            log.info("The pattern %s also asks for %s. A pattern only walks, so that's left out.",
                     self.name, " and ".join(sorted(moves.left_out)))
        return moves

    def waiting(self, now: float) -> bool:
        """Whether it means us to stand still."""
        return now < self.until

    def wants_more(self, r: "Roamer") -> bool:
        """Whether to plan on now: with a single spot left the walk would stop there,
        and one we don't get to is given up."""
        self._arrived()
        if self.ahead and self.late == math.inf:
            self.late = r.now() + SLACK + 3 * math.dist(r.mover.offset, self.ahead[0]) / self.speed
        return r.now() > self.late or \
            len(self.ahead) < 2 and (not self.steps or self.steps[0][0] == "go")

    def _arrived(self) -> None:
        while self.ahead and len(self.path) <= self.rest[0]:
            del self.ahead[0], self.rest[0]
            self.late = math.inf

    def _begin(self, r: "Roamer") -> None:
        """The next go through it, laid out anew in the field: by now we may know
        better where that lies."""
        moves, self.next = self.next or self._play(), None
        middle = self._middle(r)
        size = constants.FIELDS.get(self.slot.name, {"size": (24, 24)})["size"]
        half = tuple(max(0.0, n * constants.STUDS_PER_FLOWER / 2 - r.margin * CELL) for n in size)
        at = scripts.place(moves, half)
        self.start = middle[0] + at[0], middle[1] + at[1]
        spot = scripts.sprinkler(moves, half)
        for i, (x, z) in enumerate(self.sprinklers):
            if i:
                self.steps.append(("wait", NEXT_ONE))
            self.steps += [("go", spot[0] - at[0] + x, spot[1] - at[1] + z), ("sprinkler",)]
        self.sprinklers = []
        self.steps.append(("go", 0.0, 0.0))
        self.steps.extend(moves.steps)

    def _middle(self, r: "Roamer") -> tuple[float, float]:
        """The field's, as well as we know it: by its edges, or else by where the route
        usually leaves us, or else of what we've seen of it."""
        arrive = constants.FIELDS.get(self.slot.name, {}).get("arrive")
        guess = r.map.middle if arrive is None else (-arrive[0], -arrive[1])
        return tuple(g if m is None else m for m, g in zip(r.map.lies(), guess))

    def plan(self, r: "Roamer") -> None:
        """Set the walk's path. Called whenever the walk wonders where to go."""
        now = r.now()
        if self.waiting(now):
            r.path = self.path = []
            return
        if r.path is not self.path:     # it had to go somewhere else, and is free again
            self._lay(r)
        self._arrived()
        if self.ahead and now > self.late:
            log.debug("Pattern: can't get to (%.0f, %.0f); going on.", *self.ahead[0])
            del self.ahead[0]
            self._lay(r)
        while len(self.ahead) < AHEAD:
            if not self.steps:
                if len(self.ahead) > 1 or self.next is None and self._spent(now):
                    break
                self._begin(r)
            kind, *what = self.steps[0]
            if kind == "go":
                self.ahead.append((self.start[0] + what[0], self.start[1] + what[1]))
                self._extend(r, self.ahead[-1])
                self._arrived()
            elif self.ahead:
                break                   # not before we're there
            elif kind == "wait":
                self.until = now + what[0]
            elif kind == "jump":
                r.mover.jump()
            elif kind == "sprinkler":
                r.put_sprinkler()
            elif now - self.said >= SAY_EVERY:
                self.said = now
                log.info("Pattern %s: %s", self.name, what[0])
            self.steps.popleft()
            if kind in ("wait", "jump", "sprinkler"):
                break
        if self.ahead and not r._way_is_safe():
            self._lay(r)

    _began = -math.inf

    def _spent(self, now: float) -> bool:
        """At most one go a tenth of a second, however short it is: one that is all past
        the edge takes no time to walk."""
        if now - self._began < 0.1:
            return True
        self._began = now
        return False

    def _lay(self, r: "Roamer") -> None:
        """The way to all spots ahead, anew from here."""
        spots, self.ahead = self.ahead, []
        r.path = self.path = []
        self.rest = []
        self.late = math.inf
        for spot in spots:
            self.ahead.append(spot)
            self._extend(r, spot)

    def _extend(self, r: "Roamer", spot: tuple[float, float]) -> None:
        """Add the way to the last spot of ``ahead`` to the path."""
        here = self.path[-1] if self.path else r._run_on()
        to = r.map.nearest_safe(*spot)
        way = [] if math.dist(here, to) < 0.5 else r.map.route(
            here, to, (0, 0) if self.path else r.heading) or []
        r.goal, r.path = None, self.path
        self.path += way
        self.rest = [n + len(way) for n in self.rest] + [0]


def follower(game: "Game", slot: "FieldSlot") -> Follower | None:
    """What walks this field's pattern, or None for the AI: when it has none, when it
    doesn't work, and while a quest or the material we farm wants something from this
    field, which only the AI can go for."""
    key = slot.walk.name
    if not key:
        return None
    if game.quest_field == slot.name or game.quest_tokens:
        log.info("The AI gathers in %s for a quest, not the pattern %s.", slot.name, key)
        return None
    if materials.farms_in(game.cfg, slot.name):
        log.info("The AI gathers in %s for the %s, not the pattern %s.", slot.name,
                 game.cfg.material.first, key)
        return None
    try:
        return Follower(scripts.load(key), slot, game.cfg.character.walkspeed, game.sprinkler_spots())
    except ScriptError as exc:
        broken(key, exc)
        return None


def broken(key: str, why: ScriptError) -> None:
    log.warning("The pattern %s doesn't work, so the AI gathers instead. %s", key, why)
