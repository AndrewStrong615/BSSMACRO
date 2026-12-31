"""Planters: harvest the ones that are done and place new ones.

What goes where is decided in planting.py. How it's done is Natro Macro's
(GPL-3.0, NatroTeam: ba_placePlanter, ba_harvestPlanter, nm_searchForE, mp_UseGlitter), with
one difference: we look for the planter in the inventory at the hive, before
the walk, so one we don't have costs no trip.
"""

from __future__ import annotations

import logging
from collections import Counter
from typing import TYPE_CHECKING

from .. import constants, materials, menus, planting
from ..core import messages, nectar
from ..menus import prompt_shows
from ..planterdata import FIELD_PLANTERS
from .base import Task
from .fieldboost import GLITTER_TRIES, glitter_ready, glitter_used

if TYPE_CHECKING:
    from ..game import Game
    from ..planting import Plan, Planted

log = logging.getLogger(__name__)

STATE = "planters"              # in state.data: the Garden
LEVELS = "nectar"               # in state.data: the last levels read, and when
TRIES = 5                       # trips to harvest a planter before we give it up
PLACE_TRIES = 10                # planters and fields to try per visit
MISSES = 2                      # trips to one field per visit; then others get a turn
LATER = 600.0                   # s until we try again after that
NOT_READY = 600.0               # s until we look again at a planter that isn't fully grown
UNKNOWN_FOR = 3600.0            # s to leave a field alone with a planter we didn't place
OTHERS_FOR = 6 * 3600.0         # s to count on planters we didn't place still being out
ASKS_FOR = 0.3                  # s it takes at most to ask about a planter still growing
POPUPS = {"planteralready": "taken", "3Planters": "full", "standing": "missed"}


def load_garden(state) -> planting.Garden:
    return planting.Garden.load(state.data.get(STATE))


def nectar_levels(state) -> dict[str, float]:
    """The levels last read, less what has drained since."""
    seen = state.data.get(LEVELS) or {}
    hours = (state.clock() - seen.get("at", 0.0)) / 3600
    return {n: nectar.drained(p, hours) for n, p in seen.get("levels", {}).items()}


