"""Gathering: travel to a field, place sprinklers, gather there (the AI, or a fixed
pattern if the field has one) until it is time to leave, then go home and convert."""

from __future__ import annotations

import logging
import math
import random
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

from .. import constants, materials
from ..config import AI_STYLES, FieldSlot, PatternCard
from ..core import honey, layout, priority, vision
from ..core.tokens import CircleTokenDetector, create_detector, pick_target, priorities_for
from .. import training
from ..training.recorder import FrameRecorder
from ..training.triplog import TripLog, TripRecord
from ..training.tuner import StyleTuner
from .base import Task
from .fixed import follower
from .quests import GATHERED, QuestWatch, use_gumdrops, waits_for_us
from .stops import reachable
from .system import convert_due, use_due_items

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)


class LeaveField(Exception):
    """Raised inside a trip to end it; ``reason`` is logged and reported."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


ITEM_SECONDS = 1.0          # for an item used on a full bag to work


class GatherTrip:
    """Bookkeeping for one visit to one field."""

    CHECK_EVERY = 2.0  # seconds between backpack / interrupt checks

    def __init__(self, game: "Game", slot: FieldSlot):
        self.game = game
        self.slot = slot
        self.start = game.control.now()
        self.end: float | None = None       # when we left the field
        self._last_check = float("-inf")
        self._last_pct = -1
        self._last_change = self.start
        self._last_counter = None
        self._honey_at = self.start         # when honey was last seen coming in
        self.at_blooms = -math.inf          # when a petal quest last knew its place in the field
        self._no_honey = 0                  # looks in a row without
        self.honey_came = False             # seen at all: then we were in the field
        self._full = 0                      # readings in a row that say the bag is full
        self.backpack = 0
        self.first_pct: int | None = None   # first backpack reading (for the trip log)
        self.tokens: Counter = Counter()    # tokens detoured for, by kind
        self.seen: Counter = Counter()      # tokens the detector found, by kind (per look)
        self.skipped: Counter = Counter()   # in reach but not taken, by reason
        self.apart: tuple[int, int] | None = None   # separate tokens seen, and taken
        self.walks_home = constants.goes_home_by(slot.name, slot.return_method) == "walk"
        self.place_known = False            # the overview walk ended where it meant to
        # Where we put the saturator down, in studs from where the way home starts.
        self.saturator: tuple[float, float] | None = (0.0, 0.0)
        self.start_outside = False          # and that is beside the field, or right at its edge
        self.walking_out = False            # the trip is over: on the way back out to there
        self.idle: float | None = None      # seconds stood still (counted by the overview walk)
        self.stayed = 0.0                   # ... and by the last ring of a set, as we mean to
        self.aimless = 0.0                  # ... and walked with no token or ring to go to
        self.roamed: float | None = None    # share of the field it went over in a minute, on average
        self.rings: Counter = Counter()     # the Precise Bee's rings walked over, by colour
        self.haste: list[int] = []          # haste stacks seen at each check
        self._logged = float("-inf")        # when the honey was last logged
        self.recorder: FrameRecorder | None = None
        self.quests = QuestWatch(game, slot.name)

    def look_at_quests(self, walking: bool = False) -> bool:
        """Raise LeaveField if the quests are done with this field. Only call this
        standing still, when ``self.quests`` is due: it opens the quest log. While
        ``walking`` it only looks at the pinned one, and False says that won't do."""
        now = self.game.control.now
        began = now()
        done = self.quests.look(walking)
        if done is None:
            return False
        for name in "_honey_at", "_last_change":        # nothing to see meanwhile
            setattr(self, name, getattr(self, name) + now() - began)
        if done:
            # With next to nothing in the bag, the walk home and converting take
            # longer than it's worth: a reset is all the way home there is.
            if self.first_pct is not None and self.backpack < LITTLE_BAG:
                self.walks_home = False
                raise LeaveField(QUEST_RESET_REASON)
            raise LeaveField(QUEST_REASON)
        return True

    def elapsed(self) -> float:
        """Seconds in the field (the walk home and the hive don't count)."""
        return (self.game.control.now() if self.end is None else self.end) - self.start

    def check(self, force: bool = False, frame=None) -> None:
        """Raise LeaveField when any leave condition is met (``frame``: a
        picture taken just now, if there is one)."""
        g = self.game
        now = g.control.now()
        if not force and now - self._last_check < self.CHECK_EVERY:
            return
        self._last_check = now
        self._check_team()
        use_due_items(g, "in a field")
        use_gumdrops(g, self.slot.name)
        tokens = self._for_tokens()
        stay = tokens or g.field_boost.keeps_us(self.slot.name)
        longest = self.slot.gather_minutes * 60 or math.inf
        if self.elapsed() >= longest and not stay and not self._for_quest():
            raise LeaveField("time limit")
        frame = g.grab() if frame is None else frame
        if g.cfg.reconnect.enabled and vision.is_disconnected(frame):
            raise LeaveField(DISCONNECTED_REASON)
        if self.recorder is not None:
            self.recorder.offer(frame, self.slot.name, now)
        g.field_boost.in_field(self.slot.name, frame)
        g.field_items.in_field(self.slot.name, frame)
        buffs = getattr(getattr(g.mover, "speed", None), "buffs", None)
        if buffs is not None:
            self.haste.append(int(getattr(buffs, "haste", 0)))
        self._check_honey(frame, now)
        pct = vision.backpack_percent(frame, g.cfg.capture.backpack_offset)
        minutes = (now - g.last_convert) / 60
        if tokens and self.quests.dried_up():
            raise LeaveField(DRY_REASON)
        if pct is None:
            # Meter not visible (menu open, effect on screen): rely on time.
            self._last_change = now
            if convert_due(g, None, minutes) and not stay:
                raise LeaveField(f"convert rule ({minutes:.0f} min)")
        else:
            self.backpack = pct
            if self.first_pct is None:
                self.first_pct = pct
            if pct != self._last_pct:
                log.debug("Bag %d%%.", pct)
                self._last_pct, self._last_change = pct, now
            counter = vision.pollen_counter(frame)
            if vision.counter_changed(self._last_counter, counter, unknown=True):  # digits move
                self._last_change = now
            self._last_counter = counter
            if g.album is not None and g.cfg.capture.own_pictures and self._honey_at == now:
                g.album.offer(frame, self.slot.name, now)       # honey comes in: we are in the field
            self._log_honey(frame, pct, now)
            full_at = min(self.slot.max_backpack, g.cfg.convert.max_backpack)
            self._full = self._full + 1 if pct >= full_at else 0
            if self._full == 1 and not force:
                # One look can be wrong: 3 seconds into a trip with an empty
                # bag it said 100% (mushroom, live, Dec 22). Look again soon.
                self._last_check = now - self.CHECK_EVERY + 0.4
                return
            if self._full and use_due_items(g, "bag full"):
                # A Micro-Converter has emptied it: look again before going home.
                self._full, self._last_check = 0, now - self.CHECK_EVERY + ITEM_SECONDS
                return
            if pct >= self.slot.max_backpack and not stay:
                raise LeaveField(f"backpack {pct}%")
            if convert_due(g, pct, minutes) and not stay:
                raise LeaveField(f"convert rule ({pct}%, {minutes:.0f} min)")
            if now - self._last_change >= g.cfg.gather.stuck_timeout and pct < 95:
                raise LeaveField(LOST_REASON)
        if g.interrupt_check():
            # Live, Dec 28: three times to the next bugs for a quest by way of a walk home
            # and the balloon took 55 to 80 s each with an empty bag, a reset 13.
            if g.quests and self.first_pct is not None and self.backpack < LITTLE_BAG \
                    and now - g.last_balloon < BALLOON_EVERY:
                self.walks_home = False
                raise LeaveField(DUE_RESET_REASON)
            raise LeaveField("another task is due")

    def _check_team(self) -> None:
        """Leave if we help another account that wants us elsewhere."""
        team, cfg = self.game.team, self.game.cfg
        if not team.job():
            return
        wanted = team.field()
        reset = team.told_to_reset()
        if not reset and (wanted in (None, self.slot.name) or self.game.field_override):
            return
        if reset or (cfg.tad_sync if team.job() == "tad sync" else cfg.robo_bear).reset_to_field:
            team.was_reset()
            self.walks_home = False
            raise LeaveField(TEAM_RESET_REASON)
        raise LeaveField("the main account wants us elsewhere")

    def _for_quest(self) -> bool:
        """Whether to stay past the field's own time, as a quest isn't done with it: a full
        bag still sends us home. Live, Dec 28: Scavenge went home at 36% and 78% after ten
        minutes each, with the bag empty, and waited for the balloon."""
        return self.elapsed() < QUEST_MINUTES * 60 and self.quests.gathers()

    def _for_tokens(self) -> bool:
        """Whether a quest counts the tokens we pick up here. They count with a full bag
        too. But live, Dec 27, Bucko Bee's 740 blue boost tokens went from 0% to 40% in
        10 minutes and to 41% in the next 12: the bees seem to tire, and make tokens
        again after a short visit home, so we go there once they've dried up.
        Live, Dec 28, another trip for the last 13% cost 18 minutes; staying, about 5."""
        if not self.game.quest_tokens or not self.quests.only_tokens():
            return False
        return self.elapsed() < TOKEN_MINUTES * 60 \
            or self.elapsed() + self.quests.seconds_left() <= LAST_TOKEN_MINUTES * 60

    def _check_honey(self, frame, now: float) -> None:
        """Natro's "Inactive Honey": more than 30 s without honey coming in
        means we aren't in the field (or can't gather), however we got there.
        Only once its text has been seen, or a hidden one would end every trip.
        With a full bag it says nothing about where we are, and the reset would
        lose that bag (three times on Pineapple, live, Dec 24): walk home then.
        """
        g = self.game
        if vision.honey_coming_in(frame, few_bees=g.cfg.character.hive_bees < 25):
            g.honey_text_seen = self.honey_came = True
            self._honey_at, self._no_honey = now, 0
            return
        if self.backpack >= FULL_BAG and self._for_tokens():
            self._honey_at = now
            return
        self._honey_at = max(self._honey_at, self.at_blooms)
        self._no_honey += 1
        if (g.honey_text_seen and now - self._honey_at > NO_HONEY_SECONDS
                and self._no_honey >= NO_HONEY_LOOKS):
            raise LeaveField("backpack full, no more honey" if self.backpack >= FULL_BAG
                             else NO_HONEY_REASON)

    def _log_honey(self, frame, pct: int, now: float) -> None:
        """How the honey grows during a trip, also with a full bag: what tells
        how long staying in the field pays."""
        if now - self._logged < HONEY_LOG_SECONDS or not log.isEnabledFor(logging.DEBUG):
            return
        have = honey.honey_total(frame)
        if have is None:        # a digit is covered: the next check may see it
            return
        self._logged = now
        precise = getattr(self.game, "precision", None)
        log.debug("After %.0f s in the field: honey %s, bag %d%%, %d stacks", self.elapsed(),
                  f"{have:,}", pct, precise.have(now) if precise is not None else 0)


