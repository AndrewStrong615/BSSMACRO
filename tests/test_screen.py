"""Screen grabbing from several threads goes through one mss handle."""

import sys
import threading
import types

import numpy as np
import pytest

from bssmacro.core.screen import Rect, Screen


class FakeMss:
    opened: list = []

    def __init__(self):
        self.thread = threading.get_ident()
        self.closed = False
        self.fail_next = False
        self.monitors = [{}, {"left": 0, "top": 0, "width": 8, "height": 4}]
        FakeMss.opened.append(self)

    def grab(self, box):
        assert threading.get_ident() == self.thread, "mss used off its own thread"
        if self.fail_next:
            self.fail_next = False
            raise OSError("screen grab failed")
        img = np.zeros((box["height"], box["width"], 4), np.uint8)
        img[..., 0], img[..., 1], img[..., 2] = 10, 20, 30     # B, G, R
        return img

    def close(self):
        self.closed = True


@pytest.mark.parametrize("name", ["mss.windows", "mss.windows.gdi"])
def test_the_screen_is_copied_as_natro_does(monkeypatch, fake_mss, name):
    windows = types.SimpleNamespace(CAPTUREBLT=0x40000000)
    monkeypatch.setitem(sys.modules, name, windows)
    screen = Screen(backend="mss")
    screen.grab(Rect(0, 0, 8, 4))
    assert windows.CAPTUREBLT == 0


@pytest.fixture
def fake_mss(monkeypatch):
    FakeMss.opened = []
    monkeypatch.setitem(sys.modules, "mss", types.SimpleNamespace(mss=FakeMss))
    return FakeMss


def test_grabs_from_many_threads_share_one_handle(fake_mss):
    screen = Screen(backend="mss")
    screen.rect = Rect(0, 0, 8, 4)
    out = []

    def look():
        for _ in range(20):
            out.append(screen.grab())

    threads = [threading.Thread(target=look) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(out) == 120 and len(fake_mss.opened) == 1
    assert out[0].shape == (4, 8, 3) and tuple(out[0][0, 0]) == (30, 20, 10)   # RGB


def test_a_failed_grab_reopens_the_handle(fake_mss):
    screen = Screen(backend="mss")
    screen.rect = Rect(0, 0, 8, 4)
    screen.grab()
    fake_mss.opened[0].fail_next = True
    with pytest.raises(OSError):
        screen.grab()
    assert fake_mss.opened[0].closed
    assert screen.grab().shape == (4, 8, 3)
    assert len(fake_mss.opened) == 2
