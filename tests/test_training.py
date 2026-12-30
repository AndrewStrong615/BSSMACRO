"""Learning from runs: trip log, AI style tuner, frame recorder, labels, token model."""

import json
import random

import numpy as np
import pytest

import bssmacro.training as training
from bssmacro.config import Config, FieldSlot, TrainingSettings
from bssmacro.core.tokens import OnnxTokenDetector, Token
from bssmacro.tasks.gather import GatherTask
from bssmacro.training import CLASSES
from bssmacro.training import dataset as ds
from bssmacro.training.labeler import LabelSession
from bssmacro.training.recorder import FrameRecorder
from bssmacro.training.triplog import TripLog, TripRecord
from bssmacro.training.tuner import StyleTuner, token_report

from .conftest import blank_frame, draw_backpack
from .test_tasks import save_route


def rec(size=0.6, rate=10.0, field="pine tree", pattern="snake", reason="backpack 95%", **kw):
    minutes = 5.0
    return TripRecord(field=field, pattern=pattern, size=size, width=3, seconds=minutes * 60,
                      start_pct=0, end_pct=int(rate * minutes), reason=reason, **kw)


# ---------------------------------------------------------------- trip log
def test_trip_rate_and_fairness():
    assert rec(rate=10).rate == pytest.approx(10.0)
    assert rec().fair()
    assert not rec(reason="disconnected").fair()
    assert not rec(reason="backpack stopped changing (lost?)").fair()
    assert not rec(boosted=True).fair()
    short = TripRecord("rose", "snake", 0.6, 3, 10, 0, 5, "time limit")
    assert short.rate is None and not short.fair()


def test_trip_log_round_trip(tmp_path):
    log = TripLog(tmp_path / "t.jsonl")
    log.append(rec(tokens={"honey": 2}))
    log.append(rec(size=0.7))
    (tmp_path / "t.jsonl").open("a").write("not json\n")
    got = log.read()
    assert [r.size for r in got] == [0.6, 0.7]
    assert got[0].tokens == {"honey": 2}


# ------------------------------------------------------------------- tuner
def ai_rec(style, rate=10.0, **kw):
    return rec(pattern=f"ai:{style}", size=0.0, rate=rate, **kw)


def test_ai_trips_compare_by_style_only():
    assert ai_rec("hop").arm() == "ai:hop"
    assert rec(pattern="snake", size=0.6).arm() == "snake@0.6"     # old log lines


def test_tuner_tries_every_style_then_keeps_the_best(tmp_path):
    s = TrainingSettings(tune_styles="smart, hop", min_trials=2, explore=0.0)
    tuner = StyleTuner(s, TripLog(tmp_path / "t.jsonl"), rng=random.Random(1))
    slot = FieldSlot(name="pine tree")
    assert tuner.choose(slot, "hop").style == "hop"     # the field's own goes first
    for style, rate in [("hop", 8), ("hop", 9), ("smart", 12)]:
        tuner.observe(ai_rec(style, rate))
    assert tuner.choose(slot, "hop").style == "smart"   # smart still needs a second trip
    tuner.observe(ai_rec("smart", 11))
    assert tuner.choose(slot).style == "smart"          # best mean
    tuner.observe(ai_rec("hop", 99, field="rose"))      # other fields don't count
    assert tuner.choose(slot).style == "smart"
    assert "ai:smart" in tuner.report()


def test_tuner_explores_and_skips_unfair_trips(tmp_path):
    log = TripLog(tmp_path / "t.jsonl")
    for style, rate in [("smart", 5), ("smart", 5), ("hop", 9), ("hop", 9)]:
        log.append(ai_rec(style, rate))
    log.append(ai_rec("smart", 99, boosted=True))
    log.append(rec(pattern="snake", rate=99))           # pattern trips from old logs
    s = TrainingSettings(min_trials=2, explore=1.0)
    tuner = StyleTuner(s, log, rng=random.Random(0))
    picks = {tuner.choose(FieldSlot(name="pine tree")).style for _ in range(30)}
    assert picks == {"smart", "hop"}
    s.explore = 0.0
    assert tuner.choose(FieldSlot(name="pine tree")).style == "hop"


