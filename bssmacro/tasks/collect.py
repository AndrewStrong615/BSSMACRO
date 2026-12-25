"""Dispensers, field boosters, Beesmas stops and bug runs."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from .. import constants, menus
from ..core import vision
from ..core.patterns import build_pattern
from .base import Task
from .stops import TimedRouteTask, press_e, take, wait_for_prompt

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)


class DispenserTask(TimedRouteTask):
    kind = "dispenser"
    cooldowns = constants.DISPENSER_COOLDOWNS

    def wanted(self, game: "Game") -> bool:
        return game.cfg.collect.dispensers.get(self.item, False)

    def use(self, game: "Game") -> bool:
        used = take(game, self.item)
        if self.item == "royal jelly dispenser":
            game.control.sleep(10)      # it hands them out one by one
        return used


class GlueTask(DispenserTask):
    """The glue dispenser is in the Gummy Bear's lair: a gumdrop lets us in."""

    def run(self, game: "Game") -> None:
        game.state.mark(self.key)
        for _ in range(2):
            if not game.travel(self.route):
                return
            game.status("Using a gumdrop to get to the glue")
            dropped = menus.find_item(game, "Gumdrops") and menus.drag_item(game, "Gumdrops")
            menus.close_menus(game)
            if not dropped:
                log.warning("No gumdrops in the bag, so no way to the glue dispenser.")
                game.stats.add("dispenser glue dispenser (failed)")
                break
            game.control.sleep(0.5)
            game.walk_steps([("w", 6)])
            game.control.sleep(0.5)
            if wait_for_prompt(game):
                used = take(game, self.item)
                game.stats.add("dispenser glue dispenser" + ("" if used else " (failed)"))
                break
            log.info("No glue dispenser where the gumdrop should have brought us.")
        game.reset_character()


class AntPassTask(DispenserTask):
    """Pick up an ant pass and, if asked, use one on the Ant Challenge."""

    FULL_AGAIN = 8 * 60 * 60        # with ten passes there's no hurry
    FIGHT_SECONDS = 300

    def after(self, game: "Game", found: str) -> None:
        if found == "missed":
            return
        if game.cfg.collect.ant_challenge:
            self.challenge(game)
        elif found == "full":
            self.again_in(game, self.FULL_AGAIN)

    def challenge(self, game: "Game") -> None:
        game.walk_steps([("wd", 12), ("w", 4)])
        game.control.sleep(0.5)
        if not wait_for_prompt(game):
            log.info("Can't start the Ant Challenge: %s.",
                     menus.prompt_note(game.grab()) or "no E to press")
            return
        game.status("Ant Challenge")
        press_e(game)
        game.inp.press(str(game.cfg.gather.sprinkler_slot))
        game.walk_steps([("s", 9), ("wd", 3), ("w", 1)])
        game.inp.mouse_down()
        try:
            end = game.control.now() + self.FIGHT_SECONDS
            while game.control.now() < end:
                if vision.amulet_keep_old(game.grab()):     # it ends with an amulet
                    game.inp.mouse_up()
                    game.close_reward_popup()
                    game.stats.add("ant challenges")
                    break
                game.control.sleep(1.0)
        finally:
            game.inp.mouse_up()


class BoosterTask(TimedRouteTask):
    kind = "booster"
    priority = 20
    interrupts_gather = True
    cooldowns = constants.FIELD_BOOSTERS
    MISSED_AGAIN = 20 * 60          # Natro comes back this soon after a miss

    def wanted(self, game: "Game") -> bool:
        return game.cfg.collect.field_boosters.get(self.item, False)

    def after(self, game: "Game", found: str) -> None:
        if found == "missed":
            self.again_in(game, self.MISSED_AGAIN)

    def use(self, game: "Game") -> bool:
        used = take(game, self.item)
        boosted = self._read_boost(game) if game.cfg.collect.gather_boosted_field else None
        if boosted:
            game.boosted_field = boosted
            game.boost_until = game.control.now() + game.cfg.collect.boost_minutes * 60
            log.info("The %s boosted %s: gathering there for %d min.", self.item, boosted,
                     game.cfg.collect.boost_minutes)
        return used or bool(boosted)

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


