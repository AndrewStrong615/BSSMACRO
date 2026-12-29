"""Reading game state from screenshots.

Everything here works on plain RGB numpy arrays so it can be unit tested with
synthetic frames. Positions are given as fractions of the window so they
survive resolution changes. Template matching uses OpenCV when it is
installed and quietly reports "not found" when it is not.
"""

from __future__ import annotations

import logging
import math
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..config import TEMPLATE_DIR
from . import layout

log = logging.getLogger(__name__)

try:  # OpenCV is optional; patterns and timers work without it.
    import cv2  # type: ignore
except Exception:  # pragma: no cover - depends on install
    cv2 = None


def to_hsv(rgb: np.ndarray) -> np.ndarray:
    """Vectorised RGB(uint8) -> HSV with h in [0,360), s and v in [0,1]."""
    arr = rgb.astype(np.float32) / 255.0
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    mx = arr.max(axis=-1)
    mn = arr.min(axis=-1)
    diff = mx - mn
    h = np.zeros_like(mx)
    nz = diff > 1e-6
    rm = nz & (mx == r)
    gm = nz & (mx == g) & ~rm
    bm = nz & ~rm & ~gm
    h[rm] = (60 * ((g[rm] - b[rm]) / diff[rm]) + 360) % 360
    h[gm] = 60 * ((b[gm] - r[gm]) / diff[gm]) + 120
    h[bm] = 60 * ((r[bm] - g[bm]) / diff[bm]) + 240
    s = np.where(mx > 1e-6, diff / np.maximum(mx, 1e-6), 0)
    return np.stack([h, s, mx], axis=-1)


# -------------------------------------------------------------- backpack
# The pollen meter at the top of the screen changes color as the backpack
# fills: green when empty, through yellow and orange, to red when full.
# Reference colors per 5% step, from Natro Macro's backpack reader
# (submacros/background.ahk, GPL-3.0).
BACKPACK_COLORS: list[tuple[int, tuple[int, int, int]]] = [
    (0, (0x41, 0xFF, 0x86)), (5, (0x41, 0xFE, 0x83)), (10, (0x43, 0xFC, 0x85)),
    (15, (0x45, 0xF8, 0x83)), (20, (0x47, 0xF4, 0x81)), (25, (0x4D, 0xEE, 0x7E)),
    (30, (0x52, 0xE8, 0x7B)), (35, (0x55, 0xE0, 0x78)), (40, (0x5E, 0xD6, 0x74)),
    (45, (0x62, 0xCC, 0x70)), (50, (0x6C, 0xC1, 0x6A)), (55, (0x72, 0xB5, 0x65)),
    (60, (0x7B, 0xA7, 0x5F)), (65, (0x88, 0x98, 0x58)), (70, (0x90, 0x88, 0x51)),
    (75, (0xA0, 0x76, 0x4A)), (80, (0xAD, 0x64, 0x42)), (85, (0xB6, 0x52, 0x3B)),
    (90, (0xD3, 0x3E, 0x32)), (95, (0xE0, 0x2C, 0x2C)), (100, (0xF7, 0x1A, 0x20)),
]
_BP_PCTS = np.array([p for p, _ in BACKPACK_COLORS])
_BP_RGB = np.array([c for _, c in BACKPACK_COLORS], dtype=np.float32)


def backpack_color_percent(rgb) -> tuple[int, float]:
    """Nearest reference step for one color: (percent, color distance)."""
    d = np.linalg.norm(_BP_RGB - np.asarray(rgb, dtype=np.float32), axis=1)
    i = int(np.argmin(d))
    return int(_BP_PCTS[i]), float(d[i])


# Natro looks 34 rows from its GetYOffset, about 21 down on andrew's screen.
HONEY_TEXT_ROWS = 56
HONEY_TEXT_GOLD = np.array([255, 226, 128], np.int16)


