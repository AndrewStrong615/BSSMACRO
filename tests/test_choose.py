"""Where the walk goes: the Precise Bee's rings, and rounds through the tokens."""

import math
from pathlib import Path

import numpy as np
import pytest

from bssmacro.core import vision
from bssmacro.tasks.choose import Buffs, Precision, Tours, walk

cv2 = pytest.importorskip("cv2")

PIECE = 140
# Cut from the live rounds of Dec 22: five rings, then a balloon, goo twice and
# a pink mushroom, which have the purple ring's colour. Then three orange rings
# under beams of light, missed at first, and a token's black ring on tan ground.
PIECES = ["orange", "purple", "purple", "purple", "orange", None, None, None, None,
          "orange", None, "orange", "orange"]


def _screen(n: int, at=(500, 300)) -> np.ndarray:
    strip = cv2.imread(str(Path(__file__).parent / "data" / "rings.png"))[:, :, ::-1]
    frame = np.full((764, 1280, 3), (60, 150, 75), np.uint8)
    x, y = at
    frame[y:y + PIECE, x:x + PIECE] = strip[:, n * PIECE:(n + 1) * PIECE]
    return frame


@pytest.mark.parametrize("n", range(len(PIECES)))
def test_live_rings_are_told_from_goo_and_balloons(n):
    from bssmacro.core.rings import find_rings

    found = find_rings(_screen(n))
    assert [r.colour for r in found] == ([PIECES[n]] if PIECES[n] else [])
    for r in found:
        assert math.hypot(r.x - 570, r.y - 370) < 6


@pytest.mark.parametrize("zoom", [1.08, 1.29, 1.45])
def test_rings_are_found_with_the_camera_too_close(zoom):
    # Live it stayed 1.29 times too close for a whole trip on cactus (Dec 23).
    from bssmacro.core.rings import find_rings

    move = np.float32([[zoom, 0, 570 * (1 - zoom)], [0, zoom, 370 * (1 - zoom)]])
    for n, colour in enumerate(PIECES):
        close = cv2.warpAffine(_screen(n), move, (1280, 764), flags=cv2.INTER_CUBIC)
        assert [r.colour for r in find_rings(close, zoom)] == ([colour] if colour else []), n


def test_a_ring_is_placed_by_the_overview_cameras_scale(monkeypatch):
    from bssmacro.core.rings import Ring, studs_from_us

    v = vision.VIEWS["overview"]
    per_px = v["studs_per_pixel"] * 2
    right, up = studs_from_us(Ring(740, 282, "orange", 0.5), (764, 1280))
    assert (right, up) == pytest.approx((100 * per_px, 100 * per_px))


RINGS = [(10.0, 0.0, "orange"), (20.0, 10.0, "orange"), (30.0, 0.0, "purple")]


def _run(p: Precision, rings, now: float, speed: float = 50.0) -> float:
    """See ``rings``, walk over what's planned, and let them go."""
    here, seen, left = (0.0, 0.0), now, list(rings)
    while now < seen + 2.4:
        p.look(left, now)
        plan = p.plan(here, (0, 0), speed, now)
        if plan:
            to = plan[0].x, plan[0].z
            d = math.dist(here, to)
            step = min(d, speed * 0.05)
            new = (here[0] + (to[0] - here[0]) * step / d, here[1] + (to[1] - here[1]) * step / d)
        else:
            new = here
        now += 0.05
        for r in p.walked(here, *new, now):
            left.remove((r.x, r.z, r.colour))       # it turns green
        here = new
    now += 1.0
    p.look([], now)
    return now


def test_all_three_rings_give_a_stack():
    p = Precision()
    now = _run(p, RINGS, 100.0)
    assert (p.have(now), p.sets, p.marks) == (1, 1, 0)


def test_with_ten_stacks_only_the_purple_ring_is_walked_over():
    p = Precision(stacks=10, at=100.0)
    now = _run(p, [(0.0, 12.0, "orange"), (20.0, 10.0, "orange"), (30.0, 0.0, "purple")], 110.0)
    assert (p.have(now), p.sets, p.marks) == (10, 0, 1)


def test_ten_stacks_are_renewed_before_they_run_out():
    p = Precision(stacks=10, at=100.0)
    now = _run(p, RINGS, 145.0)
    assert (p.have(now), p.sets, p.marks) == (10, 1, 0)
    assert p.have(now + 55) == 10
    assert p.have(now + 61) == 0


