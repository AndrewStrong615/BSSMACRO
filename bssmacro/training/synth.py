"""Make labelled training pictures by placing token icons on field screenshots.

Boxing tokens by hand is slow, and the tokens that matter most for boosting
(boosts, marks, focus) are rare in any one player's frames. So, like the
"cut and paste" trick used to train detectors with little data, we paste
clean token icons (from the Bee Swarm wiki, one folder per class under
``data/training/icons/<class name>/``) onto real gather screenshots, the way
a spinning token looks in game: squashed sideways by the spin, a little flat
from the camera tilt, scaled to token size, with lighting and blur jitter.
Every pasted icon's box is known, so the labels come for free.

A model trained only on pasted icons misses some real tokens, so train on
these plus a few real labelled frames (``bssmacro label``); the labeller's
suggestions from the first model make those quick.
"""

from __future__ import annotations

import logging
import random
from pathlib import Path

import numpy as np

from ..core.vision import cv2
from . import CLASSES, TRAIN_DIR

log = logging.getLogger(__name__)

ICON_DIR = TRAIN_DIR / "icons"
SYNTH_FRAMES = TRAIN_DIR / "synth" / "frames"
SYNTH_LABELS = TRAIN_DIR / "synth" / "labels"
OUT_WIDTH = 1280
# Token diameter as a share of the frame width. Hand-labelled tokens in 60
# gather frames ran from 25 px (far corner) to 150 px of a 2560 px window.
SIZE = (0.011, 0.058)
# Marks lie flat on the field instead of spinning: a precise mark (Target
# Practice) is an orange ring of four arcs, about 0.04-0.075 of the frame
# width across and squashed by the camera tilt.
FLAT = {"precise mark"}
FLAT_SIZE = (0.035, 0.075)


