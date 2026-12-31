"""Dispensers, field boosters and Beesmas stops."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .. import beesmas, constants, materials, menus
from ..core import vision
from .quests import QuestLogTask
from .stops import TimedRouteTask, press_e, take, wait_for_prompt

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)


class DispenserTask(TimedRouteTask):
    kind = "dispenser"
    cooldowns = constants.DISPENSER_COOLDOWNS

    def wanted(self, game: "Game") -> bool:
        return game.cfg.collect.dispensers.get(self.item, False) \
            or materials.wants_stop(game.cfg, self.item)

    def use(self, game: "Game") -> bool:
        used = take(game, self.item)
        if self.item == "royal jelly dispenser":
            game.control.sleep(10)      # it hands them out one by one
        return used

    def after(self, game: "Game", found: str) -> None:
        if self.item == "wealth clock" and found != "missed":
            BeesmasTask("stockings").from_the_clock(game)


class GlueTask(DispenserTask):
    """The glue dispenser is in the Gummy Bear's lair: a gumdrop lets us in."""

    def run(self, game: "Game") -> None:
        game.state.mark(self.key)
        for _ in range(2):
            if not game.travel(self.route):
                return
            game.status("Using a gumdrop to get to the glue")
            dropped = menus.find_item(game, "Gumdrops") and menus.drag_item(game, "Gumdrops")
            unreadable = not dropped and menus.bag_unreadable(game)
            menus.close_menus(game)
            if not dropped:
                log.warning("%s, so no way to the glue dispenser.",
                            "Can't read the bag" if unreadable else "No gumdrops in the bag")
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


FULL_AGAIN = 8 * 60 * 60        # with ten passes there's no hurry


class AntPassTask(DispenserTask):
    """Pick up an ant pass and, if asked, use one on the Ant Challenge."""

    FIGHT_SECONDS = 300
    QUEST = "quest ants"            # a quest wants ants (see quests.timers_wanted)
    NEXT_TRY, NEXT_PASS = 5 * 60, 2 * 60 * 60
    # Fights in a row that added nothing. One can: live (Dec 28) the ants killed us in
    # 31 s, before any Army Ant died, and Picnic (65 of them) then waited an hour.
    IDLE_FIGHTS = 3

    def __init__(self, item: str):
        super().__init__(item)
        self.quest_again = 0.0      # when to try for a quest next
        self.before: list | None = None     # how far its ants were at the last fight
        self.idle = 0               # fights in a row since then that added nothing

    def _for_quest(self, game: "Game") -> bool:
        # Not before the log was read again: the last fight may have been enough.
        return self.QUEST in game.quest_timers and game.control.now() >= self.quest_again \
            and game.state.last(self.QUEST) <= game.state.last(QuestLogTask.KEY)

    def wanted(self, game: "Game") -> bool:
        return super().wanted(game) or self._for_quest(game) or self._in_stock(game)

    @staticmethod
    def _in_stock(game: "Game") -> bool:
        """Fetch the free one every two hours for quests to come, up to ten, as Natro
        does when Bucko or Riley Bee's quests are on."""
        q = game.cfg.quests
        return q.use_ant_passes and q.do_quests and (q.bucko_bee or q.riley_bee)

    def interrupts(self, game: "Game") -> bool:
        return self._for_quest(game) and game.quest_field is None

    def due(self, game: "Game") -> bool:
        return self._for_quest(game) or super().due(game)

    def after(self, game: "Game", found: str) -> None:
        for_quest = self.QUEST in game.quest_timers
        fought = False
        if found != "missed" and (game.cfg.collect.ant_challenge or for_quest):
            fought = self.challenge(game)
        elif found == "full":
            self.again_in(game, FULL_AGAIN)
        if for_quest:
            wait = self.NEXT_TRY if found == "missed" else 0 if fought else self.NEXT_PASS
            if fought:      # the next one at once, unless they don't count: passes aren't free
                ants = [(quest.name, ask.part) for quest in (game.quests or {}).values()
                        for ask in quest.left("ants")]
                self.idle = self.idle + 1 if ants and ants == self.before else 0
                self.before = ants
                if self.idle >= self.IDLE_FIGHTS:
                    log.warning("The last %d Ant Challenges didn't add to the quest; waiting "
                                "before using another pass.", self.idle)
                    self.before, self.idle, wait = None, 0, self.NEXT_PASS
            self.quest_again = game.control.now() + wait
            game.state.mark(self.QUEST)

    def challenge(self, game: "Game") -> bool:
        """Fight the ants with a pass. False if we couldn't start."""
        game.walk_steps([("wd", 12), ("w", 4)])
        game.control.sleep(0.5)
        if not wait_for_prompt(game):
            frame, text = game.grab(), menus.read_prompt(game)
            note = "none" if menus.says_no_pass(frame, text) else menus.prompt_note(frame)
            if not (note == "none" and self.buy(game) and wait_for_prompt(game)):
                log.info("Can't start the Ant Challenge: %s. The game says: '%s'",
                         "no ant pass" if note == "none" else note or "no E to press", text)
                game._save_debug_frame(frame, "no_ant_challenge")
                game.no_ant_pass = note == "none"
                return False
        game.no_ant_pass = False
        game.close_reward_popup()       # one of an earlier fight would end this one
        game.status("Ant Challenge")
        press_e(game)
        game.inp.press(str(game.cfg.gather.sprinkler_slot))
        game.walk_steps([("s", 9), ("wd", 3), ("w", 1)])
        game.inp.mouse_down()
        try:
            # It ends with an amulet, also when the ants kill us, and that stays until we
            # choose. Live (Dec 27 and 28) it showed in one look and not in the next in 8
            # of 14 fights, so it was left open, and came up again elsewhere later.
            start, seen = game.control.now(), False
            while game.control.now() < start + self.FIGHT_SECONDS:
                before, seen = seen, bool(vision.amulet_keep_old(game.grab()))
                if seen and before:
                    log.info("The Ant Challenge took %.0f s.", game.control.now() - start)
                    game.inp.mouse_up()
                    for _ in range(3):
                        if game.close_reward_popup():
                            break
                        game.control.sleep(0.5)
                    game.stats.add("ant challenges")
                    break
                if before and not seen:
                    log.info("The amulet was there for one look only; waiting for it.")
                game.control.sleep(1.0)
            else:
                log.info("No amulet after %d s of the Ant Challenge.", self.FIGHT_SECONDS)
        finally:
            game.inp.mouse_up()
        return True


    def buy(self, game: "Game") -> bool:
        """For a quest, a pass for tickets, and back to the challenge (nm_Ant)."""
        if not game.cfg.quests.buy_ant_passes or self.QUEST not in game.quest_timers:
            return False
        game.status("Buying an ant pass")
        game.walk_steps([("a", 6), ("sa", 10)])
        game.control.sleep(0.2)
        if not wait_for_prompt(game):
            log.info("Can't buy an ant pass: no E to press.")
            return False
        press_e(game)               # once: every press may buy another
        log.info("Bought an ant pass with tickets.")
        game.stats.add("ant passes bought")
        game.walk_steps([("wd", 10), ("d", 6)])
        game.control.sleep(0.2)
        return True