def test_a_ring_that_keeps_its_colour_wasnt_walked_over():
    """We were a few studs off where we thought: go back for it."""
    p = Precision()
    p.look(RINGS[:1], 10.0)
    assert p.walked((8.0, 0.0), 11.0, 0.0, 10.1)
    p.look([(16.0, 0.0, "orange")], 10.2)
    assert p.plan((11.0, 0.0), (0, 0), 50.0, 10.2) == []        # the picture may be from before
    p.look([(16.0, 0.0, "orange")], 10.4)
    assert [r.x for r in p.plan((11.0, 0.0), (0, 0), 50.0, 10.4)] == [16.0]


def test_rings_out_of_reach_are_left():
    p = Precision()
    p.look([(90.0, 0.0, "orange"), (100.0, 0.0, "orange"), (110.0, 0.0, "purple")], 10.0)
    assert p.plan((0.0, 0.0), (0, 0), 30.0, 10.0) == []


def test_the_last_ring_is_gone_for_as_long_as_it_lies_there():
    p = Precision()
    for now in (10.0, 10.5, 11.0):
        p.look([(40.0, 0.0, "purple")], now)
    assert p.plan((0.0, 0.0), (1, 0), 40.0, 11.2)               # there at 12.3, gone at 12.5
    p.look([(40.0, 0.0, "purple")], 11.7)
    assert p.plan((0.0, 0.0), (1, 0), 40.0, 11.7)               # a little late: it may still be there
    p.look([(40.0, 0.0, "purple")], 12.1)
    assert not p.plan((0.0, 0.0), (1, 0), 40.0, 12.1)


def test_a_ring_the_keys_already_take_us_over_isnt_waited_for():
    p = Precision()
    p.look([(10.0, 0.0, "orange"), (10.0, 20.0, "orange")], 10.0)
    p.walked((0.0, 0.0), 5.0, 0.0, 10.1)
    assert [r.z for r in p.plan((8.0, 0.0), (1, 0), 40.0, 10.1)] == [20.0]
    assert [r.z for r in p.plan((6.0, 0.0), (1, 0), 40.0, 10.1)] == [0.0, 20.0]


def test_rings_land_a_moment_after_target_practice_is_picked_up():
    p = Precision()
    assert not p.landing(10.0)
    p.due = 10.0
    p.look(RINGS[:2], 10.4)
    assert p.landing(10.5)              # one is still to come
    p.look(RINGS, 10.6)
    assert not p.landing(10.7)
    p.due = 20.0
    assert p.landing(21.0) and not p.landing(21.3)


def test_what_comes_down_later_is_worth_less_than_what_lies_there():
    t = Tours()
    lob, boost = object(), object()
    tokens = [(lob, 10.0, 0.0, t.worth(110)), (boost, -10.0, 0.0, t.worth(100))]
    assert t.plan(tokens, (0.0, 0.0), (0, 0), 40.0).order[0] is lob
    assert t.plan(tokens, (0.0, 0.0), (0, 0), 40.0, ready={id(lob): 2.0}).order[0] is boost


def test_a_tour_takes_the_best_token_first_and_cheap_ones_on_the_way():
    t = Tours()
    tokens = [("honey", 10.0, 0.0, t.worth(40)), ("boost", 20.0, 0.0, t.worth(100)),
              ("treat", -8.0, 0.0, t.worth(35))]
    assert t.plan(tokens, (0.0, 0.0), (1, 0), 40.0).order == ["honey", "boost", "treat"]


def test_a_cheap_token_behind_us_isnt_worth_turning_round_for():
    t = Tours()
    tokens = [("honey", -6.0, 0.0, t.worth(40)), ("boost", 25.0, 0.0, t.worth(100))]
    assert t.plan(tokens, (0.0, 0.0), (1, 0), 40.0).order[0] == "boost"


