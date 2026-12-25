"""Reading how much of each nectar we have from the buff bar.

Each nectar is a tile in its own colour that drains from the top over 24 hours.
Natro Macro (GPL-3.0, NatroTeam) looks for that exact colour and counts its rows
of the tile's 38 (ba_GetNectarPercent). We count from each tile's bottom up and
want a few pixels in every row: flowers behind the bar have those colours too.
"""

from __future__ import annotations

import numpy as np

from .buffs import BAR, TILE

COLOURS = {
    "comforting": (0x7E, 0x9E, 0xB3),
    "motivating": (0x93, 0x7D, 0xB3),
    "satisfying": (0xB3, 0x98, 0xA7),
    "refreshing": (0x78, 0xB3, 0x75),
    "invigorating": (0xB3, 0x59, 0x51),
}
TILE_TOP = 58           # the tiles' first row, from the window's top (live)
WIDE = 4                # pixels a row must show; the icon hides most in some (6 at least, live)
HOURS_FULL = 24.0       # a full nectar lasts this long


def read_nectars(frame: np.ndarray, tolerance: int = 1) -> dict[str, float]:
    """Percent of each nectar the buff bar shows; 0 for one that isn't there."""
    # Roblox draws its buttons and tiles in pixels: the same in every window size.
    band = frame[TILE_TOP:TILE_TOP + TILE, :BAR].astype(np.int16)
    out = dict.fromkeys(COLOURS, 0.0)
    if band.shape[0] < TILE or band.shape[1] < TILE:
        return out
    for name, colour in COLOURS.items():
        fits = (np.abs(band - colour) <= tolerance).all(axis=2)[::-1]   # from the bottom up
        tiles = fits[:, :fits.shape[1] // TILE * TILE].reshape(TILE, -1, TILE)
        full = np.logical_and.accumulate(tiles.sum(axis=2) >= WIDE)
        out[name] = round(100.0 * int(full.sum(axis=0).max()) / TILE, 1)
    return out


def drained(percent: float, hours: float) -> float:
    """What is left of ``percent`` after ``hours``."""
    return max(0.0, percent - 100.0 * max(0.0, hours) / HOURS_FULL)


def draw_nectar(frame: np.ndarray, name: str, percent: float, slot: int = 3) -> np.ndarray:
    """Paint a nectar's tile in the ``slot``-th place of the buff bar (for tests)."""
    x, full = slot * TILE, round(percent / 100 * TILE)
    frame[TILE_TOP:TILE_TOP + TILE, x:x + TILE] = (60, 60, 60)
    frame[TILE_TOP + TILE - full:TILE_TOP + TILE, x:x + TILE] = COLOURS[name]
    frame[TILE_TOP + 8:TILE_TOP + 30, x + 9:x + 30] = (20, 20, 20)      # its icon
    return frame
