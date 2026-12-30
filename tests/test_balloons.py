"""A blue hive's balloons over the field, and the tokens that fill them."""

import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from bssmacro.config import Config
from bssmacro.core import vision
from bssmacro.core.balloons import find_balloons
from bssmacro.core.tokens import Token, look_again, priorities_for
from bssmacro.tasks.roam import Roamer
from bssmacro.training import land, sim

DATA = Path(__file__).parent / "data" / "balloons"


def picture(name):
    return vision.cv2.imread(str(DATA / name))[..., ::-1].copy()


# ------------------------------------------------------------------- seeing
@pytest.mark.parametrize("name, blue, gold", [
    ("night.jpg", [(1032, 100), (1041, 205), (850, 438), (880, 523)], [(908, 168), (703, 522)]),
    ("many.jpg", [(281, 55), (522, 103), (411, 275), (588, 440), (460, 171)], [(194, 298), (706, 473)]),
])
def test_balloons_are_found_by_the_bar_in_their_middle(name, blue, gold):
    """andrew's Pine Tree, Dec 25, smeared so that no player's name can be read."""
    found = find_balloons(picture(name))
    for colour, spots in (("blue", blue), ("gold", gold)):
        those = [(b.x, b.y) for b in found if b.colour == colour]
        assert len(those) == len(spots)
        assert all(min(math.dist(s, t) for t in those) < 12 for s in spots)


@pytest.mark.parametrize("field", ["pine tree", "blue flower", "sunflower"])
def test_a_field_without_balloons_has_none(field):
    pretend = land.LandField(field, Config(), sim.World.live(night=0.0, storm=0.0), 1)
    assert find_balloons(pretend.frame()) == []


def test_the_tokens_that_fill_the_balloons_get_their_name():
    cut = picture("inflate.png")
    h, w = cut.shape[:2]
    t, = look_again(cut, [Token(w // 2, h // 2, w // 2, "generic", 0.5)])
    assert t.kind == "inflate balloons"
    cfg = Config()
    cfg.ai.hive_color = "blue"
    prio = priorities_for(cfg.ai)
    assert prio["blue boost"] < prio[t.kind] < prio["token link"]


def test_a_frog_is_no_token():
    cut = picture("frog.png")
    h, w = cut.shape[:2]
    assert look_again(cut, [Token(w // 2, h // 2, w // 2, "generic", 0.5)]) == []
    named = [Token(w // 2, h // 2, w // 2, "haste", 0.5)]
    assert look_again(cut, named) == named


# ------------------------------------------------------------------ playing
def roamer(balloons):
    r = Roamer.__new__(Roamer)
    r.balloons, r.shaded, r.by_balloons = balloons, [], 1.0
    return r


def test_balloons_are_remembered_for_a_while_and_counted_once():
    r = roamer([(0.0, 0.0, 10.0), (40.0, 0.0, 1.0)])
    r._balloons(SimpleNamespace(balloons=[(3.0, 0.0), (15.0, 0.0)], at=11.0), (1.0, 0.0))
    assert sorted(b[:2] for b in r.balloons) == [(4.0, 0.0), (16.0, 0.0)]       # one is long gone
    assert r._by_balloons(10.0, 0.0) == 2 and r._by_balloons(30.0, 0.0) == 1 and r._by_balloons(60.0, 0.0) == 0
    r._balloons(SimpleNamespace(balloons=None, at=12.0), (1.0, 0.0))            # a look that didn't look for them
    assert len(r.balloons) == 2


@pytest.mark.parametrize("colour, sees", [("blue", True), ("white", False), ("red", False), ("mixed", False)])
def test_only_a_blue_hive_looks_for_balloons(monkeypatch, colour, sees):
    from bssmacro.tasks import roam

    looks = []
    monkeypatch.setattr(roam, "find_balloons", lambda f: looks.append(1) or [])
    cfg = Config()
    cfg.ai.hive_color = colour
    sim.run_trip("pine tree", cfg, sim.World.live(balloons=3), 0.15, 1)
    assert bool(looks) == sees


def test_a_mixed_hive_looks_for_balloons_once_it_has_shown_it_makes_them(monkeypatch):
    from bssmacro.tasks import roam

    looks = []
    monkeypatch.setattr(roam, "find_balloons", lambda f: looks.append(1) or [])
    monkeypatch.setitem(sim.HIVE_DROPS, "mixed", {"inflate balloons": 1})
    cfg = Config()
    cfg.use_hive("mixed")
    sim.run_trip("pine tree", cfg, sim.World.mixed(), 0.5, 1)
    assert looks
    r = roamer([(0.0, 0.0, 10.0)])
    whole = r._shade(0.0, 0.0) - 1
    r.by_balloons = roam.Roamer.BY_BALLOONS["mixed"]
    assert 0 < r._shade(0.0, 0.0) - 1 < whole


def test_a_trip_among_balloons_stays_near_them(caplog):
    cfg = Config()
    cfg.use_hive("blue")
    world = sim.World.live(balloons=4, precise=False)
    with caplog.at_level("INFO"):
        s = sim.run_trip("pine tree", cfg, world, 1.0, 5)
    assert "Balloons: beside" in caplog.text
    assert s.left == s.lost == 0 and s.shade > 20
