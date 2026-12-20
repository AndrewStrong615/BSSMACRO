"""Reading game state from screenshots.

Everything here works on plain RGB numpy arrays so it can be unit tested with
synthetic frames. Positions are given as fractions of the window so they
survive resolution changes. Template matching uses OpenCV when it is
installed and quietly reports "not found" when it is not.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..config import TEMPLATE_DIR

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
def backpack_percent(frame: np.ndarray,
                     bar: tuple[float, float, float] = (0.468, 0.570, 0.012)) -> int:
    """Estimate how full the backpack is from the pollen bar.

    ``bar`` is (left, right, y) as window fractions. The filled part of the
    bar is colorful (green through red) and the empty part is dark grey, so
    we count saturated, bright pixels from the left edge.
    """
    h, w = frame.shape[:2]
    x0, x1 = int(bar[0] * w), int(bar[1] * w)
    y = min(h - 1, max(0, int(bar[2] * h)))
    if x1 <= x0:
        return 0
    rows = frame[max(0, y - 1):y + 2, x0:x1]
    hsv = to_hsv(rows).mean(axis=0)
    filled = (hsv[:, 1] > 0.35) & (hsv[:, 2] > 0.35)
    if not filled.any():
        return 0
    # Ignore specks: take the last filled column that has a filled run
    # leading up to it from the left.
    run_end = 0
    gap = 0
    for i, f in enumerate(filled):
        if f:
            run_end = i + 1
            gap = 0
        else:
            gap += 1
            if gap > max(3, len(filled) // 40):
                break
    return int(round(100 * run_end / len(filled)))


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


# ------------------------------------------------------------------ hive
def hive_score(frame: np.ndarray) -> float:
    """How much of the bottom quarter looks like your hive (0..1).

    Right after a reset the player stands on the hive pad. If the camera
    faces the hive, the honeycomb fills the bottom of the screen. With a
    captured ``hive`` template we use its match score; otherwise we count
    honey-gold pixels.
    """
    h = frame.shape[0]
    bottom = frame[int(h * 0.75):]
    if has_template("hive") and cv2 is not None:
        tpl = _load_template("hive")
        if bottom.shape[0] >= tpl.shape[0] and bottom.shape[1] >= tpl.shape[1]:
            res = cv2.matchTemplate(bottom, tpl, cv2.TM_CCOEFF_NORMED)
            return float(max(0.0, res.max()))
    hsv = to_hsv(bottom[::4, ::4])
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
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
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
