"""Token detection and target picking for AI gathering.

Three detectors are available:

* ``OnnxTokenDetector`` runs a YOLO-style ONNX model (the kind exported by
  Ultralytics, output shaped ``[1, 4 + classes, N]``) through OpenCV's DNN
  module. Put class names, one per line, in a ``.txt`` file next to the
  model. This is the accurate option if you train or obtain a model.
* ``CoinTokenDetector`` needs no model either: it finds honey and treat
  tokens by their colours (checked live). It's the default.
* ``CircleTokenDetector`` needs no model. Tokens are round, so it finds
  circles with a Hough transform and guesses the token type from its color.
  It is rougher, but works out of the box.

:func:`pick_target` then scores each token by priority and distance and
returns where to walk, already clamped to the field.
"""

from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .vision import cv2, to_hsv

log = logging.getLogger(__name__)

# Seconds a token lies there before it fades: the wiki's times (Ability Tokens, Dec 2026), and
# in our own films of Dec 22-23 boosts, links and the like are gone after 4 and honey after 8 to 10.
# Bees and items can stretch them by up to 45%. "generic" is several kinds: frogs and balloons 4, pulses 12.
LASTS = {"blue boost": 4.0, "red boost": 4.0, "focus": 4.0, "haste": 4.0, "bomb": 4.0, "token link": 4.0,
         "inflate balloons": 4.0, "flame": 4.0, "generic": 8.0, "baby love": 8.0, "melody": 8.0, "inspire": 8.0,
         "target practice": 8.0, "precise mark": 8.0, "honey": 10.0, "treat": 10.0,
         "item": 10.0, "blueberry": 10.0, "strawberry": 10.0, "pineapple": 10.0}
LASTS_ELSE = 8.0                # any other kind


@dataclass
class Token:
    x: int            # screen pixel, relative to the window
    y: int
    radius: int
    kind: str = "generic"
    confidence: float = 1.0


class TokenDetector:
    items = False       # whether to name the fruit too, for a material we farm (materials.py)

    def detect(self, frame: np.ndarray) -> list[Token]:
        raise NotImplementedError


