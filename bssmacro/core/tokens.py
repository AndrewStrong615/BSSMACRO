"""Token detection and target picking for AI gathering.

Two detectors are available:

* ``OnnxTokenDetector`` runs a YOLO-style ONNX model (the kind exported by
  Ultralytics, output shaped ``[1, 4 + classes, N]``) through OpenCV's DNN
  module. Put class names, one per line, in a ``.txt`` file next to the
  model. This is the accurate option if you train or obtain a model.
* ``CircleTokenDetector`` needs no model. Tokens are round, so it finds
  circles with a Hough transform and guesses the token type from its color.
  It is rougher, but works out of the box.

:func:`pick_target` then scores each token by priority and distance and
returns where to walk, already clamped to the field.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .vision import cv2, to_hsv

log = logging.getLogger(__name__)


@dataclass
class Token:
    x: int            # screen pixel, relative to the window
    y: int
    radius: int
    kind: str = "generic"
    confidence: float = 1.0


class TokenDetector:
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


class OnnxTokenDetector(TokenDetector):
    """YOLO-style ONNX model via OpenCV DNN (no extra dependencies)."""

    def __init__(self, model_path: str, input_size: int = 640,
                 conf_threshold: float = 0.35, nms_threshold: float = 0.45):
        if cv2 is None:
            raise RuntimeError("OpenCV is required for the ONNX token model")
        self.net = cv2.dnn.readNetFromONNX(model_path)
        names = Path(model_path).with_suffix(".txt")
        self.classes = names.read_text().split("\n") if names.exists() else []
        self.classes = [c.strip() for c in self.classes if c.strip()]
        self.input_size = input_size
        self.conf = conf_threshold
        self.nms = nms_threshold

    def detect(self, frame: np.ndarray) -> list[Token]:
        h, w = frame.shape[:2]
        blob = cv2.dnn.blobFromImage(frame, 1 / 255.0,
                                     (self.input_size, self.input_size), swapRB=False)
        self.net.setInput(blob)
        out = self.net.forward()
        preds = out[0].T if out.shape[1] < out.shape[2] else out[0]
        boxes, scores, ids = [], [], []
        sx, sy = w / self.input_size, h / self.input_size
        for row in preds:
            cls_scores = row[4:]
            cid = int(np.argmax(cls_scores))
            score = float(cls_scores[cid])
            if score < self.conf:
                continue
            cx, cy, bw, bh = row[:4]
            boxes.append([int((cx - bw / 2) * sx), int((cy - bh / 2) * sy),
                          int(bw * sx), int(bh * sy)])
            scores.append(score)
            ids.append(cid)
        keep = cv2.dnn.NMSBoxes(boxes, scores, self.conf, self.nms) if boxes else []
        tokens = []
        for i in np.array(keep).flatten():
            x, y, bw, bh = boxes[i]
            name = self.classes[ids[i]] if ids[i] < len(self.classes) else "generic"
            tokens.append(Token(x + bw // 2, y + bh // 2, max(bw, bh) // 2,
                                name.lower(), scores[i]))
        return tokens


def create_detector(model_path: str, hive_color: str) -> TokenDetector:
    if model_path:
        try:
            return OnnxTokenDetector(model_path)
        except Exception as exc:
            log.warning("Could not load token model %s (%s); using circle detector",
                        model_path, exc)
    return CircleTokenDetector(hive_color)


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
                min_priority: int = 0) -> Target | None:
    """Choose the best token to walk to, or None if nothing is worth it.

    The player stands at ``anchor`` (window fractions) in a top-down view.
    Screen up is forward (+z) and screen right is +x. ``position`` is the
    player's dead-reckoned offset from the field center and ``bounds`` the
    field half-size; tokens outside the field are ignored.
    """
    w, h = frame_size
    px, py = anchor[0] * w, anchor[1] * h
    best: Target | None = None
    for t in tokens:
        dx = (t.x - px) * studs_per_pixel
        dz = (py - t.y) * studs_per_pixel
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
