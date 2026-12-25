"""The bosses with a place and a timer of their own, fought as Natro Macro does.

Where we stand, how we dodge, how long we stay and when we come back is Natro's
(GPL-3.0, nm_Bugrun). How a boss is recognised, and that it died, is in
:mod:`bssmacro.core.mobs`. Each is off until it's switched on, and costs nothing
but time. Natro's distances in milliseconds at speed 18 are 4.5 tiles a second.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import numpy as np

from .. import constants
from ..core import mobs, pictures, vision
from .base import Task
from .gather import correct_drift
from .stops import reachable

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)

SEARCH_SECONDS = 5.0        # for its health bar to show
GONE_SECONDS = 15.0         # no bar for this long after we saw one: it's dead
BABY_LOVE_SECONDS = 30.0
HEALTH_LOG_SECONDS = 60.0
LOOK_COUNTS = 1.0           # s; live (Dec 24) single looks took so long that we missed "You died!"
MIN_LOOKS = 5               # before we say it isn't there
ABSENT_AGAIN = 2 * 60 * 60  # it wasn't there: look again then
ALIVE_AGAIN = 30 * 60       # it was, but we couldn't finish it


def sweep(length: float, times: int, side: str) -> list:
    """Natro's nm_loot: up and down, a step and a half further each time."""
    return times * [("w", length), (side, 1.5), ("s", length), (side, 1.5)]


class Fight:
    """What we've seen of a boss so far, and what became of it."""

    def __init__(self, game: "Game", news: str | None = None, gone: float | None = GONE_SECONDS,
                 right_half: bool = False, planters: bool = False, hurt: bool = False):
        self.game, self.news, self.gone, self.right_half = game, news, gone, right_half
        self.planters = planters            # a full bar may be a ripe planter's sign: read it
        self.hurt = hurt                    # a full bar can't be the one we're after
        self.seen: float | None = None      # when its bar last showed
        self.unseen = 0.0                   # s without it, counting only what we watched
        self.looks = 0
        self._last = game.control.now()
        self._signs: list[tuple[np.ndarray, bool]] = []     # full bars we read: a planter's?
        self.health = 100.0
        self._logged = game.control.now()

    def look(self, frame: np.ndarray | None = None) -> str | None:
        """"dead" or "died" (we did), or None while it goes on."""
        frame = self.game.look() if frame is None else frame
        if frame is None:       # the first look of a walk isn't there yet
            return None
        self.looks += 1
        if self.news and mobs.news(frame, self.news):
            return "dead"
        if mobs.news(frame, "died"):
            return "died"
        now = self.game.control.now()
        self.unseen += min(now - self._last, LOOK_COUNTS)
        self._last = now
        bars = [b for b in mobs.health_bars(frame, self.right_half) if b.percent < 100
                or not (self.hurt or self.planters and self._planter(frame, b))]
        if bars:
            self.seen, self.unseen, self.health = now, 0.0, min(b.percent for b in bars)
            if now - self._logged >= HEALTH_LOG_SECONDS:
                self._logged = now
                log.info("Its health is at %.0f%%.", self.health)
        elif self.gone is not None and self.seen is not None and self.unseen >= self.gone:
            log.info("No health bar for %.0f s (it was at %.0f%%): taking it for dead.",
                     self.gone, self.health)
            if self.news:           # we waited for the game to say so
                self.game._save_debug_frame(frame, "boss_gone")
            return "dead"
        return None

    def wait(self, seconds: float, every: float = 1.0) -> str | None:
        """Look every so often, for at most this long."""
        end = self.game.control.now() + seconds
        while True:
            came = self.look()
            left = end - self.game.control.now()
            if came or left <= 0:
                return came
            self.game.control.sleep(min(every, left))

    def find(self, seconds: float = SEARCH_SECONDS) -> str | None:
        """Wait for its health bar: "found", or what :meth:`look` says, or None."""
        begin, looks = self.game.control.now(), self.looks
        while True:
            came = self.look()
            if came is None and self.seen is not None and self.seen >= begin:
                return "found"
            if came or (self.game.control.now() >= begin + seconds
                        and self.looks >= looks + MIN_LOOKS):
                return came
            self.game.control.sleep(0.25)

    def _planter(self, frame, bar: mobs.Bar) -> bool:
        """Reading takes seconds, so each sign only once."""
        sign = mobs.sign(frame, bar)
        for known, planter in self._signs:
            if mobs.same_sign(sign, known):
                return planter
        text = self.game.read_text(frame[bar.y:bar.y + bar.height, bar.x:bar.x + bar.width])
        self._signs.append((sign, "planter" in text.lower()))
        return self._signs[-1][1]