class CircleTokenDetector(TokenDetector):
    """Model-free detector based on circle finding and color."""

    def __init__(self, hive_color: str = "blue",
                 region: tuple[float, float, float, float] = (0.15, 0.18, 0.85, 0.92)):
        self.hive_color = hive_color
        self.region = region

    def detect(self, frame: np.ndarray) -> list[Token]:
        if cv2 is None:
            return []
        h, w = frame.shape[:2]
        x0, y0 = int(self.region[0] * w), int(self.region[1] * h)
        x1, y1 = int(self.region[2] * w), int(self.region[3] * h)
        crop = frame[y0:y1, x0:x1]
        gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
        gray = cv2.medianBlur(gray, 5)
        rmin, rmax = max(4, h // 90), max(8, h // 28)
        circles = cv2.HoughCircles(gray, cv2.HOUGH_GRADIENT, dp=1.2,
                                   minDist=rmin * 2, param1=110, param2=28,
                                   minRadius=rmin, maxRadius=rmax)
        if circles is None:
            return []
        tokens = []
        for cx, cy, r in np.round(circles[0]).astype(int):
            patch = crop[max(0, cy - r // 2):cy + r // 2 + 1,
                         max(0, cx - r // 2):cx + r // 2 + 1]
            if patch.size == 0:
                continue
            tokens.append(Token(int(cx + x0), int(cy + y0), int(r),
                                self.classify(patch)))
        return tokens

    def classify(self, patch: np.ndarray) -> str:
        """Guess the token type from the mean color inside the circle."""
        hsv = to_hsv(patch).reshape(-1, 3)
        sat = hsv[hsv[:, 1] > 0.3]
        if len(sat) < max(3, len(hsv) // 6):
            return "generic"
        hue = float(np.median(sat[:, 0]))
        if 195 <= hue <= 250:
            return "blue boost"
        if hue >= 345 or hue <= 12:
            return "red boost"
        if 40 <= hue <= 60:
            return "honey"
        if 270 <= hue < 345:
            return "inspire"
        if 90 <= hue <= 160:
            return "haste"
        return "generic"


_loaded: tuple | None = None        # (model file, when it was written), its session


def _ort_session(model_path: str):
    """The model's session, loaded once rather than again on every trip: each
    holds memory on the computer and the graphics card."""
    global _loaded
    try:
        key = model_path, Path(model_path).stat().st_mtime
    except OSError:
        key = model_path, 0.0
    if _loaded is None or _loaded[0] != key:
        _loaded = None
        session = _open_session(model_path)
        if session is None:
            return None
        _loaded = key, session
    return _loaded[1]


def _open_session(model_path: str):
    """The model in ONNX Runtime, on the graphics card where it can, or None.

    OpenCV's own runner took about 400 ms a picture on a gaming laptop (live,
    Dec 21), so tokens were found two or three times a second.
    """
    try:
        import onnxruntime as ort
        have = ort.get_available_providers()
        want = [p for p in ("CUDAExecutionProvider", "DmlExecutionProvider",
                            "CPUExecutionProvider") if p in have]
        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        opts.intra_op_num_threads = min(4, max(1, (os.cpu_count() or 8) // 2))      # leave the game some cores
        if "DmlExecutionProvider" in want:
            opts.enable_mem_pattern = False
            opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        session = ort.InferenceSession(model_path, opts, providers=want)
    except Exception as exc:  # noqa: BLE001 - not installed, or this machine can't run it
        log.debug("ONNX Runtime isn't used (%s)", exc)
        return None
    log.info("Token finder runs on %s", session.get_providers()[0])
    return session


class OnnxTokenDetector(TokenDetector):
    """YOLO-style ONNX model, in ONNX Runtime if it's installed, else OpenCV.

    ``python -m bssmacro train-tokens`` writes such a model with two files
    beside it: ``.json`` (class names and the input size it was trained at)
    and ``.txt`` (class names, one per line, for models from elsewhere).
    Frames are letterboxed (scaled to fit, padded grey) like Ultralytics
    does in training, so tokens keep their shape.
    """

    session = None      # ONNX Runtime, when it's there

    def __init__(self, model_path: str, input_size: int | tuple[int, int] | None = None,
                 conf_threshold: float = 0.35, nms_threshold: float = 0.45):
        if cv2 is None:
            raise RuntimeError("OpenCV is required for the ONNX token model")
        self.model_path = model_path
        self.session = _ort_session(model_path)
        self.net = cv2.dnn.readNetFromONNX(model_path) if self.session is None else None
        self.classes: list[str] = []
        size = 640
        meta = Path(model_path).with_suffix(".json")
        names = Path(model_path).with_suffix(".txt")
        if meta.exists():
            try:
                info = json.loads(meta.read_text())
                self.classes = [str(c) for c in info.get("classes", [])]
                size = info.get("imgsz", size)      # one side, or [height, width]
                size = [int(v) for v in size] if isinstance(size, list) else int(size)
            except (ValueError, TypeError):
                log.warning("Could not read %s", meta)
        if not self.classes and names.exists():
            self.classes = [c.strip() for c in names.read_text().split("\n") if c.strip()]
        self.input_size = input_size or size
        self.conf = conf_threshold
        self.nms = nms_threshold

    def _input_hw(self) -> tuple[int, int]:
        size = self.input_size
        return (size, size) if isinstance(size, int) else (int(size[0]), int(size[1]))

    def letterbox(self, frame: np.ndarray) -> tuple[np.ndarray, float, int, int]:
        h, w = frame.shape[:2]
        sh, sw = self._input_hw()
        r = min(sw / w, sh / h)
        nw, nh = max(1, round(w * r)), max(1, round(h * r))
        px, py = (sw - nw) // 2, (sh - nh) // 2
        out = np.full((sh, sw, 3), 114, dtype=np.uint8)
        out[py:py + nh, px:px + nw] = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_AREA)
        return out, r, px, py

    def detect(self, frame: np.ndarray) -> list[Token]:
        img, r, px, py = self.letterbox(frame)
        # Frames are RGB already, which is what Ultralytics trains on.
        blob = cv2.dnn.blobFromImage(img, 1 / 255.0, self._input_hw()[::-1],
                                     swapRB=False)
        out = None
        if self.session is not None:
            try:
                out = self.session.run(None, {self.session.get_inputs()[0].name: blob})[0]
            except Exception as exc:  # noqa: BLE001 - a graphics driver that can't, after all
                log.warning("ONNX Runtime failed (%s); using OpenCV from now on", exc)
                global _loaded
                _loaded = None          # the next trip tries afresh
                self.session, self.net = None, cv2.dnn.readNetFromONNX(self.model_path)
        if out is None:
            self.net.setInput(blob)
            out = self.net.forward()
        preds = out[0].T if out.shape[1] < out.shape[2] else out[0]
        boxes, scores, ids = [], [], []
        # Nearly every row is empty; dropping them all at once keeps the walk,
        # which shares the interpreter with this thread, from stuttering.
        for row in preds[preds[:, 4:].max(axis=1) >= self.conf]:
            cls_scores = row[4:]
            cid = int(np.argmax(cls_scores))
            score = float(cls_scores[cid])
            if score < self.conf:
                continue
            cx, cy, bw, bh = row[:4]
            boxes.append([int((cx - bw / 2 - px) / r), int((cy - bh / 2 - py) / r),
                          int(bw / r), int(bh / r)])
            scores.append(score)
            ids.append(cid)
        keep = cv2.dnn.NMSBoxes(boxes, scores, self.conf, self.nms) if boxes else []
        tokens = []
        for i in np.array(keep).flatten():
            x, y, bw, bh = boxes[i]
            name = self.classes[ids[i]] if ids[i] < len(self.classes) else "generic"
            name = name.lower()
            tokens.append(Token(x + bw // 2, y + bh // 2, max(bw, bh) // 2,
                                "generic" if name == "other" else name, scores[i]))
        return look_again(frame, tokens, self.items)


# Colours (HSV) that tell some of the tokens the model has no name for.
YELLOW = (24, 130, 90), (34, 255, 255)          # the coin of Inflate Balloons
DEEP_BLUE = (111, 185, 40), (124, 255, 255)     # ... and the balloon on it
FROG_GREEN = (48, 50, 150), (66, 175, 255)      # a frog's back, seen from above
RIM = (84, 80, 110), (100, 190, 255)            # the rim that every item's coin has, and no ability's
BLUEBERRY = (98, 130, 25), (114, 255, 150)
STRAWBERRY = (0, 150, 70), (5, 255, 255)
DARK_RED = (173, 150, 70), (180, 255, 255)      # ... and the other end of red
PINEAPPLE = (21, 110, 110), (32, 255, 255)
ORANGE = (9, 130, 110), (19, 255, 255)          # tickets and dice have this as well as yellow


def _item(hsv: np.ndarray) -> str:
    """The fruit on a token, "item" for another item or a coin seen on its edge, or "".
    Of 52 in andrew's pictures (all fields, Dec 2026) it named 11 of 13 blueberries, 3 of 4
    strawberries and all 4 pineapples; 8 "items" were none, like a snail's shell."""
    rim, blue, red, dark, yellow, orange = (float((cv2.inRange(hsv, *c)[_COIN] > 0).mean()) for c in (
        RIM, BLUEBERRY, STRAWBERRY, DARK_RED, PINEAPPLE, ORANGE))
    if rim < 0.1:
        return ""
    if blue > 0.14:
        return "blueberry"
    if red + dark > 0.15:
        return "strawberry"
    if yellow > 0.15 and orange < 0.15 and blue < 0.1:
        return "pineapple"
    return "item" if rim >= 0.15 else ""


def look_again(frame: np.ndarray, tokens: list[Token], items: bool = False) -> list[Token]:
    """Name the Inflate Balloons tokens among the generic ones, and leave out
    the frogs. Of ten generic ones on a blue hive (live, Dec 25) one was the
    first and three were the second. Of 334 on a white hive none was either:
    at most 0.15 yellow, 0.03 deep blue and 0.56 frog green. With ``items`` the
    fruit and other items among them get a name too."""
    out = []
    for t in tokens:
        cut = frame[max(0, t.y - t.radius):t.y + t.radius, max(0, t.x - t.radius):t.x + t.radius]
        if t.kind == "generic" and cut.size:
            hsv = cv2.cvtColor(cv2.resize(cut, (48, 48), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2HSV)
            yellow, blue, frog = (float((cv2.inRange(hsv, *c)[_COIN] > 0).mean())
                                  for c in (YELLOW, DEEP_BLUE, FROG_GREEN))
            if frog > 0.75:
                continue
            if yellow > 0.25 and blue > 0.07:
                # Sure, so that it keeps its name while it spins and shows its edge.
                t = Token(t.x, t.y, t.radius, "inflate balloons", 1.0)
            elif items and (name := _item(hsv)):
                t = Token(t.x, t.y, t.radius, name, max(t.confidence, 0.9) if name == "item" else 1.0)
        out.append(t)
    return out


_COIN = np.hypot(*(np.mgrid[:48, :48] - 23.5)) < 23     # the part of a cut-out that's the coin


class CoinTokenDetector(TokenDetector):
    """Finds honey and treat tokens by their colours.

    Tokens are coins that spin, so a picture of one only matches it at one
    angle: matching pictures cropped from andrew's game (data/templates/
    tokens/) found 2,743 "tokens" in 192 frames, nearly all of them flowers,
    walls and light. The colours hold at every angle, though:

    * honey: a gold coin (hue 22-32) with an orange-brown drop on it
      (hue 14-22, darker); stars and leaves are gold without the drop.
    * treat: a brown biscuit (hue 16-28, saturated, darker) inside a cyan
      rim (hue 84-100).

    Sizes are for a 1529 px tall window from the AI gather camera (a token
    is about 50-130 px across there) and are scaled for others. On 104
    gather frames from pine tree it found 300+ tokens with about two false
    ones. Near the hive (gold honeycomb) it does see false ones, but it only
    runs on a field.
    """

    REF_HEIGHT = 1529

    def __init__(self, scale: float = 0.5,
                 region: tuple[float, float, float, float] = (0.03, 0.12, 0.97, 0.9)):
        if cv2 is None:
            raise RuntimeError("OpenCV is required for the coin token detector")
        self.scale = scale
        self.region = region

    def detect(self, frame: np.ndarray) -> list[Token]:
        h, w = frame.shape[:2]
        x0, y0 = int(self.region[0] * w), int(self.region[1] * h)
        x1, y1 = int(self.region[2] * w), int(self.region[3] * h)
        small = cv2.resize(frame[y0:y1, x0:x1], None, fx=self.scale, fy=self.scale,
                           interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
        hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
        area_k = (self.scale * h / self.REF_HEIGHT) ** 2
        kernel = np.ones((3, 3), np.uint8)
        found: list[tuple[str, float, float, float, float]] = []

        def blobs(mask, lo, hi):
            m = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, kernel)
            n, lab, stats, _ = cv2.connectedComponentsWithStats(m)
            for i in range(1, n):
                x, y, bw, bh, area = stats[i]
                if lo * area_k <= area <= hi * area_k and 0.25 <= bw / bh <= 4:
                    yield i, lab, int(x), int(y), int(bw), int(bh), int(area)

        gold = (hue >= 22) & (hue <= 32) & (sat >= 165) & (val >= 150)
        drop = (hue >= 14) & (hue < 22) & (sat >= 150) & (val >= 80) & (val <= 205)
        for i, lab, x, y, bw, bh, area in blobs(gold | drop, 500, 9000):
            sub = lab[y:y + bh, x:x + bw] == i
            g = (gold[y:y + bh, x:x + bw] & sub).sum() / area
            d = (drop[y:y + bh, x:x + bw] & sub).sum() / area
            if 0.08 <= d <= 0.55 and g >= 0.35 and area / (bw * bh) >= 0.45:
                found.append(("honey", x + bw / 2, y + bh / 2, max(bw, bh) / 2, min(1.0, g + d)))

        cyan = (hue >= 84) & (hue <= 100) & (sat >= 100) & (sat <= 180) & (val >= 150)
        biscuit = (hue >= 16) & (hue <= 28) & (sat >= 165) & (val >= 80) & (val <= 180)
        for _i, _lab, x, y, bw, bh, area in blobs(biscuit, 400, 9000):
            p = max(3, int(0.25 * max(bw, bh)))
            ring = cyan[max(0, y - p):y + bh + p, max(0, x - p):x + bw + p].sum() / area
            cx, cy, r = x + bw / 2, y + bh / 2, max(bw, bh) / 2
            near_honey = any(k == "honey" and abs(cx - hx) < r + hr and abs(cy - hy) < r + hr
                             for k, hx, hy, hr, _ in found)
            if ring >= 0.15 and area / (bw * bh) >= 0.4 and not near_honey:
                found.append(("treat", cx, cy, r, min(1.0, ring)))

        return [Token(int(x0 + cx / self.scale), int(y0 + cy / self.scale),
                      int(r / self.scale), kind, conf)
                for kind, cx, cy, r, conf in found]


# The token model that comes with the macro (see tools/token_labels/README.md).
BUILTIN_MODEL = Path(__file__).resolve().parent.parent / "models" / "tokens.onnx"


def create_detector(model_path: str, hive_color: str, use_coins: bool = True) -> TokenDetector:
    """The model at ``model_path``, else the built-in one, else the colour finders."""
    if not model_path and cv2 is not None and BUILTIN_MODEL.exists():
        model_path = str(BUILTIN_MODEL)
    if model_path and not Path(model_path).exists():
        log.warning("Token model %s not found; using the colour detectors", model_path)
    elif model_path:
        try:
            return OnnxTokenDetector(model_path)
        except Exception as exc:
            log.warning("Could not load token model %s (%s); using the colour detectors",
                        model_path, exc)
    if use_coins:
        return CoinTokenDetector()
    return CircleTokenDetector(hive_color)


# What top boosters of each hive colour go for, read off their boost videos
# (data/pro_footage/report.md): everyone stands under falling coconuts, blue
# walks through bubble clusters. What comes first is the same for all of them:
# Target Practice, then Token Links (andrew, Dec 23), see AIGatherSettings.
HIVE_PRIORITY: dict[str, dict[str, int]] = {
    # "generic" is on red what it is on blue: every token we have no name for, here
    # Inferno and Flame Fuel (flames), Red Pulse, Mark Surge, Rage and the like, which
    # a red hive lives on (wiki, Ability Tokens, Dec 2026). At the 10 it has by itself
    # they came after every treat.
    "red": {"red boost": 100, "coconut": 90, "flame": 70, "bubble": 20, "generic": 60},
    # "generic" is every token the finder has no name for: on a blue hive mostly
    # Inflate Balloons, Summon Frog and Blue Pulse, which fill the balloons and
    # make bubbles. Boosters pick up every one of the first (bssmeta.org, Dec 2026).
    # Not above boosts and haste: some of them are no such thing. Those we can
    # tell to be Inflate Balloons (look_again) come before anything but links,
    # what flies, and Baby Love.
    "blue": {"inflate balloons": 130, "blue boost": 100, "coconut": 90, "bubble": 80, "flame": 20,
             "generic": 60},
    "white": {"focus": 98, "coconut": 90, "bubble": 40, "flame": 30},
    # A mixed hive has some of both, so all of the above count, none as much as at home.
    # Not "generic": at 50 it took fewer tokens, not more (37 a minute against 42, simulator).
    "mixed": {"red boost": 100, "blue boost": 100, "coconut": 90, "inflate balloons": 90,
              "bubble": 50, "flame": 50},
}


def priorities_for(ai) -> dict[str, int]:
    """``ai.token_priority``, raised for the hive colour if ``color_priorities``."""
    out = dict(ai.token_priority)
    if getattr(ai, "color_priorities", False):
        out.update(HIVE_PRIORITY.get(ai.hive_color, {}))
    return out


@dataclass
class Target:
    token: Token
    dx: float   # studs to walk, camera-relative
    dz: float
    score: float


def pick_target(tokens: list[Token], frame_size: tuple[int, int],
                priorities: dict[str, int], studs_per_pixel: float,
                position: tuple[float, float], bounds: tuple[float, float],
                anchor: tuple[float, float] = (0.5, 0.55),
                min_studs: float = 1.5, max_studs: float = float("inf"),
                min_priority: int = 0, view_turn: int = 0) -> Target | None:
    """Choose the best token to walk to, or None if nothing is worth it.

    The player stands at ``anchor`` (window fractions) in a top-down view.
    Screen up is forward (+z) and screen right is +x. ``position`` is the
    player's dead-reckoned offset from the field center and ``bounds`` the
    field half-size; tokens outside the field are ignored.

    ``view_turn`` is how many 45-degree steps the camera is turned (clockwise
    positive) from the view the position is kept in; the returned offset is
    in that view, so the caller can turn back before walking.
    """
    w, h = frame_size
    px, py = anchor[0] * w, anchor[1] * h
    a = math.radians(45 * view_turn)
    ca, sa = math.cos(a), math.sin(a)
    best: Target | None = None
    for t in tokens:
        vx = (t.x - px) * studs_per_pixel
        vz = (py - t.y) * studs_per_pixel
        # A clockwise camera turn points "screen right" at (cos, -sin) and
        # "screen up" at (sin, cos) of the unturned view.
        dx, dz = vx * ca + vz * sa, -vx * sa + vz * ca
        dist = math.hypot(dx, dz)
        if dist < min_studs or dist > max_studs:
            continue
        nx, nz = position[0] + dx, position[1] + dz
        if abs(nx) > bounds[0] or abs(nz) > bounds[1]:
            continue
        prio = priorities.get(t.kind, priorities.get("generic", 10))
        if prio < min_priority:
            continue
        score = prio * t.confidence / (1.0 + dist / 8.0)
        if best is None or score > best.score:
            best = Target(t, dx, dz, score)
    return best