def ring_icon(size: int = 128, color: tuple[int, int, int] = (245, 168, 60),
              gap_deg: float = 22.0, thick: float = 0.2) -> np.ndarray:
    """An RGBA ring of four arcs, the way a precise mark looks on the ground."""
    img = np.zeros((size, size, 4), np.uint8)
    c, r = size // 2, size // 2 - 2
    t = max(2, int(r * thick))
    for start in (0, 90, 180, 270):
        cv2.ellipse(img, (c, c), (r - t // 2, r - t // 2), 0, start + gap_deg / 2,
                    start + 90 - gap_deg / 2, (*color, 255), t, cv2.LINE_AA)
    return img


def load_icons(icon_dir: Path = ICON_DIR) -> dict[int, list[np.ndarray]]:
    """RGBA icons by class index; images without alpha get a round mask."""
    out: dict[int, list[np.ndarray]] = {}
    if cv2 is None or not Path(icon_dir).exists():
        return out
    for folder in sorted(p for p in Path(icon_dir).iterdir() if p.is_dir()):
        name = folder.name.replace("_", " ").lower()
        if name not in CLASSES:
            log.warning("Icon folder %s isn't a token class; skipped", folder.name)
            continue
        for f in sorted(folder.iterdir()):
            if f.suffix.lower() not in (".png", ".webp", ".jpg", ".jpeg"):
                continue
            img = cv2.imread(str(f), cv2.IMREAD_UNCHANGED)
            if img is None:
                continue
            out.setdefault(CLASSES.index(name), []).append(_rgba(img))
    if (Path(icon_dir) / "precise mark").is_dir():
        # Precise marks are drawn, not downloaded: the wiki only has the bee's
        # icon. An empty "precise mark" folder asks for the drawn rings.
        out[CLASSES.index("precise mark")] = [
            ring_icon(color=col, gap_deg=gap) for col in ((245, 168, 60), (235, 140, 40))
            for gap in (18.0, 30.0)]
    return out


def _rgba(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
    elif img.shape[2] == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
        h, w = img.shape[:2]
        mask = np.zeros((h, w), np.uint8)
        cv2.circle(mask, (w // 2, h // 2), min(w, h) // 2, 255, -1)
        img[..., 3] = mask
    img = cv2.cvtColor(img, cv2.COLOR_BGRA2RGBA)
    # Crop to the visible part so boxes fit the token.
    ys, xs = np.nonzero(img[..., 3] > 20)
    if len(xs):
        img = img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return img


def _rim_colour(icon: np.ndarray) -> np.ndarray:
    """A token's side has the colour of its face's edge (gold, cyan, white...)."""
    h, w = icon.shape[:2]
    yy, xx = np.ogrid[:h, :w]
    r = np.hypot((yy - h / 2) / (h / 2), (xx - w / 2) / (w / 2))
    edge = icon[(r > 0.85) & (r < 0.97) & (icon[..., 3] > 200)][:, :3]
    return np.median(edge, axis=0) if len(edge) else np.array([200.0, 200.0, 200.0])


def spin(icon: np.ndarray, rng: random.Random, diameter: int, flat: bool = False) -> np.ndarray:
    """The icon as a token in the game: a thick coin, turned any way.

    Real tokens hover and tumble, so the face is squashed along a random
    direction and the side of the coin shows beside it. ``flat`` is for a
    mark on the ground: no side, only foreshortened by the camera (which looks
    anywhere from slanted to straight down).
    """
    if flat:
        w = max(3, int(diameter * rng.uniform(0.85, 1.0)))
        h = max(3, int(w * rng.uniform(0.45, 0.98)))
        out = cv2.resize(icon, (w, h), interpolation=cv2.INTER_AREA)
        rgb = out[..., :3].astype(np.float32) * rng.uniform(0.7, 1.2) + rng.uniform(-25, 25)
        out[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
        return out
    d = max(6, int(diameter))
    big = 2 * d                                  # room to turn in
    face = cv2.resize(icon, (d, d), interpolation=cv2.INTER_AREA)
    tilt = rng.uniform(0.12, 1.0)                # edge-on .. face-on
    lean, roll = rng.uniform(0, 360), rng.uniform(0, 360)
    turn = cv2.getRotationMatrix2D((d / 2, d / 2), roll, 1.0)
    squash = np.array([[1, 0, 0], [0, tilt, 0]], np.float64)
    out_turn = cv2.getRotationMatrix2D((0, 0), lean, 1.0)

    def full(m):
        return np.vstack([m, [0, 0, 1]])

    centre = np.array([[1, 0, -d / 2], [0, 1, -d / 2], [0, 0, 1]], np.float64)
    move = np.array([[1, 0, d], [0, 1, d], [0, 0, 1]], np.float64)
    m = (move @ full(out_turn) @ full(squash) @ centre @ full(turn))[:2]
    top = cv2.warpAffine(face, m, (big, big), flags=cv2.INTER_AREA)
    out = np.zeros((big, big, 4), np.uint8)
    # The side: the face's outline swept along the coin's axis.
    thick = 0.2 * d * (1 - tilt * tilt) ** 0.5
    a = np.deg2rad(lean)
    ax, ay = np.sin(a), np.cos(a)
    rim = np.clip(_rim_colour(icon) * rng.uniform(0.6, 1.05), 0, 255)
    steps = max(1, int(np.ceil(thick)))
    for i in range(1, steps + 1):
        shift = np.float32([[1, 0, ax * thick * i / steps], [0, 1, ay * thick * i / steps]])
        mask = cv2.warpAffine(top[..., 3], shift, (big, big))
        out[..., 3] = np.maximum(out[..., 3], mask)
    out[..., :3] = rim.astype(np.uint8)
    alpha = top[..., 3:4].astype(np.float32) / 255.0
    out[..., :3] = (out[..., :3] * (1 - alpha) + top[..., :3] * alpha).astype(np.uint8)
    out[..., 3] = np.maximum(out[..., 3], top[..., 3])
    ys, xs = np.nonzero(out[..., 3] > 40)
    out = out[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    rgb = out[..., :3].astype(np.float32) * rng.uniform(0.45, 1.15) + rng.uniform(-10, 20)
    out[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    if rng.random() < 0.3:
        k = rng.choice((3, 5)) if d > 30 else 3
        out = cv2.GaussianBlur(out, (k, k), 0)
    return out


def paste(frame: np.ndarray, icon: np.ndarray, x: int, y: int, alpha: float = 1.0) -> None:
    h, w = icon.shape[:2]
    a = icon[..., 3:4].astype(np.float32) / 255.0 * alpha
    region = frame[y:y + h, x:x + w].astype(np.float32)
    frame[y:y + h, x:x + w] = (region * (1 - a) + icon[..., :3] * a).astype(np.uint8)


def make_one(background: np.ndarray, icons: dict[int, list[np.ndarray]], rng: random.Random,
             max_tokens: int = 8, known=()) -> tuple[np.ndarray, list[tuple[int, int, int, int, int]]]:
    """One synthetic frame and its boxes (class, x0, y0, x1, y1).

    ``known`` are the boxes of real tokens already in ``background`` (in
    shares of its size: class, x0, y0, x1, y1). They're kept in the labels:
    an unlabelled token teaches the model to ignore tokens, which is why the
    first model (unlabelled backgrounds) saw only one in five.
    """
    h0, w0 = background.shape[:2]
    scale = OUT_WIDTH / w0
    frame = cv2.resize(background, (OUT_WIDTH, max(1, int(h0 * scale))), interpolation=cv2.INTER_AREA)
    H, W = frame.shape[:2]
    boxes: list[tuple[int, int, int, int, int]] = [
        (int(c), int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H)) for c, x0, y0, x1, y1 in known]
    if not icons or rng.random() < 0.08:       # some frames stay empty: negatives
        return frame, boxes
    classes = sorted(icons)
    for _ in range(rng.randint(1, max_tokens)):
        cls = rng.choice(classes)
        flat = CLASSES[cls] in FLAT
        d = int(W * rng.uniform(*(FLAT_SIZE if flat else SIZE)))
        tok = spin(rng.choice(icons[cls]), rng, d, flat=flat)
        th, tw = tok.shape[:2]
        # Tokens lie on the field: below the HUD and above the hotbar.
        y_lo, y_hi = int(H * 0.14), int(H * 0.88) - th
        x_lo, x_hi = int(W * 0.03), int(W * 0.97) - tw
        if y_hi <= y_lo or x_hi <= x_lo:
            continue
        for _try in range(10):
            x, y = rng.randint(x_lo, x_hi), rng.randint(y_lo, y_hi)
            if all(x + tw < b[1] or x > b[3] or y + th < b[2] or y > b[4] for b in boxes):
                break
        else:
            continue
        paste(frame, tok, x, y, rng.uniform(0.85, 1.0))
        boxes.append((cls, x, y, x + tw, y + th))
    return frame, boxes


def known_boxes(frame: Path, label_dir: Path | None) -> list[tuple[float, ...]]:
    """Labelled boxes of ``frame`` as (class, x0, y0, x1, y1), shares of its size."""
    path = None if label_dir is None else Path(label_dir) / f"{Path(frame).stem}.txt"
    if path is None or not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        c, cx, cy, w, h = (float(v) for v in line.split())
        out.append((c, cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
    return out


def generate(backgrounds: list[Path], count: int, seed: int = 0, icon_dir: Path = ICON_DIR,
             frame_dir: Path = SYNTH_FRAMES, label_dir: Path = SYNTH_LABELS,
             real_labels: Path | None = None) -> int:
    """Write ``count`` frames and YOLO labels; returns how many were written.

    With ``real_labels`` (a label folder), only backgrounds labelled there
    are used, and their real tokens stay labelled.
    """
    if cv2 is None:
        raise RuntimeError("OpenCV is needed to make synthetic frames")
    icons = load_icons(icon_dir)
    if not icons:
        raise RuntimeError(f"No token icons in {icon_dir}. Put PNGs in folders named after "
                           f"the classes, e.g. {Path(icon_dir) / 'blue boost'}")
    if not backgrounds:
        raise RuntimeError("No background screenshots given")
    if real_labels is not None:
        done = [b for b in backgrounds if (Path(real_labels) / f"{Path(b).stem}.txt").exists()]
        if done:
            backgrounds = done
        else:
            log.warning("No labelled backgrounds: tokens already in them will be taught as "
                        "'not a token'. Label some first (python -m bssmacro label).")
    rng = random.Random(seed)
    frame_dir, label_dir = Path(frame_dir), Path(label_dir)
    frame_dir.mkdir(parents=True, exist_ok=True)
    label_dir.mkdir(parents=True, exist_ok=True)
    written = 0
    for i in range(count):
        path = Path(rng.choice(backgrounds))
        bg = cv2.imread(str(path))
        if bg is None:
            continue
        frame, boxes = make_one(cv2.cvtColor(bg, cv2.COLOR_BGR2RGB), icons, rng,
                                known=known_boxes(path, real_labels))
        H, W = frame.shape[:2]
        name = f"synth_{seed}_{i:05d}"
        cv2.imwrite(str(frame_dir / f"{name}.jpg"), cv2.cvtColor(frame, cv2.COLOR_RGB2BGR),
                    [cv2.IMWRITE_JPEG_QUALITY, 90])
        (label_dir / f"{name}.txt").write_text("".join(
            f"{c} {(x0 + x1) / 2 / W:.6f} {(y0 + y1) / 2 / H:.6f} {(x1 - x0) / W:.6f} "
            f"{(y1 - y0) / H:.6f}\n" for c, x0, y0, x1, y1 in boxes))
        written += 1
    log.info("Wrote %d synthetic frames to %s (%d icon classes)", written, frame_dir, len(icons))
    return written


def find_backgrounds(*folders: Path) -> list[Path]:
    out: list[Path] = []
    for folder in folders:
        folder = Path(folder)
        if folder.exists():
            out += [p for p in folder.rglob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png")]
    return sorted(out)
