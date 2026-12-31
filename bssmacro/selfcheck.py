"""Tries every part the macro is made of on this PC, without Roblox and without
pressing a key: ``python -m bssmacro selfcheck``. The setup is tested with it, because a
part that didn't get packed only shows when it's used."""

from __future__ import annotations

import sys
import time
from typing import Callable

import numpy as np

from . import __version__


def text_picture() -> np.ndarray:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (220, 40), "white")
    ImageDraw.Draw(img).text((12, 8), "Make Honey", fill="black", font_size=22)
    return np.asarray(img)


def settings() -> str:
    from .config import DATA_DIR, PRESET_DIR, Config

    problems = Config.load(PRESET_DIR / "default.yaml").validate()
    if problems:
        raise RuntimeError(problems[0])
    return str(DATA_DIR)


def paths() -> str:
    from .core.routes import RouteBook

    book = RouteBook()
    names = book.builtin_names()
    if not names or not all(book.get(n) for n in names):
        raise RuntimeError("the built-in paths are missing")
    return f"{len(names)} built in"


def pictures() -> str:
    from .core import blooms, vision
    from .core.pictures import PICTURE_DIR, load

    names = [p.stem for p in PICTURE_DIR.glob("*.png")]
    if not names or not blooms.SIGN.exists() or vision._load_template("tokens/honey_1") is None:
        raise RuntimeError("the pictures are missing")
    for name in names:
        load(name)
    return f"{len(names)} built in"


def token_finder() -> str:
    from .core.tokens import OnnxTokenDetector, create_detector

    finder = create_detector("", "blue")
    if not isinstance(finder, OnnxTokenDetector):
        raise RuntimeError("the token model doesn't load")
    if finder.session is None:
        raise RuntimeError("ONNX Runtime doesn't load, so tokens are found slowly")
    frame = np.zeros((720, 1280, 3), np.uint8)
    finder.detect(frame)
    start = time.monotonic()
    finder.detect(frame)
    took = time.monotonic() - start
    import onnxruntime

    return (f"{finder.session.get_providers()[0]}, {took:.2f} s a picture "
            f"(has {', '.join(onnxruntime.get_available_providers())})")


def screen() -> str:
    from .core.screen import Rect, Screen

    seen = Screen("Honeywise Macro selfcheck").grab(Rect(0, 0, 320, 200))
    if seen.shape != (200, 320, 3):
        raise RuntimeError(f"the picture is {seen.shape}")
    return "works"


def hotkeys() -> str:
    from .hotkeys import start_hotkeys

    listener = start_hotkeys("f1", "f2", "f3", *[lambda: None] * 3)
    if listener is None:
        raise RuntimeError("they can't be listened for")
    listener.stop()
    return "work"


def reading() -> str:
    from .core import ocr

    if not ocr.available():
        return "only on Windows"
    text = ocr.read_text(text_picture(), timeout=60)
    start = time.monotonic()        # the first one starts the reader, which then stays open
    again = ocr.read_text(text_picture(), timeout=60)
    took = time.monotonic() - start
    if again != text:
        raise RuntimeError(f'read "{text}", then "{again}"')
    # Windows without a language to read in: the macro carries on without the text.
    return f'read "{text}", again in {took:.2f} s' if text else "nothing read (Windows may lack its text reader)"


def window() -> str:
    from PySide6.QtWidgets import QApplication

    from .gui import theme

    app = QApplication.instance() or QApplication(sys.argv[:1])
    theme.apply("dark")
    if theme.window_icon().isNull():
        raise RuntimeError("it can't be drawn")
    return f"Qt on {app.platformName()}"


def discord() -> str:
    import websocket

    return f"websocket-client {websocket.__version__}"


def qr_code() -> str:
    import segno

    return f"{len(segno.make_qr('https://example.com/#K7QM4X2P').matrix)} wide"


PARTS: list[tuple[str, Callable[[], str]]] = [
    ("Settings", settings), ("Paths", paths), ("Pictures", pictures),
    ("Token finder", token_finder), ("Screen", screen), ("Hotkeys", hotkeys),
    ("Reading text", reading), ("Window", window), ("Discord", discord),
    ("QR code", qr_code),
]


def run(parts=PARTS) -> tuple[list[str], bool]:
    """A line per part, and whether all of them work."""
    lines, fine = [f"Honeywise Macro {__version__}"], True
    for name, part in parts:
        try:
            lines.append(f"ok    {name}: {part()}")
        except Exception as exc:  # noqa: BLE001 - say which part, and go on
            fine = False
            lines.append(f"FAIL  {name}: {exc}")
    return lines, fine