class GatherTask(Task):
    name = "gather"
    priority = 90

    def __init__(self):
        self.index = 0
        self.recorder: FrameRecorder | None = None
        self.tuner: StyleTuner | None = None
        self.guard: FieldGuard | None = None
        self.box: FieldBox | None = None
        self.fixed_at = float("-inf")
        self.pattern = None         # the fixed one of this trip's field, if it has one

    def enabled(self, game: "Game") -> bool:
        g = game.cfg.gather
        return bool(g.fields) and not g.disable_gathering

    def due(self, game: "Game") -> bool:
        return True

    def next_slot(self, game: "Game") -> FieldSlot:
        fields = game.cfg.gather.fields
        if game.field_override:
            same = [s for s in fields if s.name == game.field_override]
            return same[0] if same else _like(fields[0], game.field_override)
        wanted = game.team.field()
        if wanted and game.routes.has(f"hive_to_{wanted}"):
            same = [s for s in fields if s.name == wanted]
            return same[0] if same else _like(fields[0], wanted)
        farm = self._farm(game)
        if farm:
            same = [s for s in fields if s.name == farm]
            return same[0] if same else _like(fields[0], farm)
        if game.boosted_field and game.control.now() < game.boost_until \
                and game.routes.has(f"hive_to_{game.boosted_field}"):
            same = [s for s in fields if s.name == game.boosted_field]
            return same[0] if same else _like(fields[0], game.boosted_field)
        if game.quest_field and game.routes.has(f"hive_to_{game.quest_field}"):
            same = [s for s in fields if s.name == game.quest_field]
            return same[0] if same else _like(fields[0], game.quest_field)
        slot = fields[self.index % len(fields)]
        if game.cfg.gather.rotate_fields:
            self.index = (self.index + 1) % len(fields)
        return slot

    def _farm(self, game: "Game") -> str | None:
        """Where to go for the material we farm first. Before boosts and quests, or they
        would leave it no time, but in the field they ask for if that drops it too."""
        def can_go(field: str) -> bool:
            return reachable(game, f"hive_to_{field}")

        where = materials.where(game.cfg, can_go)
        if not where:
            return None
        boosted = game.boosted_field if game.control.now() < game.boost_until else None
        for field in boosted, game.quest_field:
            if field in materials.open_fields(game.cfg) and can_go(field):
                return field
        field = where[self.index % len(where)]
        self.index += 1
        return field

    def run(self, game: "Game") -> None:
        # Live (Dec 24) gathering stood still for want of a look up to 214 s in a
        # lap, while routes, which had this already, never waited 0.2 s for one.
        with priority.above_normal():
            self._trip(game)

    def _trip(self, game: "Game") -> None:
        cycle_start = game.control.now()
        slot = self.next_slot(game)
        tcfg = game.cfg.training
        if tcfg.auto_tune and not slot.walk.name:
            if self.tuner is None:
                self.tuner = StyleTuner(tcfg, TripLog(training.TRIP_LOG))
            slot = self.tuner.choose(slot, _style(game, slot))
        self.pattern = follower(game, slot)
        # A pattern has its own place for them. A test round wants to know if the game
        # takes one where we land.
        here = not (self.pattern and self.pattern.sprinklers) or game.check_arrival
        if not game.go_to_field(slot.name, sprinklers=here):
            # Without a route we cannot reach the field; avoid a tight loop.
            game.control.sleep(5)
            return
        how = f"pattern {self.pattern.name}" if self.pattern else f"AI {_style(game, slot)}"
        farming = materials.farms_in(game.cfg, slot.name)
        game.status(f"Gathering in {slot.name} ({how})"
                    + (f" for {game.cfg.material.first}" if farming else "")
                    + (f", waiting for {game.quest_waits}" if game.quest_waits else ""))
        if slot.turn_camera:
            game.mover.turn(slot.turn_camera)
        # A slightly higher camera keeps the saturator in view round the
        # player (drift correction) and shows tokens (AI). Levelled again
        # below so the route home plays with the usual view.
        overview = bool(game.cfg.ai.overview) or self.pattern is not None
        tilt = max(0, int(game.cfg.ai.overview_pitch if overview else game.cfg.ai.camera_tilt))
        game.mover.look_down(tilt)
        vision.set_view("overview" if overview else "tilted")
        trip = GatherTrip(game, slot)
        if tcfg.record_frames:
            if self.recorder is None:
                self.recorder = FrameRecorder(tcfg.record_every, tcfg.record_scale,
                                              tcfg.max_frames, training.FRAME_DIR)
            trip.recorder = self.recorder
        if game.cfg.gather.use_dipper:
            game.park_mouse()
            game.inp.mouse_down()
        self.guard = None
        self.box = FieldBox(game, slot.name) if slot.name in constants.FIELDS else None
        # Cannon landings vary by several studs, so the arrival spot isn't a
        # fix to learn the safe box from: only a saturator line-up is.
        self.fixed_at = float("-inf")
        if game.cfg.gather.field_guard_seconds > 0:
            self.guard = FieldGuard(game, trip, game.cfg.gather.field_guard_seconds)
            game.mover.guard = self.guard
        reason = "stopped"
        try:
            self._ai_gather(game, slot, trip)
        except LeaveField as leave:
            reason = leave.reason
        finally:
            game.mover.guard = None
            game.inp.mouse_up()
            game.inp.release_all()
            try:
                if trip.walks_home and reason not in ("stopped", DISCONNECTED_REASON, NO_HONEY_REASON):
                    _back_to_start(game, slot, trip.place_known, trip.saturator)
                vision.set_view("tilted")
                if overview:
                    game.set_camera_pitch()   # back to the reset pitch the routes home expect
                else:
                    game.mover.look_level(tilt)
                if slot.turn_camera:
                    game.mover.turn(-slot.turn_camera)   # the route home expects the arrival view
            except Exception:  # stopped mid-way: the next reset re-frames the view
                log.debug("Leaving the field stopped early", exc_info=True)
            trip.end = game.control.now()
            if game.album is not None:
                game.album.keep()
            game.stats.add_field_time(slot.name, trip.elapsed())
        log.info("Leaving %s: %s", slot.name, reason)
        if trip.elapsed() >= LONG_ENOUGH:
            game.state.mark(f"gathered:{slot.name}")        # see BugRunTask
        if trip.quests.helps and reason not in (QUEST_REASON, QUEST_RESET_REASON):
            game.state.mark(GATHERED)       # else we've just seen how far they are
        gd = self.guard
        log.info("Trip check %s: tokens taken %s; seen %s; skipped %s; off-field stops %d, "
                 "wall stops %d, edge turnarounds %d%s%s%s", slot.name, dict(trip.tokens),
                 dict(trip.seen), dict(trip.skipped), gd.trips if gd else 0,
                 gd.blocked if gd else 0, gd.ahead if gd else 0,
                 f", standing still {trip.idle * 60 / max(1.0, trip.elapsed()):.1f} s a minute"
                 f" and by the last ring {trip.stayed * 60 / max(1.0, trip.elapsed()):.1f} s"
                 f", going nowhere in particular {trip.aimless / max(1.0, trip.elapsed()):.0%}"
                 if trip.idle is not None else "",
                 f", over {trip.roamed:.0%} of the field each minute" if trip.roamed is not None else "",
                 "; separate tokens %d, taken %d" % trip.apart if trip.apart else "")
        precise = getattr(game, "precision", None)
        if precise is not None and precise.thrown:
            log.info("Precise rings: walked over %s; since the start %d of %d sets in full, "
                     "%d marks; %d stacks now", dict(trip.rings), precise.sets,
                     precise.thrown, precise.marks, precise.have(game.control.now()))
        game.stats.add("gather trips")
        if trip.honey_came:
            game.reached("field")
        elif reason in (NO_HONEY_REASON, LOST_REASON):
            game.missed("field")
        if reason == DISCONNECTED_REASON:
            self._log_trip(game, slot, trip, reason, 0.0)
            return  # the reconnect task picks this up next
        if reason == NO_HONEY_REASON:       # Natro resets instead of walking home
            self._log_trip(game, slot, trip, reason, 0.0)
            game.stats.add("trips without honey")
            game.reset_character()
            return
        if reason in (QUEST_RESET_REASON, DUE_RESET_REASON, TEAM_RESET_REASON):
            self._log_trip(game, slot, trip, reason, 0.0)
            game.reset_character()
            return
        # Before walking home, check we're still in the field (live, Dec 21:
        # clover's trip ended down in blue flower and the walk home from
        # clover's start spot went nowhere). In a field we fell into, its own
        # route home keeps the bag; with nowhere known, a reset.
        if slot.name in constants.FIELDS and trip.walks_home:
            here = game.field_we_are_in(slot.name)
        else:
            here = slot.name
        if reason == OFF_FIELD_REASON and here == slot.name:
            here = None          # the guard saw us leave; the flowers can't say where to
        elif trip.place_known and (here != slot.name if here else trip.start_outside):
            # No flowers under us, but none were there when we came either. Or those of
            # the field below, but the map followed us all the way to the start of the way
            # home: live, Dec 27, the blue balloons over clover passed for blue flower,
            # and the bag was lost on the way home from there.
            here = slot.name
        if here != slot.name:
            if here is None or slot.return_method != "walk":
                self._log_trip(game, slot, trip, OFF_FIELD_REASON, 0.0)
                game.current_field = None
                game.reset_character()
                return
            log.info("We're in %s, not %s: walking home from there.", here, slot.name)
            game.current_field = here
            game.mover.reset_origin()
        try:
            game.return_to_hive(constants.goes_home_by(here, slot.return_method))
            # With a quest to go on with, minutes under the balloon are only worth it now
            # and then, and not many: what's in it stays there. Live, Dec 28: ten of them,
            # with 13% of a quest left to do, and five more with one waiting to be handed in.
            # Or with a bug of a quest back: on Dec 31 one waited 3.5 min for the balloon.
            on_quest = trip.quests.helps or game.quest_field is not None or waits_for_us(game)
            game.convert(balloon=not on_quest
                         or game.control.now() - game.last_balloon >= BALLOON_EVERY,
                         longest=BALLOON_QUEST if on_quest else None)
        except BaseException:
            self._log_trip(game, slot, trip, "stopped", 0.0)
            raise
        self._log_trip(game, slot, trip, reason, game.control.now() - cycle_start)

    def _log_trip(self, game: "Game", slot: FieldSlot, trip: GatherTrip, reason: str,
                  cycle_seconds: float) -> None:
        tcfg = game.cfg.training
        if not (tcfg.log_trips or tcfg.auto_tune):
            return
        try:
            boosted = (game.boosted_field == slot.name
                       and game.control.now() < game.boost_until) or game.field_boost.on(slot.name)
            rec = TripRecord(
                field=slot.name, pattern=f"pattern:{self.pattern.name}" if self.pattern
                else f"ai:{_style(game, slot)}", size=0.0, width=0,
                seconds=round(trip.elapsed(), 1), start_pct=trip.first_pct,
                end_pct=trip.backpack if trip.first_pct is not None else None,
                reason=reason, tokens=dict(trip.tokens), boosted=boosted,
                haste=round(sum(trip.haste) / len(trip.haste), 2) if trip.haste else 0.0,
                cycle_seconds=round(cycle_seconds, 1))
            if tcfg.log_trips:
                TripLog(training.TRIP_LOG).append(rec)
            if self.tuner is not None:
                self.tuner.observe(rec)
            if rec.rate is not None:
                log.info("Trip: %s %s made %.1f%% of a bag of honey per minute "
                         "(%.1f%%/min in the field)", slot.name, rec.pattern,
                         rec.rate, rec.fill_rate)
        except Exception as exc:  # noqa: BLE001 - bookkeeping must never stop gathering
            log.warning("Could not log the trip: %s", exc)

    def _step_back(self, game: "Game", off: "_OffField") -> None:
        if self.box is not None:
            self.box.remember = self._trusted(game)
        if step_back_onto_field(game, off, self.guard, self.box):
            self.fixed_at = game.control.now()

    TRUST_SECONDS = 20.0   # how long dead reckoning stays good enough to learn the box

    def _fix(self, game: "Game") -> bool:
        """correct_drift, remembering when we last knew where we were."""
        ok = correct_drift(game)
        if ok:
            self.fixed_at = game.control.now()
        return ok

    def _trusted(self, game: "Game") -> bool:
        return game.control.now() - self.fixed_at <= self.TRUST_SECONDS

    def _safe(self, points):
        return self.box.clamp_all(points) if self.box is not None else list(points)

    # ----------------------------------------------------------------- ai
    def _ai_gather(self, game: "Game", slot: FieldSlot, trip: GatherTrip) -> None:
        """Gather with no fixed path, unless the field has a pattern: the macro
        picks every step itself.

        ``smart`` (default) goes for the best token in reach, or else to the
        part of the field left longest; ``hop`` moves like pro boosters in
        their videos. Both stay inside the field guard's safe box.
        """
        ai = game.cfg.ai
        detector = create_detector(ai.model_path, ai.hive_color, ai.coin_detours)
        detector.items = materials.farms_in(game.cfg, slot.name)
        size = constants.field_extent(slot.name)
        bounds = (size[0] / 2 - 2, size[1] / 2 - 2)
        self.coverage = Coverage(bounds) if _style(game, slot) == "smart" or self.pattern else None
        if (ai.overview or self.pattern) and self.coverage is not None \
                and vision.view() is not vision.VIEWS["tilted"]:
            from .roam import Roamer
            guard, game.mover.guard = game.mover.guard, None    # the walk checks for itself
            try:
                # Fields aren't centred on where the route stops, so allow for
                # the whole field on either side.
                far = max(constants.FIELDS.get(slot.name, {"size": (24, 24)})["size"]) \
                    * constants.STUDS_PER_FLOWER
                Roamer(game, trip, slot.name, Coverage((far, far)), looker=create_looker(detector),
                       rng=random.Random(), counters=self.guard, eyes=create_eyes(),
                       pattern=self.pattern).run()
            finally:
                game.mover.guard = guard
        self._hop_loop(game, trip, ai, detector, bounds)

    # ---------------------------------------------------------------- hop
    def _hop_loop(self, game, trip, ai, detector, bounds, rng=None) -> None:
        """Gather like top boosters move in their videos (data/pro_footage).

        No lanes: each step either grabs a token within ``hop_reach``, takes a
        short hop of ``hop_length`` studs to a random spot in the hive
        colour's range, or stands still a moment (the pros stand still
        15-35% of the time while their bees work). Every ``look_every``
        seconds the camera turns ``look_steps`` each way to look for tokens
        out of view, and turns back before walking, so the walking frame
        never changes. Position is dead reckoning, re-found on the
        saturator every ``recenter`` seconds (red often, white never).
        """
        rng = rng or random.Random()
        roam, recenter, still = HOP_STYLE.get(ai.hive_color, HOP_STYLE["mixed"])
        if ai.recenter_seconds <= 0:
            recenter = 0
        area = (bounds[0] * roam, bounds[1] * roam)
        now = game.control.now
        last = {"look": now(), "center": now()}
        grabs: list[float] = []
        hunting = not isinstance(detector, CircleTokenDetector) or ai.circle_detours
        prios = priorities_for(ai) | materials.priorities(game.cfg, trip.slot.name)

        def scan(turn: int = 0):
            if not hunting:
                return None
            frame = layout.ground(game.grab())
            reach = ai.full_bag_detour if trip.backpack >= 90 else ai.hop_reach
            found = detector.detect(frame)
            trip.seen.update(t.kind for t in found)
            onfield = [t for t in found if not vision.on_plain_ground(frame, t.x, t.y)]
            if len(onfield) < len(found):
                trip.skipped["off the field"] += len(found) - len(onfield)
            v = vision.view()
            overview = v is not vision.VIEWS["tilted"]
            return pick_target(onfield, (frame.shape[1], frame.shape[0]),
                               prios,
                               (v["studs_per_pixel"] if overview else ai.studs_per_pixel)
                               * layout.HIGH / frame.shape[0],
                               game.mover.offset,
                               bounds, max_studs=reach, min_priority=ai.min_priority,
                               view_turn=turn,
                               **({"anchor": v["player"]} if overview else {}))

        while True:
            try:
                self._hop_step(game, trip, ai, rng, scan, area, recenter, still, last, grabs, hunting)
            except _OffField as off:
                self._step_back(game, off)

    def _hop_step(self, game, trip, ai, rng, scan, area, recenter, still, last, grabs, hunting) -> None:
        """One hop-gather step (see :meth:`_hop_loop`)."""
        now = game.control.now
        if trip.quests.due() and not trip.look_at_quests(walking=True):
            trip.look_at_quests()
        trip.check()
        t = now()
        grabs[:] = [g for g in grabs if t - g < 60]
        target = None
        if len(grabs) >= ai.hop_max_per_minute:
            trip.skipped["rate limit"] += 1
        else:
            target = scan()
            if target is None and hunting and ai.look_every > 0 and ai.look_steps \
                    and not ai.overview \
                    and t - last["look"] >= ai.look_every:
                last["look"] = t
                for steps in (ai.look_steps, -ai.look_steps):
                    game.mover.turn(steps)
                    try:
                        target = scan(steps)
                    finally:
                        game.mover.turn(-steps)
                    if target:
                        break
        if target and self.box is not None:
            x, z = game.mover.offset
            if not self.box.contains(x + target.dx, z + target.dz):
                trip.skipped["outside safe area"] += 1
                target = None     # outside the safe area
        cover = getattr(self, "coverage", None)
        if cover is not None:
            cover.visit(*game.mover.offset, now())
        if target:
            game.stats.add(f"tokens: {target.token.kind}")
            trip.tokens[target.token.kind] += 1
            grabs.append(now())
            game.mover.walk(target.dx, target.dz)
        elif rng.random() < still:
            game.control.sleep(0.5)
        elif cover is not None:
            spot = cover.next_spot(game.mover.offset, now(), ai.hop_length * 2,
                                   area, self.box, rng)
            game.mover.walk_to(*self._safe([spot])[0])
        else:
            x, z = game.mover.offset
            for _ in range(6):
                nx = x + rng.uniform(-ai.hop_length, ai.hop_length)
                nz = z + rng.uniform(-ai.hop_length, ai.hop_length)
                if abs(nx) <= area[0] and abs(nz) <= area[1]:
                    break
            else:   # outside our range: step back toward the middle
                nx, nz = x * 0.5, z * 0.5
            game.mover.walk_to(*self._safe([(nx, nz)])[0])
        if recenter and now() - last["center"] >= recenter:
            last["center"] = now()
            if not self._fix(game):
                x, z = game.mover.offset
                game.mover.walk_to(*self._safe([(x * 0.5, z * 0.5)])[0])


