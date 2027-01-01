"""The scoreboard, live rounds, the list of live failures, and the release check."""

from __future__ import annotations

import json
import logging
import subprocess
from functools import partial
from types import SimpleNamespace

import numpy as np
import pytest

from bssmacro import constants
from bssmacro.config import BlenderSlot, Config
from bssmacro.proving import cases, release, rounds
from bssmacro.proving.scoreboard import CHECKS, Scoreboard, score_log


def trip(name: str, minute: int, *, tokens=100, still=0.3, walk=(), leaves="time limit",
         arrive=(), home="Converting honey") -> list[str]:
    """A visit's log lines, as the macro writes them."""
    def at(s: int) -> str:
        return f"06:{minute + s // 60:02d}:{s % 60:02d} INFO    "

    out = [at(0) + f"Travelling: hive_to_{name} (cannon)", *(at(5) + line for line in arrive)]
    if leaves is None:
        return out
    out += [at(10) + f"Gathering in {name} (AI smart)",
            f"06:{minute:02d}:11 DEBUG   Roam at (0.0, 0.0) heading (0, 1), tracked",
            *(at(20) + line for line in walk), at(130) + f"Leaving {name}: {leaves}",
            at(130) + f"Trip check {name}: tokens taken {{'honey': {tokens}}}; seen {{'honey': 400}}; "
            f"skipped {{}}; off-field stops 0, wall stops 0, edge turnarounds 0, "
            f"standing still {still} s a minute"]
    if leaves != "walked off the field":
        out += [at(131) + f"Travelling: {name}_to_hive", at(150) + home]
    return [*out, at(170) + "Converting honey"]


def results(lines) -> dict:
    row = score_log(lines, ["cactus"]).rows[0]
    return {c: row.result(c) for c in CHECKS}


def test_a_good_trip_passes_all_five():
    board = score_log(trip("cactus", 0), ["cactus"])
    assert board.rows[0].passed and not board.problems
    assert board.rows[0].tokens_a_minute == 50
    assert not board.clean                  # one field isn't a clean round


@pytest.mark.parametrize("change, check, cause", [
    ({"arrive": ["Didn't reach cactus (pollen counter not moving); walking there instead."]},
     "arrive", "missed the field"),
    ({"walk": ["Off the field at (3, 4); walking back in."]}, "stay", "stepped off the edge"),
    ({"leaves": "walked off the field", "walk": [
        "Lost sight of the flowers we know: we fell, died or were moved."]},
     "stay", "fell or lost its place"),
    ({"leaves": "no honey coming in"}, "stay", "no honey coming in, so not in the field"),
    ({"tokens": 20}, "tokens", "picked up too few tokens"),
    ({"still": 34.6}, "moving", "stood still"),
    ({"walk": ["Stuck at (1, 1); jumping free."]}, "moving", "got stuck"),
    ({"walk": ["Blocked at (1, 1) walking a; going round."] * 4}, "moving",
     "kept bumping into something"),
    ({"home": "Couldn't walk back to the hive from cactus; resetting (the pollen in the bag is lost)."},
     "home", "walk home missed the hive"),
])
def test_each_failure_is_told_by_its_cause(change, check, cause):
    lines = trip("cactus", 0, **change)
    board = score_log(lines, ["cactus"])
    assert [(p.check, p.cause) for p in board.problems] == [(check, cause)]
    assert results(lines)[check] is False


def test_going_home_by_reset_counts_as_home():
    lines = [line.replace("Travelling: cactus_to_hive",
                          "Going home from cactus by reset (the pollen in the bag is lost).")
             for line in trip("cactus", 0)]
    assert results(lines)["home"] is True


def test_what_never_got_its_turn_is_untested_not_passed():
    fell = trip("cactus", 0, leaves="walked off the field")
    assert results(fell)["home"] is None and not score_log(fell, ["cactus"]).rows[0].passed
    missed = trip("cactus", 0, leaves=None, arrive=["Didn't reach cactus (x)."])
    assert results(missed) == {"arrive": False, "stay": None, "tokens": None, "moving": None,
                               "home": None}


def test_an_empty_bag_read_as_full_is_a_failure():
    lines = ["06:00:00 INFO    Travelling: hive_to_cactus", "06:00:10 INFO    Gathering in cactus (AI smart)",
             "06:00:13 INFO    Leaving cactus: backpack 100%"]
    assert [p.cause for p in score_log(lines, ["cactus"]).problems] == ["left too soon"]


