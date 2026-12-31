"""Decides which planter goes where, and for how long.

The settings are those of Revolution Macro's Auto-Planters: nectar goals in
percent and in order of priority, how many cycles build nectars that are short
and how many top up the others, allowed planters and fields, and when to
harvest. Revolution doesn't publish how it picks, so the picking and the harvest
times are those of Natro Macro's Planters+ (GPL-3.0, NatroTeam: ba_planter,
ba_getLastField, ba_getNextPlanter, ba_SavePlacedPlanter).
Its estimate of the nectar leaves out the growth speed, which counts (live).

A schedule made by hand either goes through its planters in order, or by the
clock, which is Revolution's Clock mode with a day for its duration.

Nothing in here looks at the screen or presses a key.
"""

from __future__ import annotations

import time
from collections.abc import Collection
from dataclasses import asdict, dataclass, field, fields

from .config import GatherSettings, PlanterSettings, PlanterTrack
from .core.nectar import drained
from .planterdata import FIELD_PLANTERS, NECTAR_FIELDS

CYCLES = 3                              # the game lets you have three planters out
FIELD_NECTAR = {f: n for n, fields in NECTAR_FIELDS.items() for f in fields}
PERCENT_PER_HOUR = 100.0 / 24.0         # nectar an hour is worth, times bonus and growth speed
OVERFULL = 110.0                        # a planter that would take a nectar past this is a waste
GLITTER = 0.75                          # of the time left, once Glitter is used (Natro)
DAY = 24.0
LEAST = 0.25                            # hours of its time by the clock a planter must have left


@dataclass
class Planted:
    """A planter that is out in a field. Times are wall clock seconds."""

    planter: str
    field: str
    placed: float
    harvest_at: float
    percent: float = 0.0                # nectar we expect from it
    upkeep: bool = False                # placed to top up a nectar that had reached its goal
    grown: bool = False                 # leave it until it's fully grown, however long it takes
    interrupt: bool = False             # cut a gather trip short for it
    glitter: bool = False               # it's still to get a Glitter
    by_clock: bool = False              # harvested at a time of the day, however it has grown

    @property
    def nectar(self) -> str:
        return FIELD_NECTAR[self.field]

    def sprinkled(self, now: float) -> None:
        """Glitter was used on it."""
        self.glitter = False
        if not self.by_clock:
            self.harvest_at = now + max(0.0, self.harvest_at - now) * GLITTER


@dataclass
class Plan:
    """What to place next."""

    planter: str
    field: str
    hours: float
    upkeep: bool = False
    grown: bool = False
    interrupt: bool = False
    glitter: bool = False
    ends: float | None = None           # wall clock seconds, if it's to be harvested then

    @property
    def nectar(self) -> str:
        return FIELD_NECTAR[self.field]

    def planted(self, now: float) -> Planted:
        nectar, speed, _ = traits(self.planter, self.field)
        return Planted(self.planter, self.field, now, self.ends or now + self.hours * 3600,
                       round(self.hours * nectar * speed * PERCENT_PER_HOUR, 1),
                       self.upkeep, self.grown, self.interrupt, self.glitter,
                       self.ends is not None)


@dataclass
class Garden:
    """The three cycles, and the field each nectar was last grown in."""

    cycles: list[Planted | None] = field(default_factory=lambda: [None] * CYCLES)
    last_field: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, data: dict | None) -> Garden:
        data = data or {}
        known = {f.name for f in fields(Planted)}
        out = cls(last_field=dict(data.get("last_field", {})))
        for i, p in enumerate(data.get("cycles", [])[:CYCLES]):
            if not p:
                continue
            # Noted by another version: what it doesn't know mustn't lose the planter.
            try:
                planted = Planted(**{k: v for k, v in p.items() if k in known})
            except TypeError:
                continue
            if any(row[0] == planted.planter for row in FIELD_PLANTERS.get(planted.field, ())):
                out.cycles[i] = planted
        return out

    def dump(self) -> dict:
        return {"cycles": [asdict(p) if p else None for p in self.cycles],
                "last_field": self.last_field}

    @property
    def out(self) -> list[Planted]:
        return [p for p in self.cycles if p]

    def expected(self, nectar: str) -> float:
        return sum(p.percent for p in self.out if p.nectar == nectar)

    def put(self, i: int, planted: Planted, together: bool = True) -> None:
        """Note a placed planter. ``together``: others due within ten minutes
        after it are harvested on the same trip, as Natro does."""
        self.cycles[i] = planted
        self.last_field[planted.nectar] = planted.field
        for p in self.out if together else ():
            if planted.harvest_at < p.harvest_at < planted.harvest_at + 600:
                p.harvest_at = planted.harvest_at