def create_looker(detector):
    from .roam import Looker
    return Looker(detector)


def create_eyes():
    from .roam import Eyes
    return Eyes()


HOP = 6.0            # studs from the start of the way home that we jump, not just walk
HOP_EVERY = 16.0     # ... once for every so many: a jump lasts 0.7 s
LINED_UP = 4.0       # studs from the saturator that lining up on it doesn't tell apart
FROM_SATURATOR = 30.0   # ... and that we still walk from it to the start of the way home


def _back_to_start(game: "Game", slot: FieldSlot, known: bool = False,
                   saturator: tuple[float, float] | None = (0.0, 0.0)) -> None:
    """Stand where the route into the field ended, so the route home starts right.

    Routes home are dead reckoning from that spot. After minutes of patterns
    and token detours our position guess has drifted, and live (bamboo, Dec
    21) the walk home then missed the hive row twice in a row while the same
    route started straight after arriving found it. The saturator was placed
    on that spot, so line up on it first (still at the gather camera, where
    the saturator check is calibrated) and only then fall back to the guess.

    ``known``: the overview walk has just matched the flowers to say where we
    are, to a stud or two. The saturator check calls up to 6 studs off lined
    up, and in 9 of 17 trips it walked at something that got no closer
    (Dec 22), so it could only make that worse.

    ``saturator``: where it stands, from that start. It's put down where we
    land, which can be 40 studs off the usual spot (pumpkin, simulator), so walk
    on from there, unless that's far: then set off at the saturator, as Natro
    always does. Live (clover, laps 14 and 22, Dec 24) we'd lost our place, left
    30 studs off without looking for it, and never came to the hives.

    More than ``HOP`` studs off, we landed beside the field and the walk
    didn't get back there. The field's side can be too high to walk up, and we
    stayed under it (simulator), so jump on the way.
    """
    if known:
        log.info("Going to the start of the way home from (%.1f, %.1f).", *game.mover.offset)
    elif saturator and correct_drift(game):
        log.info("Lined up on the saturator before heading home.")
        off = math.hypot(*saturator)
        if off > FROM_SATURATOR:
            return
        if off > LINED_UP:
            log.info("The way home starts %.0f studs from it.", off)
            game.mover.x, game.mover.z = saturator
            known = True
    if not known and vision.view() is not vision.VIEWS["tilted"] and math.hypot(*game.mover.offset) > 6.0:
        # The walk has just looked for the way back and didn't get there;
        # going straight for it unseen can lead over an edge.
        log.info("Not walking back to the start unseen from (%.0f, %.0f).", *game.mover.offset)
        return
    if known and math.hypot(*game.mover.offset) > HOP:
        x, z = game.mover.offset
        hops = math.ceil(math.hypot(x, z) / HOP_EVERY)
        for i in range(hops - 1, -1, -1):
            game.mover.jump()
            game.mover.walk_to(x * i / hops, z * i / hops)
        return
    game.mover.walk_to(0, 0)