def test_target_practice_comes_first_then_links_then_the_rest():
    from bssmacro.config import Config
    from bssmacro.core.tokens import priorities_for

    t, prio = Tours(), priorities_for(Config().ai)
    spots = {"red boost": (15.0, 0.0), "token link": (-20.0, 0.0), "target practice": (0.0, 25.0)}
    tokens = [(k, *at, t.worth(prio[k])) for k, at in spots.items()]
    assert t.plan(tokens, (0.0, 0.0), (0, 0), 40.0).order[0] == "target practice"
    assert t.plan(tokens[:2], (0.0, 0.0), (0, 0), 40.0).order[0] == "token link"


def test_walking_goes_along_diagonals_and_straights():
    assert walk((0, 0), (3, 10)) == pytest.approx(7 + 3 * math.sqrt(2))


def test_the_buff_bar_has_the_last_word_on_stacks():
    p = Precision(stacks=3, at=0.0)
    p.bar(0, 0.0, 1.0)
    assert p.have(1.0) == 3         # never seen the icon: go by our count
    p.bar(10, 60.0, 2.0)
    assert p.have(2.0) == 10 and p.marks_only(2.0)
    p.bar(0, 0.0, 4.0)
    assert p.have(4.0) == 10        # the bar is shifting
    p.bar(0, 0.0, 8.0)
    assert p.have(8.0) == 0
    p.bar(10, 20.0, 80.0)
    assert p.have(80.0) == 10 and not p.marks_only(80.0)    # time for a full set again


def test_a_full_looking_icon_does_not_make_the_stacks_last_longer():
    p = Precision()
    p.bar(9, 60.0, 0.0)
    p.bar(10, 60.0, 5.0)            # one more: a full set just now
    for t in range(6, 29):
        p.bar(10, 60.0, float(t))   # the red pepper shines through
    assert p.marks_only(29.0) and not p.marks_only(31.0)
    p.stacked_at = 41.0             # a full set of ours
    p.bar(10, 25.0, 41.5)           # the bar from before it
    assert p.marks_only(42.0)
    p.bar(10, 20.0, 50.0)           # it wasn't one after all
    assert p.have(50.0) == 10 and not p.marks_only(50.0)


def test_one_misread_count_is_not_a_new_start():
    p = Precision()
    p.bar(9, 60.0, 0.0)
    p.bar(10, 60.0, 5.0)
    p.bar(1, 60.0, 20.0)
    assert p.have(20.0) == 10
    p.bar(10, 60.0, 21.0)
    assert not p.marks_only(31.0)       # no new stack since 5.0
    for t in (32.0, 33.0, 34.0):
        p.bar(2, 60.0, t)
    assert p.have(34.0) == 2            # said three times: so it is


def test_a_ring_that_comes_into_view_late_is_of_the_same_throw():
    # Live on stump, Dec 22: the purple ring lay past the edge of the screen,
    # was seen 2.3 s after the orange ones and passed for another throw.
    p = Precision()
    for now in (0.0, 0.5, 1.0, 1.5):
        p.look(RINGS[:2], now)
    p.look(RINGS, 2.0)
    assert p.thrown == 1 and len(p.throws[0].rings) == 3


def test_matching_only_where_the_colour_is_misses_nothing():
    from bssmacro.core import rings

    mask = np.random.default_rng(1).random((382, 640)).astype(np.float32)
    mask[:, 200:] *= mask[:, 200:] > 0.9        # a crowded side and a nearly empty one
    cv2.ellipse(mask, (500, 200), (17, 17), 0, 0, 300, 1.0, 5)
    kernels = [rings._kernel(r, 6.0) for r in (16.0, 18.0, 20.0)]
    whole = np.max([cv2.filter2D(mask, -1, k, borderType=cv2.BORDER_CONSTANT) for k in kernels], axis=0)
    quick = rings._matches(mask, kernels, 0.2)
    there = whole >= 0.2
    assert there.any() and np.allclose(quick[there], whole[there], atol=1e-4)
    assert (quick[~there] < 0.2001).all() and (quick == -1).any()


def test_the_log_says_what_became_of_a_throw(caplog):
    caplog.set_level("DEBUG")
    _run(Precision(), RINGS, 0.0)
    line = next(r.getMessage() for r in caplog.records if "A throw of rings" in r.getMessage())
    assert "orange 10 studs off" in line and "purple 30 studs off" in line and "on it at" in line