class BossTask(Task):
    """Go to a boss, fight it, take what it drops, and wait for the next one."""

    priority = 41       # after the bug runs, as Natro
    boss = ""
    tries = 2
    absent_again: float = ABSENT_AGAIN

    @property
    def name(self) -> str:  # type: ignore[override]
        return self.boss

    @property
    def key(self) -> str:
        return f"mob:{self.boss}"

    @property
    def route(self) -> str:
        """The way to its field, or to the boss itself."""
        raise NotImplementedError

    def enabled(self, game: "Game") -> bool:
        return game.cfg.collect.bosses.get(self.boss, False) and reachable(game, self.route)

    def cooldown(self, game: "Game") -> float:
        return constants.mob_cooldown(self.boss, game.cfg.collect.monster_respawn_percent)

    def due(self, game: "Game") -> bool:
        return game.state.ready(self.key, self.cooldown(game))

    def again_in(self, game: "Game", seconds: float) -> None:
        game.state.mark(self.key, game.state.clock() - self.cooldown(game) + seconds)

    def run(self, game: "Game") -> None:
        came, self._died, met = "missed", False, False
        for attempt in range(1, self.tries + 1):
            if not self.go(game):
                came = "missed"
                break                       # no way there: the reason is in the log
            try:
                came = self.hunt(game)
            finally:
                game.inp.mouse_up()
            log.info("%s: %s (try %d of %d).", self.boss.capitalize(), came, attempt, self.tries)
            if came == "absent" and met:        # it was there a moment ago
                came = "lost"
            met = met or came not in ("absent", "missed")
            if came == "dead":
                game.status(f"Looting {self.boss}")
                self.loot(game)
            if came in ("dead", "too long", "interrupted") or (came == "absent" and attempt >= 2):
                break
            self._died = came == "died"
        if came == "dead":
            game.state.mark(self.key)
            game.stats.add(f"boss {self.boss}")
            game.notify(f"{self.boss.capitalize()} defeated", "", "good")
        elif came == "missed":
            game.stats.add("missed stops")
            game._save_debug_frame(game.grab(), "missed_boss")
            self.again_in(game, ALIVE_AGAIN)
        elif came == "absent":
            self.again_in(game, min(self.absent_again, self.cooldown(game)))
        elif came != "interrupted":         # we died, or ran out of time; interrupted: right after
            game.stats.add(f"boss {self.boss} (failed)")
            self.again_in(game, min(ALIVE_AGAIN, self.cooldown(game)))
        game.reset_character()

    def go(self, game: "Game") -> bool:
        """The way there, once the bees are back out: after we died, or in a small
        hive, that takes them a while (Natro)."""
        rest = 20 if self._died else min(20, max(0, 50 - game.cfg.character.hive_bees))
        if not game.travel(self.route, rest=rest):
            return False
        game.standard_camera()
        return True

    def hunt(self, game: "Game") -> str:
        """From the end of the route on: "dead", "died", "absent", "missed",
        "too long" or "interrupted"."""
        raise NotImplementedError

    def loot(self, game: "Game") -> None:
        """Pick up what it dropped, from where the hunt ended."""


def wait_for_baby_love(game: "Game") -> None:
    """More loot with it; half a minute at most."""
    if not game.cfg.collect.boss_baby_love:
        return
    game.status("Waiting for Baby Love")
    end = game.control.now() + BABY_LOVE_SECONDS
    while game.control.now() < end:
        frame = game.grab()
        if pictures.find(frame, "baby_love", 25, (0, 0, frame.shape[1], 150)):
            return
        game.control.sleep(1.0)


def interrupted(game: "Game") -> bool:
    """Something that can't wait: a disconnect, Mondo Chick, a booster."""
    return game.disconnected() or game.interrupt_check()


