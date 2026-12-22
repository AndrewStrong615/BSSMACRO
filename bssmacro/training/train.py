"""Train the token model with Ultralytics YOLO and export it for the macro.

Ultralytics (and PyTorch under it) is only needed to train, not to run the
macro: the macro loads the exported ONNX file with OpenCV. Install it once
with ``python -m pip install ultralytics``. Training runs on the CPU if
there is no NVIDIA GPU; a few hundred frames take roughly an hour there.
"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

from . import CLASSES, MODEL_PATH, TRAIN_DIR
from . import dataset as ds

log = logging.getLogger(__name__)

MIN_FRAMES = 40


# What the exported model looks at: a 16:9.6 window shrunk to 1280 px wide.
EXPORT_SIZE = (768, 1280)       # height, width


def write_sidecars(model_path: Path, imgsz) -> None:
    """Class names and input size next to the model, for OnnxTokenDetector."""
    model_path = Path(model_path)
    model_path.with_suffix(".txt").write_text("\n".join(CLASSES) + "\n")
    model_path.with_suffix(".json").write_text(json.dumps({"classes": CLASSES, "imgsz": imgsz}))


def train(epochs: int = 80, imgsz: int = 960, base: str = "yolov8n.pt",
          device: str = "", out: Path = MODEL_PATH, force: bool = False,
          synthetic: bool = False, workers: int | None = None, batch: int | None = None,
          val_fraction: float = 0.15) -> Path:
    try:
        from ultralytics import YOLO
    except ImportError:
        raise RuntimeError("Training needs Ultralytics: run  python -m pip install ultralytics  "
                           "and try again.") from None
    from . import synth
    extra = ((synth.SYNTH_FRAMES, synth.SYNTH_LABELS),) if synthetic else ()
    n = len(ds.labelled()) + sum(len(ds.labelled(f, l)) for f, l in extra)
    if n < MIN_FRAMES and not force:
        raise RuntimeError(f"Only {n} labelled frames; label at least {MIN_FRAMES} first "
                           "(or pass --force, or make synthetic ones with synth-tokens).")
    data = ds.build(val_fraction=val_fraction, extra=extra)
    log.info("Training on %d labelled frames (%s)", n, data)
    model = YOLO(base)
    kwargs = dict(data=str(data), epochs=epochs, imgsz=imgsz, project=str(TRAIN_DIR / "runs"),
                  name="tokens", exist_ok=True, patience=25, plots=False,
                  # Tokens spin and the camera turns, but the screen is never
                  # upside down and colours carry the meaning: keep hue fixed.
                  fliplr=0.5, flipud=0.0, degrees=0.0, hsv_h=0.0, hsv_s=0.3, hsv_v=0.3)
    if device:
        kwargs["device"] = device
    # Fewer loader workers keep the PC usable (e.g. the game) while training.
    if workers is not None:
        kwargs["workers"] = workers
    if batch is not None:
        kwargs["batch"] = batch
    result = model.train(**kwargs)
    best = Path(getattr(result, "save_dir", TRAIN_DIR / "runs" / "tokens")) / "weights" / "best.pt"
    if not best.exists():
        best = TRAIN_DIR / "runs" / "tokens" / "weights" / "best.pt"
    onnx = Path(YOLO(str(best)).export(format="onnx", imgsz=imgsz, opset=12,
                                       simplify=False, dynamic=False))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(onnx, out)
    write_sidecars(out, imgsz)
    log.info("Token model saved to %s", out)
    return out


def train_crops(epochs: int = 100, base: str = "yolov8s.pt", device: str = "",
                out: Path = MODEL_PATH, count: int = 3000, batch: int = 16,
                workers: int = 4) -> Path:
    """Train on full-detail crops (:mod:`.crops`) and export for whole frames."""
    try:
        from ultralytics import YOLO
    except ImportError:
        raise RuntimeError("Training needs Ultralytics: run  python -m pip install ultralytics  "
                           "and try again.") from None
    from . import crops
    data = crops.build(TRAIN_DIR / "crops", count=count)
    kwargs = dict(data=str(data), epochs=epochs, imgsz=crops.CROP, batch=batch, workers=workers,
                  project=str(TRAIN_DIR / "runs"), name="crops", exist_ok=True, patience=30,
                  plots=False, mosaic=0.5, close_mosaic=10, scale=0.35, fliplr=0.5,
                  flipud=0.0, degrees=0.0, hsv_h=0.0, hsv_s=0.3, hsv_v=0.4)
    if device:
        kwargs["device"] = device
    model = YOLO(base)
    model.train(**kwargs)
    best = Path(model.trainer.save_dir) / "weights" / "best.pt"
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    onnx = Path(YOLO(str(best)).export(format="onnx", imgsz=list(EXPORT_SIZE), opset=12,
                                       simplify=False, dynamic=False))
    shutil.copy2(onnx, out)
    shutil.copy2(best, out.with_suffix(".pt"))
    write_sidecars(out, list(EXPORT_SIZE))
    log.info("Token model saved to %s", out)
    return out