def test_tuner_ignores_unknown_styles(tmp_path):
    tuner = StyleTuner(TrainingSettings(tune_styles="hop, snake"), TripLog(tmp_path / "t.jsonl"))
    assert tuner.arms() == ["hop"]
    tuner.settings.tune_styles = "bogus"
    assert tuner.arms() == ["smart", "hop"]


def test_token_report():
    assert "honey 1.5" in token_report([rec(tokens={"honey": 2}), rec(tokens={"honey": 1})])


# ------------------------------------------------------- gather integration
def _gather_cfg(**training_kw):
    cfg = Config()
    cfg.gather.fields = [FieldSlot(name="pine tree", max_backpack=90,
                                   gather_minutes=30)]
    cfg.convert.max_backpack = 95
    cfg.convert.balloon_wait = 0
    cfg.convert.convert_timeout = 5
    for k, v in training_kw.items():
        setattr(cfg.training, k, v)
    return cfg


def _filling_frame():
    level = {"pct": 10.0}

    def frame():
        level["pct"] = min(100.0, level["pct"] + 0.2)
        return draw_backpack(blank_frame(), int(level["pct"]))
    return frame


def test_gather_logs_each_trip(make_game):
    game = make_game(_gather_cfg(), _filling_frame())
    save_route(game, "hive_to_pine tree")
    GatherTask().run(game)
    (trip,) = TripLog(training.TRIP_LOG).read()
    assert trip.field == "pine tree" and trip.pattern == "ai:smart"
    assert trip.reason.startswith("backpack")
    assert trip.start_pct is not None and trip.end_pct >= 90
    assert trip.rate and trip.rate > 0


def test_gather_auto_tune_picks_a_style(make_game):
    game = make_game(_gather_cfg(auto_tune=True, log_trips=False),
                     _filling_frame())
    save_route(game, "hive_to_pine tree")
    task = GatherTask()
    task.run(game)
    assert task.tuner is not None
    assert not training.TRIP_LOG.exists()                # logging was off
    assert sum(len(v) for v in task.tuner.rates["pine tree"].values()) == 1


def test_gather_records_frames(make_game, monkeypatch):
    pytest.importorskip("cv2")
    game = make_game(_gather_cfg(record_frames=True, record_every=1.0), _filling_frame())
    save_route(game, "hive_to_pine tree")
    task = GatherTask()
    task.run(game)
    files = list(training.FRAME_DIR.glob("pine-tree_*.jpg"))
    assert files and task.recorder.saved == len(files)


def test_recorder_respects_interval_and_cap(tmp_path):
    pytest.importorskip("cv2")
    t = {"v": 1000.0}
    r = FrameRecorder(every=2, scale=0.5, max_frames=2, folder=tmp_path, clock=lambda: t["v"])
    frame = blank_frame(200, 100)
    assert r.offer(frame, "rose", 0.0)
    t["v"] += 1
    assert r.offer(frame, "rose", 1.0) is None       # too soon
    t["v"] += 1
    assert r.offer(frame, "rose", 2.0)
    t["v"] += 1
    assert r.offer(frame, "rose", 9.0) is None       # cap reached
    assert len(list(tmp_path.glob("*.jpg"))) == 2


# ------------------------------------------------------------------ labels
def test_box_yolo_round_trip():
    b = ds.Box(2, 10, 20, 50, 40)
    line = b.to_yolo(200, 100)
    back = ds.Box.from_yolo(line, 200, 100)
    assert back.cls == 2 and back.name == "focus"
    assert (back.x0, back.y0, back.x1, back.y1) == pytest.approx((10, 20, 50, 40))
    assert ds.Box.from_yolo("garbage", 1, 1) is None
    assert ds.class_index("Blue Boost") == 0 and ds.class_index("rage") == CLASSES.index("other")