def backpack_percent(frame: np.ndarray, offset: tuple[int, int] = (62, 6),
                     search_rows: int = 60, max_distance: float = 30.0) -> int | None:
    """Read how full the backpack is (0-100), or None if the meter isn't seen.

    The meter is read at ``offset`` pixels right of the window's center and
    down from its top (Natro's spot). Roblox's top bar can push the UI down,
    so we scan the first ``search_rows`` rows at that x and keep the pixel
    that best matches a meter color.
    """
    h, w = frame.shape[:2]
    dx, dy = int(round(float(offset[0]))), int(round(float(offset[1])))
    x = min(w - 1, w // 2 + dx)
    rows = frame[:min(h, max(int(search_rows), dy + 1)), max(0, x - 1):x + 2]
    if rows.size == 0:
        return None
    # The meter fill is a flat colour a few rows tall, inside the light
    # pollen box. The game world shows above and below the box, and live
    # (Dec 22, round 11) a red mushroom cap and red flowers there read as a
    # full bag seconds after arriving with an empty one (mushroom, mountain
    # top, pepper, cactus). So only a run of matching rows with the box's
    # light frame just above and just below it counts.
    middle = rows[:, rows.shape[1] // 2].astype(np.float32)
    d = np.linalg.norm(middle[:, None, :] - _BP_RGB[None, :, :], axis=2)
    dist = d.min(axis=1)
    light = middle.min(axis=1) >= METER_FRAME_LIGHT
    best_pct, best_mean = None, float("inf")
    start = None
    for r in range(len(dist) + 1):
        if r < len(dist) and dist[r] <= max_distance:
            start = r if start is None else start
            continue
        if start is not None and r - start >= METER_MIN_ROWS:
            framed = (light[max(0, start - METER_FRAME_ROWS):start].any()
                      and light[r:r + METER_FRAME_ROWS].any())
            mean = float(dist[start:r].mean())
            if framed and mean < best_mean:
                best_mean = mean
                best_pct = backpack_color_percent(middle[start:r].mean(axis=0))[0]
        start = None
    if best_pct is not None:
        return best_pct
    # An empty meter shows no fill color, just its flat grey field
    # (about 107,107,107). Roblox's top bar is a lighter grey (~118), so
    # demand a close match over a run of rows the height of the meter.
    # The field is slightly see-through: in front of the golden hive wall
    # (right after a reset) it read 108,107,99 live, so allow 9 per channel.
    column = rows[:, rows.shape[1] // 2].astype(np.int16)
    grey = (np.abs(column - EMPTY_METER_GREY).max(axis=1) <= EMPTY_METER_TOLERANCE)
    if _longest_run(grey) >= EMPTY_METER_MIN_ROWS:
        return 0
    # Inside the pollen box the field may be tinted more by what's behind it
    # (118,100,101 over a red mushroom cap, live): allow more there.
    tinted = (np.abs(column - EMPTY_METER_GREY).max(axis=1) <= EMPTY_METER_FRAMED_TOLERANCE)
    start = None
    for r in range(len(tinted) + 1):
        if r < len(tinted) and tinted[r]:
            start = r if start is None else start
            continue
        if (start is not None and r - start >= EMPTY_METER_MIN_ROWS
                and light[max(0, start - METER_FRAME_ROWS):start].any()
                and light[r:r + METER_FRAME_ROWS].any()):
            return 0
        start = None
    return None


def honey_coming_in(frame: np.ndarray, few_bees: bool = False) -> bool:
    """Whether the honey counter shows honey being made: the golden "(+N/sec)"
    left of the top centre (Natro's nm_activeHoney, its colour and box; on
    andrew's screen that text is 52-112 pixels of it). Natro takes the white
    text on the right too for hives under 25 bees (``few_bees``)."""
    cx = frame.shape[1] // 2
    rows = frame[:HONEY_TEXT_ROWS].astype(np.int16)
    gold = np.abs(rows[:, max(0, cx - 90):cx - 20] - HONEY_TEXT_GOLD).max(axis=2) <= 20
    if gold.any():
        return True
    return few_bees and bool((rows[:, cx + 210:cx + 280].min(axis=2) >= 235).any())


def pollen_counter(frame: np.ndarray) -> np.ndarray:
    """The white digits of the "Pollen 1,234/36,699,961" counter, as a mask.

    The meter's colour only steps every few percent, which on a big bag can
    take minutes, while the digits change every second of gathering; compare
    two masks with :func:`counter_changed`. Only bright text pixels count, so
    the game showing through the bar doesn't look like a change.
    """
    k, cx = layout.scale(frame), frame.shape[1] // 2
    crop = frame[int(18.4 * k):max(1, int(61.2 * k)), cx + int(30.8 * k):cx + int(294.5 * k)]
    text = (crop.min(axis=2) >= 215).astype(np.uint8)
    # An E-prompt (e.g. "Send Trade Request to ..." near another player) can
    # lie over the counter; mark the columns its blue box covers as unknown.
    # The prompt box is a flat blue (68,124,197 live). Match it closely: on
    # Mountain Top the sky shows round the counter, and a loose "any blue"
    # test took the sky for a prompt, hid the whole counter and made every
    # arrival check fail (live, Dec 21).
    c = crop.astype(np.int16)
    blue = (np.abs(c - PROMPT_BLUE).max(axis=2) <= 14)
    # A prompt box covers the counter's rows top to bottom; the sky only
    # shows in the few rows above and below the pollen box. Live (Dec 22,
    # pineapple) sky of 69,132,191 matched in 7 of 43 rows, hid the whole
    # counter and made two good landings count as misses.
    cols = np.nonzero(blue.sum(axis=0) >= max(2, crop.shape[0] // 2))[0]
    if cols.size:
        pad = max(4, crop.shape[1] // 40)
        text[:, max(0, cols.min() - pad):cols.max() + pad + 1] = COUNTER_HIDDEN
    return text


COUNTER_HIDDEN = 2
PROMPT_BLUE = np.array([68, 124, 197], dtype=np.int16)


def counter_changed(a: np.ndarray | None, b: np.ndarray, fraction: float = 0.004,
                    unknown: bool = False) -> bool:
    """Whether the counter's digits differ; ``unknown`` when a prompt hides them."""
    if a is None or a.shape != b.shape:
        return True
    seen = (a != COUNTER_HIDDEN) & (b != COUNTER_HIDDEN)
    if seen.mean() < 0.3:
        return unknown                  # mostly covered: can't tell
    return bool(((a != b) & seen).sum() / seen.sum() > fraction)


METER_MIN_ROWS = 5            # the fill is 7 rows tall at 720p, 29 at 1529
METER_FRAME_LIGHT = 180       # the pollen box round the meter: 206-237 live
METER_FRAME_ROWS = 5
EMPTY_METER_GREY = 107
EMPTY_METER_MIN_ROWS = 12
EMPTY_METER_FRAMED_TOLERANCE = 20
EMPTY_METER_TOLERANCE = 9


def _longest_run(mask: np.ndarray) -> int:
    best = run = 0
    for v in mask:
        run = run + 1 if v else 0
        best = max(best, run)
    return best


# ------------------------------------------------------------ disconnect
def is_disconnected(frame: np.ndarray) -> bool:
    """Detect Roblox's grey 'Disconnected' dialog in the window center."""
    if template_visible(frame, "disconnected"):
        return True
    h, w = frame.shape[:2]
    box = frame[int(h * 0.38):int(h * 0.62), int(w * 0.36):int(w * 0.64)]
    if box.size == 0:
        return False
    mean = box.reshape(-1, 3).mean(axis=0)
    spread = float(np.abs(mean - mean.mean()).max())
    grey = 40 <= mean.mean() <= 75 and spread < 8
    # The dialog box is mostly flat grey with a little text on it.
    flat = float((np.abs(box.astype(int) - mean).max(axis=-1) < 12).mean())
    return bool(grey and flat > 0.7)


# --------------------------------------------------------------- cannon
# A piece of the white "Fire Cannon" E-prompt text at the top of the screen,
# from Natro Macro's nm_gotoCannon (GPL-3.0). '#' pixels are (247,255,249).
_CANNON_PROMPT = (
    "##...............##......##",
    "##...............##......##",
    "#######..........##......##",
    "#######..........##......##",
    "##...............##......##",
    "##...............##......##",
    "##...............##......##",
    "##...............##......##",
    "##...............##......##",
    "##...............##......##",
    "##...............##......##",
    "##...............##......##",
)
_CANNON_MASK = np.array([[c == "#" for c in row] for row in _CANNON_PROMPT])
PROMPT_TEXT_RGB = (247, 255, 249)


def cannon_prompt_visible(frame: np.ndarray, tolerance: int = 2,
                          top_rows: int = 160) -> bool:
    """True when the 'Fire Cannon' prompt shows at the top centre.

    Looks where Natro does: 400 pixels wide around the centre, in the top
    rows (Roblox's top bar can push it down a little). Every '#' pixel of the
    template must be the prompt's text colour; the rest is ignored.
    """
    h, w = frame.shape[:2]
    region = frame[:min(h, top_rows), max(0, w // 2 - 200):w // 2 + 200]
    return _natros_text_visible(region, _CANNON_MASK, tolerance)


def _natros_text_visible(region: np.ndarray, mask: np.ndarray, tolerance: int = 2) -> bool:
    """Natro's image search: somewhere in ``region`` every '#' pixel of
    ``mask`` is the prompts' text colour. The other pixels don't matter."""
    text = _text_mask(region, tolerance)
    mh, mw = mask.shape
    if text.shape[0] < mh or text.shape[1] < mw or text.sum() < mask.sum():
        return False
    dys, dxs = np.nonzero(mask)
    ys, xs = np.nonzero(text[dys[0]:text.shape[0] - mh + 1 + dys[0],
                             dxs[0]:text.shape[1] - mw + 1 + dxs[0]])
    for dy, dx in zip(dys[1:], dxs[1:]):    # drop the places one pixel at a time
        if not ys.size:
            return False
        fits = text[ys + dy, xs + dx]
        ys, xs = ys[fits], xs[fits]
    return bool(ys.size)


def draw_cannon_prompt(frame: np.ndarray, x: int = 0, y: int = 40) -> np.ndarray:
    """Paint the prompt fragment (for tests and calibration checks)."""
    w = frame.shape[1]
    x0 = w // 2 - 100 + x
    mh, mw = _CANNON_MASK.shape
    patch = frame[y:y + mh, x0:x0 + mw]
    patch[_CANNON_MASK] = PROMPT_TEXT_RGB
    return frame


# ----------------------------------------------------------- hive prompts
# The blue E-prompt box at the top centre (measured live on a 2560x1529
# window, 100% DPI): the box spans y 62-119, its fill is about (78,132,200),
# the text is (247,255,249) and the E key square is near white.
PROMPT_BOX_ROWS = (0, 160)
PROMPT_BOX_HALF_WIDTH = 300
# The start of "Claim Hive" ("Clai"), cut from that live frame. '#' pixels
# are text colour. Matched at a few scales so other window sizes work too.
_CLAIM_PROMPT = (
    ".........#######...................#..................................###.",
    ".......############..............###.................................#####",
    "......##############...........#####.................................#####",
    ".....################..........#####..................................####",
    "....##################.........#####...................................#..",
    "...######.......#######........#####......................................",
    "...#####..........####.........#####......................................",
    "..#####...........##...........#####......................................",
    "..#####........................#####......................................",
    ".######........................#####......................................",
    ".#####.........................#####.............#######.............#####",
    ".#####.........................#####..........############...........#####",
    ".#####.........................#####.........###############.........#####",
    ".#####.........................#####.........###############.........#####",
    "#####..........................#####..........####.....######........#####",
    "#####..........................#####....................######.......#####",
    "#####..........................#####.....................#####.......#####",
    "#####..........................#####.....................#####.......#####",
    "#####..........................#####..............#####..#####.......#####",
    "#####..........................#####...........###############.......#####",
    "#####..........................#####..........################.......#####",
    "#####..........................#####.........#################.......#####",
    ".#####.........................#####........##################.......#####",
    ".#####.........................#####........#####........#####.......#####",
    ".#####.........................#####........####.........#####.......#####",
    ".#####.........................#####.......####..........#####.......#####",
    ".#####.........................#####.......####..........#####.......#####",
    "..#####........................#####.......####..........#####.......#####",
    "..#####...........##...........#####.......####..........#####.......#####",
    "...#####..........####.........#####.......#####.........#####.......#####",
    "...######.......#######........#####........####.........#####.......#####",
    "....##################.........#####........######.....#######.......#####",
    ".....################..........#####.........#################.......#####",
    "......##############...........#####..........################.......#####",
    ".......############............#####...........###############.......#####",
    ".........#######...............#####.............######...####.......#####",
)
_CLAIM_MASK = np.array([[c == "#" for c in row] for row in _CLAIM_PROMPT])


def prompt_region(frame: np.ndarray) -> np.ndarray:
    """The part of a picture where the "E" prompts show."""
    h, w = frame.shape[:2]
    y0, y1 = PROMPT_BOX_ROWS
    return frame[min(h, y0):min(h, y1),
                 max(0, w // 2 - PROMPT_BOX_HALF_WIDTH):w // 2 + PROMPT_BOX_HALF_WIDTH]


def prompt_words(frame: np.ndarray) -> np.ndarray:
    """The same, with room for the longest words, to be read."""
    k, middle = layout.scale(frame), frame.shape[1] // 2
    return frame[:max(1, int(153 * k)), max(0, middle - int(512 * k)):middle + int(512 * k)]


def _prompt_box(region: np.ndarray, min_row: int = 30):
    """Rows and columns of the blue prompt box in ``region``, or None."""
    r, g, b = (region[..., i].astype(np.int16) for i in range(3))
    # Fill measured live: (78,132,200) for "Claim Hive", (76,106,199) at
    # your own hive. Purple-blue scenery (sky at dusk) is about (113,112,202).
    blue = (b > 170) & (r < 105) & (g > 90) & (g < 175) & (b - r > 90)
    rows = np.nonzero(blue.sum(axis=1) >= min_row)[0]
    if rows.size == 0:
        return None
    cols = np.nonzero(blue[rows].any(axis=0))[0]
    return rows.min(), rows.max(), cols.min(), cols.max(), int(blue.sum())


def prompt_box_visible(frame: np.ndarray, min_blue: int = 1500,
                       min_text: int = 150) -> bool:
    """True when a blue E-prompt box shows at the top centre.

    At your own hive it reads "Make Honey" (or, with an empty bag, "To Make
    Honey, Collect Pollen..."); at a free hive it reads "Claim Hive". The box
    must hold text-coloured pixels: scenery can be blue, but has no text.
    """
    region = prompt_region(frame)
    box = _prompt_box(region) if region.size else None
    if box is None:
        return False
    y0, y1, x0, x1, n_blue = box
    if n_blue < min_blue or y1 - y0 > 90:
        return False
    text = _text_mask(region[y0:y1 + 1, x0:x1 + 1])
    return bool(text.sum() >= min_text)


def _text_mask(region: np.ndarray, tolerance: int = 6) -> np.ndarray:
    return (np.abs(region.astype(np.int16) - np.array(PROMPT_TEXT_RGB)).max(axis=2)
            <= tolerance)


def _prompt_text_visible(frame: np.ndarray, tpl: np.ndarray, threshold: float = 0.8) -> bool:
    """True when the prompt box shows text matching ``tpl`` (a '#' mask)."""
    if not prompt_box_visible(frame):
        return False
    text = _text_mask(prompt_region(frame))
    if text.sum() < tpl.sum() * 0.25:
        return False
    if cv2 is None:
        mh, mw = tpl.shape
        if text.shape[0] < mh or text.shape[1] < mw:
            return False
        windows = np.lib.stride_tricks.sliding_window_view(text, (mh, mw))
        hits = (windows & tpl).sum(axis=(2, 3)) / tpl.sum()
        return bool(hits.max() >= 0.9)
    src = text.astype(np.float32)
    for scale in (1.0, 0.9, 0.8, 1.1, 0.7, 1.25, 0.6, 0.5):
        t = cv2.resize(tpl.astype(np.float32), None, fx=scale, fy=scale,
                       interpolation=cv2.INTER_AREA)
        t = (t > 0.5).astype(np.float32)
        if t.shape[0] > src.shape[0] or t.shape[1] > src.shape[1] or t.sum() == 0:
            continue
        score = cv2.matchTemplate(src, t, cv2.TM_CCOEFF_NORMED).max()
        if score >= threshold:
            return True
    return False


def claim_prompt_visible(frame: np.ndarray, threshold: float = 0.8) -> bool:
    """True when the "Claim Hive" E-prompt shows at the top centre."""
    return _prompt_text_visible(frame, _CLAIM_MASK, threshold)


# "Make" from the "E Make Honey" prompt at your own hive with pollen in the
# bag (live frame, 2560x1529). Other players' hives show two-line "Send
# Trade Request to ..." prompts in smaller text, which must not match.
_MAKE_PROMPT = (
    "#####.................#####..............................................................................",
    "#####.................#####..................................#...........................................",
    "######...............######................................###...........................................",
    "######...............######...............................####...........................................",
    "######..............#######...............................####...........................................",
    "#######.............#######...............................####...........................................",
    "#######.............#######...............................####...........................................",
    "########...........########...............................####...........................................",
    "########...........########...............................####...........................................",
    "########..........#########...............................####...........................................",
    "#########.........#########............#######............####........######................######.......",
    "#########.........#########.........############..........####.......######...............##########.....",
    "##########.......##########........###############........####.......#####...............############....",
    "##########.......##########........###############........####......#####...............##############...",
    "###########.....###########.........####.....######.......####.....#####...............######...#######..",
    "#####.#####.....#####.#####...................######......####....#####...............#####.......#####..",
    "#####.#####.....#####.#####....................#####......####...#####................####.........#####.",
    "#####..#####...#####..#####....................#####......####..######...............#####..........####.",
    "#####..#####...#####..#####.............#####..#####......#############..............####...........####.",
    "#####..######.#####...#####..........###############......#############..............####...........####.",
    "#####...###########...#####.........################......##############.............####################",
    "#####...###########...#####........#################......#######..#####.............####################",
    "#####....#########....#####.......##################......######...######............####################",
    "#####....#########....#####.......#####........#####......#####.....#####............####################",
    "#####....########.....#####.......####.........#####......#####.....######...........####################",
    "#####.....#######.....#####......####..........#####......####.......#####...........####................",
    "#####.....#######.....#####......####..........#####......####.......######..........#####...............",
    "#####......#####......#####......####..........#####......####........#####..........#####...............",
    "#####......#####......#####......####..........#####......####........######.........#####...............",
    "#####......####.......#####......#####.........#####......####.........#####..........#####........##....",
    "#####.......###.......#####.......####.........#####......####.........######.........######......#####..",
    "#####.......###.......#####.......######.....#######......####..........#####..........################..",
    "#####........#........#####........#################......####...........#####.........###############...",
    "#####........#........#####.........################......####...........#####..........##############...",
    "#####.................#####..........###############......####............#####...........##########.....",
    "#####.................#####............######...####......####............#####.............######.......",
)
_MAKE_MASK = np.array([[c == "#" for c in row] for row in _MAKE_PROMPT])


def make_honey_prompt_visible(frame: np.ndarray, threshold: float = 0.8) -> bool:
    """True when the "Make Honey" E-prompt (your own hive) shows."""
    return _prompt_text_visible(frame, _MAKE_MASK, threshold)


# "Collect" from "To Make Honey, Collect Pollen From Flower Fields", what our
# own pad says with an empty bag (live frame, 2560x1529).
_COLLECT_PROMPT = (
    "......#..................................................................",
    "...#######...................##.....#...............................##...",
    "..#########..................##....##...............................##...",
    ".###.....##..................##....##...............................##...",
    ".##..........................##....##...............................##...",
    ".##..........................##....##.............................######.",
    "###..............######......##....##......######.......######....######.",
    "##..............###..###.....##....##.....###..###.....###..###.....##...",
    "##.............###....##.....##....##.....##....##.....##....##.....##...",
    "##.............##......##....##....##....##......##...##............##...",
    "##.............##......##....##....##....##......##...##............##...",
    "##.............##......##....##....##....##########...##............##...",
    "###............##......##....##....##....##########...##............##...",
    ".##............##......##....##....##....##...........##............##...",
    ".##............##......##....##....##....##...........##............##...",
    ".###.....##.....##....##.....##....##.....##....#......##....##.....##...",
    "..#########.....########.....##....##.....########.....###..###.....##...",
    "...#######.......######......##....##......######.......######.......###.",
    "......#............#.........##....##.................................#..",
)
_COLLECT_MASK = np.array([[c == "#" for c in row] for row in _COLLECT_PROMPT])
# "m F" from the same text: Natro Macro's "collectpollen" (GPL-3.0). On
# andrew's screen two of its pixels come out a shade darker, so it misses there.
_COLLECT_POLLEN_PROMPT = (
    "...........................##########.....",
    *("...........................#.............#",) * 4,
    "##############.............#.............#",
    "#.....###.....#............#.............#",
    "#......#......#............#######.......#",
    *("#......#......#............#.............#",) * 9,
)
_COLLECT_POLLEN_MASK = np.array([[c == "#" for c in row] for row in _COLLECT_POLLEN_PROMPT])

# The middle of the "M" of "Make Honey": Natro Macro's "makehoney" (GPL-3.0).
_MAKE_HONEY_PROMPT = (
    *("###...................###",) * 3,
    "###....##########.....###",
    "###......########.....###",
    "###......######.......###",
    "###.......#####.......###",
    *("###........##.........###",) * 4,
    "###.........#.........###",
    *("###...................###",) * 2,
)
_MAKE_HONEY_MASK = np.array([[c == "#" for c in row] for row in _MAKE_HONEY_PROMPT])


def empty_bag_prompt_visible(frame: np.ndarray) -> bool:
    """True when our own pad says "To Make Honey, Collect Pollen From Flower Fields"."""
    return (_prompt_text_visible(frame, _COLLECT_MASK)
            or _natros_text_visible(prompt_region(frame), _COLLECT_POLLEN_MASK))


def own_hive_prompt_visible(frame: np.ndarray) -> bool:
    """True when we stand on our own pad: "Make Honey", or with an empty bag
    "To Make Honey, Collect Pollen From Flower Fields" (nm_ConfirmAtHive).

    Natro's picture first: it is a small piece, so it's there before the whole
    word is. The prompt slides in from the top, and live (lap 18, Dec 24) a walk
    home had only one look at ours, on its way in, and ran on past the hive.
    """
    return (_natros_text_visible(prompt_region(frame), _MAKE_HONEY_MASK)
            or make_honey_prompt_visible(frame)
            or empty_bag_prompt_visible(frame))


# "View" from "R View Hive", right of the prompt at our own pad since the update of
# Dec 25 (four live pictures, 2560x1529 and 1600, with an empty bag and a full one).
_VIEW_HIVE_PROMPT = (
    "###..........##.........................................",
    ".##.........###.....##..................................",
    ".##.........##......##..................................",
    ".###........##..........................................",
    "..##.......###..........................................",
    "..##.......###......##..................##......###.....",
    "..###......##.......##.......######.....###....####.....",
    "...##.....###.......##......########.....##....####.....",
    "...##.....###.......##.....##.....##.....##....####....#",
    "...###....##........##....##.......##....##....#####...#",
    "....##...###........##....##.......##....##...##..##...#",
    "....##...###........##....###########....###..##..##...#",
    "....###..##.........##....###########.....##..##..###.##",
    "....###.###.........##....###########.....##.###...##.##",
    ".....######.........##....##..............#####....#####",
    ".....#####..........##....##..............#####....#####",
    ".....#####..........##....###.............#####.....####",
    "......####..........##.....##.....##.......###......####",
    "......###...........##.....#########.......###......###.",
    "......###...........##......#######........###......###.",
    ".......##...........##.....................###.......##.",
)
_VIEW_HIVE_MASK = np.array([[c == "#" for c in row] for row in _VIEW_HIVE_PROMPT])
VIEW_HIVE_RIGHT = 460       # pixels right of the middle, to the end of the sign


def view_hive_visible(frame: np.ndarray) -> bool:
    """True when the "View Hive" sign shows. Whether other players' hives have it too
    isn't known, so it only tells where we are right after a reset."""
    middle = frame.shape[1] // 2
    return _natros_text_visible(frame[slice(*PROMPT_BOX_ROWS),
                                      max(0, middle - PROMPT_BOX_HALF_WIDTH):middle + VIEW_HIVE_RIGHT],
                                _VIEW_HIVE_MASK)


def our_pad_visible(frame: np.ndarray) -> bool:
    """After a reset: whether a sign says that we stand at our hive."""
    return own_hive_prompt_visible(frame) or view_hive_visible(frame)


def draw_hive_prompt(frame: np.ndarray, claim: bool = True, make: bool = False,
                     collect: bool = False) -> np.ndarray:
    """Paint an E-prompt box like the live one (for tests and checks).

    ``claim`` puts the start of "Claim Hive" in it, ``make`` the start of
    "Make Honey", ``collect`` a piece of the empty bag's text; otherwise it
    gets other text.
    """
    w = frame.shape[1]
    cx = w // 2
    frame[62:120, cx - 176:cx + 176] = (78, 132, 200)
    frame[66:116, cx - 176:cx - 120] = (238, 238, 242)          # the E key
    if claim or make or collect:
        mask = _MAKE_MASK if make else _COLLECT_MASK if collect else _CLAIM_MASK
        mh, mw = mask.shape
        patch = frame[72:72 + mh, cx - 78:cx - 78 + mw]
        patch[mask] = PROMPT_TEXT_RGB
    else:
        for x in range(cx - 100, cx + 150, 14):                 # plain strokes
            frame[74:106, x:x + 5] = PROMPT_TEXT_RGB
    return frame


# ------------------------------------------------------------------ hive
def hive_score(frame: np.ndarray) -> float:
    """How much of the upper screen looks like hives (0..1).

    Right after a reset the player stands on the hive pad with the camera
    behind them. Facing the hives, the honeycomb wall fills the top third of
    the screen (checked on a live 2560x1529 window: 0.30-0.39 of those
    pixels are honey-gold, versus ~0 facing away). With a captured ``hive``
    template we use its match score; otherwise we count honey-gold pixels.
    """
    h = frame.shape[0]
    region = frame[int(h * 0.03):int(h * 0.35)]
    if has_template("hive") and cv2 is not None:
        tpl = _load_template("hive")
        if region.shape[0] >= tpl.shape[0] and region.shape[1] >= tpl.shape[1]:
            res = cv2.matchTemplate(region, tpl, cv2.TM_CCOEFF_NORMED)
            return float(max(0.0, res.max()))
    return honey_gold(frame)


def honey_gold(frame: np.ndarray) -> float:
    """The share of honey-gold in the upper screen (0..1): 0.12-0.33 all round
    the hives after a death on coconut, where there's none (live, Dec 22).
    Yellow walls (bamboo) and a honeystorm have as much."""
    h = frame.shape[0]
    hsv = to_hsv(frame[int(h * 0.03):int(h * 0.35)][::4, ::4])
    gold = (hsv[..., 0] >= 28) & (hsv[..., 0] <= 55) & (hsv[..., 1] > 0.5) & (hsv[..., 2] > 0.55)
    return float(gold.mean())


# ------------------------------------------------------------- daylight
def brightness(frame: np.ndarray) -> float:
    """Median value (0..1) of the scene, ignoring the top UI bar."""
    h = frame.shape[0]
    scene = frame[int(h * 0.1):int(h * 0.9)]
    return float(np.median(scene.max(axis=-1))) / 255.0


def is_night(frame: np.ndarray, threshold: float = 0.33) -> bool:
    return brightness(frame) < threshold


NIGHT_GROUND = (23, 72, 31), (86, 100, 107)     # grass and snow (Natro's nm_confirmNight)


def night_ground(frame: np.ndarray) -> bool:
    """Whether the lower half shows ground in the colour it only has by night.

    How light the picture is doesn't tell: hives and fields glow. The grass had
    this very colour in both of andrew's night pictures, and in none by day.
    """
    from .mobs import plain_block
    side = frame.shape[1] // 8          # the lists of players and quests
    return any(plain_block(frame[:, side:-side], colour, 10, 2, "bottom") for colour in NIGHT_GROUND)


LOADING_BLUE = (34, 87, 168)


def game_loading(frame: np.ndarray) -> bool:
    """The game's plain blue loading screen (Natro's "loading")."""
    from .mobs import plain_block
    return plain_block(frame[:300], LOADING_BLUE, 100, 4, "top")


# ------------------------------------------------------- frame changing
def frame_difference(a: np.ndarray, b: np.ndarray) -> float:
    """Mean absolute difference (0..1) between two equally sized frames."""
    if a.shape != b.shape:
        return 1.0
    small_a = a[::8, ::8].astype(np.int16)
    small_b = b[::8, ::8].astype(np.int16)
    return float(np.abs(small_a - small_b).mean()) / 255.0


# ------------------------------------------------------------- templates
@lru_cache(maxsize=64)
def _load_template(name: str):
    if cv2 is None:
        return None
    path = Path(TEMPLATE_DIR) / f"{name}.png"
    if not path.exists():
        return None
    # Not imread: on Windows it can't open a path with letters like é in it.
    img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    return None if img is None else cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def find_template(frame: np.ndarray, name: str, threshold: float = 0.85,
                  region: tuple[float, float, float, float] | None = None
                  ) -> tuple[int, int] | None:
    """Return the (x, y) center of a template match, or None.

    Templates live in ``data/templates/<name>.png`` and are captured with
    ``python -m bssmacro calibrate``. ``region`` is (x0, y0, x1, y1) in
    window fractions to limit the search.
    """
    tpl = _load_template(name)
    if tpl is None or cv2 is None:
        return None
    ox = oy = 0
    if region:
        h, w = frame.shape[:2]
        ox, oy = int(region[0] * w), int(region[1] * h)
        frame = frame[oy:int(region[3] * h), ox:int(region[2] * w)]
    if frame.shape[0] < tpl.shape[0] or frame.shape[1] < tpl.shape[1]:
        return None
    res = cv2.matchTemplate(frame, tpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    if score < threshold:
        return None
    return ox + loc[0] + tpl.shape[1] // 2, oy + loc[1] + tpl.shape[0] // 2


def template_visible(frame: np.ndarray, name: str, threshold: float = 0.85,
                     region=None) -> bool:
    return find_template(frame, name, threshold, region) is not None


def has_template(name: str) -> bool:
    return _load_template(name) is not None


# The Supreme Saturator's neon light, as Natro Macro's field drift
# compensation looks for it (nm_image_assets/fdc/saturator.png: solid
# (1, 216, 255), matched with a variation of 50).
SATURATOR_RGB = (1, 216, 255)


def find_saturator(frame: np.ndarray, tolerance: int = 50,
                   min_fraction: float = 0.0004,
                   near: tuple[float, float] | None = None) -> tuple[int, int] | None:
    """Centre of the biggest neon-blue saturator blob, or None.

    Checked live on pine tree at the normal gather camera: the saturator's
    glowing body is the largest solid patch of this colour on screen (about
    0.3-1% of the window nearby, 0.03-0.15% across the field); bubbles and
    ring effects only leave small specks, which ``min_fraction`` drops. The
    top UI bar and the hotbar are ignored.
    """
    if cv2 is None:
        return None
    h, w = frame.shape[:2]
    top, bottom = int(h * 0.08), int(h * 0.9)
    region = frame[top:bottom].astype(np.int16)
    mask = (np.abs(region - np.array(SATURATOR_RGB, dtype=np.int16)).max(axis=2)
            <= tolerance).astype(np.uint8)
    n, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
    if n <= 1:
        return None
    big = [i for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= min_fraction * h * w]
    if not big:
        return None
    if near is None:
        best = max(big, key=lambda i: stats[i, cv2.CC_STAT_AREA])
    else:
        # Like Natro, take the one closest to the player: other players'
        # saturators in nearby fields glow the same colour.
        px, py = near[0] * w, near[1] * h - top
        best = min(big, key=lambda i: (centroids[i][0] - px) ** 2 + (centroids[i][1] - py) ** 2)
    cx, cy = centroids[best]
    return int(cx), int(cy) + top


def saturator_spots(frame: np.ndarray) -> list[tuple[float, float]]:
    """Every patch of the saturator's blue big enough to be it, biggest first.
    Bubbles and rings can be among them; the caller knows where to expect it."""
    if cv2 is None:
        return []
    h, w = frame.shape[:2]
    small = frame[::2, ::2, :3]
    low = np.clip(np.array(SATURATOR_RGB) - 50, 0, 255).astype(np.uint8)
    high = np.clip(np.array(SATURATOR_RGB) + 50, 0, 255).astype(np.uint8)
    mask = cv2.inRange(small, low, high)
    n, _, stats, middle = cv2.connectedComponentsWithStats(mask)
    big = [i for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= 0.0001 * h * w]
    big.sort(key=lambda i: -stats[i, cv2.CC_STAT_AREA])
    return [(float(middle[i][0]) * 2, float(middle[i][1]) * 2) for i in big[:8]]


# ------------------------------------------------------------ field boosts
_FIELD_SUFFIXES = (" field", " patch", " forest")


def announcement_region(frame: np.ndarray) -> np.ndarray:
    """The bottom-right corner where the game announces things
    ('Activated "Pumpkin Patch Boost" x 2' after a field booster)."""
    k = layout.scale(frame)
    return frame[-round(153 * k):, -round(768 * k):]


def boosted_field(text: str) -> str | None:
    """The field a booster announcement names, as a gather field name.

    'Activated "Pine Tree Forest Boost" x 2' -> "pine tree". The first boost has
    no "x 1" behind it (live, Dec 25: 'Activated "Rose Field Boost"').
    """
    import re

    from .. import constants

    m = re.search(rf"\b({'|'.join(constants.FIELDS)})({'|'.join(_FIELD_SUFFIXES)})? boost\b",
                  " ".join((text or "").lower().split()))
    return m.group(1) if m else None


# ------------------------------------------------------------ off field
OFF_FIELD_SCORE = 0.15

# Where things are in the gather view. "tilted" is the usual camera two
# steps down; "overview" looks straight down (PageUp to the top) at the
# game's farthest zoom, which shows ~146 x 87 studs: the whole width of
# every field and most of its depth (live, Dec 21: one 4-stud flower tile
# is ~70 px across there, 0.057 studs a pixel, the same both ways, and the
# player stands in the middle). Boxes are (top, bottom, left, right) as
# shares of the window; vscale is how far up/down the screen a stud reaches
# compared with left/right.
VIEWS = {
    "tilted": {"player": (0.50, 0.53), "feet": (0.44, 0.62, 0.40, 0.60),
               "patch": (0.45, 0.85, 0.20, 0.80), "ahead": (0.05, 0.17), "vscale": 0.7,
               "studs_per_pixel": 0.06},
    "overview": {"player": (0.50, 0.50), "feet": (0.43, 0.57, 0.458, 0.542),
                 "patch": (0.25, 0.75, 0.25, 0.75), "ahead": (0.035, 0.12), "vscale": 1.0,
                 "studs_per_pixel": 0.057},
}
_VIEW = {"name": "tilted"}


def set_view(name: str) -> None:
    """Which gather camera the checks below should assume."""
    _VIEW["name"] = name if name in VIEWS else "tilted"


def view() -> dict:
    return VIEWS[_VIEW["name"]]


def off_field_score(frame: np.ndarray, close: bool = False) -> float:
    """How much of the ground round the player is plain grass or dirt path.

    Fields are flower tiles; round them is flat grass (~80,140,55) and dirt
    paths (~100,82,72). On a field this reads ~0; walked off it, 0.2-0.6
    (live, clover, Dec 21). The player stands about the middle of the gather
    view, a little below centre; a wider box (down to 0.8 h) also took in
    the grass behind us while we were still on the field (pumpkin, Dec 21).

    With the camera ``close``, what's brown there is the pack on our own back:
    under a stalk of bamboo it made us "off the field" in mid-field (Dec 23).
    """
    frame = layout.ground(frame)
    h, w = frame.shape[:2]
    t, b_, l, r_ = view()["feet"]
    reg = frame[int(h * t):int(h * b_), int(w * l):int(w * r_), :3].astype(np.int16)
    r, g, b = reg[..., 0], reg[..., 1], reg[..., 2]
    grass = (np.abs(r - 80) < 16) & (np.abs(g - 140) < 14) & (b > 30) & (b < 80)
    if close:
        return float(grass.mean())
    path = (np.abs(r - 100) < 16) & (np.abs(g - 82) < 16) & (np.abs(b - 72) < 16) & (r > g)
    return float(grass.mean() + path.mean())


def draw_off_field(frame: np.ndarray) -> np.ndarray:
    """Test helper: plain grass round the player."""
    out = frame.copy()
    h, w = out.shape[:2]
    t, b, l, r = view()["feet"]
    out[int(h * t):int(h * b), int(w * l):int(w * r)] = (80, 140, 55)
    return out


def flower_signature(frame: np.ndarray) -> tuple[float, float, float]:
    """Percent of red, blue and white flower pixels on the ground round the
    player. Each field has its own mix (clover: all three; blue flower: blue
    and white, no red), so a big change means we've walked into another
    field (live, Dec 21: off clover's edge and down into blue flower, which
    the grass check can't see)."""
    frame = layout.ground(frame)
    h, w = frame.shape[:2]
    reg = frame[int(h * 0.55):int(h * 0.95), int(w * 0.2):int(w * 0.8), :3].astype(np.int16)
    r, g, b = reg[..., 0], reg[..., 1], reg[..., 2]
    red = ((r > 170) & (g < 90) & (b < 90)).mean()
    blue = ((b > 170) & (r < 110) & (g < 150)).mean()
    white = ((r > 215) & (g > 215) & (b > 215)).mean()
    return float(red * 100), float(blue * 100), float(white * 100)


def flowers_among_leaves(frame: np.ndarray) -> tuple[float, float, float]:
    """Percent of red flower, blue flower and leaf pixels on the ground round
    the player, by how the colours compare with each other and the leaves.

    ``flower_signature`` wants them as bright as in full daylight, and white
    ones too: live (Dec 23, laps 5 and 6) good cannon landings on cactus
    counted as misses, by night (less than half as bright) and by day.
    """
    frame = layout.ground(frame)
    h, w = frame.shape[:2]
    reg = frame[int(h * 0.55):int(h * 0.95), int(w * 0.2):int(w * 0.8), :3].astype(np.float32)
    r, g, b = reg[..., 0], reg[..., 1], reg[..., 2]
    leaf = g > 1.15 * np.maximum(r, b)
    if not leaf.any():
        return 0.0, 0.0, 0.0
    light = float(np.median(g[leaf]))           # about 140-160 by day, 65 by night
    red = (r > 1.8 * g) & (r > 1.8 * b) & (r > 0.7 * light)
    blue = (b > 1.35 * g) & (b > 1.6 * r) & (b > 0.7 * light)
    return float(red.mean() * 100), float(blue.mean() * 100), float(leaf.mean() * 100)


def field_colour_check(sig, colour: str) -> bool | None:
    """Do the flowers round the player (``flower_signature``) fit a field of
    ``colour``? True: plainly that colour's field; False: plainly another
    field; None: can't tell (white and mixed fields, tokens, glare).

    Measured on arrival frames (Dec 21): blue fields 12-28% blue and no red;
    red fields 2-18% red and no blue. The walk to blue flower ended in
    mushroom (7% red, 0 blue) twice and passed the pollen check, and a good
    cannon landing in blue flower (25% blue) failed it.
    """
    red, blue = sig[0], sig[1]
    if colour == "blue":
        if blue >= 2.0 and red < 0.5:
            return True
        if red >= 2.0 and blue < 0.5:
            return False
    elif colour == "red":
        if red >= 2.0 and blue < 0.5:
            return True
        if blue >= 2.0 and red < 0.5:
            return False
    return None


def different_flowers(base, now) -> bool:
    """Whether ``now`` (a recent median signature) isn't the field ``base``
    was taken on: a colour that was plain there is (nearly) gone, or one that
    was missing is now plain. White is left out: sunlight and tokens move it."""
    for c in (0, 1):
        if base[c] >= 1.0 and now[c] < min(0.3, base[c] * 0.25):
            return True
        if base[c] < 0.3 and now[c] > max(1.5, base[c] * 5):
            return True
    return False


def red_share(frame: np.ndarray, look) -> float | None:
    """How much of the red and blue on the flowers near the player is red, 0-1,
    or None when there's too little of either to tell. ``look`` is what
    ``ground_grid`` read from the frame.

    Comparing the two with each other holds from night to day and on used-up
    flowers, where each alone comes and goes: stump's blue went from 0.4% to
    18% at sunrise and looked like another field (live, Dec 21). Measured:
    clover 0.3-0.8, blue flower below it 0.0-0.3, stump and pine tree 0.0-0.2.
    """
    ground, xs, ys = look[:3]
    h, w = frame.shape[:2]
    near = (np.abs(xs - w / 2) < 0.26 * w)[None, :] & (np.abs(ys - h / 2) < 0.30 * h)[:, None]
    flowers = (ground > 0) & near
    if flowers.mean() < 0.04:
        return None
    b = int(xs[1] - xs[0])
    top = int(ys[0] - b / 2)
    reg = frame[top:top + b * len(ys), :b * len(xs), :3].astype(np.int16)
    mask = np.kron(flowers, np.ones((b, b), bool))[:reg.shape[0], :reg.shape[1]]
    r, g, bl = (reg[..., i][mask] for i in range(3))
    red = ((r > 150) & (r > 2.2 * g) & (r > 2.2 * bl)).mean()
    blue = ((bl > 120) & (bl < 235) & (r < 130) & (bl > 1.35 * g) & (bl > 1.5 * r)).mean()
    return float(red / (red + blue)) if red + blue >= 0.006 else None


def ground_patch(frame: np.ndarray) -> np.ndarray:
    """A small grey copy of the ground round the player, to compare looks."""
    frame = layout.ground(frame)
    h, w = frame.shape[:2]
    t, b, l, r = view()["patch"]
    reg = frame[int(h * t):int(h * b), int(w * l):int(w * r), :3]
    step = max(1, reg.shape[1] // 160)
    return reg[::step, ::step].mean(axis=2).astype(np.float32)


def view_still(a: np.ndarray | None, b: np.ndarray, peak: float = 0.12) -> bool:
    """Whether the ground hasn't slid between two looks (phase correlation
    peaks at no shift). Walking moves it many pixels in a third of a second;
    pressed against a wall it stays put while bees and sparkles move over it.
    On today's film, walking looks never peaked above 0.05 at no shift and
    standing still gave 0.18-0.88."""
    if a is None or a.shape != b.shape:
        return False
    fa = np.fft.fft2(a - a.mean())
    fb = np.fft.fft2(b - b.mean())
    r = fa * np.conj(fb)
    r /= np.abs(r) + 1e-6
    corr = np.fft.ifft2(r).real
    near = np.concatenate([corr[:3, :3].ravel(), corr[:3, -2:].ravel(),
                           corr[-2:, :3].ravel(), corr[-2:, -2:].ravel()])
    return bool(near.max() >= peak)


def health(frame: np.ndarray) -> float | None:
    """How full the player's own health bar is, 0-1, or None while it isn't
    shown (it only shows in the top right corner while we're hurt)."""
    k, w = layout.scale(frame), frame.shape[1]
    y = int(round(34.7 * k))
    bar = frame[y - 1:y + 2, w - round(135 * k):w - round(20 * k), :3].astype(np.int16).mean(axis=0)
    first = bar[:max(2, len(bar) // 16)]
    colour = first.mean(axis=0)
    if colour.max() < 170 or colour.max() - colour.min() < 110 or colour[2] > 130 \
            or first.std(axis=0).max() > 14:
        return None
    # Green turns yellow, then red, along the whole filled part.
    full = np.abs(bar - colour).max(axis=1) < 30
    end = int(np.argmin(full)) if not full.all() else len(full)
    rest = bar[end + 2:]
    if len(rest) >= 4 and rest.std(axis=0).max() > 25:
        return None                     # flowers, not a bar
    return end / len(full)


def brown_blocks(flat: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Which of ``ground_grid``'s blocks are smooth brown: rock, planks, or the
    stump snail's shell."""
    block = int(xs[1] - xs[0])
    top = int(ys[0] - block / 2)
    reg = flat[top:top + block * len(ys):3, :block * len(xs):3, :3].astype(np.float32)
    small = cv2.resize(reg, (len(xs), len(ys)), interpolation=cv2.INTER_AREA)
    r, g, b = small[..., 0], small[..., 1], small[..., 2]
    return (r > 45) & (r > 1.12 * g) & (r < 1.8 * g) & (g > 0.98 * b) & (g < 1.6 * b)


RIM_STUDS = 57.0        # from the middle of stump's round field to its sand rim


def stump_middle(flat: np.ndarray) -> tuple[float, float] | None:
    """Studs right and up from us to the middle of stump's field, from the
    round rim of sand about it, or None if too little of the rim is in sight.

    It showed in all of 207 looks from above on two nights (Dec 21-22), and
    unlike flowers and saturators there's only one it can be."""
    v = view()
    h, w = flat.shape[:2]
    k = v["studs_per_pixel"] * 2560 / w
    every = max(1, round(6 * w / 1280))
    few = flat[::every, ::every].astype(np.float32)
    r, g, b = few[..., 0], few[..., 1], few[..., 2]
    sand = (r > 70) & (np.abs(r / (g + 1) - 1.21) < 0.05) & (np.abs(g / (b + 1) - 1.38) < 0.09)
    sand[:int(layout.top() * len(sand))] = sand[int(layout.end() * len(sand)):] = False
    ys, xs = np.nonzero(sand)
    if len(xs) < 60:
        return None
    at = np.stack([(xs * every - v["player"][0] * w) * k,
                   (v["player"][1] * h - ys * every) * k / v["vscale"]], axis=1)
    # Every bit of sand says the middle is somewhere RIM_STUDS from it.
    turns = np.linspace(0, 2 * np.pi, 72, endpoint=False)
    round_it = RIM_STUDS * np.stack([np.cos(turns), np.sin(turns)], axis=1)
    said = (at[::max(1, len(at) // 500), None] + round_it).reshape(-1, 2)
    votes, edges, _ = np.histogram2d(said[:, 0], said[:, 1], bins=50, range=[[-100, 100]] * 2)
    p = np.pad(votes, 1)
    votes = sum(p[i:i + 50, j:j + 50] for i in range(3) for j in range(3))
    i, j = np.unravel_index(int(votes.argmax()), votes.shape)
    mid = np.array([edges[i] + 2.0, edges[j] + 2.0])
    for near in (7.0, 5.0, 4.0, 4.0):
        way = at - mid
        far = np.hypot(way[:, 0], way[:, 1])
        fits = np.abs(far - RIM_STUDS) < near
        if fits.sum() < 40:
            return None
        way = way[fits] / far[fits, None]
        mid = mid + np.linalg.lstsq(way, far[fits] - RIM_STUDS, rcond=None)[0]
    seen = np.unique(np.degrees(np.arctan2(way[:, 1], way[:, 0])) // 10).size
    if fits.mean() < 0.5 or seen < 6 or np.hypot(*mid) > RIM_STUDS + 15:
        return None
    return float(mid[0]), float(mid[1])


def crab_eyes(flat: np.ndarray) -> tuple[float, float] | None:
    """The spot between the Coconut Crab's eyes, or None if it isn't in sight:
    two big patches of one glowing red, side by side (live, Dec 22). Red
    flowers and tokens are smaller and not as pure."""
    if cv2 is None:
        return None
    red = (flat[..., 0] > 235) & (flat[..., 1] < 18) & (flat[..., 2] < 14)
    k = flat.shape[1] / 1280
    _n, _lab, stats, mids = cv2.connectedComponentsWithStats(red.astype(np.uint8))
    eyes = [(x, y) for (x, y), s in zip(mids[1:], stats[1:])
            if s[cv2.CC_STAT_AREA] >= 250 * k * k]
    for i, a in enumerate(eyes):
        for b in eyes[i + 1:]:
            if 45 * k < abs(a[0] - b[0]) < 110 * k and abs(a[1] - b[1]) < 20 * k:
                return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    return None


# The overview camera isn't quite straight down: the game stops it 10 degrees
# short. Taking it for straight down put things near the edges of the window up
# to 15% (6-8 studs) out, so looks never fitted together (roam3, Dec 21; matched
# picture details agree 2-6 times as often once the tilt is taken out).
OVERVIEW_TILT = math.tan(math.radians(10.0))
OVERVIEW_FOV = 70.0     # degrees, up and down the window


@lru_cache(maxsize=8)
def _flat_matrix(w: int, h: int) -> np.ndarray:
    """Window pixels to pixels of a picture taken from straight above."""
    lens = h / 2 / math.tan(math.radians(OVERVIEW_FOV / 2))
    lean = math.sqrt(1 + OVERVIEW_TILT ** 2)
    middle = np.array([[1, 0, -w / 2], [0, 1, -h / 2], [0, 0, 1.0]])
    tilt = np.array([[1, 0, 0], [0, lean, 0], [0, OVERVIEW_TILT / lens, 1.0]])
    return np.linalg.inv(middle) @ tilt @ middle


QUESTS_WIDE = 322       # pixels from the left that the quest log and its scroll bar take
QUESTS_LEAST = 24       # rows of it that tell; a title has 30, a bar 40
# Its title, its own blue, and what's left of a bar (live, Dec 25).
QUEST_COLOURS = np.array([[229, 240, 247], [150, 195, 222], [244, 108, 85]], np.int16)


def pinned_quests(frame: np.ndarray) -> slice:
    """The rows that quests take at the left of the window. Since the game's update
    of Dec 25 they can stay there with the menu closed, and their bars pass for
    flowers. UNPROVEN: taken to look as in the quest log, no picture of it yet.
    """
    # Every eighth pixel; words hide some of them.
    few = frame[:, 40:290:8, :3].astype(np.int16)
    panel = np.zeros(few.shape[:2], bool)
    for colour in QUEST_COLOURS:
        panel |= (np.abs(few - colour) <= 6).all(axis=2)
    rows = np.flatnonzero(panel.mean(axis=1) >= 0.5)
    if rows.size < QUESTS_LEAST:
        return slice(0, 0)
    return slice(max(0, int(rows[0]) - 10), int(rows[-1]) + 50)     # a green bar may follow


def flatten(frame: np.ndarray, whole: bool = False) -> np.ndarray:
    """An overview frame as if taken from straight above: every stud of ground
    is as many pixels everywhere. The game's bars and what's out of sight are
    black, which the ground checks take for unknown. ``whole`` keeps the ground
    to the left and right of the hotbar, for :func:`above_hotbar` to take off."""
    if cv2 is None:
        return frame
    h, w = frame.shape[:2]
    img = frame[..., :3].copy()
    img[:int(layout.top() * h)] = 0
    img[pinned_quests(frame), :QUESTS_WIDE] = 0
    if whole:
        k = layout.scale(frame)
        img[int(layout.low() * h):, max(0, int(w / 2 - layout.HOTBAR_LEFT * k)):
            int(w / 2 + layout.HOTBAR_RIGHT * k)] = 0
    else:
        img[int(layout.low() * h):] = 0
    return cv2.warpPerspective(img, _flat_matrix(w, h), (w, h), flags=cv2.INTER_LINEAR)


def above_hotbar(flat: np.ndarray) -> np.ndarray:
    """A ``whole`` flattened picture without the strip beside the hotbar."""
    if cv2 is None:
        return flat
    h, w = flat.shape[:2]
    out = flat.copy()
    out[math.ceil(flat_point(w / 2, int(layout.low() * h) - 1, (h, w))[1]):] = 0
    return out


def unflatten(flat: np.ndarray, fill=(80, 140, 55)) -> np.ndarray:
    """The other way round, for pretend frames."""
    h, w = flat.shape[:2]
    return cv2.warpPerspective(flat, _flat_matrix(w, h), (w, h),
                               flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=fill)


def flat_point(x: float, y: float, shape, back: bool = False) -> tuple[float, float]:
    """Where a window pixel lies in the flattened picture (``back``: the reverse)."""
    if cv2 is None:
        return x, y
    m = _flat_matrix(shape[1], shape[0])
    a, b, c = (np.linalg.inv(m) if back else m) @ (x, y, 1.0)
    return float(a / c), float(b / c)


def info_card(frame: np.ndarray) -> tuple[int, int] | None:
    """Where to click to close a bee's info card (its red X), or None.

    The card opens when the collector's click lands on a bee, and stays: a red
    square with a yellow title bar right of it, near the middle of the window
    (live, Dec 21: X at (1147, 476) of 2560 x 1529, 42 px wide).
    """
    if cv2 is None:
        return None
    k, (h, w) = layout.scale(frame), frame.shape[:2]
    y0, y1 = max(0, int(h / 2 - 535 * k)), int(h / 2 + 382 * k)
    x0, x1 = max(0, int(w / 2 - 640 * k)), int(w / 2 + 640 * k)
    reg = frame[y0:y1, x0:x1].astype(np.int16)
    r, g, b = reg[..., 0], reg[..., 1], reg[..., 2]
    red = ((r > 190) & (g < 90) & (b < 80)).astype(np.uint8)
    yellow = (r > 230) & (g > 205) & (b > 60) & (b < 140)
    n, _lab, stats, _ = cv2.connectedComponentsWithStats(red)
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if not (25.6 * k < bw < 66.6 * k and 0.75 < bw / max(1, bh) < 1.33
                and area > 0.6 * bw * bh):
            continue
        title = yellow[y + 2:y + bh - 2, x + bw + 2:x + 6 * bw]
        if title.shape[1] >= 4 * bw and title.mean() > 0.45:
            return x0 + x + bw // 2, y0 + y + bh // 2
    return None


# Where the player stands in the gather view, and how the walk keys map to
# screen directions with the camera facing forward (W is up the screen).
PLAYER_AT = (0.50, 0.53)
KEY_DIRS = {"w": (0.0, -1.0), "s": (0.0, 1.0), "a": (-1.0, 0.0), "d": (1.0, 0.0)}


def _plain_fraction(reg: np.ndarray) -> float:
    r, g, b = reg[..., 0], reg[..., 1], reg[..., 2]
    grass = (np.abs(r - 80) < 16) & (np.abs(g - 140) < 14) & (b > 30) & (b < 80)
    path = (np.abs(r - 100) < 16) & (np.abs(g - 82) < 16) & (np.abs(b - 72) < 16) & (r > g)
    return float(grass.mean() + path.mean())


def edge_ahead(frame: np.ndarray, keys, near: float | None = None, far: float | None = None,
               at: tuple[float, float] | None = None) -> float:
    """How much of the ground just ahead of the player, the way ``keys``
    walk, is grass or path: from ``near`` to ``far`` of the screen width out
    (up and down the screen are foreshortened, so those reach 0.7 as far).
    andrew wants the macro to turn before it leaves the field, not after.
    ``at`` is where the player stands on screen (``PLAYER_AT`` if not given)."""
    v = view()
    at = at or (v["player"] if _VIEW["name"] != "tilted" else PLAYER_AT)
    near = v["ahead"][0] if near is None else near
    far = v["ahead"][1] if far is None else far
    dx = sum(KEY_DIRS[k][0] for k in keys if k in KEY_DIRS)
    dy = sum(KEY_DIRS[k][1] for k in keys if k in KEY_DIRS)
    if dx == 0 and dy == 0:
        return 0.0
    n = (dx * dx + dy * dy) ** 0.5
    dx, dy = dx / n, dy / n * v["vscale"]
    frame = layout.ground(frame)
    h, w = frame.shape[:2]
    px, py = at[0] * w, at[1] * h
    half = 0.04 * w
    xs, ys = [], []
    for t in (near, (near + far) / 2, far):
        xs.append(px + dx * t * w)
        ys.append(py + dy * t * w)
    x0 = int(max(0, min(xs) - half * (abs(dy) > 0.1 or 0.5)))
    x1 = int(min(w, max(xs) + half * (abs(dy) > 0.1 or 0.5)))
    y0 = int(max(0, min(ys) - half * (abs(dx) > 0.1 or 0.5)))
    y1 = int(min(h, max(ys) + half * (abs(dx) > 0.1 or 0.5)))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return 0.0
    return _plain_fraction(frame[y0:y1, x0:x1, :3].astype(np.int16))


def on_plain_ground(frame: np.ndarray, x: float, y: float, radius: int = 40) -> bool:
    """Whether the screen point (x, y) is on grass or path, not a field:
    a token lying there isn't worth walking off the field for."""
    h, w = frame.shape[:2]
    x0, x1 = max(0, int(x) - radius), min(w, int(x) + radius)
    y0, y1 = max(0, int(y) - radius), min(h, int(y) + radius)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return False
    return _plain_fraction(frame[y0:y1, x0:x1, :3].astype(np.int16)) >= 0.3


GROUND_BLOCK_STUDS = 2.0
FLAT_STD, BUSY_STD = 3.0, 9.0


def _around(a: np.ndarray) -> np.ndarray:
    """Each value averaged with its eight neighbours."""
    p = np.pad(a, 1, mode="edge")
    return sum(p[1 + i:p.shape[0] - 1 + i, 1 + j:p.shape[1] - 1 + j]
               for i in (-1, 0, 1) for j in (-1, 0, 1)) / 9.0


ZOOM_WIDTH = 640        # pixels across the picture the zoom is read from
ZOOM_STEPS = 1.0, 1.45, 2.1, 3.05      # how much smaller to make it, to suit bigger flowers
ZOOM_FARTHEST = 4.4     # ... as close as the camera ever gets
ZOOM_BELOW = 0.5        # ... and how much bigger, for a field far below us

FLOWER_STEPS = 112      # how far, in those pixels, to look for the next flowers


def zooms(flat: np.ndarray) -> list[float]:
    """The first half of ``zooms_told``."""
    return zooms_told(flat)[0]


def zooms_told(flat: np.ndarray) -> tuple[list[float], bool]:
    """How much bigger the ground looks than it should, likeliest first, from
    how far apart the flowers are (they stand every 4 studs). ``[1.0]`` when
    all is as usual or they can't be told, and whether they could.

    Beside tall plants, walls and overhangs the game pushes the camera in
    close, up to 5 times, for a second or more (sunflower, blue flower and
    mushroom, live, Dec 22). Looks taken then didn't fit anything we knew.
    """
    if cv2 is None:
        return [1.0], True
    found: list[tuple[float, float]] = []       # (how plainly, zoom)
    usual = 0.0
    for step in ZOOM_STEPS:
        found += [(c, z * step) for c, z in _flower_steps(flat, int(ZOOM_WIDTH / step))]
        if step == 1.0:
            usual = max((c for c, z in found if abs(z - 1.0) < 0.06), default=0.0)
            if usual >= 0.08 and usual >= 0.9 * max(found)[0]:
                return [1.0], True
    # Right under a palm the camera is five times too close. Not looked for, it
    # passed for as usual, and all in sight for coconut's field (simulator).
    if not usual:
        c, z = max(((c, z * ZOOM_FARTHEST) for c, z in _flower_steps(flat, int(ZOOM_WIDTH / ZOOM_FARTHEST))),
                   default=(0.0, 1.0))
        if c >= 0.25 and 4.0 < z < 5.7 and c >= 1.3 * max([q for q, y in found if y <= 4.0], default=0.0):
            return [float(z)], True
    # Two or three steps between the flowers of a field far below us pass for
    # one of bigger flowers: strawberry's seen from cactus, and bamboo's from
    # the ledge the cannon dropped us on (Dec 22). The camera isn't close then.
    if not usual or usual < 0.6 * max(found)[0]:
        below = max(((c, z * ZOOM_BELOW) for c, z in _flower_steps(flat, int(ZOOM_WIDTH / ZOOM_BELOW))),
                    default=(0.0, 1.0))
        if below[0] >= 0.08 and below[1] < 0.8 and below[0] >= max(c for c, _ in found + [(0.0, 1.0)]):
            return [1.0, float(below[1])], True
    # Ours and one below it, side by side: their steps run into one shorter than
    # usual, and four of the lower one's passed for a camera three times too
    # close, so we walked off beside clover (simulator).
    both = max((c for c, z in found if 0.7 < z < 0.94), default=0.0)
    if both >= 0.2 and both >= 0.7 * max(found)[0]:
        return [1.0], True
    # Closer still there's too little ground in sight to tell where it is.
    found = sorted((f for f in found if 1.05 <= f[1] <= 4.0), reverse=True)
    most = found[0][0] if found else 0.0
    if most < 0.04:
        return [1.0], False
    out = [1.0] if usual >= 0.6 * most else []
    for plain, z in found:
        # Every second or third flower lines up as well.
        if len(out) < 2 and plain >= 0.5 * most \
                and all(abs(z / o - round(z / o)) > 0.04 for o in out):
            out.append(float(z))
    # ... and does so more plainly where we've used many up. Our own from the
    # usual height come first then: thrice too close was taken for true on
    # clover, and put us 25 studs from where we were (simulator).
    if out[0] > 1.5 and abs(out[0] - round(out[0])) <= 0.06:
        return [1.0] + [z for z in out if z != 1.0], True
    return (out if 1.0 in out else out + [1.0]), True


def _flower_steps(flat: np.ndarray, width: int) -> list[tuple[float, float]]:
    """How far apart alike things are both ways in ``flat`` made ``width``
    pixels wide: (how plainly, times the usual distance between flowers)."""
    s = cv2.resize(flat[..., :3], (width, width * flat.shape[0] // flat.shape[1]),
                   interpolation=cv2.INTER_AREA)
    s = s[int(layout.top() * len(s)):int(layout.end() * len(s))]
    r, g, b = (s[..., i].astype(np.float32) for i in range(3))
    p = np.minimum((r + b) / 2 / (_wide_blur(g, 12, 4) + 10), 1.5)
    p = np.clip(p - _wide_blur(p, 6, 2), -0.3, 0.3)
    alike = _moved_over_itself(p) / _overlap(p.shape)
    alike /= max(float(alike[0, 0]), 1e-9)
    steps = np.arange(FLOWER_STEPS)
    # Both ways at once, as flowers are; a fence or a ladder is one way only.
    line = np.minimum(np.max([np.roll(alike, k, 0)[0, steps] for k in (-1, 0, 1)], axis=0),
                      np.max([np.roll(alike, k, 1)[steps, 0] for k in (-1, 0, 1)], axis=0))
    normal = 0.996 * 4.0 / (view()["studs_per_pixel"] * 2560 / ZOOM_WIDTH)      # as measured live
    out = []
    for i in range(14, 26):
        if line[i - 1] <= line[i] > line[i + 1]:
            half = max(float(line[i // 2]), float(line[(i + 1) // 2]), 0.0)
            step = _peak(line, i)
            for n in (2, 3, 4):         # several flowers on, it's measured more finely
                j = round(n * step)
                j = max(range(j - 2, j + 3), key=lambda k: line[k])
                if line[j - 1] <= line[j] >= line[j + 1] and line[j] > 0.02 \
                        and abs(j - n * step) <= 2:
                    step = _peak(line, j) / n
            out.append((float(line[i]) - 0.5 * half, step / normal))
    return out


def _wide_blur(m: np.ndarray, sigma: float, k: int) -> np.ndarray:
    """A Gaussian blur worked out on a picture ``k`` times smaller."""
    h, w = m.shape
    small = cv2.resize(m, (max(1, w // k), max(1, h // k)), interpolation=cv2.INTER_AREA)
    return cv2.resize(cv2.GaussianBlur(small, (0, 0), sigma / k), (w, h))


def _peak(line: np.ndarray, i: int) -> float:
    bend = float(line[i - 1] - 2 * line[i] + line[i + 1])
    return i + (0.5 * float(line[i - 1] - line[i + 1]) / bend if bend < 0 else 0.0)


def _moved_over_itself(m: np.ndarray) -> np.ndarray:
    h, w = m.shape
    room = np.zeros((cv2.getOptimalDFTSize(h + FLOWER_STEPS),
                     2 * cv2.getOptimalDFTSize((w + FLOWER_STEPS + 1) // 2)), np.float32)
    room[:h, :w] = m
    waves = cv2.dft(room, nonzeroRows=h)
    return cv2.idft(cv2.mulSpectrums(waves, waves, 0, conjB=True),
                    flags=cv2.DFT_SCALE | cv2.DFT_REAL_OUTPUT)


@lru_cache(maxsize=16)
def _overlap(shape: tuple[int, int]) -> np.ndarray:
    return np.maximum(_moved_over_itself(np.ones(shape, np.float32)), 1.0)


# What the haze makes of black where it's thickest (live, blue flower; the same
# colour but thinner on mushroom, (102, 106, 63), and pine tree, (112, 103, 65)).
HAZE = (122.0, 115.0, 69.0)


def clear_haze(flat: np.ndarray) -> np.ndarray:
    """``flat`` without the yellow haze of a honeystorm, half as strong as the
    picture itself. Under it no colour looked like a flower's, and a trip was
    given up in the middle of blue flower (live, Dec 22)."""
    if cv2 is None:
        return flat
    h, w = flat.shape[:2]
    some = flat[h // 6:h * 5 // 6:6, w // 3:w * 5 // 6:6].reshape(-1, 3)
    # Something black is mostly in sight: what's left of it is the haze.
    r, g, b = np.percentile(some[some.max(axis=1) > 0], 2, axis=0) if some.any() else (0, 0, 0)
    if min(r, g) < 70 or b > 0.75 * min(r, g):
        return flat
    # With nothing black near (the middle of spider), grass was taken for haze and
    # went black with it: no flower for 2 s, 7 studs out of place (simulator).
    r, g, b = np.minimum((r, g, b), HAZE)
    left = max(0.3, 1.0 - r / 255.0)
    level = np.arange(256, dtype=np.float32)[:, None]
    table = np.clip((level - [r, g, b]) / left, 0, 255).astype(np.uint8)
    return cv2.LUT(flat, table[None].transpose(1, 0, 2).reshape(256, 1, 3))


def shrink(flat: np.ndarray, times: float) -> np.ndarray:
    """``flat``, taken ``times`` too close, as it would look from the usual
    height: smaller, with black (unknown) round it."""
    h, w = flat.shape[:2]
    ax, ay = view()["player"]
    k = 1.0 / times
    move = np.float32([[k, 0, ax * w * (1 - k)], [0, k, ay * h * (1 - k)]])
    size = max(1, round(w * k)), max(1, round(h * k))
    small = cv2.resize(flat, size, interpolation=cv2.INTER_AREA) if k < 1 else flat
    move[0, 0], move[1, 1] = w * k / small.shape[1], h * k / small.shape[0]
    return cv2.warpAffine(small, move, (w, h), flags=cv2.INTER_LINEAR)


def ground_grid(frame: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """What the ground is, block by block, in the overview camera.

    Returns ``(ground, xs, ys)``: ``ground[i, j]`` is +1 for flowers, -1 for
    grass, path or anything plain, 0 when it can't be told, and the block's
    middle is at pixel (``xs[j]``, ``ys[i]``). The bars at the top and bottom
    are left out.

    Grass has many shades across the map, but it's always flat: neighbouring
    pixels hardly differ (live frames, Dec 21: 1-3 levels), and so are walls
    and paths. A field is green with white, red or blue flowers on it. Tree
    tops are only green and rock and planks aren't green at all; those, and
    ground under goo or light, count as unknown.
    """
    h, w = frame.shape[:2]
    block = max(4, int(round(GROUND_BLOCK_STUDS / view()["studs_per_pixel"] * w / 2560)))
    step = max(1, block // 9)
    y0, y1 = int(h * layout.top()), int(h * layout.end())
    ny, nx = (y1 - y0) // block, w // block
    inside = np.arange(0, block, step)
    per = len(inside)
    rows = y0 + (np.arange(ny)[:, None] * block + inside).ravel()
    cols = (np.arange(nx)[:, None] * block + inside).ravel()
    # One colour at a time, with whole rows in one piece: this runs on every
    # look, and the plain way took twice as long.
    few = frame[rows].take(cols, axis=1)
    r, g, b = (few[..., i].astype(np.float32) for i in range(3))

    def share(mask):
        down = np.add.reduceat(mask, np.arange(0, ny * per, per), axis=0, dtype=np.float32)
        return down.reshape(ny, nx, per).sum(axis=2) / (per * per)

    means = share(r), share(g), share(b)
    std = np.sqrt(np.maximum(np.max([share(c * c) - m * m for c, m in zip((r, g, b), means)],
                                    axis=0), 0.0))
    grass = (np.abs(r - 80) < 16) & (np.abs(g - 140) < 14) & (b > 30) & (b < 80)
    path = (np.abs(r - 100) < 16) & (np.abs(g - 82) < 16) & (np.abs(b - 72) < 16) & (r > g)
    most = np.maximum(r, b)
    leaf = g > 1.15 * most
    green = _around(share(leaf))
    # How light it is (night, day): the middle one of the leaves' greens.
    many = np.bincount(few[..., 1][leaf], minlength=256).cumsum()
    level = float(np.searchsorted(many, (many[-1] + 1) // 2)) if many[-1] else 255.0
    low = np.minimum(np.minimum(r, g), b)
    white = (low > 0.75 * np.maximum(most, g)) & (most > 1.15 * level)
    # Brown planks and grey rock are neither white nor this red or blue.
    petals = _around(share(white | (r > 1.7 * g) | ((b > 1.2 * g) & (b > 1.2 * r))))
    plain = share(grass | path)
    ground = np.zeros((ny, nx), np.float32)
    ground[(std >= BUSY_STD) & (green >= 0.25) & (petals >= 0.05)] = 1.0
    ground[(std <= FLAT_STD) | (plain >= 0.5)] = -1.0
    # Flowers gathered to nothing leave a dark, flat, bluish-green dip that is
    # still field ((64, 107, 62) on pine tree); grass is lighter or yellower.
    # At night grass can look the same, so call it unknown, not flowers.
    mr, mg, mb = means
    # Then they're darker yet, and passed for grass in the middle of blue flower:
    # that cut the map in two, 47 studs from where the way home starts (simulator).
    dip = (ground < 0) & (mg > 25) & (mg < 125) & (mb > 0.4 * mg) & (mb < 0.85 * mg) \
        & (mr < 0.75 * mg) & (plain < 0.5)
    # On stump they're near black instead, and a little bluer by night once the
    # haze of a honeystorm is taken off: (24, 37, 43) on strawberry (simulator).
    dip |= (ground < 0) & (np.maximum(np.maximum(mr, mg), mb) < 60) \
        & (mr - mg < 10) & (mg - mr < 20) & (np.abs(mg - mb) < 10)
    dip |= (ground < 0) & (np.minimum(np.minimum(mr, mg), mb) > 235)      # glaring light
    if level < 110:         # pink goo by night, too dark to be told for sure below
        dip |= (ground < 0) & (mb > 40) & (mr > 0.65 * mb) & (mr < 1.02 * mb) & (mg < 0.86 * mb)
    ground[dip] = 0.0
    # Goo (see-through teal and pink squares) only ever lies on flowers.
    goo = ((g > 165) & (b > 115) & (r < 0.62 * g) & (b < 1.02 * g)) \
        | ((r > 105) & (b > 135) & (g < 0.86 * b) & (r > 0.65 * b) & (r < 1.02 * b) & (g > 70))
    ground[share(goo) >= 0.6] = 1.0
    # By night the top of a blue wall over grass passes for flowers, and the
    # grass itself is unknown: that made it field up to the wall, and we walked
    # 12 studs off blue flower (simulator). No flower fills 7 by 7 blocks,
    # however close the camera is pushed in.
    if cv2 is not None and level < 110:
        wall = (std <= FLAT_STD) & (np.maximum(mr, mb) > 1.2 * np.maximum(mg, np.minimum(mr, mb)))
        # Nor 3 by 15: often only a strip of the wall is in sight, and strawberry's
        # ledge below it passed for 3 studs more of field.
        wall = np.maximum.reduce([
            cv2.morphologyEx(wall.astype(np.uint8), cv2.MORPH_OPEN, np.ones(size, np.uint8))
            for size in ((7, 7), (3, 15), (15, 3))])
        beside = cv2.dilate(wall, np.ones((3, 3), np.uint8)) > 0
        ground[beside & (ground > 0)] = -1.0
        # Nor does a bee or a light ever cross flowers alone: over the unknown
        # grass they did, and each left some field behind. In a field at least
        # 16 of 49 blocks show flowers, however many are missed.
        flowers = (ground > 0).astype(np.uint8)
        many = cv2.boxFilter(flowers, -1, (7, 7), normalize=False, borderType=cv2.BORDER_CONSTANT)
        real = cv2.dilate((many >= 16).astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
        ground[(ground > 0) & ~real] = 0.0
    return ground, (np.arange(nx) + 0.5) * block, y0 + (np.arange(ny) + 0.5) * block


# ------------------------------------------------------------ reward popups
AMULET_RED = (201, 39, 28)      # "Keep Old" (live, Dec 23)
AMULET_GREEN = (30, 122, 50)    # "Replace"


def amulet_keep_old(frame: np.ndarray) -> tuple[int, int] | None:
    """Where the "Keep Old" button of an amulet reward popup is, or None.

    Live (round all9) a Stick Bug amulet popup sat mid-screen for the rest
    of the round. It has a red "Keep Old" and a green "Replace" button side
    by side on a yellow card: a band of rows holding both colours, red on
    the left, with yellow card above and below.
    """
    k, (h, w) = layout.scale(frame), frame.shape[:2]
    y0, y1 = max(0, int(h / 2 - 382 * k)), int(h / 2 + 459 * k)
    x0, x1 = max(0, int(w / 2 - 512 * k)), int(w / 2 + 512 * k)
    r = frame[y0:y1, x0:x1].astype(np.int16)
    red = (np.abs(r - np.array(AMULET_RED)).max(axis=2) <= 40)
    green = (np.abs(r - np.array(AMULET_GREEN)).max(axis=2) <= 40)
    rows = np.where((red.sum(1) > 77 * k) & (green.sum(1) > 77 * k))[0]
    if len(rows) < 18.3 * k or rows[-1] - rows[0] > 122 * k:
        return None
    rx = np.where(red[rows].mean(0) > 0.5)[0]
    gx = np.where(green[rows].mean(0) > 0.5)[0]
    if not len(rx) or not len(gx) or rx.max() >= gx.min():
        return None
    above = r[max(0, rows[0] - int(46 * k)):rows[0]]
    yellow = (above[..., 0] > 200) & (above[..., 1] > 180) & (above[..., 2] < 140)
    if yellow.mean() < 0.15:
        return None
    return x0 + int(rx.mean()), y0 + int(rows.mean())


def draw_amulet_popup(frame: np.ndarray) -> np.ndarray:
    """Test helper: an amulet popup's card and buttons, as live (2560 wide)."""
    h, w = frame.shape[:2]
    f = frame.copy()
    f[int(h * 0.30):int(h * 0.55), int(w * 0.44):int(w * 0.63)] = (250, 222, 90)
    f[int(h * 0.50):int(h * 0.53), int(w * 0.45):int(w * 0.53)] = AMULET_RED
    f[int(h * 0.50):int(h * 0.53), int(w * 0.54):int(w * 0.62)] = AMULET_GREEN
    return f
