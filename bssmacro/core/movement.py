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
    def __init__(self, inp: InputBackend, control: Control, walkspeed: float):
        self.inp = inp
        self.control = control
        self.walkspeed = walkspeed
        self.x = 0.0
        self.z = 0.0

    # ------------------------------------------------------------ origin
    def reset_origin(self) -> None:
        self.x = self.z = 0.0

    @property
    def offset(self) -> tuple[float, float]:
        return self.x, self.z

    # ------------------------------------------------------------- walk
    def hold(self, keys: list[str], seconds: float) -> None:
        """Hold ``keys`` together for ``seconds`` (pause-aware)."""
        if seconds <= 0 or not keys:
            return
        self.inp.keys_down(keys)
        try:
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
            self.hold([zkey, xkey], diag * SQRT2 / self.walkspeed)
        rest_x, rest_z = ax - diag, az - diag
        if rest_x > 0.01:
            self.hold([xkey], rest_x / self.walkspeed)
        if rest_z > 0.01:
            self.hold([zkey], rest_z / self.walkspeed)
        self.x += dx
        self.z += dz

    def walk_to(self, x: float, z: float) -> None:
        """Walk to an absolute dead-reckoned position."""
        self.walk(x - self.x, z - self.z)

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
        for _ in range(presses):
            self.inp.press("pagedown")
            self.control.sleep(0.05)

    def look_level(self, presses: int = 4) -> None:
        for _ in range(presses):
            self.inp.press("pageup")
            self.control.sleep(0.05)