def traits(planter: str, field_name: str) -> tuple[float, float, float]:
    """Nectar bonus, growth speed and hours to full growth of a planter there."""
    return next(row[1:] for row in FIELD_PLANTERS[field_name] if row[0] == planter)


def pair(planter: str, field_name: str) -> str:
    return f"{planter} in {field_name}"


def best_planter(cfg: PlanterSettings, field_name: str, unusable: Collection[str] = ()) -> str | None:
    """The best allowed planter for a field that isn't ``unusable`` (out, or not owned)."""
    for name, *_ in FIELD_PLANTERS[field_name]:
        if cfg.allowed_planters.get(name) and name not in unusable \
                and pair(name, field_name) not in cfg.blocked:
            return name
    return None


def gathered(cfg: PlanterSettings, gather: GatherSettings, farmed: tuple[str, ...] = ()) -> tuple[str, ...]:
    """The fields we gather in whose nectar is grown there and nowhere else, so
    that the bees sip more of it from the planter. ``farmed``: where we go for a
    material (materials.where), if we do."""
    if not cfg.where_gathering or cfg.mode != "auto" or gather.disable_gathering:
        return ()
    fields = farmed or [s.name for s in (gather.fields if gather.rotate_fields else gather.fields[:1])]
    return tuple(dict.fromkeys(f for f in fields if f in FIELD_NECTAR))


def next_field(cfg: PlanterSettings, nectar: str, last: str | None, busy: Collection[str],
               unusable: Collection[str] = (), here: Collection[str] = ()) -> str | None:
    """The field after ``last`` for this nectar that a planter can go in now.
    ``here``: the fields from ``gathered``."""
    fields = NECTAR_FIELDS[nectar]
    ours = [f for f in fields if f in here]
    start = fields.index(last) + 1 if last in fields else 0
    for f in fields[start:] + fields[:start]:
        allowed = f in ours if ours else cfg.allowed_fields.get(f)
        if allowed and f not in busy and best_planter(cfg, f, unusable):
            return f
    return None


def grow_hours(cfg: PlanterSettings, planter: str, field_name: str, have: float,
               goal: float) -> float:
    """How long to leave a planter, when ``have`` percent is there or on its way."""
    nectar, speed, full = traits(planter, field_name)
    if cfg.harvest == "full":
        return full
    to_cap = max(0.25, max(0.0, 100 - have) / nectar * 0.24 / speed)
    if nectar * speed < 1.2:
        auto = min(to_cap, 0.5)
    elif goal > have and have <= 90:
        auto = full
        if have > 0:
            auto = (goal - have + 100 / have * nectar * speed) / nectar * 0.24 / speed
    else:
        auto = to_cap
    more = 1 + 1 / (nectar * speed)
    hours = min(full, auto * more, to_cap * more)
    # Natro's own times can go over what it calls overfull, and it then
    # harvests the planter it has just placed.
    hours = min(hours, max(0.25, (OVERFULL - have) / (nectar * speed * PERCENT_PER_HOUR)))
    if cfg.harvest == "hours":
        hours = min(full, max(cfg.min_hours, min(cfg.max_hours, hours)))
    return hours


def choose(cfg: PlanterSettings, garden: Garden, levels: dict[str, float],
           unusable: Collection[str] = (), taken: Collection[str] = (),
           here: Collection[str] = ()) -> Plan | None:
    """The next planter to place, or None if there's none to place now.

    ``unusable`` planters we don't have, ``taken`` fields have one we don't know of,
    ``here`` are the fields from ``gathered``.
    """
    if len(garden.out) >= CYCLES:
        return None
    busy = {p.field for p in garden.out} | set(taken)
    gone = {p.planter for p in garden.out} | set(unusable)
    have = {g.nectar: levels.get(g.nectar, 0.0) + garden.expected(g.nectar) for g in cfg.goals}
    goals = [g for g in cfg.goals if g.percent > 0]
    upkeep = sum(p.upkeep for p in garden.out)

    def plan(goal, topping_up: bool) -> Plan | None:
        f = next_field(cfg, goal.nectar, garden.last_field.get(goal.nectar), busy, gone, here)
        if f is None:
            return None
        planter = best_planter(cfg, f, gone)
        return Plan(planter, f, grow_hours(cfg, planter, f, have[goal.nectar], goal.percent),
                    topping_up, cfg.harvest == "full")

    if len(garden.out) - upkeep < cfg.build_nectars:
        # Highest priority first, and one planter each before anything gets a second.
        short = [g for g in goals if have[g.nectar] < g.percent]
        growing = {p.nectar for p in garden.out}
        for g in sorted(short, key=lambda g: g.nectar in growing):
            if found := plan(g, False):
                return found
    if upkeep < cfg.maintain_nectars:
        reached = [g for g in goals if g.percent <= have[g.nectar] <= 90]
        for g in sorted(reached, key=lambda g: have[g.nectar]):
            if found := plan(g, True):
                return found
    return None


