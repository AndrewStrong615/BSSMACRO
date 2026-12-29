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
from bssmacro.tasks.flying import Air, Flyer, Garden, height, straight
from bssmacro.tasks.roam import Roamer, is_hue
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


def test_a_bloom_is_seen_by_its_flower_when_its_sign_isnt():
    """Live crops: a blue one, a cyan one with a violet leaf, a green one with a blue
    leaf, a green one by night, and a coin. The first two signs are cut off."""
    found = sorted(blooms.find_blooms(picture("flowers.png", (500, 600), (1440, 2560))), key=lambda b: b.x)
    assert [round((b.x - 620) / 240) for b in found] == [0, 1, 2, 3]
    assert [b.match > 0 for b in found] == [False, False, True, True]
    blue, cyan, one, green = ([is_hue(c[0], "blue") for c in b.colours] for b in found)
    assert len(blue) == 3 and all(blue) and any(one) and not all(one) and not any(cyan) and not any(green)


def test_flying_petals_are_found_by_the_blooms_colour():
    frame = picture("petals.png", (180, 62), (720, 1280))
    found = blooms.find_petals(frame, (RED,))
    assert len(found) == 3              # and none of the field's many red flowers
    for at in (501, 95), (223, 201), (487, 292):
        assert min(math.dist(at, (p.x, p.y)) for p in found) < 6
    assert blooms.find_petals(frame, (BLUE,)) == []


def test_a_blue_balloon_is_no_petal_but_a_blue_leaf_is():
    assert blooms.find_petals(picture("balloon.png", (1000, 600), (1440, 2560)), (BLUE,)) == []
    found = blooms.find_petals(picture("flowers.png", (500, 600), (1440, 2560)), (BLUE,))
    assert len([p for p in found if p.x < 740]) >= 2        # the leaves of the blue flower


def test_the_bigger_a_petal_looks_the_higher_it_is():
    assert height(80) == height(blooms.LENGTH) == 0
    assert 0 < height(120) < height(200) < 62


# --------------------------------------------------------------------- lobs
def token(kind="bomb"):
    return SimpleNamespace(kind=kind)


def look(air, places, when, lying=(), taken=(), kind="bomb"):
    return air.tokens([(x, z, token(kind)) for x, z in places], list(lying), when, lambda x, z: True, taken)


def test_a_token_on_a_line_is_a_lob_and_no_longer_a_token():
    air = Air()
    assert len(look(air, [(0, 0), (20, 20)], 1.0)) == 2
    assert len(look(air, [(3, 1), (20, 20)], 1.3)) == 2
    assert [r[:2] for r in look(air, [(6, 2), (20, 20)], 1.6)] == [(20, 20)]
    lob, = air.flyers
    assert (lob.vx, lob.vz) == pytest.approx((10, 3.33), abs=0.1)
    assert lob.at(1.9) == pytest.approx((9, 3), abs=0.1)
    assert [r[:2] for r in look(air, [(9, 3), (20, 20)], 1.9)] == [(20, 20)]    # still the same one
    assert lob.sure
    assert len(air.flyers) == 1 and air.seen["lob"] == 1


@pytest.mark.parametrize("kind", ["honey", "generic"])
def test_it_runs_after_what_may_not_be_an_abilitys_token_a_look_later(kind):
    # Films from before there were lobs: 9 a minute that flew for three looks, all but one in 60 of these kinds.
    air = Air()
    for i in range(3):
        look(air, [(3.0 * i, 0.0)], 0.7 + 0.3 * i, kind=kind)
    lob, = air.flyers
    assert not lob.sure and air.seen["lob"] == 0
    assert not air.reachable((16.0, -8.0), 25.0, 1.3, lambda x, z: (x, z))
    look(air, [(9.0, 0.0)], 1.6, kind=kind)
    assert lob.sure and air.seen["lob"] == 1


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
    assert g.flowers                    # something lies over it: nobody pops it while we're away
    for t in (2.5, 3.0):
        g.look([], t, lambda x, z: True)
    assert not g.pops and not g.flowers


