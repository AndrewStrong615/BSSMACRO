"""Blooms, their petals and lobs: seeing them, following them, going for them."""

import math
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from bssmacro.config import Config
from bssmacro.core import blooms, vision
from bssmacro.tasks.choose import Tours
from bssmacro.tasks.flying import CAMERA, Air, Flyer, Garden, height, landing, straight
from bssmacro.training import sim

DATA = Path(__file__).parent / "data" / "blooms"
RED, BLUE = 0, 113


def picture(name, at, size):
    """A crop of a live picture (Dec 22, 2560 across) in an otherwise plain one."""
    out = np.full((*size, 3), (60, 120, 50), np.uint8)
    crop = vision.cv2.imread(str(DATA / name))[..., ::-1]
    out[at[1]:at[1] + crop.shape[0], at[0]:at[0] + crop.shape[1]] = crop
    return out


# ------------------------------------------------------------------- seeing
def test_a_bloom_is_read_by_its_sign():
    b, = blooms.find_blooms(picture("bloom.png", (1000, 600), (1440, 2560)))
    assert math.dist((b.x, b.y), (1125, 737)) < 8
    assert b.seconds == pytest.approx(14, abs=1.5) and b.filled < 0.05
    assert {round(c[0], -1) for c in b.colours} == {60, 130}          # green, and one purple


def test_a_plain_field_has_no_bloom():
    assert blooms.find_blooms(picture("petals.png", (1000, 600), (1440, 2560))) == []


def test_flying_petals_are_found_by_the_blooms_colour():
    frame = picture("petals.png", (180, 62), (720, 1280))
    found = blooms.find_petals(frame, (RED,))
    assert len(found) == 3              # and none of the field's many red flowers
    for at in (501, 95), (223, 201), (487, 292):
        assert min(math.dist(at, (p.x, p.y)) for p in found) < 6
    assert blooms.find_petals(frame, (BLUE,)) == []


def test_the_bigger_a_petal_looks_the_higher_it_is():
    assert height(80) == height(blooms.LENGTH) == 0
    assert 0 < height(120) < height(200) < 62


# --------------------------------------------------------------------- lobs
def token(kind="bomb"):
    return SimpleNamespace(kind=kind)


def look(air, places, when, lying=(), taken=()):
    return air.tokens([(x, z, token()) for x, z in places], list(lying), when, lambda x, z: True, taken)


def test_a_token_on_a_line_is_a_lob_and_no_longer_a_token():
    air = Air()
    assert len(look(air, [(0, 0), (20, 20)], 1.0)) == 2
    assert len(look(air, [(3, 1), (20, 20)], 1.3)) == 2
    assert [r[:2] for r in look(air, [(6, 2), (20, 20)], 1.6)] == [(20, 20)]
    lob, = air.flyers
    assert (lob.vx, lob.vz) == pytest.approx((10, 3.33), abs=0.1)
    assert lob.at(1.9) == pytest.approx((9, 3), abs=0.1)
    assert [r[:2] for r in look(air, [(9, 3), (20, 20)], 1.9)] == [(20, 20)]    # still the same one
    assert len(air.flyers) == 1 and air.seen["lob"] == 1


def test_a_lob_from_a_token_we_took_needs_one_look_less():
    air, taken = Air(), [(0.0, 0.0, 1.0)]
    look(air, [(4, 0)], 1.3, taken=taken)
    assert not look(air, [(7, 0)], 1.55, taken=taken)
    assert air.flyers[0].vx == pytest.approx(13, abs=1)


def test_lying_tokens_never_fly():
    air = Air()
    # Three that lie in a row, seen now and then, each half a stud off.
    row = [(0.0, 0.0), (4.0, 0.0), (8.0, 0.0)]
    for i, seen in enumerate([(0, 1), (1, 2), (0, 2), (0, 1, 2), (1,), (2, 0)]):
        off = 0.4 * (-1) ** i
        assert len(look(air, [(row[k][0] + off, row[k][1]) for k in seen], 1 + 0.3 * i)) == len(seen)
    assert not air.flyers


def test_our_own_wrong_place_doesnt_make_lobs():
    air = Air()
    spots = [SimpleNamespace(x=float(x), z=float(z), hits=5) for x, z in ((0, 0), (9, 4), (-7, 12), (3, -11))]
    for i in range(4):                  # all of them drift 1 stud a look
        assert len(look(air, [(s.x + i, s.z) for s in spots], 1 + 0.1 * i, lying=spots)) == 4
    assert not air.flyers