def _fake_frames(folder, names):
    folder.mkdir(parents=True, exist_ok=True)
    for n in names:
        (folder / n).write_bytes(b"jpg")


def test_build_dataset_keeps_runs_together(tmp_path):
    frames, labels = tmp_path / "f", tmp_path / "l"
    names = [f"rose_{1_000_000 + i * 1000}.jpg" for i in range(5)] + \
            [f"pine-tree_{9_000_000 + i * 1000}.jpg" for i in range(5)] + ["rose_5000000.jpg"]
    _fake_frames(frames, names)
    for n in names[:-1]:
        ds.write_labels(frames / n, [ds.Box(0, 1, 1, 9, 9)], (100, 100), labels)
    data = ds.build(tmp_path / "out", 0.4, frame_dir=frames, label_dir=labels)
    text = data.read_text()
    assert "0: blue boost" in text and "train: images/train" in text
    train = {p.name for p in (tmp_path / "out/images/train").iterdir()}
    val = {p.name for p in (tmp_path / "out/images/val").iterdir()}
    assert len(train) + len(val) == 10 and "rose_5000000.jpg" not in train | val
    # The rose run and the pine run each land wholly on one side.
    for prefix in ("rose_", "pine-tree_"):
        sides = {("t" if n in train else "v") for n in names[:-1] if n.startswith(prefix)}
        assert len(sides) == 1
    assert ds.counts(frames, labels)["blue boost"] == 10


def test_build_without_labels_explains(tmp_path):
    with pytest.raises(ValueError):
        ds.build(tmp_path / "o", frame_dir=tmp_path / "f", label_dir=tmp_path / "l")


class FakeDetector:
    def detect(self, frame):
        return [Token(50, 40, 10, "honey"), Token(10, 10, 5, "weird")]


def test_label_session_suggests_saves_and_edits(tmp_path):
    frames, labels = tmp_path / "f", tmp_path / "l"
    _fake_frames(frames, ["rose_1.jpg", "rose_2.jpg"])
    s = LabelSession(frames, labels, FakeDetector(), loader=lambda p: blank_frame(100, 80))
    assert s.open(s.first_unlabelled())
    assert [b.name for b in s.boxes] == ["honey", "other"] and s.suggested == {0, 1}
    i = s.hit(50, 40)
    s.set_class(i, CLASSES.index("blue boost"))
    s.remove(s.hit(10, 10))
    s.add(2, 80, 70, 60, 60)
    s.save()
    assert s.done() == 1 and s.first_unlabelled() == 1
    s.open(0)                                   # saved labels win over suggestions
    assert [b.name for b in s.boxes] == ["blue boost", "focus"] and not s.suggested


# ------------------------------------------------------------- token model
class FakeNet:
    def __init__(self, rows):
        self.rows = np.array(rows, dtype=np.float32).T[None]   # [1, 4+C, N]

    def setInput(self, blob):
        self.blob = blob

    def forward(self):
        return self.rows


def test_onnx_detector_undoes_the_letterbox(tmp_path):
    pytest.importorskip("cv2")
    det = OnnxTokenDetector.__new__(OnnxTokenDetector)
    det.classes, det.input_size, det.conf, det.nms = ["blue boost", "other"], 640, 0.3, 0.45
    # A 1280x640 frame letterboxes to 640x320 with 160 px of padding on top
    # and bottom. A token at (320, 320) in the model is at (640, 320) on screen.
    det.net = FakeNet([[320, 320, 20, 20, 0.9, 0.1], [100, 300, 20, 20, 0.1, 0.8]]
                      + [[0, 0, 5, 5, 0.1, 0.1]] * 20)
    toks = det.detect(np.zeros((640, 1280, 3), np.uint8))
    by = {t.kind: t for t in toks}
    assert set(by) == {"blue boost", "generic"}
    assert (by["blue boost"].x, by["blue boost"].y) == pytest.approx((640, 320), abs=2)
    assert det.net.blob.shape == (1, 3, 640, 640)


