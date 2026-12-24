"""Dispensers, field boosters and bug runs."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from .. import constants
from ..core import vision
from ..core.patterns import build_pattern
from .base import Task

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)


class TimedRouteTask(Task):
    """Travel a route, press E, and wait out a cooldown."""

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

    def settings(self, game: "Game") -> dict[str, bool]:
        raise NotImplementedError

    def enabled(self, game: "Game") -> bool:
        if not self.settings(game).get(self.item, False):
            return False
        if not game.routes.has(self.route):
            if not self._missing_logged:
                log.warning("%s is on but has no route '%s'", self.item, self.route)
                self._missing_logged = True
            return False
        return True

    def due(self, game: "Game") -> bool:
        return game.state.ready(self.key, self.cooldowns[self.item])

    def run(self, game: "Game") -> None:
        if not game.travel(self.route):
            game.state.mark(self.key)   # like Natro, not again until it's next due
            return
        game.status(f"Collecting {self.item}")
        for _ in range(3):
            game.inp.press("e")
            game.control.sleep(0.6)
        game.control.sleep(1.5)
        game.state.mark(self.key)
        game.stats.add(f"{self.kind} {self.item}")
        game.reset_character()


class DispenserTask(TimedRouteTask):
    kind = "dispenser"
    priority = 30
    cooldowns = constants.DISPENSER_COOLDOWNS

    @property
    def route(self) -> str:
        return f"dispenser_{self.item}"

    def settings(self, game: "Game") -> dict[str, bool]:
        return game.cfg.collect.dispensers


class BoosterTask(TimedRouteTask):
    kind = "booster"
    priority = 20
    interrupts_gather = True
    cooldowns = constants.FIELD_BOOSTERS

    def settings(self, game: "Game") -> dict[str, bool]:
        return game.cfg.collect.field_boosters

    def run(self, game: "Game") -> None:
        if not game.travel(self.route):
            game.state.mark(self.key)   # like Natro, not again until it's next due
            return
        game.status(f"Using the {self.item}")
        for _ in range(3):
            game.inp.press("e")
            game.control.sleep(0.6)
        boosted = self._read_boost(game) if game.cfg.collect.gather_boosted_field else None
        game.state.mark(self.key)
        game.stats.add(f"{self.kind} {self.item}")
        if boosted:
            game.boosted_field = boosted
            game.boost_until = game.control.now() + game.cfg.collect.boost_minutes * 60
            log.info("The %s boosted %s: gathering there for %d min.", self.item, boosted,
                     game.cfg.collect.boost_minutes)
        game.reset_character()

    @staticmethod
    def _read_boost(game: "Game", pictures: int = 5) -> str | None:
        """Read 'Activated "<Field> Boost" x N' off the announcement corner.

        It appears a couple of seconds after pressing E and stays a few
        seconds (live, Dec 21: 'Activated "Pumpkin Patch Boost" x 2' from the
        mountain top booster). So take the pictures first and read them after:
        live (Dec 24) the first read alone took 20 s, and the text was gone.
        """
        corners = []
        for _ in range(pictures):
            game.control.sleep(1.2)
            corners.append(vision.announcement_region(game.grab()).copy())
        for corner in corners:
            field = vision.boosted_field(game.read_text(corner))
            if field:
                return field
        log.info("Couldn't read which field the booster boosted.")
        return None


class ExtraTask(TimedRouteTask):
    """Other collectables. Honeystorm: summon it, then sweep up the honey."""

    kind = "collect"
    priority = 35
    cooldowns = constants.EXTRA_COOLDOWNS

    def settings(self, game: "Game") -> dict[str, bool]:
        return game.cfg.collect.extras

    def run(self, game: "Game") -> None:
        if self.item != "honeystorm":
            return super().run(game)
        if not game.travel(self.route):
            game.state.mark(self.key)   # like Natro, not again until it's next due
            return
        game.status("Summoning the honeystorm")
        game.inp.press("e")
        game.control.sleep(1.0)
        game.state.mark(self.key)
        # Tokens fall around the dispenser: sweep a small snake around it.
        points = build_pattern("snake", (40.0, 40.0), width=2, size=0.9)
        end = game.control.now() + game.cfg.collect.honeystorm_seconds
        game.mover.reset_origin()
        while game.control.now() < end:
            game.mover.follow(points)
        game.mover.walk_to(0.0, 0.0)
        game.stats.add("collect honeystorm")
        game.reset_character()


class MondoTask(Task):
    """Mondo Chick lands on Mountain Top at the top of every hour: fight it
    while dodging, then sweep up the loot."""

    name = "mondo chick"
    priority = 15
    interrupts_gather = True

    @staticmethod
    def _hour(game: "Game") -> tuple[int, int]:
        now = game.wall_clock()
        return int(now // 3600), time.localtime(now).tm_min

    def enabled(self, game: "Game") -> bool:
        return (game.cfg.collect.mondo == "kill"
                and game.routes.has("hive_to_mountain_top"))

    def due(self, game: "Game") -> bool:
        hour, minute = self._hour(game)
        return (minute < game.cfg.collect.mondo_window_minutes
                and game.state.data.get("mondo_hour") != hour)

    def run(self, game: "Game") -> None:
        hour, _ = self._hour(game)
        game.state.data["mondo_hour"] = hour   # one try per hour, even if it fails
        if not game.go_to_field("mountain top"):
            return
        game.status("Fighting Mondo Chick")
        fight(game, "mountain top", game.cfg.collect.mondo_seconds)
        collect_loot(game, "mountain top")
        game.stats.add("mondo chick")
        game.reset_character()


class BugRunTask(Task):
    """Visit each field a mob lives in, let the bees fight, grab the loot."""

    priority = 40

    def __init__(self, mob: str):
        self.mob = mob
        self.name = f"bug run: {mob}"

    def enabled(self, game: "Game") -> bool:
        if not game.cfg.collect.bug_runs.get(self.mob, False):
            return False
        return any(game.routes.has(f"hive_to_{f}") for f in constants.BUG_FIELDS[self.mob])

    def due(self, game: "Game") -> bool:
        return game.state.ready(f"mob:{self.mob}", constants.MOB_COOLDOWNS[self.mob])

    def run(self, game: "Game") -> None:
        c = game.cfg.collect
        for field_name in constants.BUG_FIELDS[self.mob]:
            if not game.routes.has(f"hive_to_{field_name}"):
                continue
            if not game.go_to_field(field_name):
                continue
            game.status(f"Killing {self.mob} in {field_name}")
            fight(game, field_name, c.bug_kill_seconds)
            if c.collect_loot:
                collect_loot(game, field_name)
            game.stats.add(f"killed {self.mob}")
        game.state.mark(f"mob:{self.mob}")
        game.reset_character()


def fight(game: "Game", field_name: str, seconds: float) -> None:
    """Keep moving in small circles and jumping so mobs miss while bees attack."""
    size = constants.field_extent(field_name)
    circle = build_pattern("orbit", size, width=1)
    end = game.control.now() + seconds
    while game.control.now() < end:
        for x, z in circle:
            game.mover.walk_to(x, z)
            if game.control.now() >= end:
                break
        game.mover.jump()


def collect_loot(game: "Game", field_name: str) -> None:
    """Sweep the field once so dropped tokens get picked up."""
    size = constants.field_extent(field_name)
    for x, z in build_pattern("snake", size, width=2, size=0.8)[:12]:
        game.mover.walk_to(x, z)
    game.mover.walk_to(0, 0)
