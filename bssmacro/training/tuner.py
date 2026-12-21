"""Learn, per field, which AI gather style makes honey fastest.

Each style ("smart", "hop") is an "arm". Every arm gets ``min_trials``
trips first; after that the macro mostly gathers with the style whose trips
made honey fastest (backpack % converted per minute of the whole cycle, see
:attr:`TripRecord.rate`), and with chance ``explore`` tries another one, so a
style that got unlucky early still gets a second look. Only fair trips count
(see :meth:`TripRecord.fair`): trips cut short by a disconnect or another
task, or gathered in a boosted field, are skipped.
"""

from __future__ import annotations

import logging
import random
from collections import defaultdict
from dataclasses import replace
from statistics import mean

from ..config import AI_STYLES, FieldSlot, TrainingSettings
from .triplog import TripLog, TripRecord

log = logging.getLogger(__name__)


def parse_names(text: str) -> list[str]:
    return [p.strip() for p in str(text).split(",") if p.strip()]


def arm_name(style: str) -> str:
    return f"ai:{style}"


class StyleTuner:
    def __init__(self, settings: TrainingSettings, log_: TripLog | None = None,
                 rng: random.Random | None = None):
        self.settings = settings
        self.log = log_ or TripLog()
        self.rng = rng or random.Random()
        self.rates: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        for rec in self.log.read():
            self.observe(rec)

    def observe(self, rec: TripRecord) -> None:
        if rec.fair():
            self.rates[rec.field][rec.arm()].append(rec.rate)

    def arms(self) -> list[str]:
        return [s for s in parse_names(self.settings.tune_styles) if s in AI_STYLES] \
            or list(AI_STYLES)

    def choose(self, slot: FieldSlot, current: str = "smart") -> FieldSlot:
        """``current`` is the style the field would use without tuning."""
        arms = self.arms()
        seen = self.rates.get(slot.name, {})
        trials = {a: len(seen.get(arm_name(a), [])) for a in arms}
        need = [a for a in arms if trials[a] < self.settings.min_trials]
        if need:
            pick = min(need, key=lambda a: (trials[a], a != current))
            why = "trying"
        elif self.rng.random() < self.settings.explore:
            pick, why = self.rng.choice(arms), "exploring"
        else:
            pick = max(arms, key=lambda a: mean(seen[arm_name(a)]))
            why = "best so far"
        log.info("Tuner: %s with AI %s (%s)", slot.name, pick, why)
        return replace(slot, style=pick)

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
