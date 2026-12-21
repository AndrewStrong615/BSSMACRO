"""One line per gather trip, so the macro can learn what gathers best."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import TRIP_LOG

log = logging.getLogger(__name__)

# Trips that ended like this say nothing about how good the setup was.
UNFAIR_ENDS = ("stopped", "disconnected", "another task is due", "backpack stopped changing")


@dataclass
class TripRecord:
    field: str
    pattern: str                 # how it gathered: "ai:smart" or "ai:hop" (older logs: a pattern name)
    size: float
    width: int
    seconds: float
    start_pct: int | None
    end_pct: int | None
    reason: str
    tokens: dict[str, int] = field(default_factory=dict)
    boosted: bool = False        # a field booster was active on this field
    haste: float = 0.0           # mean haste stacks read during the trip
    cycle_seconds: float = 0.0   # hive -> field -> gather -> hive -> honey made
    time: float = field(default_factory=time.time)

    @property
    def rate(self) -> float | None:
        """Honey speed: backpack percent turned into honey per minute of the
        whole cycle (walking out, gathering, walking home, converting), or
        None if unknown. Pollen becomes honey one for one when converted, so
        this is honey per hour up to the bag size, and it charges a setup for
        the time it spends away from gathering too."""
        if self.start_pct is None or self.end_pct is None or self.seconds < 30:
            return None
        total = max(self.seconds, self.cycle_seconds)
        return max(0.0, self.end_pct - self.start_pct) / (total / 60.0)

    @property
    def fill_rate(self) -> float | None:
        """Backpack percent filled per minute in the field alone."""
        if self.start_pct is None or self.end_pct is None or self.seconds < 30:
            return None
        return max(0.0, self.end_pct - self.start_pct) / (self.seconds / 60.0)

    def fair(self) -> bool:
        """Whether this trip can be used to compare setups."""
        return (self.rate is not None and not self.boosted
                and not any(self.reason.startswith(r) for r in UNFAIR_ENDS))

    def arm(self) -> str:
        if self.pattern.startswith("ai:"):
            return self.pattern
        return f"{self.pattern}@{self.size:g}"


class TripLog:
    def __init__(self, path: Path = TRIP_LOG):
        self.path = Path(path)

    def append(self, rec: TripRecord) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(asdict(rec)) + "\n")
        except OSError as exc:
            log.warning("Could not write the trip log: %s", exc)

    def read(self) -> list[TripRecord]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(TripRecord(**json.loads(line)))
            except (ValueError, TypeError):
                continue
        return out
