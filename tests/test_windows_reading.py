"""What Windows' own text reader makes of real pictures. Only on Windows, in ``package``."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from bssmacro import questdata
from bssmacro.config import Config
from bssmacro.core import ocr, pinned
from bssmacro.tasks.quests import LogReader

pytestmark = pytest.mark.skipif(not ocr.available(), reason="needs Windows")
DATA = Path(__file__).parent / "data"


class Game:
    cfg = Config()

    @staticmethod
    def read_text(image, **_):
        text = ocr.read_text(image, timeout=60)
        print(image.shape, repr(text))
        return text


def box(name: str, x: int = 0) -> np.ndarray:
    crop = np.asarray(Image.open(DATA / f"{name}.png").convert("RGB"))[:, x:x + 270]
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[160:160 + crop.shape[0], :270] = crop
    return frame


@pytest.mark.parametrize("name,x,title,asks,so_far", [
    *(("pinned_quest", 270 * i, "pollen", ("collect", "blue"), "") for i in range(4)),
    ("pinned_quest_bugs", 0, "bombard", ("kill", "rhino beetle"), "4/10")])
def test_the_pinned_quest_is_read(name, x, title, asks, so_far):
    frame = box(name, x)
    (pin,) = pinned.find(frame)
    who, words = LogReader._read_pin(Game, frame, pin)
    assert who == ("bucko_bee", title)
    said = questdata.from_words(words[0])
    assert (said.do, said.what) == asks and questdata.so_far(words[0]).endswith(so_far)
