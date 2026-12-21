"""Token boxes in YOLO format, and the train/val split the trainer reads.

A label file sits in ``data/training/labels`` with the frame's name and a
``.txt`` suffix; each line is ``class cx cy w h`` with the box's centre and
size as fractions of the picture. An empty file means "looked at, no
tokens", which is useful too: it teaches the model what isn't a token.
"""

from __future__ import annotations

import random
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import CLASSES, FRAME_DIR, LABEL_DIR, TRAIN_DIR


@dataclass
class Box:
    cls: int
    x0: float       # pixels
    y0: float
    x1: float
    y1: float

    @property
    def name(self) -> str:
        return CLASSES[self.cls] if 0 <= self.cls < len(CLASSES) else "other"

    def to_yolo(self, w: int, h: int) -> str:
        x0, x1 = sorted((max(0.0, self.x0), min(float(w), self.x1)))
        y0, y1 = sorted((max(0.0, self.y0), min(float(h), self.y1)))
        return (f"{self.cls} {(x0 + x1) / 2 / w:.6f} {(y0 + y1) / 2 / h:.6f} "
                f"{(x1 - x0) / w:.6f} {(y1 - y0) / h:.6f}")

    @classmethod
    def from_yolo(cls, line: str, w: int, h: int) -> "Box | None":
        parts = line.split()
        if len(parts) != 5:
            return None
        try:
            c = int(parts[0])
            cx, cy, bw, bh = (float(p) for p in parts[1:])
        except ValueError:
            return None
        return cls(c, (cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h)


def class_index(kind: str) -> int:
    kind = kind.lower().strip()
    return CLASSES.index(kind) if kind in CLASSES else CLASSES.index("other")


def label_path(frame: Path, label_dir: Path = LABEL_DIR) -> Path:
    return Path(label_dir) / (Path(frame).stem + ".txt")


def read_labels(frame: Path, size: tuple[int, int], label_dir: Path = LABEL_DIR) -> list[Box] | None:
    """Boxes for ``frame`` (``size`` = width, height), or None if not labelled yet."""
    path = label_path(frame, label_dir)
    if not path.exists():
        return None
    w, h = size
    boxes = [Box.from_yolo(line, w, h) for line in path.read_text().splitlines()]
    return [b for b in boxes if b is not None]


def write_labels(frame: Path, boxes: list[Box], size: tuple[int, int],
                 label_dir: Path = LABEL_DIR) -> Path:
    path = label_path(frame, label_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = size
    good = [b for b in boxes if abs(b.x1 - b.x0) >= 3 and abs(b.y1 - b.y0) >= 3]
    path.write_text("".join(b.to_yolo(w, h) + "\n" for b in good))
    return path


def suggest(frame_rgb, detector) -> list[Box]:
    """Boxes a detector (the coin finder, or an earlier model) proposes."""
    out = []
    for t in detector.detect(frame_rgb):
        r = max(4, t.radius)
        out.append(Box(class_index(t.kind), t.x - r, t.y - r, t.x + r, t.y + r))
    return out


def frames(frame_dir: Path = FRAME_DIR) -> list[Path]:
    return sorted(Path(frame_dir).glob("*.jpg")) if Path(frame_dir).exists() else []


def labelled(frame_dir: Path = FRAME_DIR, label_dir: Path = LABEL_DIR) -> list[Path]:
    return [f for f in frames(frame_dir) if label_path(f, label_dir).exists()]


def counts(frame_dir: Path = FRAME_DIR, label_dir: Path = LABEL_DIR) -> dict[str, int]:
    """Boxes per class over every labelled frame."""
    out = {c: 0 for c in CLASSES}
    for f in labelled(frame_dir, label_dir):
        for line in label_path(f, label_dir).read_text().splitlines():
            parts = line.split()
            if parts and parts[0].isdigit() and int(parts[0]) < len(CLASSES):
                out[CLASSES[int(parts[0])]] += 1
    return out


def build(out_dir: Path = TRAIN_DIR / "dataset", val_fraction: float = 0.15, seed: int = 0,
          frame_dir: Path = FRAME_DIR, label_dir: Path = LABEL_DIR,
          extra: tuple[tuple[Path, Path], ...] = ()) -> Path:
    """Copy labelled frames into YOLO's folder layout; returns data.yaml.

    Frames from the same minute look alike, so the split keeps each run of
    frames (same field, within 60 s) together; otherwise validation would
    score pictures the model has nearly seen already.

    ``extra`` are more (frame folder, label folder) pairs, such as the
    synthetic frames. When there are real labelled frames, extras only go
    to training, so the score printed is on real frames.
    """
    out_dir = Path(out_dir)
    real = labelled(frame_dir, label_dir)
    more = [(f, ld) for fd, ld in extra for f in labelled(fd, ld)]
    lab = {f: label_dir for f in real}
    lab.update({f: ld for f, ld in more})
    items = real or [f for f, _ in more]
    if not items:
        raise ValueError("No labelled frames yet. Label some with `python -m bssmacro label`.")
    groups: dict[str, list[Path]] = {}
    for f in items:
        fld, _, stamp = f.stem.rpartition("_")
        key = f"{fld}_{int(stamp) // 60000 if stamp.isdigit() else stamp}"
        groups.setdefault(key, []).append(f)
    keys = sorted(groups)
    random.Random(seed).shuffle(keys)
    n_val = max(1, round(len(keys) * val_fraction)) if len(keys) > 1 else 0
    split = {k: ("val" if i < n_val else "train") for i, k in enumerate(keys)}
    if out_dir.exists():
        shutil.rmtree(out_dir)
    for part in ("train", "val"):
        (out_dir / "images" / part).mkdir(parents=True)
        (out_dir / "labels" / part).mkdir(parents=True)
    for key, files in groups.items():
        part = split[key]
        for f in files:
            shutil.copy2(f, out_dir / "images" / part / f.name)
            shutil.copy2(label_path(f, lab[f]), out_dir / "labels" / part / (f.stem + ".txt"))
    if real:
        for f, ld in more:
            shutil.copy2(f, out_dir / "images" / "train" / f.name)
            shutil.copy2(label_path(f, ld), out_dir / "labels" / "train" / (f.stem + ".txt"))
    if n_val == 0:  # one group only: validate on the training pictures
        for f in (out_dir / "images" / "train").iterdir():
            shutil.copy2(f, out_dir / "images" / "val" / f.name)
        for f in (out_dir / "labels" / "train").iterdir():
            shutil.copy2(f, out_dir / "labels" / "val" / f.name)
    names = "\n".join(f"  {i}: {c}" for i, c in enumerate(CLASSES))
    data = out_dir / "data.yaml"
    data.write_text(f"path: {out_dir.resolve().as_posix()}\ntrain: images/train\n"
                    f"val: images/val\nnames:\n{names}\n")
    return data
