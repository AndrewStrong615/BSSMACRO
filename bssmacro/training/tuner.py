"""Learn, per field, the pattern size (and pattern) that makes honey fastest.

Each choice of pattern and size is an "arm". Every arm gets ``min_trials``
trips first; after that the macro mostly gathers with the arm whose trips
made honey fastest (backpack % converted per minute of the whole cycle, see
:attr:`TripRecord.rate`), and with chance ``explore``
tries another one, so a setup that got unlucky early still gets a second
look. Only fair trips count (see :meth:`TripRecord.fair`): trips cut short by
a disconnect or another task, or gathered in a boosted field, are skipped.
"""

from __future__ import annotations

import logging
import random
from collections import defaultdict
from dataclasses import replace
from statistics import mean

from ..config import FieldSlot, TrainingSettings
from .triplog import TripLog, TripRecord

log = logging.getLogger(__name__)


def parse_sizes(text: str) -> list[float]:
    out = []
    for part in str(text).replace(";", ",").split(","):
        try:
            v = float(part)
        except ValueError:
            continue
        if 0.1 <= v <= 1.0 and v not in out:
            out.append(v)
    return out


def parse_names(text: str) -> list[str]:
    return [p.strip() for p in str(text).split(",") if p.strip()]


def arm_name(pattern: str, size: float) -> str:
    return f"{pattern}@{size:g}"


class PatternTuner:
    def __init__(self, settings: TrainingSettings, log_: TripLog | None = None,
                 rng: random.Random | None = None, valid_patterns=None):
        self.settings = settings
        self.log = log_ or TripLog()
        self.rng = rng or random.Random()
        self.valid = set(valid_patterns) if valid_patterns is not None else None
        self.rates: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        for rec in self.log.read():
            self.observe(rec)

    def observe(self, rec: TripRecord) -> None:
        if rec.fair():
            self.rates[rec.field][rec.arm()].append(rec.rate)

    def arms(self, slot: FieldSlot, ai_label: str = "ai") -> list[tuple[str, float]]:
        """``ai_label`` names AI gather fields in the log ("ai:hop", "ai:pattern")."""
        sizes = parse_sizes(self.settings.tune_sizes) or [slot.size]
        if slot.pattern == "ai":
            if ai_label.endswith(":hop"):
                return [(ai_label, slot.size)]     # hopping has no size to tune
            patterns = [ai_label]
        else:
            patterns = [p for p in parse_names(self.settings.tune_patterns)
                        if self.valid is None or p in self.valid] or [slot.pattern]
        return [(p, s) for p in patterns for s in sizes]

    def choose(self, slot: FieldSlot, ai_label: str = "ai") -> FieldSlot:
        arms = self.arms(slot, ai_label)
        seen = self.rates.get(slot.name, {})
        trials = {a: len(seen.get(arm_name(*a), [])) for a in arms}
        need = [a for a in arms if trials[a] < self.settings.min_trials]
        if need:
            own = (arms[0][0] if slot.pattern == "ai" else slot.pattern, slot.size)
            pick = min(need, key=lambda a: (trials[a], a != own))
            why = "trying"
        elif self.rng.random() < self.settings.explore:
            pick, why = self.rng.choice(arms), "exploring"
        else:
            pick = max(arms, key=lambda a: mean(seen[arm_name(*a)]))
            why = "best so far"
        log.info("Tuner: %s with %s size %g (%s)", slot.name, pick[0], pick[1], why)
        pattern = "ai" if slot.pattern == "ai" else pick[0]
        return replace(slot, pattern=pattern, size=pick[1])

    def report(self) -> str:
        if not self.rates:
            return "No fair gather trips logged yet."
        lines = []
        for fld in sorted(self.rates):
            arms = self.rates[fld]
            best = max(arms, key=lambda a: mean(arms[a]))
            lines.append(f"{fld}:")
            for a in sorted(arms, key=lambda a: -mean(arms[a])):
                mark = "  <- best" if a == best else ""
                lines.append(f"  {a:<22} {len(arms[a]):>3} trips  "
                             f"{mean(arms[a]):5.1f} % of a bag of honey/min{mark}")
        return "\n".join(lines)


def token_report(records: list[TripRecord]) -> str:
    """Tokens taken per trip on average, by kind (to see boosting improve)."""
    if not records:
        return "No gather trips logged yet."
    totals: dict[str, int] = defaultdict(int)
    for r in records:
        for k, n in r.tokens.items():
            totals[k] += n
    if not totals:
        return f"{len(records)} trips, no tokens taken."
    parts = [f"{k} {n / len(records):.1f}" for k, n in sorted(totals.items(), key=lambda kv: -kv[1])]
    return f"Tokens per trip over {len(records)} trips: " + ", ".join(parts)
