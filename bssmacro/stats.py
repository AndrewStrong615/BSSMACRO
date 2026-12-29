"""Session statistics shown in the GUI and the hourly Discord report."""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field


@dataclass
class Stats:
    started: float = field(default_factory=time.time)
    counters: Counter = field(default_factory=Counter)
    field_seconds: Counter = field(default_factory=Counter)
    last_hour_counters: Counter = field(default_factory=Counter)
    current_task: str = "idle"
    backpack: int | None = None     # last backpack % read, for the GUI

    def add(self, key: str, n: int = 1) -> None:
        self.counters[key] += n
        self.last_hour_counters[key] += n

    def add_field_time(self, field_name: str, seconds: float) -> None:
        self.field_seconds[field_name] += seconds

    def runtime(self) -> float:
        return time.time() - self.started

    def summary(self) -> str:
        hours, rem = divmod(int(self.runtime()), 3600)
        minutes = rem // 60
        lines = [f"Runtime: {hours}h {minutes}m", f"Current: {self.current_task}"]
        for key, n in sorted(self.counters.items()):
            lines.append(f"{key}: {n}")
        for name, secs in self.field_seconds.most_common(5):
            lines.append(f"Gathered in {name}: {int(secs // 60)} min")
        return "\n".join(lines)

    def report(self, clear: bool = False) -> str:
        """The session, and what's new since the last hourly one (``clear`` makes this it)."""
        counts = dict(self.last_hour_counters)
        if clear:
            self.last_hour_counters.clear()
        new = "\n".join(f"{k}: {n}" for k, n in sorted(counts.items())) or "Nothing new this hour."
        return f"{self.summary()}\n\nThis hour:\n{new}"