def early(cfg: PlanterSettings, garden: Garden, levels: dict[str, float],
          here: Collection[str] = ()) -> list[int]:
    """Cycles to harvest early (automatic only): their nectar would go to waste, or
    it's to be grown in a field from ``gathered`` and they're in another."""
    if cfg.mode != "auto" or cfg.harvest == "full":
        return []
    ours = {FIELD_NECTAR[f] for f in here}
    out = []
    for i, p in enumerate(garden.cycles):
        if p and p.nectar in ours and p.field not in here:
            out.append(i)
            continue
        if cfg.harvest != "auto":
            continue
        level = levels.get(p.nectar, 0.0) if p else 0.0
        if level > 99 or level > 90 and level + garden.expected(p.nectar) > 110:
            out.append(i)
    return out


def problems(cfg: PlanterSettings, here: Collection[str] = ()) -> list[str]:
    """Why no planter can be placed with these settings, in words for the player."""
    if not any(cfg.allowed_planters.values()):
        return ["Choose which planters you have first."]
    if cfg.mode == "manual":
        tracks = [t for c in cfg.cycles for t in c.tracks]
        if not tracks:
            return ["The schedule is empty. Add a planter to one of the cycles."]
        return [] if any(cfg.allowed_planters.get(t.planter) for t in tracks) else [
            "You don't have any of the planters in the schedule."]
    out = []
    if not any(cfg.allowed_fields.values()):
        out.append("All fields are disabled. Enable at least one field.")
    goals = [g.nectar for g in cfg.goals if g.percent > 0]
    if not goals:
        out.append("All nectar goals are zero. Set at least one above 0%.")
    if cfg.harvest == "hours" and cfg.min_hours > cfg.max_hours:
        out.append("The minimum hours are more than the maximum hours.")
    if not out:
        none = [n for n in goals if next_field(cfg, n, None, (), here=here) is None]
        if none:
            out.append(f"No planter and field left for {', '.join(none)}. "
                       "Enable one of its fields and a planter for it, or set its goal to 0%.")
    return out


def next_track(cfg: PlanterSettings, cycle: int, at: int, garden: Garden,
               unusable: Collection[str] = (), taken: Collection[str] = ()):
    """(place in the cycle, Plan) of the next track of a schedule made by hand,
    or None. Skips tracks with a planter the player doesn't have, or whose planter
    or field is in use elsewhere."""
    tracks = cfg.cycles[cycle].tracks if cycle < len(cfg.cycles) else []
    for step in range(len(tracks)):
        i = (at + step) % len(tracks)
        t = tracks[i]
        if not _usable(cfg, t, garden, unusable, taken):
            continue
        full = traits(t.planter, t.field)[2]
        grown = not 0 < t.hours < full
        return i, Plan(t.planter, t.field, full if grown else t.hours, False, grown, t.interrupt,
                       t.glitter)
    return None


def _usable(cfg: PlanterSettings, t: PlanterTrack, garden: Garden, unusable: Collection[str],
            taken: Collection[str]) -> bool:
    return bool(cfg.allowed_planters.get(t.planter)) and t.planter not in unusable \
        and t.field not in taken \
        and not any(t.planter == p.planter or t.field == p.field for p in garden.out)


def track_hours(t: PlanterTrack) -> float:
    """How long a track takes on a schedule by the clock."""
    return t.hours or traits(t.planter, t.field)[2] * (GLITTER if t.glitter else 1.0)


def hour_of(now: float) -> float:
    """Hours since midnight on this PC."""
    t = time.localtime(now)
    return t.tm_hour + t.tm_min / 60 + t.tm_sec / 3600