def test_a_bloom_that_was_only_covered_up_didnt_pop():
    """A balloon over it for two looks sent us off round a bloom that still stood (simulator)."""
    g = Garden()
    for t in (0.0, 0.2, 0.4):
        g.look([(20.0, 0.0, 15.0 - t, 0.5, (113,))], t, lambda x, z: True)
        g.step((20.0, 0.0), t)
    for t in (0.6, 0.8):
        g.look([], t, lambda x, z: True)
    assert g.pops == 1 and g.popped
    g.look([(20.5, 0.0, 14.0, 0.5, (113,))], 1.0, lambda x, z: True)
    assert g.pops == 0 and not g.popped and len(g.flowers) == 1 and g.flowers[0].came == 0.0
    for t in (1.2, 1.4):
        g.look([], t, lambda x, z: True)
    g.look([(20.5, 0.0, 19.9, 0.0, (113,))], 1.6, lambda x, z: True)       # a new one: the next level
    assert g.pops == 1 and len(g.flowers) == 1


def test_it_sticks_to_one_bloom_until_it_pops():
    g, there = Garden(), lambda x, z: (x, z)
    def pick(here):
        return g.pick(here, 30.0, 0.0, there, lambda f: 0.0 if 58 in f.hues else 1.0)
    g.look([(5.0, 0.0, 15.0, 0.0, (58,)), (20.0, 0.0, 15.0, 0.0, (113,)), (-40.0, 0.0, 15.0, 0.0, (113,))],
           0.0, lambda x, z: True)
    one = pick((0.0, 0.0))
    assert one.x == 20.0                        # the nearest that counts
    assert pick((-35.0, 0.0)) is one            # another one is nearer by now
    g.flowers.remove(one)
    assert pick((0.0, 0.0)).x == -40.0


def _circle(g, petals=(), safe=lambda x, z: (x, z), counts=lambda h: True):
    """Walks as the garden says from where the bloom stood at 10.0, 45 studs a second,
    with a look every 0.2 s. (seconds, x, z) of every step."""
    x = z = 0.0
    t, went = 10.4, []
    while t < 16:
        way = g.circle((x, z), t, 45.0, [p for p in petals if p.first <= t <= p.last], lambda p: 0.0, safe, counts)
        if not way:
            break
        for _ in range(8):
            left = 45 * 0.025
            while way and left > 0:
                far = math.dist((x, z), way[0])
                go = min(1.0, left / far) if far else 1.0
                x, z, left = x + go * (way[0][0] - x), z + go * (way[0][1] - z), left - far
                if go == 1.0:
                    way.pop(0)
            t += 0.025
            went.append((t, x, z))
            g.walked((x, z))
    return went


