"""Task interface used by the scheduler."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..game import Game


class Task:
    #: Lower runs first when several tasks are due.
    priority: int = 50
    #: If True, a running gather trip ends early when this task is due.
    interrupts_gather: bool = False
    name: str = "task"

    def enabled(self, game: "Game") -> bool:
        return True

    def due(self, game: "Game") -> bool:
        """Return True when the task should run now."""
        raise NotImplementedError

    def interrupts(self, game: "Game") -> bool:
        """Whether a gather trip ends early for this task."""
        return self.interrupts_gather

    def run(self, game: "Game") -> None:
        raise NotImplementedError

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.name}>"