class PlanterTask(Task):
    name = "planters"
    priority = 25

    def __init__(self):
        # Until the macro is started again: what turned out not to be in the bag,
        # and fields with a planter we don't know of.
        self.missing: set[str] = set()
        self.taken: dict[str, float] = {}
        self.wait_until = float("-inf")
        self.others = 0                         # planters out that we didn't place
        self.others_until = float("-inf")
        self.wrong: list[str] = []              # what's wrong with the settings, once logged
        self.failed: dict[int, int] = {}        # harvest trips that failed, per cycle
        self.no_glitter = False                 # none in the bag, until started again

    # ---------------------------------------------------------- when
    def enabled(self, game: Game) -> bool:
        if game.cfg.planters.bring_home:
            self.interrupts_gather = bool(load_garden(game.state).out)
            return self.interrupts_gather
        if not game.cfg.planters.enabled:
            return False
        if wrong := planting.problems(game.cfg.planters, self._here(game)):
            if wrong != self.wrong:
                log.warning("Planters are on, but can't be used: %s", " ".join(wrong))
            self.wrong = wrong
            return False
        self.wrong = []
        # The scheduler asks this right before it asks whether we interrupt.
        garden = load_garden(game.state)
        self.interrupts_gather = any(garden.cycles[i].interrupt for i in self._ready(game, garden))
        if self._by_clock(game) and game.control.now() >= self.wait_until:
            found = self._next(game, garden, {})
            self.interrupts_gather |= bool(found and found[2].interrupt)
        return True

    def due(self, game: Game) -> bool:
        cfg, garden = game.cfg.planters, load_garden(game.state)
        if cfg.bring_home:
            return bool(garden.out)
        if game.boosted_field and game.control.now() < game.boost_until:
            return False                # a field boost is worth more, as in Natro
        if self._ready(game, garden) or self._unsprinkled(game, garden):
            return True
        levels = self.read_levels(game)
        if planting.early(cfg, garden, levels, self._here(game)):
            return True
        return (game.control.now() >= self.wait_until
                and self._next(game, garden, levels) is not None)

    @staticmethod
    def _here(game: Game) -> tuple[str, ...]:
        return planting.gathered(game.cfg.planters, game.cfg.gather, materials.where(game.cfg))

    def _ready(self, game: Game, garden: planting.Garden) -> list[int]:
        now, home = game.state.clock(), game.cfg.planters.bring_home
        return [i for i, p in enumerate(garden.cycles) if p and (home or p.harvest_at <= now)]

    @staticmethod
    def _by_clock(game: Game) -> bool:
        return game.cfg.planters.mode == "manual" and game.cfg.planters.follow_clock

    def _unsprinkled(self, game: Game, garden: planting.Garden) -> list[Planted]:
        """Planters whose Glitter had to wait for the one before, and that still gain enough
        by it for a trip: with half of their time or more to go (Natro)."""
        if self.no_glitter or not glitter_ready(game.state):
            return []
        now = game.state.clock()
        return [p for p in garden.out if p.glitter and p.grown and p.harvest_at - now
                >= planting.traits(p.planter, p.field)[2] * 3600 / 2]

    def _next(self, game: Game, garden, levels) -> tuple[int, int, Plan] | None:
        """(cycle, place in a schedule made by hand, what to place)."""
        cfg, now = game.cfg.planters, game.control.now()
        taken = {f for f, until in self.taken.items() if now < until} | {
            f for f in FIELD_PLANTERS if not constants.is_open(f, game.cfg.character.hive_bees)}
        free = [i for i, p in enumerate(garden.cycles) if p is None]
        if now < self.others_until:
            free = free[:max(0, len(free) - self.others)]       # they fill places too
        if cfg.mode == "manual":
            at = game.state.data.get("planter tracks", [0] * planting.CYCLES)
            for i in free:
                found = planting.clock_track(cfg, i, game.state.clock(), garden, self.missing,
                                             taken) if cfg.follow_clock else \
                    planting.next_track(cfg, i, at[i], garden, self.missing, taken)
                if found:
                    return i, *found
            return None
        plan = (planting.choose(cfg, garden, levels, self.missing, taken, self._here(game))
                if free else None)
        return (free[0], 0, plan) if plan else None

    @staticmethod
    def read_levels(game: Game) -> dict[str, float]:
        levels = nectar.read_nectars(game.grab())
        game.state.data[LEVELS] = {"levels": levels, "at": game.state.clock()}
        return levels

    # ----------------------------------------------------------- run
    def run(self, game: Game) -> None:
        cfg, garden = game.cfg.planters, load_garden(game.state)
        levels = self.read_levels(game)
        early = planting.early(cfg, garden, levels, self._here(game))
        for i in sorted({*self._ready(game, garden), *early}):
            self._harvest(game, garden, i)
        if self._ready(game, garden):
            return                      # one is still out there: the next turn tries it again
        if cfg.bring_home:
            log.info("No planters are out any more; none are placed while bringing them home.")
            game.notify("No planters are out any more", "None are placed until you switch off "
                        "bringing them home.")
            return
        for planted in self._unsprinkled(game, garden)[:1]:     # the next has to wait again
            if game.travel(f"planter_{planted.field}"):
                game.current_field = planted.field
                self._sprinkle(game, planted)
            planted.glitter = False                 # one trip is all it's worth
            self._save(game, garden)
        missed: Counter = Counter()             # by field
        for _ in range(PLACE_TRIES):
            found = self._next(game, garden, self.read_levels(game))
            if found is None:
                break
            cycle, track, plan = found
            result = self._place(game, plan)
            if result == "placed":
                garden.put(cycle, plan.planted(game.state.clock()),
                           cfg.mode == "auto" and cfg.harvest == "auto")
                if cfg.mode == "manual":
                    at = list(game.state.data.get("planter tracks", [0] * planting.CYCLES))
                    at[cycle] = track + 1
                    game.state.data["planter tracks"] = at
                self._save(game, garden)
                game.stats.add("planters placed")
                if garden.cycles[cycle].glitter and glitter_ready(game.state):
                    self._sprinkle(game, garden.cycles[cycle])
                    self._save(game, garden)
            elif result == "missing":
                log.warning("No %s planter in the inventory; going on without it until the "
                            "macro is started again.", plan.planter)
                self.missing.add(plan.planter)
            elif result == "unreadable":
                self.wait_until = game.control.now() + LATER
                game.notify("Can't read your bag", "So no planter was placed; trying again in 10 "
                            "minutes. If the bag shows a grid of pictures, switch off Grid View "
                            "at its top to get the list back.", "warn", screenshot=True)
                break
            elif result == "taken":
                log.warning("There's already a planter in %s that we didn't place.", plan.field)
                self.taken[plan.field] = game.control.now() + UNKNOWN_FOR
            elif result == "full":
                self.others = planting.CYCLES - len(garden.out)
                self.others_until = game.control.now() + OTHERS_FOR
                text = (f"{self.others} of them the macro didn't place. Pick up what you don't "
                        "need out, so it can use that place.")
                log.warning("Three planters are already out, and %s", text)
                game.notify("Three planters are already out", text, "warn")
                break
            else:
                log.info("Couldn't place the %s planter in %s: %s.", plan.planter, plan.field,
                         "we weren't in the field" if result == "missed" else "no way there")
                missed[plan.field] += 1
                if missed[plan.field] >= MISSES:
                    self.taken[plan.field] = game.control.now() + UNKNOWN_FOR
        else:
            self.wait_until = game.control.now() + LATER
            log.warning("Couldn't place a planter in %d tries.", PLACE_TRIES)
            game.notify("Couldn't place a planter", f"Gave up after {PLACE_TRIES} tries; trying "
                        "again in 10 minutes.", "warn", screenshot=True)
        menus.close_menus(game)

    @staticmethod
    def _save(game: Game, garden: planting.Garden) -> None:
        game.state.data[STATE] = garden.dump()
        game.state.save()

    # ------------------------------------------------------- placing
    def _place(self, game: Game, plan: Plan) -> str:
        """placed, missing, unreadable (the bag), taken, full, missed (not in a field)
        or lost (no way there)."""
        item, name = f"{plan.planter} planter", bag_name(plan.planter)
        game.start_from_hive()
        game.status(f"Looking for the {item}")
        if menus.find_item(game, name, direction="up", prescroll=4) is None:
            return self._not_found(game)
        game.park_mouse()               # the bag stays open on the way, as in Natro
        if not game.travel(f"planter_{plan.field}", from_reset=False):
            return "lost"
        game.current_field = plan.field
        game.status(f"Placing the {item} in {plan.field}")
        if menus.find_item(game, name, direction="up", prescroll=4) is None:
            return self._not_found(game)
        if not menus.drag_until_asked(game, name) or not menus.press_yes(game, 5.0):
            return "missing"
        for _ in range(10):
            game.control.sleep(0.1)
            if result := popup(game.grab()):
                return result
        log.info("Placed the %s in %s for %.1f h.", item, plan.field, plan.hours)
        return "placed"

    @staticmethod
    def _not_found(game: Game) -> str:
        return "unreadable" if menus.bag_unreadable(game) else "missing"

    def _sprinkle(self, game: Game, p: Planted) -> None:
        """Use a Glitter in the field of this planter, where we stand. We can't see whether it
        took, so it's used a few times as in Natro: the game refuses all but the first."""
        p.glitter = False
        if self.no_glitter:
            return
        game.status(f"Using Glitter in {p.field}")
        if menus.find_item(game, "Glitter") is None:
            if self._not_found(game) == "missing":
                self.no_glitter = True
                log.warning("No Glitter in the bag; the planters go without until the macro is "
                            "started again.")
                game.notify("No Glitter left", "Your planters go without until you press Start "
                            "again.", "warn")
            return
        used = [menus.drag_item(game, "Glitter") for _ in range(GLITTER_TRIES)]
        if not any(used):
            return
        glitter_used(game.state)
        p.sprinkled(game.state.clock())
        game.stats.add("glitter used")
        log.info("Used Glitter on the %s planter in %s: %.1f h to go.", p.planter, p.field,
                 (p.harvest_at - game.state.clock()) / 3600)

    # ---------------------------------------------------- harvesting
    def _harvest(self, game: Game, garden: planting.Garden, i: int) -> None:
        p = garden.cycles[i]
        result = self._pick_up(game, p)
        if result in ("growing", "unreadable"):
            p.harvest_at = game.state.clock() + NOT_READY
        elif result == "failed":
            self.failed[i] = self.failed.get(i, 0) + 1
            if self.failed[i] < TRIES:
                log.info("Couldn't harvest the %s planter in %s; trying again.", p.planter, p.field)
                return
            log.warning("Forgetting the %s planter in %s after %d failed trips.", p.planter,
                        p.field, TRIES)
            game.notify("Failed to harvest a planter", f"{p.planter} in {p.field}, {TRIES} trips. "
                        "Forgetting it; pick it up yourself if it's still there.", "bad",
                        screenshot=True, ping="lost planter")
        if result not in ("growing", "unreadable"):
            garden.cycles[i] = None
        self.failed.pop(i, None)
        self._save(game, garden)

    def _pick_up(self, game: Game, p: Planted) -> str:
        """harvested, growing, gone (it's in the inventory), unreadable (it's not in
        the field, and we can't tell whether it's in the inventory) or failed."""
        game.status(f"Harvesting the {p.planter} planter in {p.field}")
        if not game.travel(f"planter_{p.field}"):
            return "failed"
        game.current_field = p.field
        if not game._wait_for(prompt_shows, 1.0, 0.2, game.grab_prompt) and not search(game):
            game.reset_character()      # the inventory opens as well at the hive, and it's safe
            if menus.find_item(game, bag_name(p.planter), direction="up", prescroll=4) is None:
                if self._not_found(game) == "missing":
                    return "failed"
                menus.close_menus(game)
                return "unreadable"
            log.warning("The %s planter isn't in %s but in the inventory.", p.planter, p.field)
            menus.close_menus(game)
            return "gone"
        game.inp.press("e", 0.1)
        if not game._wait_for(lambda f: not prompt_shows(f), 5.0, 0.1, game.grab_prompt):
            return "failed"
        game.control.sleep(0.05)
        # It asks before it lets you take one that isn't fully grown.
        if p.grown and not game.cfg.planters.bring_home:
            if menus.press_no(game, ASKS_FOR):
                log.info("The %s planter in %s isn't fully grown yet.", p.planter, p.field)
                return "growing"
        else:
            menus.press_yes(game, ASKS_FOR)
        log.info("Harvested the %s planter in %s.", p.planter, p.field)
        game.stats.add("planters harvested")
        if game.cfg.planters.auto_loot:
            game.control.sleep(1.0)
            game.travel("planter_loot", from_reset=False)
        return "harvested"


def bag_name(planter: str) -> str:
    """A planter's name among the pictures of the bag ("HeatTreatedPlanter")."""
    if planter == "planter of plenty":
        return "ThePlanterOfPlenty"
    return planter.replace("-", " ").title().replace(" ", "") + "Planter"


def popup(frame) -> str | None:
    """What the red message at the lower right says about the planter we placed."""
    return POPUPS.get(messages.shown(frame, tuple(POPUPS)))


def search(game: Game) -> bool:
    """Natro's nm_searchForE: walk a growing square spiral until a prompt shows."""
    log.info("No prompt at the planter's spot; looking round.")
    second = 4.0 / game.cfg.character.walkspeed         # per tile
    for i in range(1, 9):
        for _ in range(2):
            game.inp.keys_down(["w"])
            try:
                seen = game._wait_for(prompt_shows, 3 * i * second, game._look_gap, game.grab_prompt)
            finally:
                game.inp.keys_up(["w"])
            if seen:
                for _ in range(9):      # make sure we didn't run past it
                    game.control.sleep(0.5)
                    if prompt_shows(game.grab_prompt()):
                        return True
                    game.mover.hold(["s"], 1.5 * second)
                return False
            game.mover.turn(2)
    return False