def test_a_second_try_is_the_same_visit_and_a_second_lap_isnt():
    lines = trip("cactus", 0, arrive=["Didn't reach cactus (x); walking there instead.",
                                      "Travelling: hive_to_cactus"]) + trip("cactus", 5)
    row = score_log(lines, ["cactus"]).rows[0]
    assert len(row.visits) == 2 and row.result("arrive") is False
    assert score_log(lines, ["cactus"]).problems[0].times == 1


def test_a_missed_trip_is_over_so_the_next_lap_is_another_visit():
    missed = trip("cactus", 0, leaves=None, arrive=["Didn't reach cactus (x); resetting."])
    no_cannon = trip("cactus", 0, leaves=None, arrive=[
        "Couldn't reach the cannon after 10 tries; leaving hive_to_cactus for now."])
    board = score_log(missed + no_cannon + trip("cactus", 9), ["cactus"])
    assert len(board.rows[0].visits) == 3
    assert {(p.cause, p.times) for p in board.problems} == {("missed the field", 1),
                                                            ("never reached the cannon", 1)}


def test_dying_to_the_coconut_crab_is_fine_but_nothing_else_is():
    died = "No flowers in sight: we died or were moved. Starting over from the hive."
    fell = "Lost sight of the flowers we know: we fell, died or were moved."
    crab = "The Coconut Crab is at (-2, 37); keeping away."

    def coconut(*walk, **more):
        return score_log(trip("coconut", 0, walk=walk, leaves="walked off the field", **more), ["coconut"])

    hives = "Died: the hives are in sight, not the field."
    for board in (coconut(died), coconut(hives), coconut(crab, fell)):
        assert board.rows[0].passed and not board.problems and not board.untested
        assert "Coconut Crab ended 1 trip;" in board.report()
    assert not coconut(fell).rows[0].passed
    assert not coconut(died, arrive=["Didn't reach coconut (x)."]).rows[0].passed
    assert not score_log(trip("rose", 0, walk=[died], leaves="walked off the field"), ["rose"]).rows[0].passed
    assert score_log(full_round(coconut={"walk": [died], "leaves": "walked off the field"})).clean


def test_the_share_of_separate_tokens_is_shown_when_the_log_has_it():
    lines = [line + "; separate tokens 42, taken 40" if "Trip check" in line else line
             for line in trip("cactus", 0)]
    board = score_log(lines, ["cactus"])
    assert round(board.rows[0].share_taken) == 95 and board.rows[0].passed
    assert "| 50 | 95 |" in board.markdown() and board.report().splitlines()[1].split()[-2:] == ["50", "95"]
    assert score_log(trip("cactus", 0), ["cactus"]).rows[0].share_taken is None


def test_the_worst_comes_first():
    lines = (trip("rose", 0, tokens=10) + trip("clover", 5, home="Couldn't walk back to the hive from clover")
             + trip("cactus", 10, leaves="walked off the field") + trip("clover", 15))
    assert [(p.field, p.times, p.visits) for p in score_log(lines).problems] == [
        ("cactus", 1, 1), ("clover", 1, 2), ("rose", 1, 1)]


def test_travel_and_staying_in_come_before_tokens_however_rare():
    lines = trip("rose", 0, tokens=10) + [line for n in range(9) for line in trip("clover", 4 * n + 4)] \
        + trip("clover", 50, arrive=["Didn't reach clover (x); walking there instead."])
    assert [p.check for p in score_log(lines).problems] == ["arrive", "tokens"]


STUCK = {"walk": ["Stuck at (1, 1); jumping free."]}


def full_round(**changes) -> list[str]:
    return [line for i, f in enumerate(constants.FIELDS)
            for line in trip(f, 3 * i, **changes.get(f.replace(" ", "_"), {}))]


def test_only_all_17_fields_passing_is_a_clean_round():
    assert score_log(full_round()).clean
    assert not score_log(full_round(rose=STUCK)).clean
    assert not score_log(trip("rose", 0)).clean
    assert not Scoreboard([]).clean
    board = score_log(full_round(rose=STUCK))
    assert "16 of 17 fields pass" in board.report() and "| rose | ✅ | ✅ | ✅ | ❌ |" in board.markdown()


def test_slow_tokens_are_shown_but_dont_fail_the_field():
    board = score_log(full_round(rose={"tokens": 5}))
    assert board.clean and "| rose | ✅ | ✅ | slow |" in board.markdown()
    assert [(p.field, p.check) for p in board.problems] == [("rose", "tokens")]