class KingBeetleTask(BossTask):
    """In his lair behind Blue Flower: circle away from him along the wall."""

    boss = "king beetle"
    route = "hive_to_blue flower"
    FLOOR = (137, 125, 0)
    # Where to step, how long to look, and from there the way to where he falls.
    DODGE: tuple[tuple[list, float, list], ...] = (
        ([], 0.0, [("sd", 4.5), ("s", 11.25), ("d", 2.25)]),
        ([("s", 9)], 1.0, [("sd", 4.5), ("s", 4.5), ("d", 2.25)]),
        ([("d", 9)], 0.1, [("s", 6.75), ("a", 4.5)]),
        ([("s", 9)], 1.0, [("w", 5.625), ("a", 4.5)]),
        ([("d", 9)], 1.0, [("w", 5.625), ("a", 9)]),
        ([("sd", 9)], 0.0, [("wa", 11.25), ("a", 11.25)]),
        ([("sd", 9)], 0.0, [("wa", 11.25), ("a", 11.25)]),
        # In the far corner he doesn't reach us.
        ([("turn", -1)], 300.0, [("turn", 1), ("wa", 15.75), ("a", 11.25)]),
    )

    def hunt(self, game: "Game") -> str:
        game.walk_steps([("dw", 22.5), ("w", 18), ("turn", 2), ("wait", 1.0)])
        if game.cfg.collect.boss_baby_love:
            game.walk_steps([("s", 9), ("wait", 1.5)])
            wait_for_baby_love(game)
            game.walk_steps([("w", 6.75), ("a", 6.75)])
        game.walk_steps([("d", 5), ("jump", 0.2), ("d", 3), ("dw", 5), ("turn", -2)])
        if not self._inside(game):
            log.info("Not in the King Beetle's lair.")
            return "missed"
        game.status("Searching for the King Beetle")
        fight = Fight(game, "king", right_half=True)
        came = fight.find()
        if came is None:
            return "absent"
        self._to_loot = self.DODGE[0][2]
        if came != "found":
            return came
        game.status("Fighting the King Beetle")
        fight.right_half = False
        if not (came := fight.wait(2.0, every=0.5)):
            for steps, seconds, self._to_loot in self.DODGE:
                game.walk_steps(steps)
                if came := fight.wait(seconds):
                    break
        return came or "too long"

    def _inside(self, game: "Game") -> bool:
        for _ in range(5):
            if mobs.plain_block(game.grab(), self.FLOOR, 10, 10, "bottom"):
                return True
            game.control.sleep(0.2)
        return False

    def loot(self, game: "Game") -> None:
        game.walk_steps(self._to_loot)
        game.close_reward_popup()       # his amulet
        game.walk_steps(sweep(13.5, 7, "d"))
        game.close_reward_popup()


class TunnelBearTask(BossTask):
    """He kills at a touch, but walks slower than we do: back away down his tunnel."""

    boss = "tunnel bear"
    route = "boss_tunnel bear"
    WALLS = ((133, 142, 143), (45, 94, 11), (180, 193, 195))    # by the game's light
    FUR = (0, 0, 0)
    ROUNDS = 120

    def hunt(self, game: "Game") -> str:
        frame = game.grab()
        if not any(mobs.plain_block(frame, wall, 25, 15, "top") for wall in self.WALLS):
            log.info("Not at the Tunnel Bear's tunnel.")
            return "missed"
        game.inp.tap(",", 2)
        game.inp.tap("pagedown", 3)
        game.control.sleep(2.0)
        wait_for_baby_love(game)
        game.status("Searching for the Tunnel Bear")
        game.walk_steps([("s", 27), ("a", 2.475)])
        fight = Fight(game, "tunnel")
        came = fight.find()
        if came != "found":
            return came or "absent"
        game.status("Fighting the Tunnel Bear")
        game.inp.tap("pageup", 3)
        for _ in range(self.ROUNDS):
            for _ in range(15):         # his black fur fills the view above us: he's near
                frame = game.grab()
                if (came := fight.look(frame)) or not mobs.plain_block(frame, self.FUR, 10, 5, "top"):
                    break
                game.walk_steps([("s", 0.9)])
            if came := came or fight.wait(1.0):
                break
        game.inp.tap("pagedown", 3)
        return came if came in ("dead", "died") else "too long"

    def loot(self, game: "Game") -> None:
        game.walk_steps([("w", 54), ("s", 81)])


class StumpSnailTask(BossTask):
    """He has 30 million health and keeps the damage we did, so a visit may end
    before he does. He only hurts who touches his head."""

    boss = "stump snail"
    route = "hive_to_stump"
    ROUND = [("d", 2.5), ("w", 2.5), ("a", 2.5), ("s", 5), ("a", 2.5), ("w", 2.5), ("d", 5),
             ("s", 2.5), ("a", 2.5), ("w", 5), ("a", 2.5), ("s", 2.5), ("d", 2.5)]
    ROUND_SECONDS = 30.0
    NO_HONEY = 10       # looks in a row, half a second apart, without honey or his bar
    NO_BAR = 10.0       # s; live (Dec 24) no honey came in though he was right there

    def hunt(self, game: "Game") -> str:
        game.status("Searching for the Stump Snail")
        fight = Fight(game, gone=None, planters=True)      # his bar is often off the screen
        came = fight.find()
        if came != "found":
            return came or "absent"
        game.status("Fighting the Stump Snail")
        game.walk_steps([("w", 1)])
        game.place_sprinklers()
        game.inp.tap("pageup", 2)
        minutes = game.cfg.collect.snail_minutes
        start = round_at = game.control.now()
        no_honey = 0
        game.inp.mouse_down()
        while not minutes or game.control.now() - start < minutes * 60:
            if game.cfg.gather.sprinkler == "supreme" and game.control.now() >= round_at:
                round_at = game.control.now() + self.ROUND_SECONDS
                game.walk_steps(self.ROUND)
                correct_drift(game)
            frame = game.grab()
            if vision.amulet_keep_old(frame):       # his shell amulet: he's dead
                game.inp.mouse_up()
                game.close_reward_popup()
                return "dead"
            if came := fight.look():
                return came
            no_honey = 0 if fight.unseen < self.NO_BAR or vision.honey_coming_in(
                frame, game.cfg.character.hive_bees < 25) else no_honey + 1
            if no_honey >= self.NO_HONEY:
                log.info("No honey coming in and no Stump Snail in view; starting over.")
                return "lost"
            if interrupted(game):
                return "interrupted"
            game.control.sleep(0.5)
        log.info("Leaving the Stump Snail at %.0f%% health after %d minutes.", fight.health, minutes)
        return "too long"


