"""Teaching the macro from its own runs.

Two things are learned here:

* **Tokens (boosting).** :mod:`.recorder` saves screenshots while the macro
  gathers, :mod:`.labeler` is a small window to box the tokens in them, and
  :mod:`.train` turns the boxes into a YOLO token model (ONNX) that AI
  gather loads through ``ai.model_path``. With it the AI sees boost, focus,
  haste and precision tokens, not only honey and treats.
* **Gathering.** :mod:`.triplog` writes one line per gather trip (field,
  pattern, size, how fast the bag filled, tokens taken) and :mod:`.tuner`
  reads them back to pick, per field, the pattern size that fills the bag
  fastest, while still trying the others now and then.
"""

from __future__ import annotations

from ..config import DATA_DIR

TRAIN_DIR = DATA_DIR / "training"
FRAME_DIR = TRAIN_DIR / "frames"
LABEL_DIR = TRAIN_DIR / "labels"
TRIP_LOG = TRAIN_DIR / "trips.jsonl"
MODEL_DIR = DATA_DIR / "models"
MODEL_PATH = MODEL_DIR / "tokens.onnx"

# Token classes the model learns, in label order. Names match
# ``ai.token_priority``; "other" is any token not worth naming (ability
# tokens like rage or pulse), which the AI scores as "generic".
CLASSES = [
    "blue boost", "red boost", "focus", "haste", "precise mark", "bear morph",
    "inspire", "baby love", "token link", "melody", "bomb", "honey", "treat", "other",
    # Added after watching pro boost footage (data/pro_footage/report.md).
    # Append only: label files store the index.
    "target practice", "coconut", "bubble", "flame",
]
