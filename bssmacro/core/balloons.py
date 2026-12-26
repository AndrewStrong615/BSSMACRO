"""Field balloons over the flowers, seen from the overview camera.

A blue hive's bees leave big balloons in the field, blue ones and gold ones.
They take in pollen gathered from the flowers near them, and most of a blue
hive's honey comes from that (85% of it on andrew's, Dec 25). Each one shows
how full it is on a small green bar in its middle, always the same size on the
screen: a green bar with the plain colour of a balloon above and below it is
nothing else (seven pictures of a blue hive in Pine Tree, Dec 25).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .vision import cv2

WIDE = 800                      # pixels across that a look is worked on at
BAR = 25, 5                     # the bar there; it's a little bigger, but its ends fray
NEAR = 25, 9                    # what's looked at above and below it, for the colour
APART = 14                      # ... and how far from its middle
GREEN = (45, 60, 60), (85, 255, 255)
COLOURS = {"blue": ((104, 110, 45), (124, 255, 255)), "gold": ((15, 70, 60), (31, 215, 235))}
MOSTLY = 0.7                    # share of the bar that must be green: its white numbers thin it out
ENDS = 25, (7, 5)               # ... and beside its ends: between rows of flowers the grass goes on
PLAIN = 0.85                    # share of what's above and below that has the balloon's colour


@dataclass
class Balloon:
    x: float                    # pixels in the picture it was found in
    y: float
    colour: str                 # "blue" or "gold"


def find_balloons(frame: np.ndarray) -> list[Balloon]:
    """The balloons in an RGB look whose bars show."""
    if cv2 is None:
        return []
    k = WIDE / frame.shape[1]
    small = cv2.medianBlur(cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), 5)
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)

    def share(lo_hi, box):
        return cv2.boxFilter(cv2.inRange(hsv, *map(np.array, lo_hi)), cv2.CV_32F, box,
                             borderType=cv2.BORDER_CONSTANT) / 255

    bar = share(GREEN, BAR)
    if bar.max() < MOSTLY:
        return []
    out = []
    for colour, limits in COLOURS.items():
        plain = share(limits, NEAR)
        both = np.zeros_like(plain)
        both[APART:-APART] = np.minimum(plain[:-2 * APART], plain[2 * APART:])
        far, box = ENDS
        end = share(limits, box)
        ends = np.zeros_like(plain)
        ends[:, far:-far] = np.minimum(end[:, :-2 * far], end[:, 2 * far:])
        fits = ((bar >= MOSTLY) & (both >= PLAIN) & (ends >= PLAIN)).astype(np.uint8)
        n, _, _, middles = cv2.connectedComponentsWithStats(cv2.dilate(fits, np.ones((5, 9), np.uint8)))
        out += [Balloon(x / k, y / k, colour) for x, y in middles[1:n]]
    return out
