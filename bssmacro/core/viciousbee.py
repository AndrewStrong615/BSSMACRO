"""Sees the Vicious Bee, also from below the ground, with Fuzzy Macro's detector.

The model is Fuzzy Macro's (YOLO11n; the file says AGPL-3.0). It isn't part of Honeywise Macro:
like Fuzzy Macro itself we fetch it from their page the first time it's needed, but only
if the player has switched that on.
"""

from __future__ import annotations

import hashlib
import logging
import urllib.request
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..config import DATA_DIR
from . import tokens
from .vision import cv2

log = logging.getLogger(__name__)

URL = ("https://raw.githubusercontent.com/Fuzzy-Team/fuzzymacroaimodels/"
       "5ddf79bd993463ecf11cd1a7d5135ce87de6c033/vicious_bee.onnx")
SHA256 = "3ce70fe10ad573ddcbbaf16c01750d8a338ad8edd69de191a376521655354c3f"
MODEL = DATA_DIR / "models" / "vicious_bee.onnx"
SIDE = 736          # px, the picture it was trained on, stretched to a square
SURE = 0.4          # Fuzzy Macro's


def fetch(path: Path, download: bool) -> None:
    """Download the model unless it's there. Raises OSError if we can't, or may not."""
    if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == SHA256:
        return
    if not download:
        raise OSError("downloading it is switched off")
    log.info("Fetching the Vicious Bee detector.")
    with urllib.request.urlopen(URL, timeout=60) as resp:
        data = resp.read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise OSError("the file isn't the one we know")
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_bytes(data)
    part.replace(path)


class Detector:
    def __init__(self, path: Path) -> None:
        self.session = tokens._open_session(str(path))
        self.net = cv2.dnn.readNetFromONNX(str(path)) if self.session is None else None
        self.score(np.zeros((SIDE, SIDE, 3), np.uint8))     # the first look is the slowest

    def score(self, frame: np.ndarray) -> float:
        """How sure it is, 0 to 1, that the bee shows somewhere."""
        blob = cv2.dnn.blobFromImage(cv2.resize(frame[..., :3], (SIDE, SIDE)), 1 / 255.0)
        if self.session is not None:
            out = self.session.run(None, {self.session.get_inputs()[0].name: blob})[0]
        else:
            self.net.setInput(blob)
            out = self.net.forward()
        return float(out[0][4:].max())      # rows: x, y, width, height, how sure


@lru_cache(maxsize=1)
def _load(path: Path, download: bool) -> Detector:
    fetch(path, download)
    return Detector(path)


def load(download: bool = False) -> Detector | None:
    """The detector, or None if it can't be had; the next hunt tries again."""
    try:
        return _load(MODEL, download)
    except Exception as exc:  # noqa: BLE001 - no internet, or a model this machine can't run
        log.warning("No Vicious Bee detector (%s).", exc)
        return None
