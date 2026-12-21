"""Gathering: travel to a field, place sprinklers, run a pattern or AI
gather until it is time to leave, then go home and convert."""

from __future__ import annotations

import logging
import random
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

from .. import constants
from ..config import FieldSlot
from ..core import vision
from ..core.patterns import PATTERNS, build_pattern
from ..core.tokens import CircleTokenDetector, create_detector, pick_target, priorities_for
from .. import training
from ..training.recorder import FrameRecorder
from ..training.triplog import TripLog, TripRecord
from ..training.tuner import PatternTuner
from .base import Task
from .system import convert_due, use_due_gather_buffs

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)


class LeaveField(Exception):
    """Raised inside a trip to end it; ``reason`` is logged and reported."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class GatherTrip:
    """Bookkeeping for one visit to one field."""

    CHECK_EVERY = 2.0  # seconds between backpack / interrupt checks

    def __init__(self, game: "Game", slot: FieldSlot):
        self.game = game
        self.slot = slot
        self.start = game.control.now()
        self._last_check = float("-inf")
        self._last_pct = -1
        self._last_change = self.start
        self._last_counter = None
        self.backpack = 0
        self.first_pct: int | None = None   # first backpack reading (for the trip log)
        self.tokens: Counter = Counter()    # tokens detoured for, by kind
        self.haste: list[int] = []          # haste stacks seen at each check
        self.recorder: FrameRecorder | None = None

    def elapsed(self) -> float:
        return self.game.control.now() - self.start

    def check(self, force: bool = False) -> None:
        """Raise LeaveField when any leave condition is met."""
        g = self.game
        now = g.control.now()
        if not force and now - self._last_check < self.CHECK_EVERY:
            return
        self._last_check = now
        use_due_gather_buffs(g)
        if self.elapsed() >= self.slot.gather_minutes * 60:
            raise LeaveField("time limit")
        frame = g.grab()
        if g.cfg.reconnect.enabled and vision.is_disconnected(frame):
            raise LeaveField("disconnected")
        if self.recorder is not None:
            self.recorder.offer(frame, self.slot.name, now)
        buffs = getattr(getattr(g.mover, "speed", None), "buffs", None)
        if buffs is not None:
            self.haste.append(int(getattr(buffs, "haste", 0)))
        pct = vision.backpack_percent(frame, g.cfg.capture.backpack_offset)
        minutes = (now - g.last_convert) / 60
        if pct is None:
            # Meter not visible (menu open, effect on screen): rely on time.
            self._last_change = now
            if convert_due(g, None, minutes):
                raise LeaveField(f"convert rule ({minutes:.0f} min)")
        else:
            self.backpack = pct
            if self.first_pct is None:
                self.first_pct = pct
            if pct != self._last_pct:
                self._last_pct, self._last_change = pct, now
            counter = vision.pollen_counter(frame)
            if vision.counter_changed(self._last_counter, counter, unknown=True):  # digits move
                self._last_change = now
            self._last_counter = counter
            if pct >= self.slot.max_backpack:
                raise LeaveField(f"backpack {pct}%")
            if convert_due(g, pct, minutes):
                raise LeaveField(f"convert rule ({pct}%, {minutes:.0f} min)")
            if now - self._last_change >= g.cfg.gather.stuck_timeout and pct < 95:
                raise LeaveField("backpack stopped changing (lost?)")
        if g.interrupt_check():
            raise LeaveField("another task is due")


class GatherTask(Task):
    name = "gather"
    priority = 90

    def __init__(self):
        self.index = 0
        self.recorder: FrameRecorder | None = None
        self.tuner: PatternTuner | None = None

    def enabled(self, game: "Game") -> bool:
        g = game.cfg.gather
        return bool(g.fields) and not g.disable_gathering

    def due(self, game: "Game") -> bool:
        return True

    def next_slot(self, game: "Game") -> FieldSlot:
        fields = game.cfg.gather.fields
        if game.field_override:
            same = [s for s in fields if s.name == game.field_override]
            return same[0] if same else replace(fields[0], name=game.field_override)
        if game.boosted_field and game.control.now() < game.boost_until \
                and game.routes.has(f"hive_to_{game.boosted_field}"):
            same = [s for s in fields if s.name == game.boosted_field]
            return same[0] if same else replace(fields[0], name=game.boosted_field)
        if game.quest_field and game.routes.has(f"hive_to_{game.quest_field}"):
            same = [s for s in fields if s.name == game.quest_field]
            return same[0] if same else replace(fields[0], name=game.quest_field)
        slot = fields[self.index % len(fields)]
        if game.cfg.gather.rotate_fields:
            self.index = (self.index + 1) % len(fields)
        return slot

    def run(self, game: "Game") -> None:
        cycle_start = game.control.now()
        slot = self.next_slot(game)
        tcfg = game.cfg.training
        if tcfg.auto_tune:
            if self.tuner is None:
                self.tuner = PatternTuner(tcfg, TripLog(training.TRIP_LOG),
                                          valid_patterns=PATTERNS)
            slot = self.tuner.choose(slot, _ai_label(game))
        if not game.go_to_field(slot.name):
            # Without a route we cannot reach the field; avoid a tight loop.
            game.control.sleep(5)
            return
        game.status(f"Gathering in {slot.name} ({slot.pattern})")
        if slot.turn_camera:
            game.mover.turn(slot.turn_camera)
        game.place_sprinklers()
        # A slightly higher camera keeps the saturator in view round the
        # player (drift correction) and shows tokens (AI). Levelled again
        # below so the route home plays with the usual view.
        if slot.pattern == "ai":
            tilt = max(0, int(game.cfg.ai.camera_tilt))
        else:
            tilt = max(0, int(game.cfg.gather.drift_tilt)) if slot.drift_check else 0
        game.mover.look_down(tilt)
        trip = GatherTrip(game, slot)
        if tcfg.record_frames:
            if self.recorder is None:
                self.recorder = FrameRecorder(tcfg.record_every, tcfg.record_scale,
                                              tcfg.max_frames, training.FRAME_DIR)
            trip.recorder = self.recorder
        if game.cfg.gather.use_dipper:
            game.inp.mouse_down()
        reason = "stopped"
        try:
            if slot.pattern == "ai":
                self._ai_gather(game, slot, trip)
            else:
                self._pattern_gather(game, slot, trip)
        except LeaveField as leave:
            reason = leave.reason
        finally:
            game.inp.mouse_up()
            game.inp.release_all()
            try:
                if reason not in ("stopped", "disconnected"):
                    _back_to_start(game, slot)
                game.mover.look_level(tilt)
                if slot.turn_camera:
                    game.mover.turn(-slot.turn_camera)   # the route home expects the arrival view
            except Exception:  # stopped mid-way: the next reset re-frames the view
                pass
            game.stats.add_field_time(slot.name, trip.elapsed())
        log.info("Leaving %s: %s", slot.name, reason)
        game.stats.add("gather trips")
        if reason == "disconnected":
            self._log_trip(game, slot, trip, reason, 0.0)
            return  # the reconnect task picks this up next
        try:
            game.return_to_hive(slot.return_method)
            game.convert()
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
                       and game.control.now() < game.boost_until)
            rec = TripRecord(
                field=slot.name, pattern=_ai_label(game) if slot.pattern == "ai" else slot.pattern,
                size=slot.size, width=slot.width,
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
                log.info("Trip: %s %s@%g made %.1f%% of a bag of honey per minute "
                         "(%.1f%%/min in the field)", slot.name, slot.pattern, slot.size,
                         rec.rate, rec.fill_rate)
        except Exception as exc:  # noqa: BLE001 - bookkeeping must never stop gathering
            log.warning("Could not log the trip: %s", exc)

    # ------------------------------------------------------------ pattern
    def _pattern_gather(self, game: "Game", slot: FieldSlot, trip: GatherTrip) -> None:
        size = constants.field_extent(slot.name)
        points = build_pattern(slot.pattern, size, size=slot.size, width=slot.width,
                               rotation=slot.rotation, invert=slot.invert,
                               shift=(slot.shift_x, slot.shift_z))
        loops = 0
        # With drift correction on, check four times a loop: a whole snake
        # loop (~40 s on pine tree) drifted far enough, live, that the
        # saturator was out of view by the end of it.
        parts = 4 if slot.drift_check and len(points) >= 8 else 1
        step = -(-len(points) // parts)
        chunks = [points[i:i + step] for i in range(0, len(points), step)]
        while True:
            for n, chunk in enumerate(chunks):
                game.mover.follow(chunk, during=trip.check)
                if slot.drift_check and n < len(chunks) - 1 and correct_drift(game):
                    log.info("Back on the saturator (loop %d, part %d).", loops + 1, n + 1)
                    game.mover.walk_to(*chunk[-1])
            loops += 1
            if slot.drift_check:
                # Sprinklers stay put while we're in the field. Re-placing
                # them where dead reckoning *thinks* the centre is (as this
                # used to every 3 loops) dragged them along with our drift
                # and walked the pattern off the field (seen live).
                if correct_drift(game):
                    log.info("Back on the saturator after loop %d.", loops)
                else:
                    log.info("Saturator not lined up after loop %d (not seen, or not "
                             "the saturator); using dead reckoning.", loops)
                game.mover.walk_to(0, 0)

    # ----------------------------------------------------------------- ai
    def _ai_gather(self, game: "Game", slot: FieldSlot, trip: GatherTrip) -> None:
        """Gather pollen first, and leave the pattern only for tokens worth it.

        Honey comes from pollen, so the bees keep working a pattern round the
        sprinkler (``ai.base_pattern``) the whole time. While walking, the
        screen is scanned for tokens; one that is valuable enough
        (``min_priority``), close enough (``max_detour`` studs) and inside the
        field interrupts the pattern. After grabbing it we rejoin the pattern
        at its nearest point. With a nearly full bag only tokens right next
        to us are taken, since the trip is about to end anyway.
        """
        ai = game.cfg.ai
        detector = create_detector(ai.model_path, ai.hive_color, ai.coin_detours)
        size = constants.field_extent(slot.name)
        bounds = (size[0] / 2 - 2, size[1] / 2 - 2)
        base = ai.base_pattern if ai.base_pattern in PATTERNS else "snake"
        if ai.style == "hop":
            self._hop_loop(game, trip, ai, detector, bounds)
            return
        points = build_pattern(base, size, size=slot.size, width=slot.width,
                               rotation=slot.rotation, invert=slot.invert,
                               shift=(slot.shift_x, slot.shift_z))
        self._ai_loop(game, slot, trip, ai, detector, bounds, points)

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

        def scan(turn: int = 0):
            if not hunting:
                return None
            frame = game.grab()
            reach = ai.full_bag_detour if trip.backpack >= 90 else ai.hop_reach
            return pick_target(detector.detect(frame), (frame.shape[1], frame.shape[0]),
                               priorities_for(ai), ai.studs_per_pixel, game.mover.offset,
                               bounds, max_studs=reach, min_priority=ai.min_priority,
                               view_turn=turn)

        while True:
            trip.check()
            t = now()
            grabs[:] = [g for g in grabs if t - g < 60]
            target = None
            if len(grabs) < ai.hop_max_per_minute:
                target = scan()
                if target is None and hunting and ai.look_every > 0 and ai.look_steps \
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
            if target:
                game.stats.add(f"tokens: {target.token.kind}")
                trip.tokens[target.token.kind] += 1
                grabs.append(now())
                game.mover.walk(target.dx, target.dz)
            elif rng.random() < still:
                game.control.sleep(0.5)
            else:
                x, z = game.mover.offset
                for _ in range(6):
                    nx = x + rng.uniform(-ai.hop_length, ai.hop_length)
                    nz = z + rng.uniform(-ai.hop_length, ai.hop_length)
                    if abs(nx) <= area[0] and abs(nz) <= area[1]:
                        break
                else:   # outside our range: step back toward the middle
                    nx, nz = x * 0.5, z * 0.5
                game.mover.walk_to(nx, nz)
            if recenter and now() - last["center"] >= recenter:
                last["center"] = now()
                if not correct_drift(game):
                    x, z = game.mover.offset
                    game.mover.walk_to(x * 0.5, z * 0.5)

    def _ai_loop(self, game, slot, trip, ai, detector, bounds, points) -> None:
        scan_gap = 1.0 / max(1, ai.max_fps)
        last = {"scan": float("-inf"), "center": game.control.now()}
        detours: list[float] = []
        hunting = not isinstance(detector, CircleTokenDetector) or ai.circle_detours
        if not hunting:
            log.info("AI gather: no token model set, so gathering with the %s "
                     "pattern only (turn on ai.coin_detours or set ai.model_path for token detours)", ai.base_pattern)

        def scan() -> None:
            trip.check()
            now = game.control.now()
            if not hunting or now - last["scan"] < scan_gap:
                return
            detours[:] = [t for t in detours if now - t < 60]
            if len(detours) >= ai.max_detours_per_minute:
                return
            last["scan"] = now
            frame = game.grab()
            reach = ai.full_bag_detour if trip.backpack >= 90 else ai.max_detour
            target = pick_target(detector.detect(frame), (frame.shape[1], frame.shape[0]),
                                 priorities_for(ai), ai.studs_per_pixel,
                                 game.mover.offset, bounds, max_studs=reach,
                                 min_priority=ai.min_priority)
            if target:
                raise _Detour(target)

        i = 0
        while True:
            try:
                game.mover.follow(points[i:] + points[:i], during=scan)
                i = 0
            except _Detour as d:
                t = d.target
                log.debug("AI: %s token %.1f studs away", t.token.kind,
                          (t.dx ** 2 + t.dz ** 2) ** 0.5)
                game.stats.add(f"tokens: {t.token.kind}")
                trip.tokens[t.token.kind] += 1
                detours.append(game.control.now())
                game.mover.walk(t.dx, t.dz)
                trip.check()
                # Detours go by dead reckoning, and far tokens are farther
                # than they look (live: 28 detours ended in the pumpkin
                # patch). So after each one, find the saturator again; if it
                # isn't lined up, head back toward the centre before going on.
                if not correct_drift(game):
                    x, z = game.mover.offset
                    game.mover.walk_to(x * 0.3, z * 0.3)
                i = _nearest(points, game.mover.offset)
            if game.control.now() - last["center"] >= ai.recenter_seconds:
                correct_drift(game)
                game.mover.walk_to(0, 0)
                last["center"] = game.control.now()
                i = _nearest(points, game.mover.offset)


def _back_to_start(game: "Game", slot: FieldSlot) -> None:
    """Stand where the route into the field ended, so the route home starts right.

    Routes home are dead reckoning from that spot. After minutes of patterns
    and token detours our position guess has drifted, and live (bamboo, Dec
    21) the walk home then missed the hive row twice in a row while the same
    route started straight after arriving found it. The saturator was placed
    on that spot, so line up on it first (still at the gather camera, where
    the saturator check is calibrated) and only then fall back to the guess.
    """
    if (slot.drift_check or slot.pattern == "ai") and correct_drift(game):
        log.info("Lined up on the saturator before heading home.")
    game.mover.walk_to(0, 0)


def _ai_label(game: "Game") -> str:
    """How AI gather trips are named in the trip log, so styles can be compared."""
    return f"ai:{game.cfg.ai.style}"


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


class _Detour(Exception):
    def __init__(self, target):
        super().__init__(target.token.kind)
        self.target = target


def _nearest(points, pos) -> int:
    return min(range(len(points)),
               key=lambda k: (points[k][0] - pos[0]) ** 2 + (points[k][1] - pos[1]) ** 2)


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
    anchor = PLAYER_ANCHOR
    held: set[str] = set()
    lost_since = None
    first = None
    fx = fy = float("nan")
    start = game.control.now()
    check_at, check_dist = None, None
    try:
        while game.control.now() - start < timeout:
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
    spp = game.cfg.ai.studs_per_pixel
    # The sprinkler marks the field center, so our offset is minus its offset.
    sx = (hit[0] - w * 0.5) * spp
    sz = (h * 0.55 - hit[1]) * spp
    game.mover.x, game.mover.z = -sx, -sz
    return True
