"""Where we are, from the flowers we see.

A field's flowers and tiles make a pattern that stays put while we walk. This
keeps a growing picture of that pattern, and finds each new look in it. Unlike
adding up steps from one look to the next, that doesn't drift: on recorded
trips it stayed within a stud or three of the saturator where that was in
sight, while adding up steps ended 10 to 20 studs out and walked us off clover
and stump (live, Dec 21).

Looks must be flattened first (``vision.flatten``).
"""

from __future__ import annotations

import math

import numpy as np

from . import vision

WIDTH = 320             # pixels across the small pictures that are compared
SIZE = 1120             # pixels across the mosaic, about 510 studs: a look shows 146 of them, and
                        # beside bamboo we land 150 from the far end. Too small a mosaic can't tell our place there


class GroundMosaic:
    MATCH = 0.16        # how alike a look and the mosaic must be, 0-1 (right ones: 0.3-0.8)
    CLEAR = 1.10        # and how much more than anywhere farther off
    KEEP = 0.93         # what's left of older looks after each new one
    TILE = 2.5          # studs round the best place that count as the same place

    def __init__(self) -> None:
        self.fit = 0.0              # how well the last look we searched for fitted, 1 = the same
        self.per_px = vision.view()["studs_per_pixel"] * 2560 / WIDTH
        self.clear()

    def clear(self) -> None:
        self.total = np.zeros((SIZE, SIZE, 3), np.float32)
        self.weight = np.zeros((SIZE, SIZE), np.float32)
        self.looks = 0

    def picture(self, flat: np.ndarray) -> tuple[np.ndarray, np.ndarray, int]:
        """The ground's colours with the light evened out, how much each pixel
        counts, and how many rows were cut off the top."""
        cv2 = vision.cv2
        h, w = flat.shape[:2]
        size = WIDTH, int(round(WIDTH * h / w))
        s = cv2.resize(flat[..., :3], size, interpolation=cv2.INTER_AREA).astype(np.float32)
        r, g, b = s[..., 0], s[..., 1], s[..., 2]
        light = s.mean(axis=2)
        # The black round what's in sight mustn't darken the ground beside it.
        there = (light > 4).astype(np.float32)

        def round_about(img, size):
            much = np.maximum(cv2.GaussianBlur(there, (0, 0), size), 0.05)
            return cv2.GaussianBlur(img * (there if img.ndim == 2 else there[..., None]),
                                    (0, 0), size) / (much if img.ndim == 2 else much[..., None])

        level = round_about(light, 8) + 12
        parts = np.stack([(r - g) / level, (b - g) / level, light / level], axis=2)
        parts = np.clip(parts - round_about(parts, 5), -0.5, 0.5)
        counts = cv2.erode(there, np.ones((9, 9)))
        us = vision.view()["player"]
        counts[int((us[1] - 0.07) * size[1]):int((us[1] + 0.09) * size[1]),
               int((us[0] - 0.035) * WIDTH):int((us[0] + 0.035) * WIDTH)] = 0
        y0, y1 = int(0.06 * size[1]), int(0.90 * size[1])
        return (parts * counts[..., None])[y0:y1], counts[y0:y1], y0 - size[1] // 2

    @staticmethod
    def alike(one, other) -> float:
        """How alike two looks are laid right over each other: near 1 when we
        haven't moved in between."""
        (a, seen_a, top_a), (b, seen_b, top_b) = one, other
        if a.shape != b.shape or top_a != top_b:
            return 0.0
        both = ((seen_a > 0) & (seen_b > 0))[..., None]
        a, b = a * both, b * both
        size = float((a * a).sum()) * float((b * b).sum())
        return float((a * b).sum()) / math.sqrt(size) if size > 0 else 0.0

    def _corner(self, at: tuple[float, float], top: int) -> tuple[int, int]:
        return (int(round(SIZE / 2 + at[0] / self.per_px)) - WIDTH // 2,
                int(round(SIZE / 2 - at[1] / self.per_px)) + top)

    def add(self, picture, at: tuple[float, float]) -> None:
        """Put a look taken standing ``at`` (studs right, up) into the mosaic."""
        parts, counts, top = picture
        x, y = self._corner(at, top)
        h, w = counts.shape
        if x < 0 or y < 0 or x + w > SIZE or y + h > SIZE:
            return
        total, weight = self.total[y:y + h, x:x + w], self.weight[y:y + h, x:x + w]
        seen = np.where(counts > 0, self.KEEP, 1.0)     # what's hidden now stays as it was
        total *= seen[..., None]
        weight *= seen
        total += parts
        weight += counts
        self.looks += 1

    def find(self, picture, guess: tuple[float, float],
             reach: float, zoom: float = 1.0) -> tuple[float, float] | None:
        """Where the look was taken, within ``reach`` studs of ``guess``, or
        None if the mosaic doesn't show it plainly. A look the camera was
        ``zoom`` times too close for shows less ground, which looks like more
        places, so in a wide search it must fit one more plainly."""
        if not self.looks:
            return None
        cv2 = vision.cv2
        parts, counts, top = picture
        h, w = counts.shape
        n = max(4, int(reach / self.per_px))
        x, y = self._corner(guess, top)
        x0, y0 = x - n, y - n
        if x0 < 0 or y0 < 0 or x0 + w + 2 * n > SIZE or y0 + h + 2 * n > SIZE:
            return None
        weight = self.weight[y0:y0 + h + 2 * n, x0:x0 + w + 2 * n]
        there = self.total[y0:y0 + h + 2 * n, x0:x0 + w + 2 * n] / np.maximum(weight, 0.3)[..., None]
        energy = (parts ** 2).sum(axis=2)
        same = cv2.matchTemplate(there, parts, cv2.TM_CCORR)
        ours = cv2.matchTemplate((weight > 0.3).astype(np.float32), energy, cv2.TM_CCORR)
        theirs = cv2.matchTemplate((there ** 2).sum(axis=2), counts, cv2.TM_CCORR)
        alike = same / np.sqrt(np.maximum(ours * theirs, 1e-3))
        alike[ours < 0.25 * float(energy.sum())] = 0        # too little of it in the mosaic yet
        # The tiles repeat every 4 studs, so on a field of mostly one colour
        # several places look nearly as good: lean to where we should be.
        gx = SIZE / 2 + guess[0] / self.per_px - WIDTH // 2 - x0
        gy = SIZE / 2 - guess[1] / self.per_px + top - y0
        far = np.hypot(np.arange(alike.shape[1])[None, :] - gx,
                       np.arange(alike.shape[0])[:, None] - gy) * self.per_px
        lean = alike * (1.0 - 0.25 * np.minimum(1.0, (far / 12.0) ** 2))
        i, j = np.unravel_index(int(lean.argmax()), lean.shape)
        best = float(lean[i, j])
        k = int(round(self.TILE / self.per_px))
        rest = lean.copy()
        rest[max(0, i - k):i + k + 1, max(0, j - k):j + k + 1] = 0
        clear = self.CLEAR
        if alike[i, j] < 0.6:
            clear += 0.15 * (zoom - 1.0) * min(1.0, max(0.0, reach - 8.0) / 20.0)
        self.fit = float(alike[i, j])
        if float(alike[i, j]) < self.MATCH or best < clear * float(rest.max()):
            return None

        def between(lo, mid, hi):
            bend = lo - 2 * mid + hi
            return 0.5 * (lo - hi) / bend if bend < 0 else 0.0

        di = dj = 0.0
        if 0 < i < alike.shape[0] - 1:
            di = between(alike[i - 1, j], alike[i, j], alike[i + 1, j])
        if 0 < j < alike.shape[1] - 1:
            dj = between(alike[i, j - 1], alike[i, j], alike[i, j + 1])
        px, py = x0 + j + dj + WIDTH // 2, y0 + i + di - top
        if math.hypot(di, dj) > 1.5:
            return None
        return float((px - SIZE / 2) * self.per_px), float((SIZE / 2 - py) * self.per_px)