class CommandoChickTask(BossTask):
    """He's back within half an hour, a level stronger, and keeps his damage."""

    boss = "commando chick"
    route = "boss_commando chick"
    absent_again = constants.MOB_COOLDOWNS["commando chick"]
    GONE = 55.0         # Natro waits eleven times five seconds
    COME_AGAIN = [("w", 5), ("wait", 0.05), ("s", 9), ("wait", 4.0), ("jump", 0.05), ("s", 0.5),
                  ("wait", 1.5)]

    def hunt(self, game: "Game") -> str:
        for i in range(5):                  # "Commando Chick fled!": go in once more
            frame = game.grab()
            if mobs.news(frame, "died"):
                return "died"
            if not mobs.news(frame, "fled"):
                break
            if i == 4:
                return "lost"
            game.walk_steps(self.COME_AGAIN)
        game.status("Searching for the Commando Chick")
        game.inp.tap("i", 4)
        fight = Fight(game, "chick", gone=self.GONE)
        came = fight.find()
        if came != "found":
            return came or "absent"
        game.status("Fighting the Commando Chick")
        minutes = game.cfg.collect.chick_minutes
        start = game.control.now()
        while not minutes or game.control.now() - start < minutes * 60:
            game.inp.click()
            if came := fight.look():
                return came
            if interrupted(game):
                return "interrupted"
            game.control.sleep(0.35)
        return "too long"


class CoconutCrabTask(BossTask):
    """To and fro in front of him, in time with his claws, then back out of the
    way of his coconuts: a dance of 24 seconds, over and over."""

    boss = "coconut crab"
    route = "hive_to_coconut"
    tries = 6
    MINUTES = 15
    STEPS, STEP_SECONDS = 14, 0.31          # of two tiles, each way
    BEGIN, BACK, END = 0.5, 19.0, 24.0      # s into the dance
    HOME = (-84.0, 16.0)        # where he falls, in studs from where a dance begins
    LOOK_EVERY = 1.0

    def hunt(self, game: "Game") -> str:
        game.place_sprinklers()
        game.mover.hold(["d"], 1.4)
        game.mover.hold(["s"], 1.0)
        game.status("Searching for the Coconut Crab")
        self.fight = Fight(game, "crab", planters=True)
        came = self.fight.find()
        if came != "found":
            return came or "absent"
        game.status("Fighting the Coconut Crab")
        start = game.control.now()
        with game._walking():
            game.inp.mouse_down()
            while game.control.now() - start < self.MINUTES * 60:
                if came := self._dance(game):
                    return came
        return "too long"

    def _dance(self, game: "Game") -> str | None:
        start = looked = game.control.now()
        game.mover.reset_origin()

        def step(key: str, tiles: float, until: float = 0.0) -> str | None:
            nonlocal looked
            game.mover.hold([key], tiles * constants.STUDS_PER_FLOWER / game.mover.walkspeed)
            came = None
            if game.control.now() - looked >= self.LOOK_EVERY:
                looked = game.control.now()
                came = self.fight.look()
            game.control.sleep(max(0.0, start + until - game.control.now()))
            return came

        if came := step("w", 4, self.BEGIN):
            return came
        for i in range(4):
            begin = self.BEGIN + i * self.STEPS * self.STEP_SECONDS
            side = "da"[i % 2 == 0]
            if came := step("w" if side == "a" else "s", 1):
                return came
            for n in range(1, self.STEPS + 1):
                if came := step(side, 2, begin + n * self.STEP_SECONDS):
                    return came
        return step("s", 0, self.BACK) or step("s", 6.5, self.END)

    def loot(self, game: "Game") -> None:
        game.mover.walk_to(*self.HOME)
        for side in 3 * "da":
            game.walk_steps(sweep(9, 4, side))


BOSSES = (TunnelBearTask, KingBeetleTask, StumpSnailTask, CommandoChickTask, CoconutCrabTask)