OFF_FIELD_REASON = "walked off the field"
DISCONNECTED_REASON = "disconnected"
NO_HONEY_REASON = "no honey coming in"
LOST_REASON = "backpack stopped changing (lost?)"
QUEST_REASON = "the quests are done here"
QUEST_RESET_REASON = QUEST_REASON + ", with little in the bag"
DUE_RESET_REASON = "another task is due, with little in the bag"
TEAM_RESET_REASON = "the main account wants us elsewhere, or to reset"
DRY_REASON = "the quest's tokens hardly come any more"
QUEST_MINUTES = 30          # at most in one trip for a quest, while there's room in the bag
TOKEN_MINUTES = 30          # at most in one trip for a quest that counts tokens ...
LAST_TOKEN_MINUTES = 45     # ... but until here if it will be done by then
LITTLE_BAG = 20             # % in the bag not worth taking home when a quest calls elsewhere
BALLOON_EVERY = 30 * 60.0   # s between two waits for the balloon while quests go on ...
BALLOON_QUEST = 150.0       # ... and the longest of them: most balloons are done by then
LONG_ENOUGH = 30.0          # s in a field for the bees to have beaten the bugs there
NO_HONEY_SECONDS = 30.0
FULL_BAG = 95               # the meter's colour from here on is that of a full bag
HONEY_LOG_SECONDS = 10.0
NO_HONEY_LOOKS = 5          # and at least this many looks, if they come slowly


