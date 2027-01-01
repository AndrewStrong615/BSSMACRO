"""Bug runs and Mondo Chick, fought as Natro Macro does (GPL-3.0, nm_Bugrun and nm_Mondo).

We stand still and let the bees fight, or walk in a square around what hits hard,
until the health bars are gone; then sweep up what fell. All the bugs that are
due are fought in one run, in Natro's order, walking on to the next field where
Natro does. Its distances in milliseconds at speed 18 are 4.5 tiles a second.
"""

from __future__ import annotations

import logging
import random
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, NamedTuple

from .. import constants, materials
from ..core import bugtimer, pictures
from ..team import SEARCHER
from .base import Task
from .bosses import Fight, interrupted, sweep
from .hopping import Hopper
from .stops import reachable

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)


class Spot(NamedTuple):
    """A field with bugs in it, and how Natro fights there."""

    field: str
    mobs: tuple[str, ...]
    bees: int               # fewer than this and we can't get in
    rest: int               # s at the hive at most, for the bees to come back out
    loot: list
    gone: float = 2.0       # s without a health bar: they're dead
    arrive: list = []       # from the end of the route on
    walk_on: list = []      # the way from the spot before, if we were just there
    aside: bool = True      # look to the left once no bar shows
    square: str = ""        # the keys of a round, for what we have to walk around
    rounds: int = 0         # sides of it at most
    turn: int = 0           # before walking it
    hive: int = 50          # with this many bees there's no need to rest


SPOTS = (
    Spot("spider", ("spider",), 5, 20, [("d", 3), *sweep(9, 3, "a"), ("s", 6)]),
    Spot("strawberry", ("ladybug",), 5, 5,
         [("s", 2), ("sd", 8), *sweep(14, 2, "a"), ("w", 14)],
         gone=1.0, arrive=[("wait", 1.0)], walk_on=[("a", 30), ("turn", -2)]),
    Spot("mushroom", ("ladybug",), 0, 5, [("sd", 5), ("d", 2), *sweep(9, 4, "a")],
         arrive=[("turn", -2)], walk_on=[("a", 12), ("s", 16), ("sa", 16)]),
    Spot("clover", ("ladybug", "rhino beetle"), 0, 10,
         [("d", 4), ("w", 8), ("a", 1.5), ("s", 8), ("a", 1.5), ("w", 8), ("a", 1.5), ("s", 16),
          *2 * [("a", 1.5), ("w", 8), ("a", 1.5), ("s", 8)]], gone=2.5, aside=False),
    Spot("blue flower", ("rhino beetle",), 0, 5, [("s", 2), ("sd", 5), *sweep(8, 3, "a")],
         walk_on=[("wait", 5.0), ("s", 22), ("turn", -2), ("s", 10)]),
    Spot("bamboo", ("rhino beetle",), 5, 10,
         [("s", 9), ("d", 1.5), *sweep(18, 2, "a"), ("w", 18)]),
    Spot("pineapple", ("rhino beetle", "mantis"), 10, 20, [("sd", 4.5), *sweep(13.5, 5, "a")]),
    Spot("pumpkin", ("werewolf",), 15, 20,
         [("s", 4), ("sa", 6), *sweep(14, 4, "d"), ("w", 14)], square="wasd", rounds=25),
    Spot("pine tree", ("mantis",), 15, 20,
         [("s", 10), ("a", 1.5), *sweep(10, 3, "a"), ("w", 20), ("d", 1.5), ("s", 10),
          *3 * [("d", 1.5), ("w", 10), ("d", 1.5), ("s", 10)]], gone=1.0, hive=60),
    Spot("rose", ("scorpion",), 15, 20,
         [("w", 2), ("wa", 10), *4 * [("s", 16), ("d", 1.5), ("w", 16), ("d", 1.5)],
          ("s", 16), ("wa", 6)],
         arrive=[("s", 4.5), ("d", 6.75)], square="sdwa", rounds=17, turn=-4, hive=60),
)
SOON_BACK = 600             # s: a bug that is back this soon isn't worth waiting or looking twice for
# How Natro gets from the spider's loot to where it starts, without looting.
SPIDER_UNLOOTED = [("s", 4.5), ("a", 4.5)]