def clock_track(cfg: PlanterSettings, cycle: int, now: float, garden: Garden,
                unusable: Collection[str] = (), taken: Collection[str] = ()):
    """As :func:`next_track`, for a schedule by the clock: the track whose time it is.

    One with set hours is harvested when they're over, also if it was placed late. One
    until it's fully grown gets its whole time, so it only starts in the first half: later
    it would take up the time of those after it."""
    tracks = cfg.cycles[cycle].tracks if cycle < len(cfg.cycles) else []
    hour, found = hour_of(now), []
    for i, t in enumerate(tracks):
        takes = track_hours(t)
        left = takes - (hour - t.start) % DAY
        if left >= (LEAST if t.hours else takes / 2):
            found.append((left, i, t))
    for left, i, t in sorted(found, key=lambda one: one[:2]):
        if not _usable(cfg, t, garden, unusable, taken):
            continue
        if t.hours:
            return i, Plan(t.planter, t.field, left, False, False, t.interrupt, t.glitter,
                           now + left * 3600)
        return i, Plan(t.planter, t.field, traits(t.planter, t.field)[2], False, True,
                       t.interrupt, t.glitter)
    return None


def clashes(cfg: PlanterSettings) -> list[str]:
    """What can't go as a schedule by the clock says, in words for the player."""
    if cfg.mode != "manual" or not cfg.follow_clock:
        return []
    tracks = [(i, t) for i, c in enumerate(cfg.cycles[:CYCLES]) for t in c.tracks
              if cfg.allowed_planters.get(t.planter)]
    out = []
    for nth, (row, a) in enumerate(tracks):
        for other, b in tracks[nth + 1:]:
            if (b.start - a.start) % DAY >= track_hours(a) \
                    and (a.start - b.start) % DAY >= track_hours(b):
                continue
            if row == other:
                out.append(f"Cycle {row + 1}: {pair(a.planter, a.field)} and "
                           f"{pair(b.planter, b.field)} overlap.")
            elif a.planter == b.planter or a.field == b.field:
                same = f"the {a.planter} planter" if a.planter == b.planter else a.field
                out.append(f"Cycles {row + 1} and {other + 1} both want {same} at the same time.")
    return out


@dataclass
class Bar:
    """One planter in the forecast, in hours from now."""

    cycle: int
    start: float
    end: float
    planter: str
    field: str


def forecast(cfg: PlanterSettings, garden: Garden, levels: dict[str, float], now: float,
             hours: float, at: Collection[int] = (0,) * CYCLES, here: Collection[str] = ()
             ) -> tuple[list[Bar], dict[str, list[float]]]:
    """What will be planted over the next ``hours``, and each nectar's percent
    every quarter of an hour, if every trip works out."""
    garden = Garden.load(garden.dump())
    levels, at = dict(levels), list(at)
    bars: list[Bar] = []
    open_bars: dict[int, Bar] = {}
    course: dict[str, list[float]] = {g.nectar: [] for g in cfg.goals}

    def show(i: int, p: Planted, t: float) -> None:
        bar = Bar(i, t, min(hours, (p.harvest_at - now) / 3600), p.planter, p.field)
        bars.append(bar)
        open_bars[i] = bar

    for i, p in enumerate(garden.cycles):
        if p:
            show(i, p, 0.0)
    for quarter in range(int(hours * 4)):
        t = quarter / 4
        clock = now + t * 3600
        now_due = early(cfg, garden, levels, here)
        for i, p in enumerate(garden.cycles):
            if p and (p.harvest_at <= clock or i in now_due):
                levels[p.nectar] = min(100.0, levels.get(p.nectar, 0.0) + p.percent)
                open_bars[i].end = t
                garden.cycles[i] = None
        for i in range(CYCLES):
            if garden.cycles[i]:
                continue
            if cfg.mode == "manual":
                found = clock_track(cfg, i, clock, garden) if cfg.follow_clock \
                    else next_track(cfg, i, at[i], garden)
                if found:
                    at[i], plan = found[0] + 1, found[1]
            else:
                plan = found = choose(cfg, garden, levels, here=here)
            if found:
                planted = plan.planted(clock)
                if planted.glitter:
                    planted.sprinkled(clock)
                garden.put(i, planted, cfg.mode == "auto" and cfg.harvest == "auto")
                show(i, garden.cycles[i], t)
        for n, line in course.items():
            line.append(levels.get(n, 0.0))
            levels[n] = drained(levels.get(n, 0.0), 0.25)
    return [b for b in bars if b.end > b.start], course
