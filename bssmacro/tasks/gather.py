"""Gathering: travel to a field, place sprinklers, run a pattern or AI
gather until it is time to leave, then go home and convert."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .. import constants
from ..config import FieldSlot
from ..core import vision
from ..core.patterns import build_pattern
from ..core.tokens import create_detector, pick_target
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
        pct = vision.backpack_percent(frame, g.cfg.capture.backpack_offset)
        minutes = (now - g.last_convert) / 60
        if pct is None:
            # Meter not visible (menu open, effect on screen): rely on time.
            self._last_change = now
            if convert_due(g, None, minutes):
                raise LeaveField(f"convert rule ({minutes:.0f} min)")
        else:
            self.backpack = pct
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

    def enabled(self, game: "Game") -> bool:
        g = game.cfg.gather
        return bool(g.fields) and not g.disable_gathering

    def due(self, game: "Game") -> bool:
        return True

    def next_slot(self, game: "Game") -> FieldSlot:
        fields = game.cfg.gather.fields
        slot = fields[self.index % len(fields)]
        if game.cfg.gather.rotate_fields:
            self.index = (self.index + 1) % len(fields)
        return slot

    def run(self, game: "Game") -> None:
        slot = self.next_slot(game)
        if not game.go_to_field(slot.name):
            # Without a route we cannot reach the field; avoid a tight loop.
            game.control.sleep(5)
            return
        game.status(f"Gathering in {slot.name} ({slot.pattern})")
        if slot.turn_camera:
            game.mover.turn(slot.turn_camera)
        game.place_sprinklers()
        trip = GatherTrip(game, slot)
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
            game.stats.add_field_time(slot.name, trip.elapsed())
        log.info("Leaving %s: %s", slot.name, reason)
        game.stats.add("gather trips")
        if reason == "disconnected":
            return  # the reconnect task picks this up next
        game.return_to_hive(slot.return_method)
        game.convert()

    # ------------------------------------------------------------ pattern
    def _pattern_gather(self, game: "Game", slot: FieldSlot, trip: GatherTrip) -> None:
        size = constants.field_extent(slot.name)
        points = build_pattern(slot.pattern, size, size=slot.size, width=slot.width,
                               rotation=slot.rotation, invert=slot.invert,
                               shift=(slot.shift_x, slot.shift_z))
        loops = 0
        while True:
            for x, z in points:
                game.mover.walk_to(x, z)
                trip.check()
            loops += 1
            if slot.drift_check:
                # Sprinklers stay put while we're in the field. Re-placing
                # them where dead reckoning *thinks* the centre is (as this
                # used to every 3 loops) dragged them along with our drift
                # and walked the pattern off the field (seen live).
                correct_drift(game)
                game.mover.walk_to(0, 0)

    # ----------------------------------------------------------------- ai
    def _ai_gather(self, game: "Game", slot: FieldSlot, trip: GatherTrip) -> None:
        ai = game.cfg.ai
        detector = create_detector(ai.model_path, ai.hive_color)
        size = constants.field_extent(slot.name)
        bounds = (size[0] / 2 - 2, size[1] / 2 - 2)
        game.mover.look_down()
        frame_gap = 1.0 / max(1, ai.max_fps)
        last_center = game.control.now()
        idle = 0
        while True:
            trip.check()
            frame = game.grab()
            tokens = detector.detect(frame)
            target = pick_target(tokens, (frame.shape[1], frame.shape[0]),
                                 ai.token_priority, ai.studs_per_pixel,
                                 game.mover.offset, bounds)
            if target:
                idle = 0
                # Walk part of the way, then look again: tokens move and expire.
                step = min(1.0, 8.0 / max(0.1, (target.dx ** 2 + target.dz ** 2) ** 0.5))
                game.mover.walk(target.dx * step, target.dz * step)
            else:
                idle += 1
                if idle >= 3:
                    game.mover.walk_to(0, 0)
                    idle = 0
                game.control.sleep(frame_gap)
            if game.control.now() - last_center >= ai.recenter_seconds:
                correct_drift(game)
                game.mover.walk_to(0, 0)
                last_center = game.control.now()


def correct_drift(game: "Game") -> None:
    """If a sprinkler template is captured, use it to fix the position guess."""
    if not vision.has_template("sprinkler"):
        return
    frame = game.grab()
    hit = vision.find_template(frame, "sprinkler", threshold=0.7)
    if not hit:
        return
    h, w = frame.shape[:2]
    spp = game.cfg.ai.studs_per_pixel
    # The sprinkler marks the field center, so our offset is minus its offset.
    sx = (hit[0] - w * 0.5) * spp
    sz = (h * 0.55 - hit[1]) * spp
    game.mover.x, game.mover.z = -sx, -sz
