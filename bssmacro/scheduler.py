"""Picks what to do next.

Each loop, the scheduler runs the most urgent enabled task that is due.
Gathering has the lowest priority and is always due, so it fills every gap.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from . import constants
from .tasks.base import Task
from .tasks.bosses import BOSSES
from .tasks.collect import (
    AntPassTask,
    BeesmasTask,
    BoosterTask,
    BugRunTask,
    DispenserTask,
    ExtraTask,
    GlueTask,
    MondoTask,
)
from .tasks.gather import GatherTask
from .tasks.machines import (
    BlenderTask,
    StickerPrinterTask,
    StickerStackTask,
    WindShrineTask,
)
from .tasks.memory import MemoryMatchTask
from .tasks.planters import PlanterTask
from .tasks.questbook import QuestBookTask
from .tasks.quests import GIVERS, QuestTask
from .tasks.system import ConvertTask, HotbarTask, ReconnectTask
from .tasks.vichop import VicHopTask

if TYPE_CHECKING:
    from .game import Game

log = logging.getLogger(__name__)


def default_tasks(game: "Game") -> list[Task]:
    cfg = game.cfg
    tasks: list[Task] = [ReconnectTask(), ConvertTask(), VicHopTask()]
    tasks += [HotbarTask(i) for i in range(len(cfg.hotbar))]
    tasks += [BoosterTask(name) for name in constants.FIELD_BOOSTERS]
    tasks += [PlanterTask(i) for i in range(len(cfg.planters.planters))]
    tasks.append(MondoTask())
    tasks += [ExtraTask(name) for name in constants.EXTRA_COOLDOWNS]
    special = {"glue dispenser": GlueTask, "ant pass dispenser": AntPassTask}
    tasks += [special.get(name, DispenserTask)(name) for name in constants.DISPENSER_COOLDOWNS]
    tasks += [MemoryMatchTask(name) for name in constants.MEMORY_COOLDOWNS]
    tasks += [BeesmasTask(name) for name in constants.BEESMAS_COOLDOWNS]
    tasks += [BlenderTask(), WindShrineTask(), StickerPrinterTask(), StickerStackTask()]
    tasks += [QuestTask(giver) for giver in GIVERS]
    tasks.append(QuestBookTask())
    tasks += [BugRunTask(mob) for mob in constants.BUG_FIELDS]
    tasks += [boss() for boss in BOSSES]
    tasks.append(GatherTask())
    return sorted(tasks, key=lambda t: t.priority)


class Scheduler:
    def __init__(self, game: "Game", tasks: list[Task] | None = None):
        self.game = game
        self.tasks = sorted(tasks if tasks is not None else default_tasks(game),
                            key=lambda t: t.priority)
        game.interrupt_check = self.gather_interrupted

    def enabled_tasks(self) -> list[Task]:
        out = []
        for t in self.tasks:
            try:
                if t.enabled(self.game):
                    out.append(t)
            except Exception:
                log.exception("Checking %s failed", t)
        return out

    def next_task(self) -> Task | None:
        for t in self.enabled_tasks():
            try:
                if t.due(self.game):
                    return t
            except Exception:
                log.exception("Checking whether %s is due failed", t)
        return None

    def gather_interrupted(self) -> bool:
        """True if a task flagged ``interrupts_gather`` is due right now."""
        for t in self.enabled_tasks():
            if t.interrupts_gather and not isinstance(t, ReconnectTask):
                try:
                    if t.due(self.game):
                        return True
                except Exception:
                    log.exception("Checking whether %s is due failed", t)
        return False

    def step(self) -> Task | None:
        task = self.next_task()
        if task is None:
            self.game.control.sleep(1.0)
            return None
        log.debug("Running %s", task)
        task.run(self.game)
        return task