# --------------------------------------------------------------- rounds
def test_a_round_only_gathers():
    cfg = Config()
    cfg.gather.fields[0].name, cfg.gather.fields[0].turn_camera = "rose", 2
    cfg.collect.field_boosters["blue field booster"] = cfg.planters.enabled = True
    out = rounds.round_config(cfg, ["rose", "cactus"], 3)
    assert [(s.name, s.turn_camera, s.gather_minutes) for s in out.gather.fields] == [
        ("rose", 2, 3), ("cactus", 0, 3)]
    assert not any(out.collect.dispensers.values()) and not any(out.collect.field_boosters.values())
    assert not out.planters.enabled and cfg.planters.enabled        # andrew's preset stays as it was


def test_a_round_stops_by_itself_and_keeps_what_was_on_screen(make_game, tmp_path, monkeypatch, caplog):
    from bssmacro.engine import Engine
    from bssmacro.tasks.gather import GatherTask

    pytest.importorskip("cv2")
    fields = []

    def visit(self, game):
        slot = self.next_slot(game)
        fields.append(slot.name)
        log = logging.getLogger("bssmacro.game")
        log.info("Travelling: hive_to_%s", slot.name)
        game.grab()
        log.info("Gathering in %s (AI smart)", slot.name)
        log.debug("Roam at (0.0, 0.0)")
        if slot.name == "rose":
            log.info("Off the field at (1, 2); walking back in.")

    monkeypatch.setattr(GatherTask, "run", visit)
    monkeypatch.setattr(rounds.Film, "EVERY", 0.0)

    def engine(cfg):
        def factory(cfg, control):
            game = make_game(cfg)
            game.control = control
            game.ensure_hive = lambda: True
            return game
        cfg.reconnect.enabled = False
        return Engine(cfg, game_factory=factory)

    folder = tmp_path / "round"
    before = logging.getLogger("bssmacro").level
    board = rounds.play(Config(), ["rose", "clover"], laps=2, folder=folder, engine_factory=engine)
    assert fields == ["rose", "clover"] * 2
    assert [p.field for p in board.problems] == ["rose"]
    info = json.loads((folder / "round.json").read_text())
    assert info["finished"] and info["fields"] == ["rose", "clover"] and not info["clean"]
    assert "Roam at" in (folder / "macro.log").read_text()
    saved = sorted((folder / "failures").iterdir())
    assert saved and all(f.name.endswith("-rose-stay") for f in saved)
    assert list(saved[0].glob("*.jpg")) and "Off the field" in (saved[0] / "log.txt").read_text()
    assert logging.getLogger("bssmacro").level == before


def test_a_round_stops_when_the_disk_fills(make_game, tmp_path, monkeypatch, caplog):
    from bssmacro.engine import Engine
    from bssmacro.tasks.gather import GatherTask

    trips = []

    def visit(self, game):
        trips.append(1)
        game.control.sleep(0.05)

    monkeypatch.setattr(GatherTask, "run", visit)
    monkeypatch.setattr(rounds, "DISK_CHECK_SECONDS", 0.05)
    monkeypatch.setattr(rounds, "disk_full", lambda folder, min_free_gb=0: len(trips) >= 2)

    def engine(cfg):
        def factory(cfg, control):
            game = make_game(cfg)
            game.control = control
            game.ensure_hive = lambda: True
            return game
        cfg.reconnect.enabled = False
        return Engine(cfg, game_factory=factory)

    with caplog.at_level(logging.ERROR):
        rounds.play(Config(), ["rose"], laps=50, folder=tmp_path / "round", engine_factory=engine,
                    hours=0.05)
    assert 2 <= len(trips) < 50
    assert "disk is nearly full" in caplog.text
    info = json.loads((tmp_path / "round" / "round.json").read_text())
    assert not info["finished"]


def test_a_failure_that_cant_be_saved_doesnt_raise(tmp_path, monkeypatch, caplog):
    film = rounds.Film()

    def full(folder, with_leg=False):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(film, "save", full)
    recorder = rounds.Recorder(tmp_path / "round", film)
    failure = SimpleNamespace(at="17:36:57", field="pine tree", check="home")
    with caplog.at_level(logging.WARNING):
        recorder._save(failure, ["a line"])
    assert "Couldn't save the pine tree failure" in caplog.text
    recorder.close()


def test_a_round_leaves_the_stops_alone():
    cfg = Config()
    c = cfg.collect
    c.blender, c.sticker_stack, c.ant_challenge = [BlenderSlot("oil")], "both", True
    c.memory_match["mega"] = c.beesmas["candles"] = True
    out = rounds.round_config(cfg, ["rose"], 3).collect
    assert not any(out.memory_match.values()) and not any(out.beesmas.values())
    assert not out.blender and out.sticker_stack == "off" and not out.ant_challenge