def test_onnx_detector_reads_sidecar(tmp_path, monkeypatch):
    cv2 = pytest.importorskip("cv2")
    from bssmacro.training.train import write_sidecars
    model = tmp_path / "tokens.onnx"
    model.write_bytes(b"")
    write_sidecars(model, 960)
    assert json.loads(model.with_suffix(".json").read_text())["imgsz"] == 960
    monkeypatch.setattr(cv2.dnn, "readNetFromONNX", lambda p: FakeNet([[0, 0, 1, 1] + [0] * 14]))
    det = OnnxTokenDetector(str(model))
    assert det.input_size == 960 and det.classes == CLASSES


def test_training_command_runs(tmp_path, capsys):
    from bssmacro.__main__ import main
    preset = tmp_path / "p.yaml"
    Config().save(preset)
    TripLog(training.TRIP_LOG).append(rec(tokens={"blue boost": 1}))
    assert main(["--preset", str(preset), "training"]) == 0
    out = capsys.readouterr().out
    assert "Gather trips logged: 1" in out and "blue boost" in out


def test_rate_counts_the_whole_cycle():
    r = rec(rate=10)                         # 50% in 5 min of gathering
    r.cycle_seconds = 600                    # plus 5 min of walking and converting
    assert r.fill_rate == pytest.approx(10.0) and r.rate == pytest.approx(5.0)


def test_logged_trip_has_cycle_time(make_game, clock):
    game = make_game(_gather_cfg(), _filling_frame())
    save_route(game, "hive_to_pine tree")
    # Live, the walk home and the honey making counted as time in the field.
    game.return_to_hive = lambda method: setattr(clock, "t", clock.t + 500)
    game.convert = lambda **_: None
    GatherTask().run(game)
    (trip,) = TripLog(training.TRIP_LOG).read()
    assert trip.seconds < 500 < trip.cycle_seconds


# ------------------------------------------------------- pro boost (hop) AI
def test_pick_target_maps_a_turned_view_back():
    from bssmacro.core.tokens import pick_target
    tok = [Token(600, 300, 10, "blue boost")]          # 100 px right of the player
    kw = dict(frame_size=(1000, 600), priorities={"blue boost": 100}, studs_per_pixel=0.05,
              position=(0, 0), bounds=(50, 50), anchor=(0.5, 0.5))
    plain = pick_target(tok, **kw)
    assert (plain.dx, plain.dz) == pytest.approx((5, 0))
    # Camera turned 90 degrees clockwise: screen right is behind us.
    turned = pick_target(tok, view_turn=2, **kw)
    assert (turned.dx, turned.dz) == pytest.approx((0, -5), abs=1e-9)


def _studs_a_pixel(high):
    """The setting is for a picture 1529 high; one of ``high`` shows the same ground."""
    return 0.06 * 1529 / high


def _hop_game(make_game, monkeypatch, detector, color="red"):
    from bssmacro.tasks import gather
    monkeypatch.setattr(gather, "create_detector", lambda *a: detector)
    monkeypatch.setattr(gather, "correct_drift", lambda game: False)
    game = make_game()
    game.cfg.ai.style = "hop"
    game.cfg.ai.hive_color = color
    game.cfg.ai.overview = False      # these check the tilted view and its look-arounds
    game.cfg.ai.hop_reach = 8.0
    return game