def test_a_ring_beside_the_hotbar_is_seen():
    # The strip was black for the ground checks' sake, and one ring in 16 lay there (live, Dec 22).
    from bssmacro.core.rings import find_rings

    frame = _screen(0, at=(200, 610))
    vision.set_view("overview")
    try:
        whole = vision.flatten(frame, whole=True)
        assert [r.colour for r in find_rings(whole)] == ["orange"]
        assert not find_rings(vision.above_hotbar(whole))
        off = np.abs(vision.above_hotbar(whole).astype(int) - vision.flatten(frame)).max(axis=(1, 2))
        assert np.count_nonzero(off) <= 1       # the ground checks get what they always got
    finally:
        vision.set_view("tilted")


def test_a_ring_that_is_covered_for_a_moment_is_still_gone_for():
    """Live, Dec 23: the last ring was out of sight for 0.6 seconds, passed for
    gone, and we turned off for another token right before it."""
    p = Precision()
    p.look(RINGS, 10.0, lambda x, z: True)
    p.walked((8.0, 0.0), 12.0, 2.0, 10.3)
    p.walked((12.0, 2.0), 20.0, 10.0, 10.6)
    for now in (10.3, 10.6, 10.9):
        p.look([], now, lambda x, z: True)
    assert [r.colour for r in p.plan((20.0, 10.0), (0, 0), 30.0, 11.0)] == ["purple"]
    p.walked((20.0, 10.0), 30.0, 0.0, 11.5)
    p.look([], 13.0)
    assert p.sets == 1


def test_a_ring_that_isnt_there_is_given_up():
    p = Precision()
    p.look(RINGS[2:], 10.0, lambda x, z: True)
    for now in (10.2, 10.4, 10.6, 10.8):
        assert p.plan((0.0, 0.0), (0, 0), 50.0, now)
        p.look([], now, lambda x, z: True)
    assert not p.plan((0.0, 0.0), (0, 0), 50.0, 10.8)


def test_a_ring_off_the_screen_isnt_taken_for_gone():
    p = Precision()
    p.look(RINGS[2:], 10.0, lambda x, z: True)
    for now in (10.2, 10.4, 10.6, 10.8, 11.0):
        p.look([], now, lambda x, z: False)
    assert p.plan((0.0, 0.0), (0, 0), 50.0, 11.0)


def test_we_stay_a_second_at_the_last_ring_of_a_set_only():
    p = Precision()
    p.look(RINGS, 10.0)
    p.walked((8.0, 0.0), 12.0, 0.0, 10.2)
    p.walked((18.0, 8.0), 20.0, 10.0, 10.5)
    assert p.staying(10.5) is None
    p.walked((28.0, 2.0), 30.0, 0.0, 10.8)
    assert p.staying(11.7) == (30.0, 0.0) and p.staying(11.9) is None


def test_with_ten_stacks_we_stay_at_the_purple_ring():
    p = Precision(stacks=10, at=5.0)
    p.look(RINGS, 10.0)
    p.walked((8.0, 0.0), 12.0, 0.0, 10.2)
    assert p.staying(10.2) is None
    p.walked((28.0, 0.0), 30.0, 0.0, 10.6)
    assert p.staying(10.7) == (30.0, 0.0)


def test_a_third_ring_we_havent_seen_is_looked_for():
    p = Precision()
    p.look(RINGS[:2], 10.0)
    assert not p.missing(10.1)          # first the two that lie there
    p.walked((8.0, 0.0), 12.0, 0.0, 10.2)
    p.walked((18.0, 8.0), 20.0, 10.0, 10.5)
    assert p.missing(10.6) and not p.missing(12.6)


def _beams(name: str):
    from bssmacro.core.rings import find_rings, purple_beam

    picture = cv2.imread(str(Path(__file__).parent / "data" / "beams" / f"{name}.jpg"))[:, :, ::-1]
    whole = vision.flatten(picture.copy(), whole=True)
    rings = find_rings(whole)
    assert {r.colour for r in rings} == {"orange"}
    return purple_beam(whole, rings), purple_beam(whole, [])