def test_tries_stops_once_each_and_keeps_pictures(make_game, tmp_path, monkeypatch):
    from bssmacro.engine import Engine
    from bssmacro.state import State
    from bssmacro.tasks import stops

    from .window import Stop

    pytest.importorskip("cv2")
    monkeypatch.setattr(stops, "PROMPT_SECONDS", 0.05)
    trips = []

    def engine(cfg):
        cfg.reconnect.enabled = False

        def factory(cfg, control):
            place = Stop(partial(make_game, builtin_routes=True), cfg)
            game = place.game
            game.control, game.state = control, state
            game.ensure_hive = lambda: True
            game.reset_character = lambda *a, **k: None
            game.read_text = lambda image, **k: ""

            def travel(name, **k):
                trips.append(name)
                place.ready = "treat" not in name
                return True
            game.travel = travel
            return game
        return Engine(cfg, game_factory=factory)

    state = State(tmp_path / "timers.json")
    state.mark("dispenser:wealth clock")            # on cooldown, says the timer
    results = rounds.play_stops(Config(), ["wealth clock", "treat dispenser", "black bear"],
                                minutes=0.5, folder=tmp_path / "s", engine_factory=engine, state=state)
    assert results == {"wealth clock": "used", "treat dispenser": "missed", "black bear": "failed"}
    assert sorted(set(trips)) == ["dispenser_treat dispenser", "dispenser_wealth clock",
                                  "quest_black_bear"]
    assert list((tmp_path / "s" / "wealth_clock").glob("full_*.png"))
    assert json.loads((tmp_path / "s" / "stops.json").read_text())["stops"] == results


def test_only_machines_are_looked_at():
    with pytest.raises(ValueError, match="blender"):
        rounds.play_stops(Config(), ["wealth clock"], look=True)


@pytest.mark.parametrize("name", ["blender", "sticker stack", "normal", "nowhere"])
def test_stops_that_cant_be_tried(name):
    with pytest.raises(ValueError, match=name):
        rounds.stops_config(Config(), [name])


def test_every_other_stop_can_be_tried():
    names = ["wealth clock", "blue field booster", "robo pass", "candles", "winter memory match",
             "normal memory match", "brown bear"]
    _, timers = rounds.stops_config(Config(), names)
    assert timers == {
        "wealth clock": "dispenser:wealth clock", "blue field booster": "booster:blue field booster",
        "robo pass": "collect:robo pass", "candles": "collect:candles",
        "winter memory match": "memory:winter", "normal memory match": "memory:normal",
        "brown bear": "quest:brown_bear"}


def test_a_round_needs_real_fields():
    with pytest.raises(ValueError, match="rosé"):
        rounds.play(Config(), ["rosé"])


def test_the_film_keeps_the_end_and_the_start_of_the_walk_home(tmp_path):
    pytest.importorskip("cv2")
    clock = SimpleNamespace(t=1000.0)
    film = rounds.Film(clock=lambda: clock.t)
    screen = SimpleNamespace(grab=lambda rect=None: np.zeros((800, 1600, 3), np.uint8))
    film.watch(screen)
    for second in range(300):
        clock.t = 1000.0 + second
        if second == 100:
            film.new_leg()
        assert screen.grab().shape == (800, 1600, 3)
        screen.grab()                       # twice at once is kept once
        screen.grab(rect=object())          # part of the window isn't kept
    assert film.save(tmp_path / "a") == 135
    assert film.save(tmp_path / "b", with_leg=True) == 200      # seconds 100 to 299, no gap here


# ---------------------------------------------------------------- cases
def test_the_list_of_live_failures_is_in_order():
    known = cases.load()
    assert all(c.field in constants.FIELDS and c.seen for c in known.values())


def test_a_rounds_failures_go_on_the_list_once(tmp_path):
    folder = tmp_path / "20261223-0100-abc1234"
    folder.mkdir()
    board = score_log(full_round(rose={"walk": ["Off the field at (1, 2)"]}))
    (folder / "round.json").write_text(json.dumps({"started": "2026-12-23 01:00", **board.to_dict()}))
    known = {}
    (case,) = cases.add_round(folder, known)
    assert (case.id, case.field, case.check, case.state) == ("rose-stay-1223", "rose", "stay", "open")
    assert case.frames.startswith("rounds/20261223-0100-abc1234/failures/") \
        and case.frames.endswith("-rose-stay")
    cases.add_round(folder, known)
    assert len(known) == 1 and len(case.seen) == 1
    case.state = "fixed"                    # it came back: a new case, the old test missed it
    cases.add_round(folder, known)
    assert list(known) == ["rose-stay-1223", "rose-stay-1223-2"]
    cases.save(known, tmp_path / "cases.yaml")
    assert cases.load(tmp_path / "cases.yaml") == known