def test_hop_gathers_tokens_and_stays_in_its_range(make_game, monkeypatch):
    from bssmacro.tasks.gather import HOP_STYLE, GatherTrip, LeaveField

    class Every4th:
        n = 0

        def detect(self, frame):
            Every4th.n += 1
            h, w = frame.shape[:2]
            if Every4th.n % 4 == 0:   # honey 3 studs ahead
                return [Token(int(w * 0.5), int(h * 0.55 - 3 / _studs_a_pixel(h)), 10, "honey")]
            return []
    game = _hop_game(make_game, monkeypatch, Every4th(), "red")
    slot = FieldSlot(name="pine tree", gather_minutes=2, max_backpack=100)
    trip = GatherTrip(game, slot)
    seen = []
    orig = game.mover.walk_to

    def walk_to(x, z):
        orig(x, z)
        seen.append(game.mover.offset)
    game.mover.walk_to = walk_to
    grabs = []
    count = game.stats.add

    def add(name, *args):
        if name == "tokens: honey":
            grabs.append(game.control.now())
        count(name, *args)
    game.stats.add = add
    with pytest.raises(LeaveField):
        GatherTask()._ai_gather(game, slot, trip)
    assert len(grabs) == trip.tokens["honey"] >= 3
    # The limit is for any one minute. The trip itself runs a second or two
    # over its two minutes, so it may hold one or two more than twice that.
    assert max(sum(t <= g < t + 60 for g in grabs) for t in grabs) <= game.cfg.ai.hop_max_per_minute
    from bssmacro import constants
    half = constants.field_extent("pine tree")[0] / 2 - 2
    roam = HOP_STYLE["red"][0] * half
    assert seen and max(abs(x) for x, _ in seen) <= roam + 1e-6
    keys = game.inp.pressed_keys()
    assert "." in keys and "," in keys          # it looked round
    assert keys.count(".") == keys.count(",")   # and always turned back
    assert not game.inp.held


def test_hop_finds_a_token_only_seen_after_turning(make_game, monkeypatch):
    from bssmacro.tasks.gather import GatherTrip, LeaveField
    holder = {}

    class BehindTheCamera:
        def detect(self, frame):
            keys = holder["game"].inp.pressed_keys()
            h, w = frame.shape[:2]
            # Only visible while the camera is turned one step clockwise.
            if keys and keys[-1] == ".":
                return [Token(int(w * 0.5), int(h * 0.55 - 5 / _studs_a_pixel(h)), 10, "blue boost")]
            return []
    game = _hop_game(make_game, monkeypatch, BehindTheCamera(), "white")
    holder["game"] = game
    game.cfg.ai.look_every = 1
    slot = FieldSlot(name="pine tree", gather_minutes=0.5, max_backpack=100)
    trip = GatherTrip(game, slot)
    with pytest.raises(LeaveField):
        GatherTask()._ai_gather(game, slot, trip)
    assert trip.tokens["blue boost"] >= 1


