"""Which buffs we have, and how many of each, for the hourly report.

Every buff is a tile of 38 pixels in a row at the top left, in its own colour. This is
DetectBuffs of StatMonitor, the hourly report of Natro Macro (GPL-3.0, by SP): it looks
for a few pixels in exactly that colour along the tile's bottom, which is the last part
to drain. The counts in the corners are read by :func:`buffs.read_stacks`.

Haste, Precision and the bear morphs already have readers of their own in ``buffs``.
"""

from __future__ import annotations

import numpy as np

from . import buffs, pictures
from .buffs import TILE

TOP = 52                # the first row of the strip StatMonitor looks at, in our window
LOW, BOTTOM = 30, 50    # the rows of it where a tile's bottom is
LETTERS = (78, 95)      # the rows of the window the counts are written in
OFF = 1                 # how far a colour may be off

# Buffs that show a count of up to ten, by their tile's colour.
COUNTED = {
    "focus": 0x22FF06, "bomb combo": 0x272727, "balloon aura": 0xFAFD38,
    "wealth clock": 0xE2AC35, "reindeer fetch": 0xCC2C2C, "inspire": 0xF4EF14,
}
# Buffs that are only on or off.
PLAIN = {"jelly bean share": 0xF9CCFF, "baby love": 0x8DE4F3}
BLOAT = 0x4880CC                        # Bubble Bloat drains from x6 to x1
NOTES = 0xF0F0F0                        # melody and haste share a colour ...
NOTE = 0x242424                         # ... but only melody has this in it
BOOST = 0x90FF8E                        # the tile of a red, blue or white boost ...
RED, BLUE = 0xE46156, 0x56A4E4          # ... and its flower
# A mark's tile is one green; what it's for shows in a few pixels of its lowest rows.
MARKS = {
    "pollen mark": ("3d713b3d713b3d713b3d713b3d713b396a381f39221422185d603fbdb472", 6),
    "honey mark": ("3d713b3d713b3d713b3d713b386736192f1d1c26169e8a1decc722", 6),
    "festive mark": ("3d713b3258303b40336f4339b94c3bb94938b34939ad4839b24938b84938b64938", 6),
    "guiding star": ("efe490eee28ee7d283e1c779d2b87092814f90804ed2b870e2c87ae9d484eee38fefe490", 10),
}
THREE_TOP = 81
THREE = np.array([[c == "#" for c in row] for row in (
    "..###..", ".#####.", "##...##", ".....##", "....###", "....###",
    ".....##", "......#", "......#", "##...##", "#######", "..###..")])
# In the order of the report, with the most of each.
MOST = {"haste": 10, "focus": 10, "bomb combo": 10, "balloon aura": 10, "inspire": 10,
        "red boost": 10, "blue boost": 10, "white boost": 10, "precision": 10,
        "wealth clock": 5, "reindeer fetch": 10, "pollen mark": 3, "honey mark": 3,
        "festive mark": 1, "melody": 1, "baby love": 1, "bear morph": 1,
        "jelly bean share": 1, "guiding star": 1}


def _is(area: np.ndarray, colour: int, off: int = OFF) -> np.ndarray:
    want = np.array([colour >> 16, colour >> 8 & 255, colour & 255], np.int16)
    return (np.abs(area - want) <= off).all(axis=2)


def _runs(area: np.ndarray, colour: int, wide: int = 5) -> list[int]:
    """Where ``wide`` pixels in a row have the colour: one x per tile, its rightmost."""
    fits = _is(area, colour)
    run = fits[:, wide - 1:].copy()
    for i in range(1, wide):
        run &= fits[:, wide - 1 - i:-i]
    found: list[int] = []
    for x in np.flatnonzero(run.any(axis=0))[::-1]:
        x = int(x) + wide - 1
        if not found or found[-1] - x >= TILE - 1:
            found.append(x)
    return found


def _row(area: np.ndarray, row: str, off: int) -> int | None:
    """The rightmost place of a row of pixels, or None."""
    want = np.frombuffer(bytes.fromhex(row), np.uint8).reshape(-1, 3).astype(np.int16)
    wide = area.shape[1] - len(want) + 1
    if wide <= 0:
        return None
    fits = np.ones((area.shape[0], wide), bool)
    for i, colour in enumerate(want):
        fits &= (np.abs(area[:, i:i + wide] - colour) <= off).all(axis=2)
        if not fits.any():
            return None
    return int(np.flatnonzero(fits.any(axis=0))[-1]) + len(want) - 1