def test_a_lob_counts_as_caught_when_its_gone_after_we_were_under_it():
    air = Air()
    for i in range(3):
        look(air, [(3.0 * i, 0.0)], 1 + 0.3 * i)
    assert not air.step((8.0, -1.0), (8.0, 1.0), 1.8)
    for i in range(4):
        look(air, [], 1.9 + 0.2 * i)
    assert [f.kind for f in air.step((8.0, 1.0), (8.0, 2.0), 2.5)] == ["lob"]
    assert air.caught["lob"] == 1 and not air.flyers


def test_a_flight_is_met_ahead_of_where_it_is():
    air = Air()
    for i in range(3):
        look(air, [(3.0 * i, 0.0)], 1 + 0.3 * i)
    (lob, _left), = air.reachable((16.0, -8.0), 25.0, 1.6, lambda x, z: (x, z))
    assert lob.meet[0] > 7.5
    assert not air.reachable((-90.0, 0.0), 25.0, 1.6, lambda x, z: (x, z))       # too far
    assert not air.reachable((16.0, -8.0), 25.0, 1.6, lambda x, z: None)        # off the field


def test_straight_finds_the_even_motion():
    at, way, off = straight([(0.0, 1.0, 2.0), (1.0, 3.0, 1.0), (3.0, 7.0, -1.0)])
    assert at == pytest.approx((7, -1)) and way == pytest.approx((2, -1)) and off < 1e-6


# ------------------------------------------------------------ blooms, petals
def test_a_bloom_that_goes_while_were_at_it_popped():
    g = Garden()
    g.look([(10.0, 0.0, 15.0, 0.4, (RED,))], 1.0, lambda x, z: True)
    assert g.hues() == ()               # nobody's near it: nothing to look for yet
    g.step((8.0, 0.0), 1.2)
    assert g.hues() == (RED,)
    g.look([], 1.4, lambda x, z: True)
    g.look([], 1.6, lambda x, z: True)
    assert (g.pops, g.flowers, g.hues()) == (1, [], (RED,))
    assert g.threw(20.0, 5.0) and not g.threw(80.0, 5.0)


def test_a_bloom_that_wilts_or_is_far_didnt_pop():
    g = Garden()
    g.look([(10.0, 0.0, 15.0, 0.4, (RED,))], 1.0, lambda x, z: True)
    for t in (1.5, 2.0):
        g.look([], t, lambda x, z: True)
    assert not g.pops and not g.flowers


def test_the_petals_of_a_standing_bloom_dont_fly():
    g = Garden()
    g.look([(10.0, 0.0, 15.0, 0.4, (RED,))], 1.0, lambda x, z: True)
    g.step((8.0, 0.0), 1.2)
    assert not g.threw(12.0, 1.0) and g.threw(20.0, 0.0)


def test_a_white_petal_must_be_seen_to_fly():
    air, still = Air(), Air()
    for i in range(4):
        air.petals([(5.0 + 3 * i, 0.0, 100.0, False)], 1 + 0.2 * i, lambda x, z: True, (0.0, -10.0))
        still.petals([(5.0, 0.0, 100.0, False)], 1 + 0.2 * i, lambda x, z: True, (0.0, -10.0))
    assert air.flyers[0].sure and not still.flyers[0].sure


def seen_from(eye, at, up):
    """Where a thing ``up`` studs over ``at`` seems to lie, from a camera over ``eye``."""
    k = CAMERA / (CAMERA - up)
    return tuple(e + (a - e) * k for e, a in zip(eye, at))


def test_a_petals_height_doesnt_fool_us_about_where_it_comes_down():
    at, bloom = (20.0, 6.0), (5.0, 2.0)
    lines = [((x, -10.0), seen_from((x, -10.0), at, up), 0.0) for x, up in ((0.0, 24.0), (6.0, 16.0), (12.0, 8.0))]
    assert math.dist(lines[0][1], at) > 10      # taken as it looks, we'd have run far past it
    x, z, up = landing(lines, bloom)
    assert math.dist((x, z), at) < 1.5 and up == pytest.approx(8, abs=3)