# The honey (and in Beesmas the snowflakes) falls ahead of the honeystorm's
# dispenser: up there, then to and fro across it (nm_Honeystorm).
STORM_SWEEP = [("w", 11)] + 2 * (
    3 * [("a", 20), ("w", 3), ("d", 20), ("w", 3)] + [("w", 1.5)]
    + 3 * [("a", 20), ("s", 3), ("d", 20), ("s", 3)])


def sweep_storm(game: "Game") -> None:
    if game.cfg.gather.use_dipper:
        game.inp.mouse_down()
    try:
        game.walk_steps(STORM_SWEEP, game.cfg.collect.honeystorm_seconds)
    finally:
        game.inp.mouse_up()


class ExtraTask(TimedRouteTask):
    """The honeystorm, and the robo pass."""

    kind = "collect"
    priority = 35
    cooldowns = constants.EXTRA_COOLDOWNS

    def wanted(self, game: "Game") -> bool:
        return game.cfg.collect.extras.get(self.item, False)

    def use(self, game: "Game") -> bool:
        used = take(game, self.item)
        if self.item == "honeystorm":
            sweep_storm(game)
        return used


def _to_and_fro(times: int, out: str, back: str, long: float, side: str,
                step: float = 1.25) -> list:
    return times * [(out, long), (side, step), (back, long), (side, step)] + [(out, long)]


# How to pick up what falls out: seconds to wait first, then the walk (Natro).
BEESMAS_LOOT: dict[str, tuple[float, list]] = {
    "stockings": (0.0, [("w", 8), ("s", 2.5), ("d", 3), ("jump", 0.5), ("d", 3), ("wait", 0.4),
                        ("a", 9), ("jump", 0.5), ("a", 3), ("wait", 0.4), ("d", 6)]),
    "beesmas feast": (3.0, [("turn", -1), ("wd", 3), ("d", 1),
                            *_to_and_fro(2, "s", "w", 5, "a", 1.5)]),
    "gingerbread house": (3.0, []),
    "candles": (4.0, [("w", 4), ("d", 6), ("a", 10)]),
    "samovar": (5.0, [("wd", 4), ("d", 1), *_to_and_fro(3, "s", "w", 6, "a")]),
    "lid art": (5.0, [("wd", 3), *_to_and_fro(2, "s", "w", 4.5, "a")]),
    "honey wreath": (4.0, [("s", 1), ("sa", 4.5), ("a", 1), *_to_and_fro(3, "w", "s", 6, "d")]),
}


class BeesmasTask(TimedRouteTask):
    """What stands about during Beesmas: use it, then pick up what it drops."""

    kind = "collect"
    priority = 33
    cooldowns = constants.BEESMAS_COOLDOWNS

    def wanted(self, game: "Game") -> bool:
        return game.cfg.collect.beesmas.get(self.item, False)

    def use(self, game: "Game") -> bool:
        used = take(game, self.item)
        if self.item == "snow machine":
            self._to_the_storm(game)
        else:
            wait, steps = BEESMAS_LOOT.get(self.item, (0.0, []))
            game.control.sleep(wait)
            game.walk_steps(steps)
        return used

    @staticmethod
    def _to_the_storm(game: "Game") -> None:
        """Its snowflakes fall where the honeystorm's honey does, one jump away."""
        game.walk_steps([("a", 18), ("d", 7), ("w", 11), ("a", 2), ("wait", 1.0)])
        if game.cfg.collect.extras.get("honeystorm") and wait_for_prompt(game):
            if take(game, "honeystorm"):
                game.stats.add("collect honeystorm")
            game.state.mark("collect:honeystorm")
        sweep_storm(game)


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
        return game.state.ready(f"mob:{self.mob}", constants.mob_cooldown(
            self.mob, game.cfg.collect.monster_respawn_percent))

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