@pytest.mark.parametrize("name, at, way", [
    ("covered", (1118, 231), (0.57, -0.82)),    # under a snail's shell on stump
    ("above", (635, 110), (-0.50, -0.87)),      # half past the top edge on dandelion
    ("edge", (1156, 350), (0.62, -0.78)),       # half past the right one on cactus
])
def test_a_beam_leads_to_the_purple_ring_that_isnt_in_sight(name, at, way, monkeypatch):
    # From the live rounds of Dec 22: only orange rings show, and the third was never found.
    monkeypatch.setitem(vision._VIEW, "name", "overview")
    beam, without = _beams(name)
    assert math.dist((beam.x, beam.y), at) < 12
    assert beam.way == pytest.approx(way, abs=0.03)
    assert without is None              # no telling the ring's end from the bee's


def test_the_end_of_a_beam_is_gone_for_like_a_ring():
    p = Precision()
    p.look(RINGS[:2], 10.0)
    p.beam(28.0, 1.0, False, 10.0)
    assert [r.colour for r in p.plan((0.0, 0.0), (0, 0), 50.0, 10.0)].count("purple") == 1
    p.look(RINGS, 10.2)                 # there it is itself: no second one
    assert len(p.throws) == 1 and len(p.throws[0].rings) == 3
    purple = p.throws[0].rings[2]
    assert (purple.x, purple.z, purple.beam) == (30.0, 0.0, "")


def test_where_a_beam_goes_out_of_sight_isnt_the_ring_yet():
    p = Precision()
    p.look(RINGS[:2], 10.0)
    p.beam(20.0, 0.0, True, 10.0)
    assert not p.walked((18.0, 0.0), 20.0, 0.0, 10.3)
    assert not any(r.colour == "purple" for r in p.plan((20.0, 0.0), (0, 0), 50.0, 10.3))
    p.look(RINGS[:2], 10.4)
    p.beam(30.0, 0.0, False, 10.4)      # it leads on to there
    assert p.walked((28.0, 0.0), 30.0, 0.0, 10.6)


def test_a_beam_without_a_throw_is_nothing():
    p = Precision()
    p.beam(20.0, 0.0, False, 10.0)
    assert not p.throws and not p.plan((0.0, 0.0), (0, 0), 50.0, 10.0)


def test_a_buff_that_still_runs_isnt_worth_another_token():
    b = Buffs("white")
    assert not b.enough("baby love", 100.0) and not b.enough("honey", 100.0)
    b.took("baby love", 100.0)
    assert b.enough("baby love", 110.0) and not b.enough("melody", 110.0)
    assert not b.enough("baby love", 124.0)         # time to fetch the next


def test_focus_is_worth_it_until_ten_stacks_and_again_before_they_run_out():
    b = Buffs("white")
    for i in range(9):
        b.took("focus", 100.0 + i)
        assert not b.enough("focus", 100.0 + i)
    b.took("focus", 109.0)
    assert b.enough("focus", 115.0) and not b.enough("focus", 123.0)
    b.took("focus", 140.0)                          # they had run out: one again
    assert not b.enough("focus", 141.0)


def test_a_boost_is_for_flowers_of_its_colour():
    assert Buffs("white").enough("red boost", 0.0) and Buffs("red").enough("blue boost", 0.0)
    assert not Buffs("red").enough("red boost", 0.0) and not Buffs("mixed").enough("red boost", 0.0)


def test_rings_that_never_give_a_stack_are_left_alone():
    """On a blue hive without a Precise Bee we ran to 584 of them in an evening (live, Dec 25)."""
    p, now = Precision(), 100.0
    for _ in range(p.NOT_OURS):
        assert p.ours(now)
        now = _run(p, RINGS[:1], now) + 3.0
    assert not p.ours(now)
    p.due = now                         # we did pick up a Target Practice token
    assert p.ours(now + 1) and not p.ours(now + 10)
    p.bar(1, 60.0, now + 11)            # and the buff bar shows it was ours
    assert p.ours(now + 12)


def test_a_new_trip_tries_the_rings_again():
    p, now = Precision(), 100.0
    for _ in range(p.NOT_OURS):
        now = _run(p, RINGS[:1], now) + 3.0
    p.new_trip()
    for _ in range(p.AGAIN):
        assert p.ours(now)
        now = _run(p, RINGS[:1], now) + 3.0
    assert not p.ours(now)


def test_our_own_rings_are_never_given_up():
    p, now = Precision(), 100.0
    for n in range(3 * p.NOT_OURS):
        now = _run(p, RINGS if n % 6 == 0 else RINGS[:1], now) + 3.0
        assert p.ours(now)