@contextmanager
def swinging(game: "Game"):
    """Use our tool meanwhile, if we do that at all."""
    if game.cfg.gather.use_dipper:
        game.inp.mouse_down()
    try:
        yield
    finally:
        game.inp.mouse_up()


def can_fight(game: "Game", mob: str) -> bool:
    """Whether there's a field where we may fight it, back or not."""
    return any(mob in s.mobs and may_go(game, s, mob) for s in SPOTS)


def may_go(game: "Game", spot: Spot, mob: str) -> bool:
    return game.cfg.character.hive_bees >= spot.bees \
        and f"{mob} in {spot.field}" not in game.cfg.collect.bug_skip \
        and reachable(game, f"hive_to_{spot.field}")


class BugRunTask(Task):
    """All the bugs that are due, one field after the other."""

    name = "bug run"
    priority = 40
    SEARCH_SECONDS = 3.0
    SIDE, SIDE_SECONDS = 6.75, 1.25     # tiles of the square; s for a bar to show after each
    TRIES = 2
    JUST_THERE = 0.75       # of a bug's time to come back, after gathering in its field:
                            # our bees beat it then
    WAIT_HERE = 45.0        # s: with no longer to go we wait for it; coming again takes 60
    MISSED_AGAIN = 300      # s until we try a field again that we didn't get to or died in,
                            # or where a quest's bug wasn't, or didn't die

    def __init__(self) -> None:
        self.went_for: list[str] = []
        self.look_twice = True      # go again if no bar shows, as Natro
        self.quick = False          # only the number of bugs counts: no rest, no loot
        # By (bug, field): how many times in a row it wasn't there, and by the game's own
        # sign there, how long until it's back.
        self.empty: dict[tuple[str, str], int] = {}
        self.signs: dict[tuple[str, str], float] = {}

    def _spots(self, game: "Game", mobs: list[str]) -> list[Spot]:
        return [s for s in SPOTS if any(
            mob in s.mobs and may_go(game, s, mob) and not self._beaten(game, s, mob)
            and self._back(game, s, mob) for mob in mobs)]

    @staticmethod
    def _back(game: "Game", spot: Spot, mob: str) -> bool:
        """Not if we were there a moment ago, before something broke the run off."""
        return game.state.ready(f"mob:{mob} in {spot.field}", BugRunTask._away(game, mob))

    @staticmethod
    def _away(game: "Game", mob: str) -> float:
        wait = 0 if BugRunTask._only_for_quests(game, mob) else game.cfg.collect.bug_wait_minutes
        return constants.mob_cooldown(mob, game.cfg.collect.monster_respawn_percent) + wait * 60

    def _beaten(self, game: "Game", spot: Spot, mob: str) -> bool:
        """For a quest we don't go where we are gathering, or have just been."""
        return self._only_for_quests(game, mob) and (
            spot.field == game.current_field
            or game.state.since(f"gathered:{spot.field}") < self.JUST_THERE * self._away(game, mob))

    @staticmethod
    def _only_for_quests(game: "Game", mob: str) -> bool:
        return not BugRunTask._on(game, mob)

    @staticmethod
    def _on(game: "Game", mob: str) -> bool:
        return game.cfg.collect.bug_runs.get(mob, False) or materials.wants_fight(game.cfg, mob)

    def _wanted(self, game: "Game") -> list[str]:
        return [mob for mob in game.cfg.collect.bug_runs
                if (self._on(game, mob) or f"mob:{mob}" in game.quest_timers) and self._spots(game, [mob])]

    def _due(self, game: "Game") -> list[str]:
        """Those whose fields we've all been to come due together; but if a quest has
        nothing else left for us to do, each field as soon as its bug is back."""
        idle = game.quests is not None and game.quest_field is None
        return [mob for mob in self._wanted(game)
                if game.state.ready(f"mob:{mob}", self._away(game, mob))
                or idle and self._only_for_quests(game, mob)]

    def enabled(self, game: "Game") -> bool:
        return bool(self._wanted(game))

    def interrupts(self, game: "Game") -> bool:
        # In a field of our own there's nothing to lose for the quest.
        return (game.cfg.quests.gather_interrupt or game.quest_field is None) and any(
            f"mob:{mob}" in game.quest_timers for mob in self._due(game))

    def due(self, game: "Game") -> bool:
        return bool(self._due(game))

    def run(self, game: "Game") -> None:
        mobs = self.went_for = self._due(game)
        spots = self._spots(game, mobs)
        before = None           # the spot we're standing in
        again: dict[str, float] = {}    # s until a bug is worth another try, if one went wrong
        for i, spot in enumerate(spots):
            if not set(mobs) & set(spot.mobs):
                continue
            if i and interrupted(game):
                log.info("Something more urgent came up; the rest of the bugs come after it.")
                break
            here = [mob for mob in mobs if mob in spot.mobs]
            # For a quest the next field is worth more than the 40 s of a second
            # look, the 10 s of rest at the hive and the 10 to 15 s of picking up.
            # But for a bug that takes long to come back a second look is cheap: the
            # first may have been from where a missed cannon left us.
            self.quick = all(self._only_for_quests(game, mob) for mob in here)
            self.look_twice = not self.quick or any(
                constants.MOB_COOLDOWNS[mob] > SOON_BACK and (mob, spot.field) not in self.empty
                for mob in here)
            came = self.visit(game, spot, " and ".join(here), before)
            log.info("%s in %s: %s.", " and ".join(here).capitalize(), spot.field, came)
            before = None
            if came == "missed":
                game.stats.add("missed stops")
            for mob in here:
                at = mob, spot.field
                if came == "absent":
                    self.empty[at] = self.empty.get(at, 0) + 1
                else:
                    self.empty.pop(at, None)
                wait = self._wait(game, mob, came, self.signs.pop(at, None), self.empty.get(at, 0))
                game.state.mark(f"mob:{mob} in {spot.field}", self._since(game, mob, wait))
                if wait is not None:
                    again[mob] = min(wait, again.get(mob, wait))
                if came == "dead":
                    game.stats.add(f"killed {mob}")
            if came == "absent" and self.quick:
                game._save_debug_frame(game.grab(), f"no_{here[0]}")
            if came not in ("missed", "died"):
                before = spot
                if self.quick and not (i + 1 < len(spots) and spots[i + 1].walk_on):
                    before = None       # nobody walks on from here
                elif game.cfg.collect.collect_loot:
                    game.status(f"Looting {spot.field}")
                    with swinging(game):
                        game.walk_steps(self._to_loot(spot) + spot.loot)
            for mob in here:
                if not any(mob in later.mobs for later in spots[i + 1:]):
                    game.state.mark(f"mob:{mob}", self._since(game, mob, again.get(mob)))
            if came == "dead" and spot is not spots[-1]:
                mobs = self._still_wanted(game, mobs)
                if not mobs:
                    log.info("That's all the bugs we need.")
                    break
        game.reset_character()

    def _wait(self, game: "Game", mob: str, came: str, sign: float | None = None,
              empty: int = 1) -> float | None:
        """How long until we try a field again, or None for as long as a bug takes to come
        back. andrew, Dec 31: the spider of a Polar Bear quest was there, but not fought
        for up to an hour. One empty look, or a cannon that missed, counted as beaten.

        Where it comes back the game says when (``sign``). The werewolf has no such sign
        that we saw; that evening we went there six times, 5 min apart, so each empty
        visit in a row doubles that, up to a third of the time it takes to come back."""
        if came in ("missed", "died"):
            return self.MISSED_AGAIN
        if came == "absent" and sign is not None:
            return min(sign, self._away(game, mob))
        if came != "dead" and f"mob:{mob}" in game.quest_timers:
            away = self._away(game, mob)
            longer = self.MISSED_AGAIN * 2 ** min(5, max(0, empty - 1))
            return min(longer, max(self.MISSED_AGAIN, away / 3), away)
        return None

    def _since(self, game: "Game", mob: str, wait: float | None) -> float:
        """What to note as the time we beat it, for it to be due after ``wait``."""
        now = game.state.clock()
        return now if wait is None else now - self._away(game, mob) + wait

    def _still_wanted(self, game: "Game", mobs: list[str]) -> list[str]:
        """Without those that a quest had enough of."""
        from .quests import bugs_left
        if any(self._only_for_quests(game, mob) for mob in mobs):
            bugs_left(game)
        return [mob for mob in mobs if not self._only_for_quests(game, mob)
                or f"mob:{mob}" in game.quest_timers]

    def visit(self, game: "Game", spot: Spot, what: str, before: Spot | None) -> str:
        """"dead", "too long", "absent", "died" or "missed". Like Natro, if no bar
        shows, or we died, go there once more; but see ``look_twice``."""
        self._sides, came = 0, "absent"
        for attempt in range(self.TRIES):
            steps = self._walk_on(game, spot, before) if attempt == 0 else []
            if not steps:
                rest = min(spot.rest, max(0, spot.hive - game.cfg.character.hive_bees))
                if attempt == 0 and self.quick:
                    rest = 0
                if not game.go_to_field(spot.field, rest=rest):
                    return "missed"
                steps = spot.arrive
            game.walk_steps(steps)
            game.status(f"Searching for {what} in {spot.field}")
            fight = Fight(game, gone=None if spot.square else spot.gone, planters=True)
            came = fight.find(self.SEARCH_SECONDS)
            if came is None and (sign := self._read_signs(game, spot)) is not None:
                if sign > self.WAIT_HERE:
                    return "absent"
                log.info("Waiting for it here.")
                came = fight.find(sign + self.SEARCH_SECONDS)
                for mob in spot.mobs:       # one that should be here by now has no sign
                    if (left := self.signs.pop((mob, spot.field), 0.0)) > sign:
                        self.signs[mob, spot.field] = left - sign
            if came == "found":
                game.status(f"Fighting {what} in {spot.field}")
                came = self.fight(game, spot, fight)
            if came in ("dead", "too long") or came != "died" and not self.look_twice:
                return came or "absent"
        return came or "absent"

    def _read_signs(self, game: "Game", spot: Spot) -> float | None:
        """How long until the first of the bugs we came for is back, if the game says so.

        andrew's pictures, Dec 31: in the Spider cave it said 1:42, over the ladybugs in
        Strawberry 25 s, and we left and came back 5 min later."""
        words = bugtimer.blocks(game.grab())
        text = game.read_text(words) if words is not None else ""
        for mob in spot.mobs:
            left = bugtimer.seconds(text, mob)
            if mob in self.went_for and left is not None and left <= constants.MOB_COOLDOWNS[mob]:
                log.info("The sign there says the %s is back in %.0f s.", mob, left)
                self.signs[mob, spot.field] = left
        return min((self.signs[mob, spot.field] for mob in spot.mobs
                    if (mob, spot.field) in self.signs), default=None)

    @staticmethod
    def _walk_on(game: "Game", spot: Spot, before: Spot | None) -> list:
        """From the spot before, if it's the one Natro walks on from."""
        if before is None or SPOTS.index(spot) != SPOTS.index(before) + 1 or not spot.walk_on:
            return []
        unlooted = before.field == "spider" and not game.cfg.collect.collect_loot
        return (SPIDER_UNLOOTED if unlooted else []) + spot.walk_on

    def fight(self, game: "Game", spot: Spot, fight: Fight) -> str:
        game.inp.tap("pageup", 4)
        turned = 0
        with swinging(game):
            if spot.square:
                came = self._walk_around(game, spot, fight)
            else:
                came, end = None, game.control.now() + game.cfg.collect.bug_kill_seconds
                while game.control.now() < end and not (came := fight.look()):
                    # Halfway to calling it dead: is it only out of view?
                    if spot.aside and fight.unseen >= spot.gone / 2 and not turned:
                        turned = 2
                        game.inp.tap(",", turned)
                    game.control.sleep(0.1)
            game.inp.tap("pagedown", 4)
            if turned:
                game.inp.tap(".", turned)
            game.control.sleep(0.5)
        return came or "too long"

    def _walk_around(self, game: "Game", spot: Spot, fight: Fight) -> str | None:
        game.walk_steps([("turn", spot.turn)] if spot.turn else [])
        for self._sides in range(1, spot.rounds + 1):
            game.walk_steps([(spot.square[(self._sides - 1) % 4], self.SIDE)])
            came = fight.find(self.SIDE_SECONDS)
            if came != "found":
                return came or "dead"
        return None

    def _to_loot(self, spot: Spot) -> list:
        """From the corner of the square we ended in to its middle."""
        if not spot.square:
            return []
        first, second, third, fourth = spot.square
        corner = self._sides % 4
        steps = [(third if corner in (1, 2) else first, 4.5),
                 (second if corner in (0, 1) else fourth, 4.5)]
        return steps if self._sides or not spot.turn else [("turn", spot.turn), *steps]