class _OffField(Exception):
    """Raised by FieldGuard from inside a walk: we've left the flowers."""

    def __init__(self, keys: tuple[str, ...], seconds: float, why: str = "grass round us"):
        super().__init__("off the field")
        self.keys = keys
        self.seconds = seconds
        self.why = why


_OPPOSITE = {"w": "s", "s": "w", "a": "d", "d": "a"}


class FieldBox:
    """Where it's safe to walk, in studs from where the route into the field
    stopped (the saturator), learned per field.

    It starts as the field's short side less a margin, centred on the
    arrival spot. Routes don't stop in the middle of every field, though
    (clover's stops near its left edge), so whenever we walk off we pull
    that side of the box in to just short of where we were, and keep it for
    the next trips (state ``fieldbox``).
    """

    MARGIN = 6.0      # studs kept from each edge of the starting box
    PULL = 5.0        # studs inside the spot where we walked off
    MIN_SIDE = 14.0   # never shrink below this

    def __init__(self, game: "Game", field: str):
        self.game, self.field = game, field
        self.remember = True
        side = constants.field_extent(field)[0] / 2 - self.MARGIN
        self.x0, self.x1, self.z0, self.z1 = -side, side, -side, side
        saved = game.state.data.get("fieldbox", {}).get(field)
        if saved and len(saved) == 4:
            self.x0, self.x1 = max(self.x0, saved[0]), min(self.x1, saved[1])
            self.z0, self.z1 = max(self.z0, saved[2]), min(self.z1, saved[3])

    @property
    def centre(self) -> tuple[float, float]:
        return (self.x0 + self.x1) / 2, (self.z0 + self.z1) / 2

    def contains(self, x: float, z: float) -> bool:
        return self.x0 <= x <= self.x1 and self.z0 <= z <= self.z1

    def clamp(self, x: float, z: float) -> tuple[float, float]:
        return min(self.x1, max(self.x0, x)), min(self.z1, max(self.z0, z))

    def clamp_all(self, points):
        return [self.clamp(x, z) for x, z in points]

    def walked_off(self, x: float, z: float, keys) -> None:
        """We left the field at about (x, z) holding ``keys``: pull that side in."""
        if "a" in keys:
            self.x0 = min(max(self.x0, x + self.PULL), self.x1 - self.MIN_SIDE)
        if "d" in keys:
            self.x1 = max(min(self.x1, x - self.PULL), self.x0 + self.MIN_SIDE)
        if "s" in keys:
            self.z0 = min(max(self.z0, z + self.PULL), self.z1 - self.MIN_SIDE)
        if "w" in keys:
            self.z1 = max(min(self.z1, z - self.PULL), self.z0 + self.MIN_SIDE)
        # The arrival spot is on the field by definition: keep it inside.
        self.x0, self.x1 = min(self.x0, -2.0), max(self.x1, 2.0)
        self.z0, self.z1 = min(self.z0, -2.0), max(self.z1, 2.0)
        if not self.remember:
            # Our position is only dead reckoning: good for this trip, not
            # worth keeping (cannon landings vary by several studs).
            log.info("Safe area for %s this trip: x %.0f..%.0f, z %.0f..%.0f studs.",
                     self.field, self.x0, self.x1, self.z0, self.z1)
            return
        boxes = self.game.state.data.setdefault("fieldbox", {})
        boxes[self.field] = [round(v, 1) for v in (self.x0, self.x1, self.z0, self.z1)]
        self.game.state.save()
        log.info("Safe area for %s is now x %.0f..%.0f, z %.0f..%.0f studs.",
                 self.field, self.x0, self.x1, self.z0, self.z1)