def test_hop_without_a_model_does_not_chase_circles(make_game, monkeypatch):
    from bssmacro.core.tokens import CircleTokenDetector
    from bssmacro.tasks.gather import GatherTrip, LeaveField

    class Circles(CircleTokenDetector):
        def detect(self, frame):
            h, w = frame.shape[:2]
            return [Token(w // 2, int(h * 0.55 - 50), 10, "blue boost")]
    game = _hop_game(make_game, monkeypatch, Circles("blue"), "blue")
    slot = FieldSlot(name="pine tree", gather_minutes=0.5, max_backpack=100)
    trip = GatherTrip(game, slot)
    with pytest.raises(LeaveField):
        GatherTask()._ai_gather(game, slot, trip)
    assert not trip.tokens and "." not in game.inp.pressed_keys()


def test_ai_trip_is_logged_with_its_style(make_game, monkeypatch):
    from bssmacro.tasks import gather
    monkeypatch.setattr(gather, "create_detector", lambda *a: FakeDetector())
    monkeypatch.setattr(gather, "correct_drift", lambda game: False)
    cfg = _gather_cfg()
    cfg.ai.style = "hop"
    game = make_game(cfg, _filling_frame())
    save_route(game, "hive_to_pine tree")
    GatherTask().run(game)
    (trip,) = TripLog(training.TRIP_LOG).read()
    assert trip.pattern == "ai:hop"


# --------------------------------------------------------- synthetic frames
def test_colour_priorities():
    from bssmacro.core.tokens import priorities_for
    cfg = Config()
    cfg.ai.hive_color = "red"
    assert priorities_for(cfg.ai)["flame"] == 70
    cfg.ai.hive_color = "blue"
    assert priorities_for(cfg.ai)["bubble"] == 80
    cfg.ai.color_priorities = False
    assert priorities_for(cfg.ai)["bubble"] == cfg.ai.token_priority["bubble"]
    assert set(cfg.ai.token_priority) >= set(CLASSES) - {"other"}


def test_red_and_mixed_hives_go_for_their_bees_nameless_tokens():
    from bssmacro.core.tokens import priorities_for

    cfg = Config()
    prio = {}
    for cfg.ai.hive_color in ("red", "mixed", "white"):
        prio[cfg.ai.hive_color] = priorities_for(cfg.ai)
    for p in prio["red"], prio["mixed"]:        # Inferno, Red Pulse and so on
        assert p["honey"] < p["generic"] < p["red boost"]
    assert prio["white"]["generic"] < prio["white"]["treat"]
    assert prio["mixed"]["red boost"] == prio["mixed"]["blue boost"]


def test_precise_then_links_come_first_for_every_hive_and_in_old_presets():
    from bssmacro.core.tokens import priorities_for

    old = {"target practice": 95, "precise mark": 98, "token link": 75, "honey": 55}
    for ai in ({}, {"token_priority": old}, {"token_priority": {"precise mark": 98, "token link": 75}}):
        for colour in ("red", "blue", "white", "mixed"):
            p = priorities_for(Config.from_dict({"ai": {**ai, "hive_color": colour}}).ai)
            rest = max(v for k, v in p.items() if k not in ("target practice", "precise mark", "token link"))
            assert p["target practice"] == p["precise mark"] > p["token link"] > rest
    assert Config.from_dict({"ai": {"token_priority": old}}).ai.token_priority["honey"] == 55
    mine = Config.from_dict({"ai": {"token_priority": {**old, "token link": 20}}}).ai.token_priority
    assert (mine["token link"], mine["target practice"]) == (20, 95)      # chosen: kept
    saved = {"token link": 150, "inspire": 85, "baby love": 80, "melody": 70}
    assert Config.from_dict({"ai": {"token_priority": saved}}).ai.token_priority["baby love"] == 140
    mine = Config.from_dict({"ai": {"token_priority": {**saved, "melody": 5}}}).ai.token_priority
    assert (mine["melody"], mine["baby love"]) == (5, 80)
    saved = {"petal": 142, "bloom": 125}
    mine = Config.from_dict({"ai": {"token_priority": saved}}).ai.token_priority
    assert mine["bloom"] < mine["petal"] < mine["haste"]


def test_synth_makes_labelled_frames_and_trains_with_them(tmp_path, monkeypatch):
    cv2 = pytest.importorskip("cv2")
    from bssmacro.training import synth
    icons = tmp_path / "icons"
    for name, colour in (("blue boost", (255, 80, 40)), ("red_boost", (40, 40, 230))):
        (icons / name).mkdir(parents=True)
        icon = np.zeros((64, 64, 4), np.uint8)
        cv2.circle(icon, (32, 32), 30, (*colour, 255), -1)
        cv2.imwrite(str(icons / name / "a.png"), icon)
    (icons / "not a class").mkdir()
    bgs = tmp_path / "bg"
    bgs.mkdir()
    for i in range(3):
        cv2.imwrite(str(bgs / f"{i}.jpg"), np.full((765, 1280, 3), 60 + i, np.uint8))
    out_f, out_l = tmp_path / "sf", tmp_path / "sl"
    n = synth.generate(synth.find_backgrounds(bgs), 25, icon_dir=icons,
                       frame_dir=out_f, label_dir=out_l)
    assert n == 25
    lines = [ln.split() for f in out_l.iterdir() for ln in f.read_text().splitlines()]
    assert lines and {int(p[0]) for p in lines} <= {0, 1}
    for p in lines:
        cx, cy, w, h = map(float, p[1:])
        assert 0 < w < 0.1 and 0 < h < 0.1 and 0.1 < cy < 0.9
    # Without real labels the synthetic frames are split for validation too;
    # with real ones they only go to training.
    real_f, real_l = tmp_path / "rf", tmp_path / "rl"
    data = ds.build(tmp_path / "d1", frame_dir=real_f, label_dir=real_l, extra=((out_f, out_l),))
    assert any((data.parent / "images" / "val").iterdir())
    _fake_frames(real_f, ["rose_1000000.jpg", "rose_9000000.jpg"])
    for f in real_f.iterdir():
        ds.write_labels(f, [ds.Box(0, 1, 1, 9, 9)], (100, 100), real_l)
    data = ds.build(tmp_path / "d2", 0.5, frame_dir=real_f, label_dir=real_l, extra=((out_f, out_l),))
    val = [p.name for p in (data.parent / "images" / "val").iterdir()]
    assert val and not any(v.startswith("synth_") for v in val)
    assert len(list((data.parent / "images" / "train").iterdir())) == 26


def test_synth_without_icons_explains(tmp_path):
    pytest.importorskip("cv2")
    from bssmacro.training import synth
    with pytest.raises(RuntimeError, match="icons"):
        synth.generate([tmp_path / "x.jpg"], 1, icon_dir=tmp_path / "none")


def test_coverage_heads_for_the_patch_left_longest():
    from bssmacro.tasks.gather import Coverage
    c = Coverage((20, 20))
    c.visit(0, 0, now=100)
    c.visit(8, 0, now=130)
    spot = c.next_spot((4, 0), now=131, reach=8, area=(20, 20))
    assert abs(spot[0] - 4) <= 8 and c.grown(*c.cell(*spot), 131) == 1.0
    # Nothing safe in reach: head toward the middle.
    assert c.next_spot((4, 4), now=131, reach=1, area=(20, 20)) == (2, 2)


def test_synth_keeps_the_real_tokens_labelled(tmp_path):
    from bssmacro.core.vision import cv2
    from bssmacro.training import synth

    bgs, labels, icons = tmp_path / "bg", tmp_path / "labels", tmp_path / "icons" / "honey"
    for d in (bgs, labels, icons):
        d.mkdir(parents=True)
    for name in ("a", "b"):
        cv2.imwrite(str(bgs / f"{name}.jpg"), np.full((360, 640, 3), 90, np.uint8))
    (labels / "a.txt").write_text("12 0.500000 0.500000 0.100000 0.100000\n")
    cv2.imwrite(str(icons / "h.png"), np.full((64, 64, 3), 200, np.uint8))
    n = synth.generate(synth.find_backgrounds(bgs), 6, icon_dir=tmp_path / "icons",
                       frame_dir=tmp_path / "f", label_dir=tmp_path / "l", real_labels=labels)
    assert n == 6
    # Only the labelled background is used, and its token stays in every label file.
    for f in (tmp_path / "l").glob("*.txt"):
        assert any(line.startswith("12 0.5") for line in f.read_text().splitlines())


def test_spun_token_is_a_coin_with_a_side():
    import random

    from bssmacro.training import synth

    icon = np.zeros((64, 64, 4), np.uint8)
    yy, xx = np.ogrid[:64, :64]
    icon[(yy - 32) ** 2 + (xx - 32) ** 2 <= 32 ** 2] = (240, 200, 20, 255)
    rng = random.Random(0)
    shapes = [synth.spin(icon, rng, 40).shape for _ in range(30)]
    assert all(max(h, w) <= 48 for h, w, _ in shapes)
    assert min(min(h, w) for h, w, _ in shapes) < 25    # some nearly edge-on


def test_crops_keep_held_out_frames_apart(tmp_path):
    from bssmacro.core.vision import cv2
    from bssmacro.training import crops

    frames, labels = tmp_path / "frames", tmp_path / "labels"
    frames.mkdir(), labels.mkdir()
    for i, name in enumerate(("clover_1", "clover_2", "rose_9")):       # one full-size screenshot
        shape = (1529, 2560, 3) if i == 1 else (764, 1280, 3)
        cv2.imwrite(str(frames / f"{name}.jpg"), np.full(shape, 60 + 60 * i, np.uint8))
        (labels / f"{name}.txt").write_text("11 0.5 0.5 0.05 0.05\n")
    (tmp_path / "held_out.txt").write_text("rose_9.jpg\n")
    data = crops.build(tmp_path / "out", count=7, frame_dir=frames, label_dir=labels,
                       icon_dir=tmp_path / "none")
    made = sorted((tmp_path / "out" / "images" / "train").iterdir())
    assert len(made) == 7
    assert all(cv2.imread(str(f)).shape == (640, 640, 3) for f in made)
    assert max(cv2.imread(str(f)).mean() for f in made) < 150     # never the held-out frame
    val = sorted(f.name for f in (tmp_path / "out" / "images" / "val").iterdir())
    assert len(val) == 4 and all(n.startswith("rose_9_") for n in val)
    assert "target practice" in data.read_text()


def test_onnx_detector_takes_a_wide_input(monkeypatch):
    from bssmacro.core import tokens

    net = FakeNet([[0] * 6])
    monkeypatch.setattr(tokens.cv2.dnn, "readNetFromONNX", lambda p: net)
    det = tokens.OnnxTokenDetector("none.onnx", input_size=(768, 1280))
    img, r, px, py = det.letterbox(np.zeros((1529, 2560, 3), np.uint8))
    assert img.shape == (768, 1280, 3) and r == pytest.approx(0.5, abs=0.01) and px == 0


def test_precise_mark_rings_are_drawn_only_when_asked_for(tmp_path):
    cv2 = pytest.importorskip("cv2")
    from bssmacro.training import synth

    (tmp_path / "honey").mkdir()
    cv2.imwrite(str(tmp_path / "honey" / "a.png"), np.full((32, 32, 3), 200, np.uint8))
    assert CLASSES.index("precise mark") not in synth.load_icons(tmp_path)
    (tmp_path / "precise mark").mkdir()
    rings = synth.load_icons(tmp_path)[CLASSES.index("precise mark")]
    assert rings and all(r.shape[2] == 4 for r in rings)
    ring = rings[0]
    # Four arcs round an empty middle.
    assert ring[64, 64, 3] == 0 and ring[:, :, 3].max() == 255
    flat = synth.spin(ring, random.Random(1), 100, flat=True)
    assert flat.shape[0] < flat.shape[1]


@pytest.mark.builtin_model
def test_the_built_in_token_model_loads_and_looks():
    pytest.importorskip("cv2")
    from bssmacro.core import tokens

    det = tokens.create_detector("", "blue")
    assert isinstance(det, tokens.OnnxTokenDetector) and det.classes == CLASSES
    assert det.detect(np.full((764, 1280, 3), 90, np.uint8)) == []


@pytest.mark.builtin_model
@pytest.mark.parametrize("trouble", ["broken install", "fails on a picture"])
def test_the_token_finder_falls_back_to_opencv(monkeypatch, trouble):
    pytest.importorskip("cv2")
    import sys
    import types

    from bssmacro.core import tokens

    class Session:
        def get_providers(self):
            return ["DmlExecutionProvider"]

        def get_inputs(self):
            return [types.SimpleNamespace(name="images")]

        def run(self, *_):
            raise RuntimeError("device removed")

    if trouble == "broken install":     # what two runtime packages leave behind
        monkeypatch.setitem(sys.modules, "onnxruntime", types.ModuleType("onnxruntime"))
    else:
        monkeypatch.setattr(tokens, "_ort_session", lambda _p: Session())
    det = tokens.create_detector("", "blue")
    assert det.detect(np.full((764, 1280, 3), 90, np.uint8)) == []
    assert det.session is None and det.net is not None


def test_only_one_onnx_runtime_is_ever_required():
    from pathlib import Path
    lines = (Path(__file__).parent.parent / "requirements.txt").read_text().splitlines()
    names = [ln.split(">")[0] for ln in lines if ln.startswith("onnxruntime")]
    assert names == ["onnxruntime-directml"]
