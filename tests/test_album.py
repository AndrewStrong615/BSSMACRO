"""The player's own pictures of the fields: only good ones, and never more than a few."""

import numpy as np
import pytest

from bssmacro import album
from bssmacro.album import EVERY, MOST, Album, cut, score, shots
from bssmacro.config import Config
from bssmacro.constants import FIELDS
from bssmacro.tasks.gather import GatherTask, GatherTrip, LeaveField

from .conftest import blank_frame, draw_backpack

cv2 = pytest.importorskip("cv2")


def field_frame(cover: float = 1.0, light: float = 1.0, w: int = 1280, h: int = 764) -> np.ndarray:
    """Flowers on grass over a share of the view, and a wall over the rest."""
    frame = np.full((h, w, 3), (60, 140, 60), np.uint8)
    for y in range(0, h, 24):
        for x in range(0, w, 24):
            frame[y:y + 12, x:x + 12] = (235, 200, 180)
    frame[:, int(w * cover):] = (70, 90, 160)
    return (frame * light).astype(np.uint8)


@pytest.fixture
def taken(tmp_path):
    clock = iter(range(1, 1000))
    return Album(tmp_path / "shots", clock=lambda: next(clock))


def trip(taken, frame, field="pine tree"):
    taken.offer(frame, field, 0.0)
    return taken.keep()


def test_the_cut_leaves_out_the_bars_whatever_the_window_is():
    for w, h in (2560, 1529), (1920, 1017), (1366, 705), (3440, 1377), (1280, 1000):
        frame = np.zeros((h, w, 3), np.uint8)
        frame[:round(.1 * h)] = frame[-round(.16 * h):] = 255       # honey and pollen, the hotbar
        frame[:, :round(.22 * h)] = 255                             # the quests
        pic = cut(frame)
        assert pic.max() == 0 and abs(pic.shape[1] / pic.shape[0] - 16 / 9) < .02
    assert cut(np.zeros((600, 400, 3), np.uint8)) is None


def test_only_a_good_picture_is_kept(taken):
    assert score(cut(field_frame())) > .9 > score(cut(field_frame(.6)))
    for bad in field_frame(.3), field_frame(light=.25), blank_frame(1280, 764), blank_frame(1280, 764, 255):
        assert trip(taken, bad) is None
    assert not taken.folder.exists()
    kept = trip(taken, field_frame())
    assert cv2.imread(str(kept)).shape == (720, 1280, 3)
    assert [f.name for f in taken.folder.iterdir()] == [kept.name]


def test_a_trip_keeps_its_best_look(taken):
    for i, cover in enumerate((.6, .9, .7)):
        taken.offer(field_frame(cover), "rose", i * EVERY)
    best = round(score(cut(field_frame(.9))) * 1000)
    assert taken.keep().name.startswith(f"rose_{best:04d}_")
    assert taken.keep() is None                     # nothing left from that trip
    taken.offer(field_frame(.6), "rose", 100.0)
    taken.offer(field_frame(), "rose", 101.0)       # too soon to look again
    assert "_1000_" not in taken.keep().name


def test_a_field_never_has_more_than_the_best_few(taken):
    covers = [.6, .62, .65, .7, .75, .8, .85, .9, .61, .95]
    for cover in covers:
        trip(taken, field_frame(cover))
    trip(taken, field_frame(.6), "pineapple")
    there = shots("pine tree", taken.folder)
    assert len(there) == MOST and len(list(taken.folder.iterdir())) == MOST + 1
    want = sorted(round(score(cut(field_frame(c))) * 1000) for c in covers)[-MOST:]
    assert sorted(album._score_of(f) for f in there) == want
    assert [f.stem.split("_")[-1] for f in there] == sorted(
        (f.stem.split("_")[-1] for f in there), key=int)


def test_no_field_has_the_pictures_of_another(taken):
    for field in FIELDS:
        trip(taken, field_frame(), field)
    assert [len(shots(field, taken.folder)) for field in FIELDS] == [1] * len(FIELDS)


def test_a_full_disk_doesnt_stop_the_macro(taken, monkeypatch):
    def full(*_):
        raise OSError("No space left on device")

    monkeypatch.setattr("pathlib.Path.write_bytes", full)
    assert trip(taken, field_frame()) is None


@pytest.mark.parametrize("on, honey, kept", [(True, True, 1), (False, True, 0), (True, False, 0)])
def test_a_trip_takes_them_only_while_honey_comes_in(make_game, clock, taken, monkeypatch, on, honey, kept):
    """Beside the field, or lost, there's none."""
    monkeypatch.setattr("bssmacro.core.vision.honey_coming_in", lambda *_a, **_k: honey)
    cfg = Config()
    cfg.capture.own_pictures = on
    game = make_game(cfg, lambda: draw_backpack(field_frame(), 20))
    game.album = taken
    slot = cfg.gather.fields[0]
    visit = GatherTrip(game, slot)
    clock.sleep(5)
    visit.check()
    taken.keep()
    assert len(shots(slot.name, taken.folder)) == kept


def test_the_end_of_a_trip_saves_its_picture(make_game, taken, monkeypatch):
    game = make_game(Config(), lambda: draw_backpack(field_frame(), 20))
    game.album = taken

    def gather(self, game, slot, visit):
        taken.offer(field_frame(), slot.name, 0.0)
        raise LeaveField("time limit")

    monkeypatch.setattr(GatherTask, "_ai_gather", gather)
    monkeypatch.setattr(type(game), "go_to_field", lambda *_a, **_k: True)
    task = GatherTask()
    task.run(game)
    assert len(list(taken.folder.iterdir())) == 1