class _Blocked(_OffField):
    """Walking into a wall: keys held but the ground isn't moving."""


class _EdgeAhead(_OffField):
    """The ground just ahead is grass or path: turn before we get there."""


class FieldGuard:
    """Notice leaving the field while walking.

    Live (clover, Dec 21) a pattern leg after a token detour walked us out
    onto the grass by the honeystorm dispenser, and dead reckoning can't see
    that. The screen can: round the player a field is flower tiles, outside
    it's flat grass or dirt path (:func:`vision.off_field_score`). Two looks
    in a row off the field stop the walk; the trip then steps back the way it
    came and shrinks its safe box on that side. The pollen counter standing
    still for ``seconds`` is a second sign (bees near the edge keep it moving,
    so it's the slower one).
    """

    EVERY = 0.25
    EDGE_AHEAD = 0.25   # grass/path share ahead that turns us round

    def __init__(self, game: "Game", trip: "GatherTrip", seconds: float):
        self.game, self.trip, self.seconds = game, trip, seconds
        now = game.control.now()
        self.last_gain = self.last_on = now
        self.last_look = float("-inf")
        self.counter = None
        self.off_looks = 0
        self.trips = 0
        self.patch = None
        self.still_looks = 0
        self.blocked = 0
        self.ahead = 0

    def rearm(self) -> None:
        self.last_gain = self.last_on = self.game.control.now()
        self.counter = None
        self.off_looks = 0
        self.patch = None
        self.still_looks = 0

    def looks_on_field(self) -> bool:
        """One look: our flowers round the player, no grass or path."""
        return vision.off_field_score(self.game.grab()) < vision.OFF_FIELD_SCORE

    def still_off(self, looks: int = 4) -> bool:
        """After stepping back: are we still off our field?"""
        g = self.game
        off = 0
        for _ in range(looks):
            if vision.off_field_score(g.grab()) >= vision.OFF_FIELD_SCORE:
                off += 1
            g.control.sleep(0.3)
        return off >= looks - 1

    def __call__(self) -> None:
        g = self.game
        now = g.control.now()
        if now - self.last_look < self.EVERY:
            return
        self.last_look = now
        frame = g.grab()
        patch = vision.ground_patch(frame)
        moving_keys = any(k in "wasd" for k in g.mover.held)
        if moving_keys and vision.view_still(self.patch, patch):
            self.still_looks += 1
        else:
            self.still_looks = 0
        self.patch = patch if moving_keys else None
        if vision.off_field_score(frame) >= vision.OFF_FIELD_SCORE:
            self.off_looks += 1
        else:
            self.off_looks = 0
            self.last_on = now
        counter = vision.pollen_counter(frame)
        from ..game import FIELD_CHECK_MIN_TEXT
        unreadable = (counter == 1).sum() < FIELD_CHECK_MIN_TEXT
        if unreadable or self.trip.backpack >= 97 or \
                vision.counter_changed(self.counter, counter, unknown=True):
            self.last_gain = now
        self.counter = counter
        if not g.mover.held:
            return
        if moving_keys and vision.edge_ahead(frame, g.mover.held) >= self.EDGE_AHEAD \
                and vision.off_field_score(frame) < vision.OFF_FIELD_SCORE:
            self.ahead += 1
            raise _EdgeAhead(g.mover.held, 0.0, "edge ahead")
        if self.still_looks >= 2:
            self.blocked += 1
            self.still_looks = 0
            raise _Blocked(g.mover.held, 2 * self.EVERY, "blocked by a wall")
        if self.off_looks >= 2:
            self.trips += 1
            raise _OffField(g.mover.held, now - self.last_on)
        if now - self.last_gain >= self.seconds:
            self.trips += 1
            raise _OffField(g.mover.held, now - self.last_gain, "pollen counter still")


