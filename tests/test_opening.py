"""The window shows before what plays the game is loaded, which takes the longest."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from bssmacro import opening

pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
ROOT = Path(__file__).parent.parent

WINDOW = """
import sys
from pathlib import Path

class Slow:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in ("numpy", "cv2", "onnxruntime"):
            raise ImportError(f"{name} is loaded before the window shows")

sys.meta_path.insert(0, Slow())
from PySide6.QtWidgets import QApplication
import bssmacro.gui.app as gui
from bssmacro.config import Config

qt = QApplication([])
gui.start_hotkeys = lambda *a: None
new, used = Path(sys.argv[1]) / "new.yaml", Path(sys.argv[1]) / "used.yaml"
Config().save(used)
for preset in (new, used):
    app = gui.App(preset, later=True)
    app.window.show()
    qt.processEvents()
    assert app.engine is None and app.current == ("setup" if preset == new else "home")
    app.show("settings")
sys.meta_path.pop(0)
app.make_ready()
assert app.engine is not None and not app.engine.running
first = app.engine
app.make_ready()
assert app.engine is first
print("fine")
"""


def test_the_window_shows_without_what_plays_the_game(tmp_path):
    env = os.environ | {"QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(ROOT)}
    env.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)
    done = subprocess.run([sys.executable, "-c", WINDOW, str(tmp_path)], env=env, cwd=tmp_path,
                          capture_output=True, text=True, timeout=100)
    assert done.stdout.strip().endswith("fine"), done.stderr[-2000:]


def test_says_where_the_time_went(monkeypatch):
    monkeypatch.setattr(opening, "_marks", [("Python", 0.4), ("window", 2.0)])
    assert opening.in_words() == "2.00 s: Python 0.40, window 1.60"


def test_the_picture_is_there_in_the_size_it_says():
    from PIL import Image

    with Image.open(ROOT / "bssmacro/gui" / opening.PICTURE) as picture:
        assert picture.size == opening.SIZE and picture.format == "BMP"


def test_it_looks_for_the_same_sign_that_its_open():
    from bssmacro import installed

    assert opening.RUNNING == installed.MUTEX
