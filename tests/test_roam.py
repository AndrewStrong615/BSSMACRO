"""The field map read from the overview camera, and the continuous walk."""

import math

import numpy as np
import pytest

from bssmacro.core import vision
from bssmacro.core.fieldmap import FieldMap
from bssmacro.core.tokens import Token
from bssmacro.tasks.roam import TokenMemory
from bssmacro.training import sim

pytest.importorskip("cv2")


@pytest.fixture(autouse=True)
def overview():
    vision.set_view("overview")
    yield
    vision.set_view("tilted")


def field_frame(left=-20, right=24, up=16, down=-30, hole=None, w=1280, h=764):
    """Flowers on green between those sides (studs from the player), flat grass outside."""
    k = 2560 / w * 0.057
    x = (np.arange(w) - w / 2) * k
    z = (h / 2 - np.arange(h)) * k
    xx, zz = np.meshgrid(x, z)
    img = np.empty((h, w, 3), np.uint8)
    img[:] = (90, 170, 97)
    inside = (xx > left) & (xx < right) & (zz > down) & (zz < up)
    img[inside] = (58, 150, 72)
    flower = inside & (((xx % 4) - 2) ** 2 + ((zz % 4) - 2) ** 2 < 1.3 ** 2)
    img[flower] = (230, 235, 225)
    if hole:
        img[(xx - hole[0]) ** 2 + (zz - hole[1]) ** 2 < hole[2] ** 2] = (110, 80, 60)
    return img


def seen(frame, pose=(0.0, 0.0), looks=4, m=None):
    m = m or FieldMap((104, 104))
    for _ in range(looks):
        m.observe(frame, pose, 0.0)
    return m


def test_the_map_finds_the_fields_edges():
    m = seen(field_frame())
    for x, z in ((0, 0), (-16, 0), (20, 0), (0, 12), (0, -26)):
        assert m.is_safe(x, z), (x, z)
    for x, z in ((-20, 0), (25, 0), (0, 17), (30, 30)):
        assert not m.is_safe(x, z), (x, z)


def test_the_map_is_kept_where_the_saturator_is():
    # Seen from 10 studs to the right, the same edges are 10 studs nearer or farther.
    m = seen(field_frame(left=-30, right=14), pose=(10.0, 0.0))
    assert m.is_safe(-16, 0) and m.is_safe(20, 0)
    assert not m.is_safe(-22, 0) and not m.is_safe(26, 0)


def test_a_close_up_look_doesnt_spoil_the_map():
    m = seen(field_frame())
    before = m.votes.copy()
    assert not m.observe(field_frame(left=2, right=60, up=2, down=-60), (0, 0), 0.0)
    assert (m.votes == before).all()


def test_routes_go_round_the_stump():
    m = seen(field_frame(hole=(4, 0, 5)))
    assert not m.is_safe(4, 0)
    path = m.route((-8, 0), (16, 0))
    here = (-8, 0)
    for spot in path:
        n = 20
        for i in range(1, n + 1):
            x = here[0] + (spot[0] - here[0]) * i / n
            z = here[1] + (spot[1] - here[1]) * i / n
            assert math.hypot(x - 4, z) > 4.0
        here = spot
    assert here == (16, 0)


def test_blocked_squares_open_again_later():
    m = seen(field_frame())
    m.block(0, 0, ("d",))
    assert not m.is_safe(4, 0) and m.is_safe(-4, 0)
    m.observe(field_frame(), (0, 0), m.BLOCK_SECONDS + 1)
    assert m.is_safe(4, 0)


def test_grass_at_our_feet_sends_us_to_the_flowers_beside_us():
    m = seen(field_frame(left=8, right=50))
    x, z = m.nearest_safe(0, 0)
    assert 8 < x < 16


def test_a_token_counts_once_and_a_fake_is_dropped():
    mem = TokenMemory()
    everywhere = lambda x, z: True      # noqa: E731
    tok = Token(0, 0, 8, "honey", 0.9)
    mem.look([(10, 0, tok)], 1.0, everywhere)
    mem.look([(10.8, 0.3, tok)], 1.4, everywhere)
    assert len(mem.spots) == 1 and mem.spots[0].hits == 2
    assert [s.kind for s in mem.touched(10, 0, 2.0)] == ["honey"]
    mem.look([(10, 0, tok)], 2.4, everywhere)       # still fading out
    assert not mem.spots and not mem.duds
    mem.look([(10, 0, tok)], 4.0, everywhere)       # still there: it never was one
    assert not mem.spots and len(mem.duds) == 1


@pytest.mark.parametrize("name, world", [
    ("clover", sim.World(obstacle=7.0, walls="wa")),
    ("pine tree", sim.World(signs=5, hidden=0.5, speed_error=0.1)),
])
def test_the_walk_stays_in_and_keeps_moving(name, world):
    score = sim.run_trip(name, world=world, minutes=0.7, seed=3)
    assert score.lost == 0
    assert score.off_field_share < 1.0
    assert score.takes > 75
    assert score.standing / score.seconds < 0.1
    assert score.stops <= 4


def test_falling_into_another_field_ends_the_trip():
    from types import SimpleNamespace

    from bssmacro.tasks.gather import LeaveField
    from bssmacro.tasks.roam import Roamer

    r = SimpleNamespace(elsewhere=None, ELSEWHERE_SECONDS=8.0)
    Roamer._fell(r, False, False, 0.0)          # saturator hidden, ground still fits
    Roamer._fell(r, False, True, 10.0)
    Roamer._fell(r, True, False, 12.0)          # seen again: we never left
    Roamer._fell(r, False, False, 30.0)
    Roamer._fell(r, False, True, 31.0)
    Roamer._fell(r, False, False, 38.0)
    with pytest.raises(LeaveField):
        Roamer._fell(r, False, False, 40.0)