def _toward(dx: float, dz: float) -> list[str]:
    """The keys that walk roughly toward an offset (one of eight ways)."""
    far = max(abs(dx), abs(dz))
    keys = []
    if abs(dx) > 0.4 * far:
        keys.append("d" if dx > 0 else "a")
    if abs(dz) > 0.4 * far:
        keys.append("w" if dz > 0 else "s")
    return sorted(keys)


_WAYS = (("w",), ("d", "w"), ("d",), ("d", "s"), ("s",), ("a", "s"), ("a",), ("a", "w"))


def way_back(game: "Game", keys, box: "FieldBox | None" = None) -> list[str]:
    """The keys that lead back onto the field from just off it.

    Look for it first: the way with clearly the least grass and path ahead.
    If every way looks the same, go by dead reckoning toward the middle of
    the safe area, and only then by undoing the ``keys`` we were walking
    with. Undoing them alone is wrong when we slid off sideways, or had
    already turned round when the guard noticed: it walks us farther out.
    """
    frame = game.grab()
    plain = {way: vision.edge_ahead(frame, way) for way in _WAYS}
    best = min(plain.values())
    if max(plain.values()) - best >= 0.25:
        clear = [way for way in _WAYS if plain[way] <= best + 0.02]
        if box is not None and len(clear) > 1:   # several are clear: the one nearest the middle
            (x, z), (cx, cz) = game.mover.offset, box.centre
            clear.sort(key=lambda way: -((("d" in way) - ("a" in way)) * (cx - x)
                                         + (("w" in way) - ("s" in way)) * (cz - z))
                       / len(way) ** 0.5)
        return list(clear[0])
    if box is not None:
        (x, z), (cx, cz) = game.mover.offset, box.centre
        if (cx - x) ** 2 + (cz - z) ** 2 > 3.0 ** 2:
            return _toward(cx - x, cz - z)
    return sorted({_OPPOSITE[k] for k in keys if k in _OPPOSITE})


def step_back_onto_field(game: "Game", off: _OffField, guard: FieldGuard,
                         box: FieldBox | None = None) -> bool:
    """Walk back onto the field (:func:`way_back`) until the ground round us
    is flowers again, then line up."""
    back = sorted({_OPPOSITE[k] for k in off.keys if k in _OPPOSITE})
    if isinstance(off, _EdgeAhead):
        # Not off yet: just stop this leg and keep the safe area off that side.
        log.debug("Edge ahead walking %s; turning back.", "+".join(off.keys))
        game.stats.add("edge turnarounds")
        if box is not None:
            # Walking diagonally, only pull in the side the grass is on.
            frame = game.grab()
            sides = [k for k in off.keys
                     if vision.edge_ahead(frame, (k,)) >= FieldGuard.EDGE_AHEAD] or off.keys
            pull, box.PULL = box.PULL, 0.0
            try:
                box.walked_off(*game.mover.offset, sides)
            finally:
                box.PULL = pull
        guard.rearm()
        return False
    if isinstance(off, _Blocked):
        log.info("Blocked walking %s (the ground stopped moving); backing off the wall.",
                 "+".join(off.keys))
        game.stats.add("wall bumps")
        guard_fn, game.mover.guard = game.mover.guard, None
        try:
            if box is not None:
                box.walked_off(*game.mover.offset, off.keys)
            if back:
                game.mover.hold(back, 1.5 / max(1.0, game.mover.walkspeed) * 4)   # ~1.5 tiles back
        finally:
            game.mover.guard = guard_fn
            guard.rearm()
        return False
    back = way_back(game, off.keys, box)
    log.info("Off the field (%s, %.1f s, walking %s); stepping back %s.",
             off.why, off.seconds, "+".join(off.keys), "+".join(back) or "nowhere")
    game.stats.add("off-field returns")
    guard_fn, game.mover.guard = game.mover.guard, None
    lined_up = False
    try:
        if box is not None:
            box.walked_off(*game.mover.offset, [_OPPOSITE[b] for b in back] or off.keys)
        if back:
            # Walk back in short steps until the ground round us is our
            # field again (two looks in a row), for at most 5 s. A fixed
            # time wasn't enough live (clover, Dec 21: still on the grass).
            # Look for the way back again before each step.
            if guard.looks_on_field():      # only the pollen counter said so: undo that walk
                game.mover.hold(back, min(1.5, off.seconds + 0.4))
            on, walked = 0, 0.0
            while on < 2 and walked < 5.0:
                if guard.looks_on_field():
                    on += 1
                    continue
                on = 0
                back = way_back(game, off.keys, box) or back
                game.mover.hold(back, 0.35)
                walked += 0.35
            if on >= 2:
                game.mover.hold(back, 0.6)     # a little further in, off the edge
        lined_up = correct_drift(game)
        if not lined_up and box is not None:
            game.mover.walk_to(*box.centre)
        if guard.still_off():
            # One more go: back to where the route left us, which is on the field.
            game.mover.walk_to(0.0, 0.0)
            if guard.still_off():
                # Dropped down a ledge, say: walking back won't work. Start
                # again from the hive.
                raise LeaveField(OFF_FIELD_REASON)
    finally:
        game.mover.guard = guard_fn
        guard.rearm()
    return lined_up


def _like(slot: FieldSlot, field: str) -> FieldSlot:
    """A field that isn't on the list, gathered as this one is, except for its pattern."""
    return replace(slot, name=field, walk=PatternCard())


def _style(game: "Game", slot: FieldSlot) -> str:
    """The AI style for this field: its own, else the AI tab's (smart or hop)."""
    style = slot.style or game.cfg.ai.style
    return style if style in AI_STYLES else "smart"


# Hop style per hive colour, from pro boost footage (data/pro_footage/report.md):
# (share of the field to roam, seconds between saturator re-centres,
#  chance to stand still a moment instead of hopping).
# Red holds the middle of the field and moves least; blue works one area
# through bubble clusters; white roams to the edges and never re-centres.
HOP_STYLE = {
    "red": (0.35, 15, 0.35),
    "blue": (0.6, 45, 0.2),
    "white": (0.95, 0, 0.15),
    "mixed": (0.6, 30, 0.25),
}


