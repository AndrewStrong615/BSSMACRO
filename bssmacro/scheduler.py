"""Picks what to do next.

Each loop, the scheduler runs the most urgent enabled task that is due.
Gathering has the lowest priority and is always due, so it fills every gap.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from . import constants, questdata
from .core import priority
from .core.control import StopRequested
from .game import GameGone
from .tasks.base import Task
from .tasks.bosses import BOSSES
from .tasks.bugs import BugRunTask, MondoHopTask, MondoTask
from .tasks.collect import (
    AntPassTask,
    BeesmasTask,
    BoosterTask,
    DispenserTask,
    ExtraTask,
    GlueTask,
)
from .tasks.gather import GatherTask
from .tasks.hopping import ServerHopTask
from .tasks.machines import (
    BlenderTask,
    StickerPrinterTask,
    StickerStackTask,
    WindShrineTask,
)
from .tasks.memory import MemoryMatchTask
from .tasks.planters import PlanterTask
from .tasks.quests import FeedTask, QuestLogTask, QuestTask
from .tasks.system import ConvertTask, HotbarTask, ReconnectTask
from .tasks.team import FollowTask, RoboBearTask
from .tasks.vichop import VicHopTask

if TYPE_CHECKING:
    from .game import Game

log = logging.getLogger(__name__)


def default_tasks(game: "Game") -> list[Task]:
    cfg = game.cfg
    tasks: list[Task] = [ReconnectTask(), ConvertTask(), VicHopTask(),
                         MondoHopTask(), ServerHopTask(), RoboBearTask(), FollowTask()]
    tasks += [HotbarTask(i) for i in range(len(cfg.hotbar))]
    tasks += [BoosterTask(name) for name in constants.FIELD_BOOSTERS]
    tasks.append(PlanterTask())
    tasks.append(MondoTask())
    tasks += [ExtraTask(name) for name in constants.EXTRA_COOLDOWNS]
    special = {"glue dispenser": GlueTask, "ant pass dispenser": AntPassTask}
    tasks += [special.get(name, DispenserTask)(name) for name in constants.DISPENSER_COOLDOWNS]
    tasks += [MemoryMatchTask(name) for name in constants.MEMORY_COOLDOWNS]
    tasks += [BeesmasTask(name) for name in constants.BEESMAS_COOLDOWNS]
    tasks += [BlenderTask(), WindShrineTask(), StickerPrinterTask(), StickerStackTask()]
    tasks.append(QuestLogTask())
    tasks += [QuestTask(giver) for giver in questdata.GIVERS]
    tasks += [FeedTask(fruit) for fruit in questdata.FRUITS.values()]
    tasks.append(BugRunTask())
    tasks += [boss() for boss in BOSSES]
    tasks.append(GatherTask())
    return sorted(tasks, key=lambda t: t.priority)


class Scheduler:
    """Runs one task after the other. One that keeps failing is set aside for a while, so
    it doesn't hold up, or end, everything else."""

    FAILURES = 3                    # in a row until a task is set aside
    ASIDE_SECONDS = 30 * 60.0       # then one more failure sets it aside again

    def __init__(self, game: "Game", tasks: list[Task] | None = None):
        self.game = game
        self.tasks = sorted(tasks if tasks is not None else default_tasks(game),
                            key=lambda t: t.priority)
        self.running: Task | None = None
        self.failures: dict[Task, int] = {}     # in a row, by task
        self.aside: dict[Task, float] = {}      # until when it's left alone (control time)
        game.interrupt_check = self.gather_interrupted

    def enabled_tasks(self) -> list[Task]:
        now = self.game.control.now()
        return [t for t in self.tasks if now >= self.aside.get(t, now)
                and self._ask(t, t.enabled)]

    def _ask(self, task: Task, question) -> bool:
        try:
            return bool(question(self.game))
        except StopRequested:
            raise
        except Exception:
            log.exception("Checking whether to do %s failed", task.name)
            self.failed(task)
            return False

    def failed(self, task: Task) -> bool:
        """Note that a task broke down. Whether it's set aside now. Never reconnecting or
        gathering: without those there's nothing left to do."""
        self.failures[task] = self.failures.get(task, 0) + 1
        if self.failures[task] < self.FAILURES or isinstance(task, (ReconnectTask, GatherTask)):
            return False
        self.aside[task] = self.game.control.now() + self.ASIDE_SECONDS
        text = f"It went wrong {self.failures[task]} times in a row. Everything else goes on, " \
               f"and it's tried again in {self.ASIDE_SECONDS / 60:.0f} minutes."
        log.warning("Leaving out %s for now. %s", task.name, text)
        self.game.notify(f"Leaving out {task.name} for now", text, "warn")
        return True

    def next_task(self) -> Task | None:
        for t in self.enabled_tasks():
            if self._ask(t, t.due):
                return t
        return None

    def gather_interrupted(self) -> bool:
        """True if a task flagged ``interrupts_gather`` is due right now, other than the
        one that's running: live, Dec 26, bugs for a quest were due until their run was
        over, so it broke off after its first field, again and again."""
        for t in self.enabled_tasks():
            if t is not self.running and not isinstance(t, ReconnectTask) \
                    and self._ask(t, t.interrupts) and self._ask(t, t.due):
                return True
        return False

    def step(self) -> Task | None:
        task = self.next_task()
        if task is None:
            self.game.control.sleep(1.0)
            return None
        log.debug("Running %s", task)
        # At normal priority single looks at the screen took seconds on andrew's PC:
        # in the field, and in front of bosses, which don't wait (live, Dec 24).
        self.running = task
        try:
            with priority.above_normal():
                task.run(self.game)
        except (StopRequested, GameGone):   # that isn't the task's fault
            raise
        except Exception as exc:
            exc.set_aside = self.failed(task)       # for the engine
            raise
        finally:
            self.running = None
        self.failures.pop(task, None)
        return task