class BoosterTask(TimedRouteTask):
    kind = "booster"
    priority = 20
    interrupts_gather = True
    cooldowns = constants.FIELD_BOOSTERS
    MISSED_AGAIN = 20 * 60          # Natro comes back this soon after a miss

    def enabled(self, game: "Game") -> bool:
        return super().enabled(game) and (
            self.item != "mountain top booster"
            or constants.is_open("mountain top", game.cfg.character.hive_bees))

    def wanted(self, game: "Game") -> bool:
        return (game.cfg.collect.field_boosters.get(self.item, False)
                or self.key in game.quest_timers or game.field_boost.wants(self.item))

    def due(self, game: "Game") -> bool:
        """With staggered boosts not while the last one is still on (Revolution)."""
        if game.cfg.collect.stagger_boosts and self.key not in game.quest_timers \
                and not game.field_boost.wants(self.item) \
                and game.boosted_field and game.control.now() < game.boost_until:
            return False
        return super().due(game)

    def after(self, game: "Game", found: str) -> None:
        if found == "missed":
            self.again_in(game, self.MISSED_AGAIN)

    def use(self, game: "Game") -> bool:
        c = game.cfg.collect
        used = take(game, self.item)
        keep = game.field_boost.field()     # Auto Field Boost stays with its own field
        read = c.gather_boosted_field or c.stagger_boosts or keep
        boosted = self._read_boost(game) if read else None
        if keep:
            game.field_boost.used_booster(self.item, boosted)
            return used or bool(boosted)
        if boosted and c.boost_fields and boosted not in c.boost_fields:
            log.info("The %s boosted %s, which isn't on the list: not gathering there.",
                     self.item, boosted)
        elif boosted and not constants.is_open(boosted, game.cfg.character.hive_bees):
            log.info("The %s boosted %s, which needs %d bees: not gathering there.", self.item,
                     boosted, constants.FIELDS[boosted]["zone"])
        elif boosted and constants.goes_home_by(boosted, "walk") == "reset":
            # Going home from there costs the bag, so a full boosted one is lost.
            log.info("The %s boosted %s: not gathering there, the way home empties the bag.",
                     self.item, boosted)
        elif boosted:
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

    def after(self, game: "Game", found: str) -> None:
        if found == "full":
            self.again_in(game, FULL_AGAIN)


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
        # Natro never leaves a field for the wreath either.
        self.interrupts_gather = (game.cfg.collect.beesmas_interrupt
                                  and self.item != "honey wreath")
        return beesmas.wanted(game, self.item)

    def from_the_clock(self, game: "Game") -> None:
        """The stockings hang near the wealth clock: go on from there when they're
        (almost) ready, as Natro does. If we miss them, their own trip follows."""
        route = f"{self.route} from clock"
        if (not self.enabled(game) or not game.routes.has(route)
                or game.state.remaining(self.key, self.cooldown(game)) > 20):
            return
        game.control.sleep(0.5)
        if game.travel(route, from_reset=False) and wait_for_prompt(game):
            used = self.use(game)
            game.state.mark(self.key)
            game.stats.add(f"{self.kind} {self.item}" + ("" if used else " (failed)"))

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