class MondoTask(Task):
    """Mondo Chick lands on Mountain Top at the top of every hour. The bees fight
    him; we stand where he doesn't reach us, and take part in the loot."""

    name = "mondo chick"
    priority = 15
    interrupts_gather = True
    KEY, ROUTE = "mob:mondo chick", "planter_mountain top"
    AGAIN = 960                     # s after the last try, so once an hour
    LEAVES_AT = 15                  # min past the hour
    TRIES = 5                       # if he kills us
    BUFF_VARIATION = 50
    LOOT_SECONDS, LOOT_SWEEPS = 45.0, 12

    @staticmethod
    def _minute(game: "Game") -> int:
        return time.localtime(game.wall_clock()).tm_min

    def only_buff(self, game: "Game") -> bool:
        """Whether to leave him to others once we've hit him."""
        return game.cfg.collect.mondo == "buff"

    def enabled(self, game: "Game") -> bool:
        return game.cfg.collect.mondo != "off" and self._can_go(game)

    def _can_go(self, game: "Game") -> bool:
        return reachable(game, self.ROUTE) \
            and constants.is_open("mountain top", game.cfg.character.hive_bees)

    def interrupts(self, game: "Game") -> bool:
        return game.cfg.collect.mondo_interrupt

    def due(self, game: "Game") -> bool:
        return (self._minute(game) < game.cfg.collect.mondo_window_minutes
                and game.state.ready(self.KEY, self.AGAIN))

    def dead_already(self, game: "Game") -> bool:
        """We have his buff, on the server where we've been all along."""
        frame = game.grab()
        if pictures.find(frame, "mondo_buff", self.BUFF_VARIATION, (0, 0, frame.shape[1], 150)):
            log.info("We have Mondo Chick's buff, so this hour's is dead already.")
            return True
        return False

    def battle(self, game: "Game") -> str:
        """Hunt him, again if he kills us."""
        for _ in range(self.TRIES):
            came = self.hunt(game)
            log.info("Mondo Chick: %s.", came)
            if came != "died" or self._minute(game) >= self.LEAVES_AT:
                break
        return came

    def run(self, game: "Game") -> None:
        if self.dead_already(game):
            game.state.mark(self.KEY)
            return
        came = self.battle(game)
        if came == "dead":
            game.stats.add("mondo chick")
            game.notify("Mondo Chick defeated", "", "good")
            if game.cfg.collect.collect_loot:
                self.loot(game)
        elif came == "buffed":
            game.stats.add("mondo chick hit for the buff")
        elif came == "missed":
            game.stats.add("missed stops")
        elif came == "absent":
            game._save_debug_frame(game.grab(), "no_mondo")
        else:
            game.stats.add("mondo chick (failed)")
        game.state.mark(self.KEY)
        game.reset_character()

    def hunt(self, game: "Game") -> str:
        if not game.travel(self.ROUTE, rest=2.0):
            return "missed"
        game.standard_camera()
        game.walk_steps([("d", 14), ("turn", -1)])
        game.status("Searching for Mondo Chick")
        fight = Fight(game, "mondo", hurt=True)     # by the time we're up here he is
        came = fight.find()
        if came != "found":
            return came or "absent"
        self.met(game)
        game.status("Fighting Mondo Chick")
        start = clicked = game.control.now()
        c = game.cfg.collect
        while self._minute(game) < self.LEAVES_AT \
                and game.control.now() - start < self.LEAVES_AT * 60:
            if came := fight.wait(1.0, every=0.25):
                return came
            if game.disconnected():
                return "interrupted"
            if self.only_buff(game) and game.control.now() - start >= c.mondo_buff_seconds:
                return "buffed"
            if game.control.now() - clicked >= 60:
                clicked = game.control.now()
                game.inp.click()
        return "too long"

    def met(self, game: "Game") -> None:
        """He's here."""

    def loot(self, game: "Game", seconds: float = LOOT_SECONDS) -> None:
        game.status("Looting Mondo Chick")
        side = random.choice("ad")
        other = "d" if side == "a" else "a"
        game.walk_steps([("turn", -1), ("wd", 7.5), (side, 7.5)])
        with swinging(game):
            game.walk_steps([step for i in range(self.LOOT_SWEEPS)
                             for step in sweep(16, 5, side if i % 2 else other)], seconds)