def _three(frame: np.ndarray, left: int) -> bool:
    """Whether a tile's count is x3. It's too much like x8 for ``read_stacks`` on Focus's
    bright green and on a mark's flower. White is light in each colour, those aren't."""
    seen = frame[THREE_TOP:THREE_TOP + len(THREE), left + 27:left + 34].min(axis=2) > 150
    return seen.shape == THREE.shape and bool((seen == THREE).mean() > 0.93)


def _number(frame: np.ndarray, x0: int, x1: int) -> int | None:
    """The number written between two columns, as Natro reads those of two digits or more."""
    digits: dict[int, int] = {}
    for n in (0, 2, 4, 5, 6, 7, 8, 9, 1, 3):
        for x, _ in pictures.find_all(frame, f"buff_{n}", 20, (x0, LETTERS[0], x1, LETTERS[1])):
            if n == 1 and digits.get(x - 5) == 4 or n == 3 and digits.get(x - 1) == 8:
                continue        # the upright of a 4, the right half of an 8
            if all(abs(x - other) >= 3 for other in digits):
                digits[x] = n
    return int("".join(str(digits[x]) for x in sorted(digits))) if digits else None


def read(frame: np.ndarray) -> dict[str, float]:
    """The buffs that are on, by name, and their count (1 for one without a count).

    Also "balloon blessing" (its count) and "bubble bloat" (what it multiplies by), which
    the report shows as they are now.
    """
    out: dict[str, float] = {}
    strip = frame[TOP:TOP + BOTTOM].astype(np.int16)
    if strip.shape[0] < BOTTOM or strip.shape[1] < 2 * TILE:
        return out
    low, marks = strip[LOW:], strip[20:]

    def stacks(right: int) -> int:
        left = right + 1 - TILE
        return 3 if _three(frame, left) else buffs.read_stacks(frame, left, buffs.TILE_TOP, TILE)

    speed = buffs.read_speed_buffs(frame)
    out["haste"], out["bear morph"] = speed.haste, int(speed.bear)
    out["precision"] = buffs.read_precision(frame)[0]
    for name, colour in COUNTED.items():
        if places := _runs(low, colour):
            out[name] = stacks(places[0])
    for name, colour in PLAIN.items():
        out[name] = int(bool(_runs(low, colour)))
    for name, (row, off) in MARKS.items():
        at = _row(low if name == "guiding star" else marks, row, off)
        if at is not None:
            # These pixels are the tile's first (Pollen Mark, live), not its last.
            left = at + 1 - len(row) // 6
            out[name] = 1 if MOST[name] == 1 else min(MOST[name], stacks(left + TILE - 1))
    for right in _runs(low, BOOST):
        flower = strip[15:34, max(0, right + 1 - TILE):right]
        name = "red" if _is(flower, RED, 20).any() else "blue" if _is(flower, BLUE, 20).any() \
            else "white"
        out[f"{name} boost"] = stacks(right)
    # The note's stem: two rows of three dark pixels, in a tile of the shared colour.
    for right in _runs(low, NOTES):
        note = _is(strip[15:40, max(0, right + 1 - TILE):right], NOTE, 12)
        if (note[:-1, :-2] & note[:-1, 1:-1] & note[:-1, 2:]
                & note[1:, :-2] & note[1:, 1:-1] & note[1:, 2:]).any():
            out["melody"] = 1
    if at := pictures.find(frame, "buff_Blessing", 21, (0, TOP, frame.shape[1], TOP + BOTTOM), 7):
        whole = pictures.find(frame, "buff_Blessingx100", 20,
                              (0, TOP, frame.shape[1], TOP + BOTTOM), 7)
        out["balloon blessing"] = 100 if whole else min(100, _number(frame, at[0] + 8,
                                                                    at[0] + 36) or 1)
    if bloat := _runs(low, BLOAT, 4):
        full = _is(strip[6:44, bloat[0] - 3:bloat[0] + 1], BLOAT).all(axis=1)
        out["bubble bloat"] = round(1 + 5 * (38 - int(full.argmax())) / 38, 2)
    return {name: n for name, n in out.items() if n}
