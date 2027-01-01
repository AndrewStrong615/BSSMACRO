"""The hourly reports: what goes into them, and that they last."""

import json
import time
from types import SimpleNamespace

import numpy as np
import pytest

import bssmacro.history as history
from bssmacro.history import History, HoneyTrack, Recorder
from tests.conftest import blank_frame, draw_backpack

START = time.mktime((2026, 12, 26, 14, 0, 0, 0, 0, -1))


@pytest.fixture
def run(tmp_path, make_game, monkeypatch):
    """A session whose clock and pictures the test sets."""
    clock = SimpleNamespace(t=START + 60)
    past = History(tmp_path / "history.json", clock=lambda: clock.t)
    game = make_game()
    engine = SimpleNamespace(game=game, control=SimpleNamespace(paused=False))
    rec = Recorder(engine, past)
    shown = SimpleNamespace(honey=None, buffs={})
    monkeypatch.setattr(history.honey, "honey_total", lambda frame: shown.honey)
    monkeypatch.setattr(history.buffbar, "read", lambda frame: shown.buffs)

    def play(task, seconds, honey=None, buffs=None):
        shown.honey, shown.buffs = honey, buffs or {}
        game.stats.current_task = task
        for _ in range(seconds):
            clock.t += 1
            game.newest = clock.t, np.zeros((100, 200, 3), np.uint8)
            rec.tick(1.0)

    return SimpleNamespace(play=play, rec=rec, past=past, game=game, engine=engine, clock=clock)


def test_honey_ignores_readings_that_cant_be_right():
    t = HoneyTrack()
    assert [t.look(n) for n in (100, 100, 100)] == [0, 0, 0] and t.have == 100
    assert t.look(105) == 5
    assert t.look(None) == 0
    assert t.look(1050) == 0            # a digit too many
    assert t.look(10) == 0              # one hidden
    assert t.look(110) == 5 and t.have == 110


def test_honey_spent_isnt_earned_and_a_long_gap_is():
    t = HoneyTrack()
    for n in (1000,) * 3:
        t.look(n)
    assert [t.look(n) for n in (600, 600, 603)] == [0, 0, 0] and t.have == 603
    assert sum(t.look(n) for n in (900, 901, 902)) == 299 and t.have == 902


def test_an_hour_knows_where_the_time_and_the_honey_went(run):
    run.play("Gathering in pine tree (AI smart)", 120, honey=1_000_000)
    run.game.stats.add("gather trips")
    run.game.stats.backpack = 80
    run.play("Travelling: pine_tree_to_hive", 30, honey=1_000_000)
    run.play("Converting honey", 60, honey=1_050_000)
    hour = run.past.dump()[-1]
    assert hour["t"] == START
    assert hour["secs"] == {"g": 120, "o": 30, "h": 60}
    assert hour["fields"] == {"Pine Tree": 120}
    assert hour["counts"] == {"gather trips": 1}
    assert sum(hour["honey"]) == run.rec.earned == 50_000
    assert hour["did"][:6] == "ogghh " or hour["did"][1:3] == "gg"
    assert hour["bag"][3] == 80


def test_the_backpack_is_followed_in_the_field(run):
    """Until Dec 31 only the hive's own looks counted: nothing on the tracker during a trip."""
    def see(frame):
        run.clock.t += history.LOOK_EVERY
        run.game.newest = run.clock.t, frame
        run.rec.tick(1.0)
        return run.game.stats.backpack

    run.game.stats.current_task = "Gathering in pine tree (AI smart)"
    assert run.game.stats.backpack is None
    assert see(draw_backpack(blank_frame(), 40)) == 40
    assert see(blank_frame(value=120)) == 40            # something covers it for a moment
    run.game.screen.grab = lambda *a, **k: blank_frame(value=120)
    assert run.game.backpack() is None and run.game.stats.backpack == 40
    assert see(draw_backpack(blank_frame(), 60)) == 60
    assert 40 in run.past.dump()[-1]["bag"]


def test_buffs_are_kept_as_a_level_a_minute(run):
    run.play("Gathering in pine tree", 58, buffs={"haste": 10})
    run.play("Gathering in pine tree", 60)
    run.play("Gathering in pine tree", 60, buffs={"haste": 4, "melody": 1, "bubble bloat": 3})
    buffs = run.past.dump()[-1]["buffs"]
    assert buffs["haste"][:5] == ".A04."
    assert buffs["melody"][:5] == ".001."       # looked for before, and not there
    assert set(buffs) == {"haste", "melody"}


def test_paused_time_counts_as_paused(run):
    run.engine.control.paused = True
    run.play("Gathering in pine tree", 20)
    assert run.past.dump()[-1]["secs"] == {"p": 20}


def test_a_new_hour_starts_a_new_report_and_old_ones_go(run):
    run.play("Converting honey", 5)
    run.clock.t = START + 3600 + 5
    run.play("Converting honey", 5)
    assert [h["t"] for h in run.past.dump()] == [START, START + 3600]
    run.clock.t = START + 50 * 3600 + 5
    run.play("Converting honey", 5)
    assert [h["t"] for h in run.past.dump()] == [START + 50 * 3600]


def test_reports_survive_a_restart_and_a_broken_file(run, tmp_path):
    run.play("Converting honey", 5)
    run.past.save()
    again = History(tmp_path / "history.json", clock=run.past.clock)
    assert again.dump() == run.past.dump()
    (tmp_path / "history.json").write_text("{")
    assert History(tmp_path / "history.json").hours == []


def test_the_thread_saves_when_the_macro_stops(run, tmp_path, monkeypatch):
    monkeypatch.setattr(history, "STEP", 0.01)
    run.rec.start()
    time.sleep(0.1)
    run.rec.stop()
    for _ in range(100):
        if (tmp_path / "history.json").exists():
            break
        time.sleep(0.02)
    assert json.loads((tmp_path / "history.json").read_text())["hours"]
    assert run.rec.ended is not None
