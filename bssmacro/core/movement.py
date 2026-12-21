"""Walking, turning and camera control.

Distances are in studs and converted to key-hold times with the player's
walk speed, so one set of paths and patterns works at any speed. Axes are
camera-relative: +x is right (D), +z is forward (W).

The mover keeps a dead-reckoned position since the last :meth:`reset_origin`
so gathering can stay inside the field without seeing the player.
"""

from __future__ import annotations

import math

from .control import Control
from .input import InputBackend

SQRT2 = math.sqrt(2.0)


class Mover:
    def __init__(self, inp: InputBackend, control: Control, walkspeed: float, speed=None):
        self.inp = inp
        self.control = control
        self.walkspeed = walkspeed
        # Optional: returns the current speed as a multiple of walkspeed
        # (haste etc., see buffs.SpeedReader). Walks then cover the planned
        # distance at whatever speed we really have.
        self.speed = speed
        self.x = 0.0
        self.z = 0.0
        # Optional: called every ~0.1 s while walking; may raise to stop the
        # walk (the gather trip's off-field guard). ``held`` is what's down.
        self.guard = None
        self.held: tuple[str, ...] = ()

    # ------------------------------------------------------------ origin
    def reset_origin(self) -> None:
        self.x = self.z = 0.0

    @property
    def offset(self) -> tuple[float, float]:
        return self.x, self.z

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
        try:
            if {k.lower() for k in keys} & {"w", "a", "s", "d"}:
                self._walk_for(seconds, self.control.now())
            else:   # zooming, turning or other keys: haste doesn't apply
                self.control.sleep(seconds)
        finally:
            self.inp.keys_up(keys)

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
        if diag > 0.01:
            self._walk_keys([zkey, xkey], diag * SQRT2 / self.walkspeed)
        rest_x, rest_z = ax - diag, az - diag
        if rest_x > 0.01:
            self._walk_keys([xkey], rest_x / self.walkspeed)
        if rest_z > 0.01:
            self._walk_keys([zkey], rest_z / self.walkspeed)
        self.x += dx
        self.z += dz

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
                    self._walk_for(secs, start)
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
            self._walk_for(secs, self.control.now())
        finally:
            self.inp.keys_up(keys)
            self.held = ()

    def _walk_for(self, secs: float, start: float) -> None:
        """Keep walking (keys already held) until ``secs`` seconds' worth of
        distance at walkspeed is covered, counting from ``start``."""
        if self.speed is None:
            while True:
                remaining = secs - (self.control.now() - start)
                if remaining <= 1e-3:
                    return
                if self.guard is not None:
                    self.guard()
                self.control.sleep(remaining if self.guard is None else min(0.1, remaining))
        factor = max(0.25, min(4.0, float(self.speed())))
        last = start
        while True:
            now = self.control.now()
            secs -= (now - last) * factor
            last = now
            if secs <= 1e-3:
                return
            if self.guard is not None:
                self.guard()
            factor = max(0.25, min(4.0, float(self.speed())))
            self.control.sleep(min(0.1, secs / factor))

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
