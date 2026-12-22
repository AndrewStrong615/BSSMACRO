"""Training pictures for the token model: full-detail crops of labelled frames.

A far token is 25 px wide in a 2560 px window. Shrinking whole frames to the
network's 640-960 px leaves 6-9 px of it, too little to learn from. So we
train on 640 px squares cut from frames at 1280 px wide, and run the exported
model on the whole 1280 px frame (the network doesn't mind a larger picture).

Each training crop comes from a labelled frame of ours with extra tokens
pasted on (:mod:`.synth`). Frames named in ``held_out.txt`` are kept out of
training; they're cut into tiles to choose the best epoch.
"""

from __future__ import annotations

import random
import shutil
from pathlib import Path

import numpy as np

from ..core.vision import cv2
from . import CLASSES, FRAME_DIR, LABEL_DIR, TRAIN_DIR
from . import dataset as ds
from . import synth

CROP = 640
FRAME_WIDTH = 1280      # every frame is shrunk to this first, like the exported model does
HELD_OUT = "held_out.txt"
MIN_SHARE = 0.35        # a token cut off more than this by the crop's edge isn't labelled


def held_out(folder: Path = TRAIN_DIR) -> set[str]:
    path = Path(folder) / HELD_OUT
    if not path.exists():
        return set()
    return {Path(line.strip()).stem for line in path.read_text().splitlines() if line.strip()}


def cut(frame: np.ndarray, boxes, x: int, y: int, size: int = CROP) -> tuple[np.ndarray, list[str]]:
    """The square at (x, y) and its YOLO label lines."""
    lines = []
    for c, x0, y0, x1, y1 in boxes:
        u0, v0 = max(0, x0 - x), max(0, y0 - y)
        u1, v1 = min(size, x1 - x), min(size, y1 - y)
        if u1 - u0 < 4 or v1 - v0 < 4:
            continue
        if (u1 - u0) * (v1 - v0) < MIN_SHARE * (x1 - x0) * (y1 - y0):
            continue
        lines.append(f"{int(c)} {(u0 + u1) / 2 / size:.6f} {(v0 + v1) / 2 / size:.6f} "
                     f"{(u1 - u0) / size:.6f} {(v1 - v0) / size:.6f}")
    return frame[y:y + size, x:x + size], lines


def random_crop(frame: np.ndarray, boxes, rng: random.Random, size: int = CROP):
    """A crop, usually one with a token somewhere in it, sometimes darkened (night)."""
    h, w = frame.shape[:2]
    if boxes and rng.random() < 0.8:
        _c, x0, y0, x1, y1 = rng.choice(boxes)
        x = int((x0 + x1) / 2 - rng.uniform(0.15, 0.85) * size)
        y = int((y0 + y1) / 2 - rng.uniform(0.15, 0.85) * size)
    else:
        x, y = rng.randint(0, max(0, w - size)), rng.randint(0, max(0, h - size))
    x, y = min(max(0, x), w - size), min(max(0, y), h - size)
    img, lines = cut(frame, boxes, x, y, size)
    if rng.random() < 0.3:
        img = (img.astype(np.float32) * rng.uniform(0.35, 0.9)).astype(np.uint8)
    return img, lines


def _write(out: Path, part: str, name: str, img: np.ndarray, lines: list[str]) -> None:
    cv2.imwrite(str(out / "images" / part / f"{name}.jpg"), cv2.cvtColor(img, cv2.COLOR_RGB2BGR),
                [cv2.IMWRITE_JPEG_QUALITY, 92])
    (out / "labels" / part / f"{name}.txt").write_text("".join(line + "\n" for line in lines))


def build(out: Path, count: int = 3000, seed: int = 0, frame_dir: Path = FRAME_DIR,
          label_dir: Path = LABEL_DIR, icon_dir: Path = synth.ICON_DIR,
          keep_out: set[str] | None = None, max_tokens: int = 22) -> Path:
    """Write ``count`` training crops and the held-out tiles; returns data.yaml."""
    if cv2 is None:
        raise RuntimeError("OpenCV is needed to make training crops")
    out = Path(out)
    keep_out = held_out(Path(label_dir).parent) if keep_out is None else keep_out
    frames = ds.labelled(frame_dir, label_dir)
    train = [f for f in frames if f.stem not in keep_out]
    if not train:
        raise ValueError("No labelled frames yet. Label some with `python -m bssmacro label`.")
    if out.exists():
        shutil.rmtree(out)
    for kind in ("images", "labels"):
        for part in ("train", "val"):
            (out / kind / part).mkdir(parents=True)
    icons = synth.load_icons(icon_dir)
    rng = random.Random(seed)

    def load(path: Path) -> np.ndarray:
        img = cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)
        h, w = img.shape[:2]
        if w != FRAME_WIDTH:
            img = cv2.resize(img, (FRAME_WIDTH, round(h * FRAME_WIDTH / w)),
                             interpolation=cv2.INTER_AREA)
        return img

    # One frame at a time, so each picture is only read once.
    for k, path in enumerate(train):
        img, known = load(path), synth.known_boxes(path, label_dir)
        for i in range(k, count, len(train)):
            extra = icons if rng.random() < 0.75 else {}
            frame, boxes = synth.make_one(img, extra, rng, max_tokens, known)
            _write(out, "train", f"{i:05d}", *random_crop(frame, boxes, rng))
    for path in [f for f in frames if f.stem in keep_out] or train[:10]:
        frame, boxes = synth.make_one(load(path), {}, rng, known=synth.known_boxes(path, label_dir))
        h, w = frame.shape[:2]
        for x in (0, w - CROP):
            for y in sorted({0, h - CROP}):
                _write(out, "val", f"{path.stem}_{x}_{y}", *cut(frame, boxes, x, y))
    names = "\n".join(f"  {i}: {c}" for i, c in enumerate(CLASSES))
    data = out / "data.yaml"
    data.write_text(f"path: {out.resolve().as_posix()}\ntrain: images/train\n"
                    f"val: images/val\nnames:\n{names}\n")
    return data
