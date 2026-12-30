"""Walking, turning and camera control.

Distances are in studs and converted to key-hold times with the player's
walk speed, so one set of paths and patterns works at any speed. Axes are
camera-relative: +x is right (D), +z is forward (W).

The mover keeps a dead-reckoned position since the last :meth:`reset_origin`
so gathering can stay inside the field without seeing the player.
"""

from __future__ import annotations

import logging
import math

from .control import Control
from .input import InputBackend

SQRT2 = math.sqrt(2.0)
LONG_GAP = 0.3          # s without a look at our speed that's worth a line in the log
LAST_STRETCH = 0.15     # s: the end of a walk is one sleep, with no look at the screen


log = logging.getLogger(__name__)

class Mover:
    def __init__(self, inp: InputBackend, control: Control, walkspeed: float, speed=None):
        self.inp = inp
        self.control = control
        self.walkspeed = walkspeed
        # Optional: returns the current speed as a multiple of walkspeed
        # (haste etc., see buffs.SpeedReader). Walks then cover the planned
        # distance at whatever speed we really have.
        self.speed = speed
        # s between looks at our speed. On routes the game sets it to nothing
        # much, as Natro's Walk asks again as soon as it has the answer.
        self.every = 0.1
        self.x = 0.0
        self.z = 0.0
        # Optional: called every ~0.1 s while walking; may raise to stop the
        # walk (the gather trip's off-field guard). ``held`` is what's down.
        self.guard = None
        # Optional: called just as often on a walk; waits, with the keys let go,
        # while the game can't get them (see Game.wait_for_front).
        self.attend = None
        self.held: tuple[str, ...] = ()
        # How far the last walk got, in seconds at walkspeed, and the speed
        # it ended at (see :meth:`walked_before`).
        self.covered = 0.0
        self._pace = 1.0
        self.forget_way()

    # ------------------------------------------------------------ origin
    def reset_origin(self) -> None:
        self.x = self.z = 0.0

    def forget_way(self) -> None:
        """A route begins: note afresh how its walks went, in case it misses."""
        self.slowest, self.fastest = math.inf, 0.0      # times our walk speed
        self.longest_gap = 0.0                          # s without a look at our speed

    @property
    def offset(self) -> tuple[float, float]:
        return self.x, self.z

    @property
    def pace(self) -> float:
        """Our speed at the end of the last walk, as a multiple of walkspeed."""
        return self._pace

    # ------------------------------------------------------------- walk
    def hold(self, keys: list[str], seconds: float) -> None:
        """Hold ``keys`` together for ``seconds`` of walking at walkspeed (pause-aware).

        With haste compensation on, ``seconds`` is the distance at our base
        walkspeed: under haste we let go sooner. Routes are timed this way,
        and live (bamboo, Dec 21) haste x1.2 from gathering made every leg of
        the walk home 20% long, so it missed the hive row each time.
        """
        if seconds <= 0 or not keys:
            return
        self.inp.keys_down(keys)
        before, self.held = self.held, tuple(k.lower() for k in keys)
        try:
            if {k.lower() for k in keys} & {"w", "a", "s", "d"}:
                self._walk_for(seconds, self.control.now(), keys)
            else:   # zooming, turning or other keys: haste doesn't apply
                self.control.sleep(seconds)
        finally:
            self.held = before
            self.inp.keys_up(keys)

    def coast(self, seconds: float) -> None:
        """Walk on for ``seconds`` at walkspeed with the keys that are already
        down, and leave them down (a route's ``tiles`` step between ``down``
        and ``up``). As in Natro, haste counts here too."""
        keys = sorted({"w", "a", "s", "d"} & self.inp.held)
        if not keys or seconds <= 0:
            self.control.sleep(seconds)
            return
        before, self.held = self.held, tuple(keys)
        try:
            self._walk_for(seconds, self.control.now(), keys)
        finally:
            self.held = before

    def walk(self, dx: float, dz: float) -> None:
        """Walk a camera-relative offset in studs.

        The shared part of the two axes is walked diagonally (Roblox keeps
        total speed constant, so each axis moves at speed / sqrt(2)), then
        the rest in a straight line.
        """
        if self.walkspeed <= 0:
            raise ValueError("walkspeed must be positive")
        xkey = "d" if dx > 0 else "a"
        zkey = "w" if dz > 0 else "s"
        ax, az = abs(dx), abs(dz)
        diag = min(ax, az)
        goal = self.x + dx, self.z + dz
        if diag > 0.01:
            self._walk_keys([zkey, xkey], diag * SQRT2 / self.walkspeed)
        rest_x, rest_z = ax - diag, az - diag
        if rest_x > 0.01:
            self._walk_keys([xkey], rest_x / self.walkspeed)
        if rest_z > 0.01:
            self._walk_keys([zkey], rest_z / self.walkspeed)
        self.x, self.z = goal      # the legs added up to this, bar rounding

    def walk_to(self, x: float, z: float) -> None:
        """Walk to an absolute dead-reckoned position."""
        self.walk(x - self.x, z - self.z)

    def _legs(self, dx: float, dz: float) -> list[tuple[frozenset, float]]:
        """The key sets and hold times that walk an offset (as :meth:`walk`)."""
        xkey = "d" if dx > 0 else "a"
        zkey = "w" if dz > 0 else "s"
        ax, az = abs(dx), abs(dz)
        diag = min(ax, az)
        legs = []
        if diag > 0.01:
            legs.append((frozenset((zkey, xkey)), diag * SQRT2 / self.walkspeed))
        if ax - diag > 0.01:
            legs.append((frozenset((xkey,)), (ax - diag) / self.walkspeed))
        if az - diag > 0.01:
            legs.append((frozenset((zkey,)), (az - diag) / self.walkspeed))
        return legs

    def follow(self, points, during=None) -> None:
        """Walk through ``points`` in one continuous movement.

        Unlike calling :meth:`walk_to` per point, keys stay held from one
        segment to the next: a key that the next segment also needs is never
        let go, and new keys go down before old ones come up, so the
        character doesn't stop and start at every corner (andrew saw the
        stop-start "jitter" slow gathering, worst with speed boosts).

        ``during`` (e.g. the gather checks, which read the screen) runs at
        the start of each point's first leg *while walking*, and its time is
        taken off that leg, so slow checks don't stall the walk.
        """
        if self.walkspeed <= 0:
            raise ValueError("walkspeed must be positive")
        held: set[str] = set()
        try:
            for x, z in points:
                first = True
                for keys, secs in self._legs(x - self.x, z - self.z):
                    self._switch_keys(held, keys)
                    start = self.control.now()
                    if first and during is not None:
                        during()
                    first = False
                    self._walk_for(secs, start, keys)
                self.x, self.z = x, z
        finally:
            if held:
                self.inp.keys_up(sorted(held))
            self.held = ()

    def _walk_keys(self, keys: list[str], secs: float) -> None:
        """Like :meth:`hold`, but for walking: scaled by the current speed."""
        if secs <= 0 or not keys:
            return
        self.inp.keys_down(keys)
        self.held = tuple(sorted(keys))
        try:
            self._walk_for(secs, self.control.now(), keys)
        finally:
            self.inp.keys_up(keys)
            self.held = ()

    def moved(self, keys, seconds: float) -> None:
        """Count ``seconds`` at walkspeed with ``keys`` held into our position."""
        names = {k.lower() for k in keys}
        dx = ("d" in names) - ("a" in names)
        dz = ("w" in names) - ("s" in names)
        if dx or dz:
            step = self.walkspeed * seconds / math.hypot(dx, dz)
            self.x += dx * step
            self.z += dz * step

    def _walk_for(self, secs: float, start: float, keys=()) -> None:
        """Keep walking (``keys`` already held) until ``secs`` seconds' worth
        of distance at walkspeed is covered, counting from ``start``.

        The position is kept up to date even when the guard or a stop cuts
        the walk short; it used to jump back to where the walk began, which
        put the safe box and the way back in the wrong place.
        """
        left = [secs]
        self._factors: list[float] = []
        new_leg = getattr(self.speed, "new_leg", None)
        if new_leg is not None:
            new_leg(keys)
        try:
            self._walk_until(left, start)
            left[0] = 0.0
        finally:
            self.covered = secs - left[0]
            self._pace = self._factors[-1] if self._factors else 1.0
            self.moved(keys, self.covered)
            f = self._factors
            # Live (pine tree, rounds all11/all16) haste built 0->3 over the
            # long w legs of the walk home; say when a leg's speed changed.
            if f and max(f) - min(f) > 0.05 and secs >= 1.0:
                log.info("Speed changed during a %.1f s leg (x%.2f to x%.2f); held %.1f s.",
                         secs, f[0], f[-1], self.control.now() - start)

    def walked_before(self, still: float) -> float:
        """How far the last walk got before it stood still for its last
        ``still`` seconds, in seconds at walkspeed, as holds are given."""
        return max(0.0, self.covered - still * self._pace)

    def _walk_until(self, left: list[float], start: float) -> None:
        """Count ``left[0]`` seconds of walking down to nothing. Between two
        looks at our speed we count the average of both, as Natro's Walk does.
        Time we stood waiting isn't walking: a pause of a second made a leg a
        second short, and he stopped before Blue HQ's door."""
        last, before, unseen, waited = start, None, 0.0, self.control.waited
        while True:
            if self.attend is not None:
                self.attend()
            factor = 1.0 if self.speed is None else max(0.25, min(4.0, float(self.speed())))
            if self.speed is not None and (not self._factors or self._factors[-1] != factor):
                self._factors.append(factor)
                self.slowest, self.fastest = min(self.slowest, factor), max(self.fastest, factor)
            last, waited = last + self.control.waited - waited, self.control.waited
            now = self.control.now()
            if before is not None:
                self.longest_gap = max(self.longest_gap, now - last)
            left[0] -= (now - last) * (factor if before is None else (before + factor) / 2)
            if before is not None and now - last > max(LONG_GAP, unseen):
                unseen = now - last
                log.debug("Walked %.2f s without looking at our speed.", unseen)
            before = factor
            take = getattr(self.speed, "take_owed", None)
            if take is not None:
                left[0] += take()
            last = now
            if left[0] <= 1e-3:
                return
            step = left[0] / factor
            # Nothing may look at the screen in the last bit: whatever that
            # takes, we'd walk too far (at haste x1.5, 1.2 tiles per 0.1 s).
            if self.guard is not None and step > LAST_STRETCH:
                self.guard()
                now = self.control.now()
                left[0] -= (now - last) * factor
                last = now
                if left[0] <= 1e-3:
                    return
                step = left[0] / factor
            whole = self.speed is None and self.guard is None
            self.control.sleep(step if whole or step <= LAST_STRETCH else self.every)
            if step <= LAST_STRETCH:
                return

    def _switch_keys(self, held: set[str], keys) -> None:
        new = set(keys)
        down, up = sorted(new - held), sorted(held - new)
        if down:
            self.inp.keys_down(down)
        if up:
            self.inp.keys_up(up)
        held.clear()
        held.update(new)
        self.held = tuple(sorted(new))

    def jump(self) -> None:
        self.inp.press("space")

    # ----------------------------------------------------------- camera
    def turn(self, steps: int) -> None:
        """Rotate the camera in 45 degree steps; positive is clockwise."""
        key = "." if steps > 0 else ","
        for _ in range(abs(steps)):
            self.inp.press(key)
            self.control.sleep(0.05)

    def zoom_out(self, seconds: float = 1.5) -> None:
        self.hold(["o"], seconds)

    def zoom_in(self, seconds: float = 1.5) -> None:
        self.hold(["i"], seconds)

    def look_down(self, presses: int = 4) -> None:
        """Tilt the camera to look down on the player from above.

        Checked live: in Bee Swarm, PageUp raises the camera over the player
        (a more top-down view) and PageDown lowers it toward the ground.
        """
        for _ in range(presses):
            self.inp.press("pageup")
            self.control.sleep(0.05)

    def look_level(self, presses: int = 4) -> None:
        """Undo :meth:`look_down`."""
        for _ in range(presses):
            self.inp.press("pagedown")
            self.control.sleep(0.05)
