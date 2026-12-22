import numpy as np

from bssmacro.__main__ import main
from bssmacro.config import Config
from bssmacro.core.tokens import Token
from bssmacro.core.vision import cv2
from bssmacro.training import dataset as ds
from bssmacro.training import replay


def box(kind, x, y, r=20):
    return ds.Box(ds.class_index(kind), x - r, y - r, x + r, y + r)


def test_scores_misses_names_and_false_ones():
    ai = Config().ai
    frame = np.full((720, 1280, 3), 120, np.uint8)
    score = replay.FrameScore()
    boxes = [box("blue boost", 660, 380), box("honey", 600, 400), box("honey", 100, 200)]
    found = [Token(663, 382, 18, "blue boost"), Token(601, 399, 18, "treat"),
             Token(900, 600, 18, "honey")]
    replay.score_frame(frame, boxes, found, ai, score)
    assert score.tokens == {"blue boost": 1, "honey": 2}
    assert score.found == {"blue boost": 1, "honey": 1}
    assert score.named["honey"] == 0 and score.false == {"honey": 1}
    assert (score.choices, score.right_choice) == (1, 1)
    # Missing the boost and taking the honey next to it isn't the right choice.
    replay.score_frame(frame, boxes, found[1:], ai, score)
    assert (score.choices, score.right_choice) == (2, 1)
    assert "2 labelled frames" in score.report()


def test_replay_command(tmp_path, capsys):
    frames, labels = tmp_path / "f", tmp_path / "l"
    frames.mkdir()
    p = frames / "clover_1.jpg"
    cv2.imwrite(str(p), np.full((720, 1280, 3), 120, np.uint8))
    ds.write_labels(p, [box("honey", 640, 300)], (1280, 720), labels)
    assert main(["replay", "clover", "--frames", str(frames), "--labels", str(labels),
                 "--trips", "1", "--minutes", "0.2", "--workers", "1"]) == 0
    out = capsys.readouterr().out
    assert "1 labelled frames, 1 tokens" in out and "clover" in out