def test_a_bloom_burst_once_petals_fly_from_it():
    for petals, pops in (0, 0), (1, 0), (2, 1):
        g = Garden()
        g.look([(10.0, 0.0, 15.0, 0.4, (RED,))], 1.0, lambda x, z: True)
        g.step((8.0, 0.0), 1.2)
        g.look([], 1.4, lambda x, z: True)
        g.burst([Flyer(20.0, 5.0 * i, "petal", 1.4, 1.4) for i in range(petals)], 1.4)
        assert g.pops == pops


def popped(at=(0.0, 0.0)):
    g = Garden()
    g.popped = [(10.0, *at, (RED,))]
    return g


def lap(g, here, now, petals, safe=lambda x, z: (x, z)):
    return g.lap(here, (0, 0), 29.0, now, petals, lambda f: 0.0, safe)


def petals_round(n, out=14.0):
    return [Flyer(out * math.cos(math.tau * i / n), out * math.sin(math.tau * i / n), "petal", 10.2, 10.2)
            for i in range(n)]


def test_a_lap_goes_round_past_one_petal_after_the_other():
    ring = petals_round(6)
    stops = lap(popped(), (13.0, -3.0), 10.3, ring)
    places = [(f.x, f.z) for f in ring]
    assert len(stops) >= 4 and set(stops) <= set(places)
    # Each stop is next to the one before it: round, not across.
    assert all(math.dist(a, b) < 15 for a, b in zip(stops, stops[1:]))


def test_a_lap_goes_round_the_bloom_where_no_petal_is_seen():
    g = popped((50.0, 20.0))
    stops = lap(g, (50.0, 20.0), 10.1, [])
    assert len(stops) >= 2
    assert all(math.dist(s, (50.0, 20.0)) == pytest.approx(Garden.OUT) for s in stops)
    assert stops[0] not in lap(g, stops[0], 10.6, [])       # been there


def test_a_lap_keeps_to_the_petal_its_going_for():
    g, (a, b) = popped(), petals_round(2)
    first = lap(g, (0.0, -1.0), 10.3, [a, b])[0]
    bound = g.bound
    assert first == (bound.x, bound.z)
    other = b if bound is a else a
    other.x *= 0.95                     # now a little nearer than ours
    assert lap(g, (0.0, -1.0), 10.4, [a, b])[0] == (bound.x, bound.z)


def test_a_lap_ends_with_the_petals():
    g, petals = popped(), petals_round(6)
    assert not lap(Garden(), (0.0, 0.0), 10.3, petals)      # nothing popped
    assert not lap(g, (0.0, 0.0), 10 + Garden.LAP, [])
    assert lap(g, (13.0, 0.0), 10 + Garden.LAP, petals)     # still in sight
    assert not lap(g, (13.0, 0.0), 10 + Garden.LAST, petals)


def test_a_lap_stays_on_the_field():
    stops = lap(popped(), (0.0, 0.0), 10.1, petals_round(6), lambda x, z: (x, z) if x > 0 else None)
    assert stops and all(x > 0 for x, _z in stops)


# ------------------------------------------------------------ going for them
def test_what_will_be_gone_isnt_put_later_in_a_tour():
    far, near = SimpleNamespace(kind="lob", x=30.0, z=0.0), SimpleNamespace(kind="bomb", x=-20.0, z=0.0)
    near_first = [(near, -20.0, 0.0, 500.0), (far, 30.0, 0.0, 10.0)]
    plan = Tours().plan
    assert plan(near_first, (0.0, 0.0), (0, 0), 25.0).order == [near, far]
    assert far not in plan(near_first, (0.0, 0.0), (0, 0), 25.0, until={id(far): 1.5}, first=near).order


def _trips(on):
    cfg = Config()
    cfg.ai.blooms = cfg.ai.lobs = on
    total = Counter()
    for seed in range(1, 7):        # a trip has only a few lobs, and luck decides over those
        s = sim.run_trip("pineapple", cfg, sim.World.live(blooms=2.0, lobs=0.25), 1.0, seed)
        assert not s.left and not s.false_alarms
        total.update(popped=s.popped, petals=s.petals_caught, lobs=s.lobs_caught)
    return total


def test_it_goes_for_blooms_petals_and_lobs():
    with_them, without = _trips(True), _trips(False)
    assert with_them["popped"] >= 2 * without["popped"] + 3
    assert with_them["petals"] > without["petals"]
    assert with_them["lobs"] > without["lobs"]
