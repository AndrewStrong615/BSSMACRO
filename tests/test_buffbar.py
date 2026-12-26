"""Which buffs are on, read from real pictures of the buff bar."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from bssmacro.core import buffbar

# What each row of haste_bars.png shows, for those cut straight off the screen (the
# others were saved as JPEG, which changes the colours the tiles are known by).
BARS = {
    2: {"haste": 1, "bear morph": 1, "focus": 1, "wealth clock": 5, "baby love": 1,
        "red boost": 3, "melody": 1, "balloon blessing": 12},
    4: {"haste": 3, "bear morph": 1, "focus": 1, "wealth clock": 5, "baby love": 1,
        "red boost": 10, "balloon blessing": 10},
    5: {"haste": 3, "focus": 10, "wealth clock": 5, "red boost": 8, "melody": 1,
        "balloon blessing": 10},
    6: {"haste": 2, "focus": 3, "wealth clock": 5, "melody": 1},
    7: {"haste": 3, "bear morph": 1, "wealth clock": 5, "baby love": 1, "pollen mark": 3,
        "red boost": 10, "balloon blessing": 10},
    8: {"haste": 2, "focus": 3, "wealth clock": 5, "red boost": 2, "melody": 1},
    10: {"haste": 3, "bear morph": 1, "focus": 1, "wealth clock": 5, "baby love": 1,
         "red boost": 10, "melody": 1, "balloon blessing": 10},
}


@pytest.mark.parametrize("row", BARS)
def test_reads_a_real_buff_bar(row):
    bars = np.asarray(Image.open(Path(__file__).parent / "data/haste_bars.png").convert("RGB"))
    frame = np.zeros((1529, 2560, 3), np.uint8)
    frame[50:102, :640] = bars[row * 52:(row + 1) * 52]
    assert buffbar.read(frame) == BARS[row]


def test_bubble_bloat_drains_from_six_to_one():
    def bloat(rows):
        frame = np.full((1529, 2560, 3), 90, np.uint8)
        frame[96 - rows:96, 76:114] = (0x48, 0x80, 0xCC)
        return buffbar.read(frame).get("bubble bloat")

    assert bloat(38) == 6.0 and bloat(19) == 3.5


def test_no_buffs_on_a_plain_or_tiny_picture():
    assert buffbar.read(np.full((1529, 2560, 3), 120, np.uint8)) == {}
    assert buffbar.read(np.full((40, 60, 3), 120, np.uint8)) == {}