def _full(went, x=0.0, z=0.0):
    return len({int(math.degrees(math.atan2(c - z, b - x)) % 360 // 45) for _t, b, c in went
                if math.dist((b, c), (x, z)) > 8}) == 8


def test_a_popped_bloom_is_gone_round_all_the_way():
    """andrew, Dec 29: "once it breaks a bloom it fully commits for a brief time and makes the
    full circle". Whatever else flies, pops or stands there."""
    g = Garden()
    g.popped = [(10.0, 0.0, 0.0, (113,))]
    went = _circle(g)
    assert _full(went) and 12.0 < went[-1][0] < 14.6
    turned = [math.atan2(b[2], b[1]) - math.atan2(a[2], a[1]) for a, b in zip(went, went[1:])
              if min(math.hypot(*a[1:]), math.hypot(*b[1:])) > 8]
    ways = {math.copysign(1, (d + math.pi) % math.tau - math.pi) for d in turned if abs(d) > 1e-6}
    assert len(ways) == 1                       # never back
    assert not _circle(g)                       # and only once

    # Another one pops meanwhile, petals come and go, and a balloon was there before.
    g = Garden()
    g.popped = [(10.0, 0.0, 0.0, (113,)), (10.9, 40.0, 0.0, (58,))]
    petals = [Flyer(0.0, 17.0, "petal", 10.5, 12.6, sure=True), Flyer(-12.0, -3.0, "petal", 11.1, 12.0, sure=True),
              Flyer(0.0, -19.0, "petal", 9.0, 12.6, sure=True)]
    went = _circle(g, petals, counts=lambda hues: 113 in hues)
    assert _full(went) and max(b for _t, b, _c in went) < 20
    near = [min(math.dist((p.x, p.z), w[1:]) for w in went) for p in petals]
    assert near[0] < 1.0 and near[1] < 1.5 and near[2] > 3.0


def test_a_round_that_isnt_worth_it():
    g = Garden()
    g.popped = [(10.0, 0.0, 0.0, (58,))]
    assert not _circle(g, counts=lambda hues: not hues or 113 in hues)      # doesn't count
    g.popped = [(10.0, 0.0, 0.0, ())]
    assert not _circle(g)                       # couldn't be read, and no petal of ours
    assert _circle(g, [Flyer(0.0, 17.0, "petal", 10.4, 12.6, sure=True)])
    # It still stands: a balloon had covered it.
    g = Garden()
    g.popped = [(10.0, 0.0, 0.0, (113,))]
    assert g.circle((0.0, 0.0), 10.4, 45.0, [], None, lambda x, z: (x, z), lambda h: True)
    g.popped = []
    assert not g.circle((0.0, 5.0), 10.6, 45.0, [], None, lambda x, z: (x, z), lambda h: True)


def test_one_look_at_a_flower_without_its_sign_isnt_enough():
    g, there = Garden(), lambda x, z: (x, z)
    g.look([(10.0, 0.0, None, 0.0, (BLUE,), ((BLUE, 0.2),))], 1.0, lambda x, z: True)
    assert not g.reachable((0.0, 0.0), 30.0, 1.0, there) and not g.seen
    g.look([(10.5, 0.0, None, 0.0, (BLUE,), ((BLUE, 0.5),))], 1.5, lambda x, z: True)
    (flower, left), = g.reachable((0.0, 0.0), 30.0, 1.5, there)
    assert flower.leaves == ((BLUE, 0.5),) and left > 5 and g.seen == 1
    g.look([(10.5, 0.0, 18.0, 0.3, (), ())], 2.0, lambda x, z: True)     # now the sign, not the leaves
    assert flower.until == 20.0 and flower.filled == 0.3 and flower.hues == (BLUE,)


def test_the_petals_of_a_standing_bloom_dont_fly():
    g = Garden()
    g.look([(10.0, 0.0, 15.0, 0.4, (RED,))], 1.0, lambda x, z: True)
    g.step((8.0, 0.0), 1.2)
    assert not g.threw(12.0, 1.0) and g.threw(20.0, 0.0)


def test_a_white_petal_must_be_seen_to_fly():
    air, still = Air(), Air()
    for i in range(4):
        air.petals([(5.0 + 3 * i, 0.0, 100.0, False)], 1 + 0.2 * i, lambda x, z: True)
        still.petals([(5.0, 0.0, 100.0, False)], 1 + 0.2 * i, lambda x, z: True)
    assert air.flyers[0].sure and not still.flyers[0].sure


def test_what_outlasts_a_petal_isnt_taken_for_a_new_one():
    air = Air()
    for i in range(60):
        t = 0.2 * i
        air.petals([(5.0 + 0.3 * (i % 2), 0.0, 100.0, True)] + [(30.0, 0.0, 100.0, True)] * (40 <= i < 45), t,
                   lambda x, z: True)
        air.step((-50.0, 0.0), (-50.0, 0.0), t)
        if i == 43:
            assert [f.x for f in air.flyers] == [30.0]
    assert air.seen["petal"] == 2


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


def test_a_petal_quest_knows_nothing_but_blooms(monkeypatch):
    """andrew, Dec 29: "It should not see or notice any tokens besides blooms ... stick to a
    bloom, collect all of it, move to the next one"."""
    goals, tokens = [], []
    plan, seen = Roamer._plan, Roamer._tokens
    monkeypatch.setattr(Roamer, "_plan", lambda self: (plan(self), goals.append((self.garden.one, self.goal))))
    monkeypatch.setattr(Roamer, "_tokens", lambda self, *a: (tokens.append(1), seen(self, *a)))
    cfg = Config()
    cfg.ai.hive_color = "blue"
    s = sim.run_trip("pine tree", cfg, sim.World.live(blooms=12.0, quest="blue petal", counting=.8,
                                                         precise=False), 1.0, 2)
    assert not s.lost and not s.left
    assert not tokens and {type(goal).__name__ for _one, goal in goals} <= {"Flower", "NoneType"}
    assert s.popped >= 5 and s.petals_counted >= 4
    # From one bloom to the next, and never back to one it left.
    kept = [one for k, (one, _g) in enumerate(goals) if one is not None and (k == 0 or goals[k - 1][0] is not one)]
    assert len(kept) == len({id(one) for one in kept})