class MondoHopTask(Hopper, MondoTask):
    """Mondo Hop, as Revolution Macro: in the first 14 minutes of the hour, when he's on
    every server, beat him here, then on one public server after the other. Each needs a
    hive of ours, since the bees fight him."""

    name = "mondo hop"
    priority = 9                    # before Vic Hop, which has the whole hour
    LAST_MINUTE = 14
    REFUSALS = 5                    # in a row, to find or join a server

    def __init__(self) -> None:
        self.start_over()

    def only_buff(self, game: "Game") -> bool:
        return False

    def enabled(self, game: "Game") -> bool:
        return game.cfg.mondo_hop.enabled and self._can_go(game)

    def interrupts(self, game: "Game") -> bool:
        return True

    def due(self, game: "Game") -> bool:
        return self._minute(game) < self.LAST_MINUTE and game.state.ready(self.name, self.AGAIN)

    def hop_timeout(self, game: "Game") -> float:
        return game.cfg.mondo_hop.hop_timeout_seconds

    def run(self, game: "Game") -> None:
        self.start_over()
        joined = killed = refused = 0
        moved, has_hive = False, True
        self.server = ""
        searches = game.cfg.mondo_hop.role == SEARCHER
        # The main account is on the first server itself.
        if not searches and not self.dead_already(game):
            killed += self.beat(game)
        while self._minute(game) < self.LAST_MINUTE and refused < self.REFUSALS:
            log.info("Going to another server for Mondo Chick.")
            before = len(self._visited)
            came = self.hop(game, game.team.next_mondo(self._visited))
            if len(self._visited) > before:     # we had one to go to, so we've left ours
                moved, has_hive = True, False
            if not came:
                refused += 1
                continue
            joined, refused = joined + 1, 0
            has_hive = game.ensure_hive()
            if not has_hive:
                log.info("Server %d: no free hive.", joined)
            elif self._minute(game) < self.LEAVES_AT:
                killed += self.beat(game)
        log.info("Mondo Hop: %d servers joined, Mondo Chick defeated %d times.", joined, killed)
        game.notify("Mondo Hop finished", f"{joined} servers joined, Mondo Chick defeated "
                    f"{killed} times.")
        game.stats.add(self.name if killed or joined else f"{self.name} (failed)")
        if moved:
            self.go_home(game, has_hive)
        else:
            game.reset_character()
        game.state.mark(self.name)
        game.state.mark(self.KEY)       # the plain Mondo Chick has nothing left to do this hour

    def beat(self, game: "Game") -> bool:
        """Beat him on this server and take the loot, which a searcher leaves to the main
        account. Whether we did."""
        try:
            came = self.battle(game)
        finally:
            game.team.met_mondo(None)
        if came == "missed":
            game.stats.add("missed stops")
        if came != "dead":
            return False
        game.stats.add("mondo chick")
        game.notify("Mondo Chick defeated", "", "good")
        if game.cfg.mondo_hop.role != SEARCHER:
            self.loot(game, game.cfg.mondo_hop.loot_seconds)
        return True

    def met(self, game: "Game") -> None:
        if game.cfg.mondo_hop.role == SEARCHER and self.server:
            game.team.met_mondo(self.server)