class Coverage:
    """Which parts of the field we gathered last, so we go where pollen is.

    Flowers regrow after being gathered, so the best place to walk to (when
    no token is worth it) is the patch we left longest ago. The field is cut
    into ``cell`` stud squares; standing in one marks it and its neighbours
    (the player's tool and the bees round them gather there too).
    """

    CELL = 4.0
    REGROW = 40.0     # seconds after which a patch counts as fully grown back

    def __init__(self, bounds: tuple[float, float]):
        self.hx, self.hz = bounds
        self.nx = max(1, int(2 * self.hx // self.CELL))
        self.nz = max(1, int(2 * self.hz // self.CELL))
        self.seen: dict[tuple[int, int], float] = {}

    def cell(self, x: float, z: float) -> tuple[int, int]:
        i = int((x + self.hx) // self.CELL)
        j = int((z + self.hz) // self.CELL)
        return min(self.nx - 1, max(0, i)), min(self.nz - 1, max(0, j))

    def centre(self, i: int, j: int) -> tuple[float, float]:
        return (-self.hx + (i + 0.5) * self.CELL, -self.hz + (j + 0.5) * self.CELL)

    def visit(self, x: float, z: float, now: float) -> None:
        ci, cj = self.cell(x, z)
        for i in range(ci - 1, ci + 2):
            for j in range(cj - 1, cj + 2):
                if 0 <= i < self.nx and 0 <= j < self.nz:
                    self.seen[(i, j)] = now

    def grown(self, i: int, j: int, now: float) -> float:
        """0 just gathered .. 1 fully grown back (or never gathered)."""
        t = self.seen.get((i, j))
        return 1.0 if t is None else min(1.0, (now - t) / self.REGROW)

    def next_spot(self, pos, now: float, reach: float, area, box=None, rng=None):
        """The best-grown patch within ``reach`` studs, inside ``area`` and the box."""
        x, z = pos
        best, best_score = None, -1.0
        for i in range(self.nx):
            for j in range(self.nz):
                cx, cz = self.centre(i, j)
                d = ((cx - x) ** 2 + (cz - z) ** 2) ** 0.5
                if d > reach or d < self.CELL * 0.5:
                    continue
                if abs(cx) > area[0] or abs(cz) > area[1]:
                    continue
                if box is not None and not box.contains(cx, cz):
                    continue
                # Grown pollen first; among equals, nearer and a little random.
                score = self.grown(i, j, now) - 0.01 * d + (rng.random() * 0.02 if rng else 0)
                if score > best_score:
                    best, best_score = (cx, cz), score
        if best is None:   # nothing in reach that's safe: head for the middle
            return x * 0.5, z * 0.5
        return best


# Where the player stands on screen at the gather camera (window fractions),
# measured live on pine tree: the saturator sits under the player's feet.
PLAYER_ANCHOR = (0.48, 0.53)


def correct_drift(game: "Game", timeout: float = 6.0, box: float = 0.04) -> bool:
    """Walk back until the saturator is under the player again.

    Like Natro Macro's field drift compensation: hold the key toward the
    saturator (screen left = A, up = W) and look again every few frames,
    letting go of each key once that axis is lined up. On success the dead
    reckoning is reset to the field centre. Returns True if we re-centred.

    At most ``timeout`` seconds are walked, and only while the target keeps
    getting closer (below), so a false match can't take us far; if the saturator isn't seen, nothing moves. And the target must come
    closer as we walk: live on pine tree, something neon blue that moves
    with the player (a bee or effect) stayed put on screen while we held the
    keys and walked us into the pumpkin patch. If 0.35 s of walking doesn't
    bring it at least a little closer, we stop at once.
    """
    if game.cfg.gather.sprinkler != "supreme":
        return _correct_drift_template(game)
    anchor = PLAYER_ANCHOR if vision.view() is vision.VIEWS["tilted"] else vision.view()["player"]
    held: set[str] = set()
    lost_since = None
    first = None
    fx = fy = float("nan")
    start = game.control.now()
    check_at, check_dist = None, None
    last = start
    speed = game.mover.speed
    try:
        while game.control.now() - start < timeout:
            now = game.control.now()
            game.mover.moved(held, (now - last) * (speed() if speed is not None else 1.0))
            last = now
            frame = game.grab()
            h, w = frame.shape[:2]
            hit = vision.find_saturator(frame, near=anchor)
            if hit is None:
                # Hidden behind the tree, a bee or an effect: wait a little.
                if lost_since is None:
                    lost_since = game.control.now()
                    game.inp.keys_up(sorted(held))
                    held.clear()
                if game.control.now() - lost_since > 1.0:
                    log.debug("Drift: saturator out of sight (first seen: %s)", first)
                    return False
                game.control.sleep(0.05)
                continue
            lost_since = None
            fx, fy = hit[0] / w - anchor[0], hit[1] / h - anchor[1]
            if first is None:
                first = (round(fx, 3), round(fy, 3))
            dist = (fx * fx + fy * fy) ** 0.5
            now = game.control.now()
            if check_at is None:
                check_at, check_dist = now + 0.35, dist
            elif now >= check_at:
                if dist > check_dist - 0.01:
                    log.debug("Drift: target isn't getting closer (%s -> %.3f, %.3f); "
                              "not the saturator, stopping", first, fx, fy)
                    return False
                check_at, check_dist = now + 0.35, dist
            want = set()
            if fx < -box:
                want.add("a")
            elif fx > box:
                want.add("d")
            if fy < -box:
                want.add("w")
            elif fy > box:
                want.add("s")
            if not want:
                log.debug("Drift: lined up (first seen at %s)", first)
                game.mover.x = game.mover.z = 0.0
                return True
            game.inp.keys_down(sorted(want - held))
            game.inp.keys_up(sorted(held - want))
            held = want
            game.control.sleep(0.03)
        log.debug("Drift: gave up after %.1f s (first seen %s, last %.3f, %.3f)",
                  timeout, first, fx, fy)
        return False
    finally:
        game.inp.keys_up(sorted(held))


def _correct_drift_template(game: "Game") -> bool:
    """Older fallback: a captured sprinkler template fixes the position guess."""
    if not vision.has_template("sprinkler"):
        return False
    frame = game.grab()
    hit = vision.find_template(frame, "sprinkler", threshold=0.7)
    if not hit:
        return False
    h, w = frame.shape[:2]
    spp = game.cfg.ai.studs_per_pixel * layout.HIGH / h
    # The sprinkler marks the field center, so our offset is minus its offset.
    sx = (hit[0] - w * 0.5) * spp
    sz = (h * 0.55 - hit[1]) * spp
    game.mover.x, game.mover.z = -sx, -sz
    return True