@pytest.mark.parametrize("state, went, needs", [
    ("open", set(), "a test"), ("open", {"failed as expected"}, "a fix"), ("open", {"failed"}, "state: fixed"),
    ("fixed", {"passed"}, ""), ("fixed", {"passed", "failed"}, "a new fix"),
    ("fixed", {"skipped"}, "its pictures"),
])
def test_what_a_case_still_needs(state, went, needs):
    said = cases._needs(cases.Case("x", "rose", "stay", "fell", state=state), went)
    assert said.startswith(needs) and bool(said) == bool(needs)


# -------------------------------------------------------------- release
@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "bssmacro").mkdir(parents=True)

    def git(*args):
        return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                               "-c", "commit.gpgsign=false", *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(name, text):
        (root / name).write_text(text)
        git("add", "-A")
        git("commit", "-qm", name)
        return git("rev-parse", "HEAD")

    git("init", "-q")
    return SimpleNamespace(root=root, commit=commit, first=commit("bssmacro/a.py", "1"))


def played(folder, commit, lines, changed=False):
    folder.mkdir()
    (folder / "macro.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (folder / "round.json").write_text(json.dumps({"commit": commit, "changed": changed, "clean": True}))
    return folder


def test_a_clean_round_on_this_code_lets_it_out(repo, tmp_path):
    folder = played(tmp_path / "r", repo.first, full_round())
    assert release.problems(folder, repo.root) == []
    repo.commit("notes.md", "words don't matter")
    assert release.problems(folder, repo.root) == []
    repo.commit("bssmacro/a.py", "2")
    assert release.problems(folder, repo.root) == ["Changed since the round: bssmacro/a.py"]


def test_what_keeps_the_code_in(repo, tmp_path):
    # round.json claims a clean round each time: the log decides.
    bad = played(tmp_path / "bad", repo.first, full_round(rose=STUCK))
    assert "wasn't clean" in release.problems(bad, repo.root)[0]
    some = played(tmp_path / "some", repo.first, trip("rose", 0))
    assert any("clover" in why for why in release.problems(some, repo.root))
    edited = played(tmp_path / "edited", repo.first, full_round(), changed=True)
    assert "never committed" in release.problems(edited, repo.root)[0]
    other = played(tmp_path / "other", "0" * 40, full_round())
    assert "isn't here" in release.problems(other, repo.root)[0]


def test_the_proof_scores_the_same_without_the_debug_lines(repo, tmp_path):
    folder = played(tmp_path / "r", repo.first, full_round())
    release.write_proof(folder, tmp_path / "proof")
    assert "DEBUG" not in (tmp_path / "proof" / "macro.log").read_text()
    assert release.problems(tmp_path / "proof", repo.root) == []
    assert "a clean round" in (tmp_path / "proof" / "SCOREBOARD.md").read_text(encoding="utf-8")


def test_a_travel_round_hardly_stays_in_the_field():
    cfg = rounds.round_config(Config(), ["rose"], rounds.TRAVEL_MINUTES)
    assert cfg.gather.fields[0].gather_minutes * 60 <= 10
    assert cfg.gather.fields[0].return_method == "walk"
    assert not cfg.convert.convert_balloon
    assert rounds.round_config(Config(), ["rose"], 3).convert.convert_balloon


@pytest.mark.parametrize("came,code", [("used", 0), ("looked", 0), ("nothing to do", 0),
                                       ("missed", 1), ("failed", 1), ("not tried", 1)])
def test_stops_ends_with_an_error_only_when_one_went_wrong(monkeypatch, came, code):
    from bssmacro.__main__ import main

    monkeypatch.setattr(rounds, "play_stops", lambda *a, **k: {"wealth clock": "used", "robo pass": came})
    assert main(["stops", "wealth clock", "robo pass"]) == code


def test_a_broken_download_of_a_recording_is_tried_again(monkeypatch):
    went = [subprocess.CalledProcessError(128, "git"), b"the log"]

    def git(*args):
        came = went.pop(0)
        if isinstance(came, Exception):
            raise came
        return came

    monkeypatch.setattr(cases, "_git", git)
    monkeypatch.setattr(cases.time, "sleep", lambda s: None)
    assert cases.text("runs/cmpA.log") == "the log"
