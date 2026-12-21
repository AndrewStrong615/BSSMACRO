"""Save gather screenshots to label for the token model."""

from __future__ import annotations

import logging
import time
from pathlib import Path

import numpy as np

from ..core.vision import cv2
from . import FRAME_DIR

log = logging.getLogger(__name__)


class FrameRecorder:
    """Writes a JPEG every ``every`` seconds while a trip calls :meth:`offer`.

    Frames are named ``<field>_<unix ms>.jpg`` so the labeller can show where
    each came from. Saving stops at ``max_frames`` files in the folder, so a
    forgotten setting can't fill the disk.
    """

    def __init__(self, every: float = 4.0, scale: float = 0.5, max_frames: int = 3000,
                 folder: Path = FRAME_DIR, clock=time.time):
        self.every = max(0.5, float(every))
        self.scale = min(1.0, max(0.1, float(scale)))
        self.max_frames = int(max_frames)
        self.folder = Path(folder)
        self.clock = clock
        self._last = float("-inf")
        self._count: int | None = None
        self.saved = 0

    def count(self) -> int:
        if self._count is None:
            self._count = len(list(self.folder.glob("*.jpg"))) if self.folder.exists() else 0
        return self._count

    def offer(self, frame: np.ndarray, field: str, now: float) -> Path | None:
        """Save ``frame`` (RGB) if it's time; returns the file written, if any."""
        if cv2 is None or now - self._last < self.every:
            return None
        if self.count() >= self.max_frames:
            if self.saved == 0 and self._last == float("-inf"):
                log.info("Training: %d screenshots saved already (max_frames); not saving more.",
                         self.count())
            self._last = now
            return None
        self._last = now
        img = frame
        if self.scale < 1.0:
            img = cv2.resize(frame, None, fx=self.scale, fy=self.scale,
                             interpolation=cv2.INTER_AREA)
        self.folder.mkdir(parents=True, exist_ok=True)
        name = f"{field.replace(' ', '-')}_{int(self.clock() * 1000)}.jpg"
        path = self.folder / name
        ok = cv2.imwrite(str(path), cv2.cvtColor(img, cv2.COLOR_RGB2BGR),
                         [cv2.IMWRITE_JPEG_QUALITY, 92])
        if not ok:
            log.warning("Training: could not write %s", path)
            return None
        self._count = self.count() + 1
        self.saved += 1
        return path
