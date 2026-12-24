"""One scoreboard for live rounds: a pass or fail per field on five checks.

Everything is read from the macro's own log, so any round can be scored, also
one played before this existed. The checks, in the order of a trip:

1. **arrive**: the first try lands in the right field;
2. **stay**: it never leaves the flowers, falls or dies;
3. **tokens**: it picks up at least :data:`TOKENS_A_MINUTE`;
4. **moving**: it never gets stuck, stands about or keeps bumping into things;
5. **home**: the walk home finds our hive, so the pollen isn't lost (stump goes home by reset).

A check that never got its turn (no walk home after a fall) is "untested",
which is not a pass. A field passes when every check in :data:`COUNTED` was
tested and none of them failed on any visit. One exception: dying to the Coconut Crab is fine (andrew, Dec 22:
nobody should macro Coconut while it's there), so such a trip counts only up
to that point, and what it leaves untested doesn't hold the field back.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from .. import constants

CHECKS = ("arrive", "stay", "tokens", "moving", "home")
# Slow tokens are shown, but a field passes without them for now: getting there
# and staying in come first (andrew, Dec 22). Add "tokens" to count them again.
COUNTED = ("arrive", "stay", "moving", "home")
TITLES = {"arrive": "Arrives", "stay": "Stays in", "tokens": "Tokens",
          "moving": "Never stuck", "home": "Gets home"}

# The log's count of tokens *seen* takes one token for several (it is counted
# anew whenever the finder loses it for two looks), so a share of it would be
# wrong. Good trips pick up 34 to 50 a minute (rounds 9, 11 and final17, Dec 22).
TOKENS_A_MINUTE = 30.0
SHORT_TRIP = 20.0       # seconds: no trip should be this short, or can be judged on tokens
STILL_A_MINUTE = 5.0    # seconds a minute stood still before it counts as stuck
BUMPS, BUMP_SECONDS = 4, 15.0   # this many walls within this long is being stuck too

# What gets fixed first: getting there, staying in and getting home. More tokens
# comes later (andrew, Dec 22). Within a step, what costs more and happens more
# often leads: a fall loses the whole bag and the rest of the trip.
STEP = {"arrive": 1, "stay": 1, "home": 1, "moving": 2, "tokens": 3}
COST = {"stay": 5, "home": 4, "arrive": 4, "moving": 1, "tokens": 1}


@dataclass
class Failure:
    field: str
    check: str
    cause: str
    at: str                 # time of day in the log


@dataclass
class Visit:
    """One trip to one field."""

    field: str
    began: str
    results: dict[str, bool] = field(default_factory=dict)      # check -> passed
    failures: list[Failure] = field(default_factory=list)
    gathering: str | None = None    # when gathering began
    seconds: float = 0.0            # spent gathering
    tokens: int | None = None       # None: the log doesn't say
    separate: tuple[int, int] | None = None     # real tokens seen, and how many it took
    walking_home: bool = False
    lost_why: str = ""              # what the walk said just before it gave up
    bumps: list[float] = field(default_factory=list)
    crab: bool = False              # the Coconut Crab was seen
    excused: bool = False           # ... and ended the trip

    @property
    def tokens_a_minute(self) -> float | None:
        if self.tokens is None or self.seconds < SHORT_TRIP:
            return None
        return self.tokens * 60 / self.seconds

    def fail(self, check: str, cause: str, at: str) -> list[Failure]:
        """Note a failure; returns it, or nothing if this visit already had it."""
        self.results[check] = False
        if any(f.check == check and f.cause == cause for f in self.failures):
            return []
        self.failures.append(Failure(self.field, check, cause, at))
        return self.failures[-1:]

    def passed(self, check: str) -> None:
        """Unless it failed already."""
        self.results.setdefault(check, True)


def _seconds(clock: str) -> float:
    h, m, s = clock.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def _between(a: str, b: str) -> float:
    """Seconds from one time of day to the next (rounds run past midnight)."""
    return (_seconds(b) - _seconds(a)) % 86400


_LINE = re.compile(r"^(\d\d:\d\d:\d\d) (\w+)\s+(.*)$")
_OUT = re.compile(r"Travelling: hive_to_(.+?)(?: \(cannon\))?$")
_HOME = re.compile(r"Travelling: .+_to_hive(?: \(cannon\))?$|Going home from .+ by reset ")
_CHECK = re.compile(r"Trip check .+?: tokens taken (\{.*?\});(?:.*standing still ([\d.]+) s)?")
_SEPARATE = re.compile(r"; separate tokens (\d+), taken (\d+)")
_DIED = "died or was thrown out of the field"
_WHY_LOST = (("No flowers in sight", _DIED), ("Died: ", _DIED), ("Never found our place", _DIED),
             ("Lost sight of the flowers", "fell or lost its place"),
             ("we're in another field", "fell into another field"),
             ("Can't read the screen", "couldn't read the screen"))


class Scorer:
    """Reads a log line by line, so a round can also be scored while it runs."""

    def __init__(self) -> None:
        self.visits: list[Visit] = []
        self.visit: Visit | None = None     # the one under way

    def feed(self, line: str) -> list[Failure]:
        """Take one log line; returns the failures it shows."""
        m = _LINE.match(line.rstrip("\n"))
        if not m or m[2] == "DEBUG":
            return []
        at, level, text = m.groups()
        v = self.visit
        if out := _OUT.match(text):
            # A second try at a field we didn't reach is still the same visit.
            if v is None or v.field != out[1] or v.gathering:
                self.visit = Visit(out[1], at)
                self.visits.append(self.visit)
            return []
        return [] if v is None else self._read(v, at, level, text)

    def _read(self, v: Visit, at: str, level: str, text: str) -> list[Failure]:
        if text.startswith(f"Didn't reach {v.field} "):
            if text.endswith("; resetting."):       # that trip is over; older versions tried again
                self.visit = None
            return v.fail("arrive", "missed the field", at)
        if text.startswith("Couldn't reach the cannon after "):
            self.visit = None
            return v.fail("arrive", "never reached the cannon", at)
        if text.startswith("Gathering in "):
            v.gathering = at
            v.passed("arrive")
        elif text.startswith("Off the field"):
            return v.fail("stay", "stepped off the edge", at)
        elif text.startswith("Stuck at"):
            return v.fail("moving", "got stuck", at)
        elif text.startswith("Blocked "):
            v.bumps = [b for b in v.bumps if (_seconds(at) - b) % 86400 <= BUMP_SECONDS]
            v.bumps.append(_seconds(at))
            if len(v.bumps) >= BUMPS:
                return v.fail("moving", "kept bumping into something", at)
        elif text.startswith("Leaving "):
            return self._left(v, at, text.partition(": ")[2])
        elif trip := _CHECK.match(text):
            return self._trip(v, at, trip)
        elif _HOME.match(text):
            v.walking_home = True
        elif text.startswith("Couldn't walk back to the hive"):
            v.walking_home = False
            return v.fail("home", "walk home missed the hive", at)
        elif text.startswith("Converting honey"):
            if v.walking_home:
                v.passed("home")
            self.visit = None
        elif level == "ERROR" and text.startswith("Task failed"):
            self.visit = None
            return v.fail("moving", "the macro crashed", at)
        elif text.startswith("The Coconut Crab is at"):
            v.crab = True
        else:
            v.lost_why = next((why for said, why in _WHY_LOST if said in text), v.lost_why)
        return []

    @staticmethod
    def _left(v: Visit, at: str, reason: str) -> list[Failure]:
        v.seconds = _between(v.gathering, at) if v.gathering else 0.0
        if reason.startswith("walked off the field"):
            # Versions that don't look for the crab yet only show the death.
            if v.field == "coconut" and (v.crab or v.lost_why == _DIED):
                v.excused = True
                return []
            return v.fail("stay", v.lost_why or "walked off the field", at)
        if not reason.startswith(("stopped", "disconnected")):
            if v.seconds >= SHORT_TRIP:
                v.passed("stay")
        if reason.startswith("no honey coming in"):
            return v.fail("stay", "no honey coming in, so not in the field", at)
        if reason.startswith("backpack stopped changing"):
            return v.fail("moving", "stopped collecting pollen", at)
        if reason.startswith(("backpack", "convert rule")) and v.seconds < SHORT_TRIP:
            # An empty bag read as full (mushroom, mountain top; round 11).
            return v.fail("stay", "left too soon", at)
        return []

    @staticmethod
    def _trip(v: Visit, at: str, trip: re.Match) -> list[Failure]:
        if v.excused:
            return []
        new = []
        if both := _SEPARATE.search(trip.string):
            v.separate = int(both[1]), int(both[2])
        v.tokens = sum(ast.literal_eval(trip[1]).values())
        if v.tokens_a_minute is not None:
            if v.tokens_a_minute < TOKENS_A_MINUTE:
                new += v.fail("tokens", "picked up too few tokens", at)
            v.passed("tokens")
        if trip[2] and float(trip[2]) > STILL_A_MINUTE:
            new += v.fail("moving", "stood still", at)
        v.passed("moving")
        return new


@dataclass
class Row:
    """One field over all its visits."""

    field: str
    visits: list[Visit]

    def tried(self, check: str) -> list[bool]:
        return [v.results[check] for v in self.visits if check in v.results]

    def result(self, check: str) -> bool | None:
        """True: passed on every visit that tested it; None: untested."""
        tried = self.tried(check)
        return all(tried) if tried else None

    @property
    def excused(self) -> bool:
        return any(v.excused for v in self.visits)

    @property
    def passed(self) -> bool:
        results = [self.result(c) for c in COUNTED]
        return False not in results and (None not in results or self.excused)

    @property
    def tokens_a_minute(self) -> float | None:
        rated = [v for v in self.visits if v.tokens_a_minute is not None]
        seconds = sum(v.seconds for v in rated)
        return sum(v.tokens for v in rated) * 60 / seconds if seconds else None


    @property
    def share_taken(self) -> float | None:
        """Percent taken of the tokens seen, each counted once. Shown, not
        judged: no live round has been played with this count yet."""
        both = [v.separate for v in self.visits if v.separate]
        seen = sum(b[0] for b in both)
        return 100 * sum(b[1] for b in both) / seen if seen else None


@dataclass
class Problem:
    """One cause of failure on one field."""

    field: str
    check: str
    cause: str
    times: int
    visits: int
    at: list[str]

    @property
    def weight(self) -> float:
        return COST[self.check] * self.times / self.visits


class Scoreboard:
    def __init__(self, visits: Iterable[Visit], fields: Iterable[str] = ()):
        """``fields``: what the round set out to test (default: all 17)."""
        self.visits = [v for v in visits if v.results]
        self.fields = list(fields) or list(constants.FIELDS)
        self.fields += [f for f in dict.fromkeys(v.field for v in self.visits)
                        if f not in self.fields]
        self.rows = [Row(f, [v for v in self.visits if v.field == f]) for f in self.fields]

    @property
    def problems(self) -> list[Problem]:
        """What went wrong, worst first."""
        found: dict[tuple, list[str]] = {}
        for v in self.visits:
            for f in v.failures:
                found.setdefault((f.field, f.check, f.cause), []).append(f.at)
        visits = Counter(v.field for v in self.visits)
        return sorted((Problem(*key, len(at), visits[key[0]], at) for key, at in found.items()),
                      key=lambda p: (STEP[p.check], -p.weight, CHECKS.index(p.check), p.field))

    @property
    def untested(self) -> list[tuple[str, str]]:
        return [(r.field, c) for r in self.rows for c in COUNTED
                if r.result(c) is None and not r.excused]

    @property
    def clean(self) -> bool:
        """Every one of the 17 fields visited, and every counted check passed."""
        return set(constants.FIELDS) <= {r.field for r in self.rows if r.passed} \
            and all(r.passed for r in self.rows)

    # ------------------------------------------------------------- words
    @staticmethod
    def _word(check: str, result: bool | None, words: dict) -> str:
        return "slow" if check == "tokens" and result is False else words[result]

    def summary(self) -> str:
        good = sum(r.passed for r in self.rows)
        return f"{good} of {len(self.rows)} fields pass" + (
            ": a clean round." if self.clean else ".")

    def _crab(self) -> list[str]:
        times = sum(v.excused for v in self.visits)
        return [f"The Coconut Crab ended {times} trip{'s' * (times > 1)}; that doesn't count."] \
            if times else []

    def report(self) -> str:
        """The scoreboard as text for a terminal."""
        words = {True: "pass", False: "FAIL", None: "-"}
        lines = [f"{'':14s}" + "".join(f"{TITLES[c]:>13s}" for c in CHECKS) + f"{'per min':>9s}{'% taken':>9s}"]
        for r in self.rows:
            rate, share = r.tokens_a_minute, r.share_taken
            lines.append(f"{r.field:14s}" + "".join(f"{self._word(c, r.result(c), words):>13s}" for c in CHECKS)
                         + "".join(f"{'' if n is None else round(n):>9}" for n in (rate, share)))
        lines += ["", self.summary(), *self._crab()]
        if self.problems:
            lines += ["", "Fix in this order, one at a time:"]
            lines += [f"{n:3d}. {p.field}: {p.cause} ({p.times} of {p.visits} visits, "
                      f"at {', '.join(p.at)})" for n, p in enumerate(self.problems, 1)]
        if self.untested and not self.clean:
            lines += ["", "Untested: " + ", ".join(
                f"{f} ({TITLES[c].lower()})" for f, c in self.untested)]
        return "\n".join(lines)

    def markdown(self) -> str:
        """The scoreboard for a pull request."""
        marks = {True: "✅", False: "❌", None: "–"}
        lines = ["| Field | " + " | ".join(TITLES[c] for c in CHECKS) + " | Tokens a minute | % of seen taken |",
                 "|---" * (len(CHECKS) + 3) + "|"]
        for r in self.rows:
            rate, share = r.tokens_a_minute, r.share_taken
            lines.append(f"| {r.field} | " + " | ".join(self._word(c, r.result(c), marks) for c in CHECKS)
                         + "".join(f" | {'' if n is None else round(n)}" for n in (rate, share)) + " |")
        return "\n".join([*lines, "", self.summary(), *self._crab()])

    def to_dict(self) -> dict:
        return {
            "clean": self.clean,
            "summary": self.summary(),
            "results": {r.field: {"visits": len(r.visits), "tokens_a_minute": r.tokens_a_minute,
                                 "share_taken": r.share_taken,
                                 **{c: r.result(c) for c in CHECKS}} for r in self.rows},
            "problems": [dict(field=p.field, check=p.check, cause=p.cause, times=p.times,
                              visits=p.visits, at=p.at) for p in self.problems],
        }


def score_log(lines: Iterable[str], fields: Iterable[str] = ()) -> Scoreboard:
    scorer = Scorer()
    for line in lines:
        scorer.feed(line)
    return Scoreboard(scorer.visits, fields)
