"""The field map read from the overview camera, and the continuous walk."""

import math
import re
from collections import deque
from types import SimpleNamespace

import numpy as np
import pytest

from bssmacro.config import Config, FieldSlot
from bssmacro.core import vision
from bssmacro.core.fieldmap import HALF, FieldMap, _planes
from bssmacro.core.groundmosaic import GroundMosaic
from bssmacro.core.tokens import Token
from bssmacro.tasks.gather import GatherTrip, LeaveField
from bssmacro.tasks.flying import Flyer
from bssmacro.tasks.roam import Roamer, TokenMemory
from bssmacro.training import sim

from .conftest import bare_game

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


def test_an_edge_tells_how_far_across_we_are():
    # Held up a stud past an edge, most of the ground in sight was new to the
    # map, and one side alone fits all along it: we never found ourselves again.
    m = seen(field_frame(left=-40, right=40, up=30, down=-30))
    look = field_frame(left=-90, right=0, up=30, down=-30)      # from x = 40, on the right side
    ground, xs, ys = vision.ground_grid(vision.flatten(look))
    x, _ = m.place((ground, xs, ys), look.shape, (0.0, 0.0), 60.0)
    assert abs(x - 40) <= 3
    look = field_frame(left=-90, right=90, up=90, down=-90)     # flowers all round: could be anywhere
    ground, xs, ys = vision.ground_grid(vision.flatten(look))
    assert m.place((ground, xs, ys), look.shape, (0.0, 0.0), 60.0) is None


def test_the_map_is_kept_where_the_saturator_is():
    # Seen from 10 studs to the right, the same edges are 10 studs nearer or farther.
    m = seen(field_frame(left=-30, right=14), pose=(10.0, 0.0))
    assert m.is_safe(-16, 0) and m.is_safe(20, 0)
    assert not m.is_safe(-22, 0) and not m.is_safe(26, 0)


@pytest.mark.parametrize("kind", (np.uint8, np.float32))
def test_the_most_and_least_of_a_pictures_colours(kind):
    part = np.random.default_rng(3).integers(0, 256, (40, 60, 3)).astype(kind)[4:30, 5:50]
    r, g, b, most, least = _planes(part)
    assert (np.dstack((r, g, b)) == part).all() and most.dtype == kind
    assert (most == part.max(axis=2)).all() and (least == part.min(axis=2)).all()


def test_a_close_up_look_doesnt_spoil_the_map():
    m = seen(field_frame())
    before = m.votes.copy()
    assert not m.observe(field_frame(left=2, right=60, up=2, down=-60), (0, 0), 0.0)
    assert (m.votes == before).all()


def two_beds(h=764, w=1280, up_white=0.1, down_white=0.9, strip=(-7, 4)):
    """Cactus above and pumpkin below, with grass between, from the player."""
    k = 2560 / w * 0.057
    xx, zz = np.meshgrid((np.arange(w) - w / 2) * k, (h / 2 - np.arange(h)) * k)
    img = field_frame(left=-50, right=50, up=34, down=-34)
    rng = np.random.default_rng(1)
    white = rng.random((40, 60))[((zz + 80) // 4).astype(int), ((xx + 100) // 4).astype(int)] \
        < np.where(zz > 0, up_white, down_white)
    img[(img[..., 0] == 230) & ~white] = (215, 45, 40)
    img[(img[..., 0] == 215) & (xx // 4 % 2 == 0)] = (60, 90, 215)      # they have both
    img[(zz > strip[0]) & (zz < strip[1])] = (90, 170, 97)
    return img


@pytest.mark.parametrize("white", (False, True))
def test_of_two_fields_side_by_side_ours_is_told_by_its_flowers(white):
    # Landing on the grass between them, on cactus, the nearest flowers were
    # now one field's and now the other's (Dec 22).
    m = seen(two_beds(), m=FieldMap((144, 72), None, white))
    ours, other = ((0, -20), (0, 20)) if white else ((0, 20), (0, -20))
    assert m.is_safe(*ours) and not m.on_field(*other)
    assert (m.middle[1] < 0) == white
    x, z = m.nearest_safe(*other)
    assert (z < 0) == white


def test_one_field_alone_is_ours_whatever_its_flowers():
    for white in (False, True):
        m = seen(field_frame(), m=FieldMap((104, 104), None, white))
        assert m.is_safe(0, 0) and m.is_safe(-16, 0)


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


def test_only_the_fields_own_edge_is_jumped_at():
    """andrew, Dec 31: "sometimes when it's macroing, it like jumps", in the middle of
    pine tree, beside what had stopped us there a moment before."""
    m = seen(field_frame(hole=(4, 0, 5)))
    m.block(0, -14, ("d",))
    jumps = []
    roamer = SimpleNamespace(map=m, climbs=0, CLIMBS=Roamer.CLIMBS, heading=(-1, 0),
                             mover=SimpleNamespace(jump=lambda: jumps.append(1)))
    for spot in ((4, -14), (4, 0), (10, 0)):        # by a wall just met, and what stands there
        assert not m.is_safe(*spot) and not m.by_edge(*spot), spot
        assert not Roamer._climb(roamer, *spot)
    assert not jumps
    for spot in ((24, 0), (30, 0)):                 # right by its side, and below it
        assert m.by_edge(*spot) and Roamer._climb(roamer, *spot), spot
    assert len(jumps) == 2


def test_grass_at_our_feet_sends_us_to_the_flowers_beside_us():
    m = seen(field_frame(left=8, right=50))
    x, z = m.nearest_safe(0, 0)
    assert 8 < x < 16


def test_a_token_we_ran_past_between_two_checks_is_picked_up():
    mem = TokenMemory()
    mem.look([(10, 0, Token(0, 0, 8, "honey", 0.9))], 1.0, lambda x, z: True)
    assert not mem.touched(13, 0, 1.2)
    assert [s.kind for s in mem.touched(13, 0, 1.2, was=(7, 0))] == ["honey"]


def test_the_log_counts_the_tokens_we_really_took(caplog):
    # We took our place for where our keys lead, 5 studs from where the game had
    # us after a turn. A quarter of the tokens taken were noticed, twice as many
    # tokens looked like as few as before, and we turned back for the rest.
    caplog.set_level("INFO")
    # One trip alone swings between 48% and 77% with the seed, so three together.
    trips = [sim.run_trip("pine tree", world=sim.World.live(), minutes=0.6, seed=s) for s in (3000, 3001, 3002)]
    # What a Token Link or a full set of rings collects goes without us: the log can't know.
    real = sum(t.taken - t.collected for t in trips)
    lines = [r.getMessage() for r in caplog.records if "Trip check" in r.getMessage()]
    logged = sum(int(re.search(r"separate tokens \d+, taken (\d+)", line)[1]) for line in lines)
    assert len(lines) == 3 and real >= 75 and 0.55 * real <= logged <= 1.1 * real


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


def test_what_falls_where_we_just_picked_one_up_is_a_new_token():
    # Until Dec 29 it passed for the old one, then for a sign, and all that fell
    # within 3 studs of it was left lying for 45 seconds, Token Links too.
    mem, honey, link = TokenMemory(), Token(0, 0, 8, "honey", 0.9), Token(0, 0, 8, "token link", 0.9)
    everywhere = lambda x, z: True      # noqa: E731
    mem.look([(10, 0, honey)], 1.0, everywhere)
    mem.touched(10, 0, 1.2)
    mem.look([(10, 0, honey)], 1.4, everywhere)     # still fading out
    assert not mem.spots
    mem.look([], 1.6, everywhere), mem.look([], 1.8, everywhere)        # gone: we have it
    mem.look([(11, 0, link)], 3.0, everywhere)
    assert [s.kind for s in mem.spots] == ["token link"] and not mem.duds


def test_a_sign_is_left_alone_only_as_long_as_it_shows():
    mem, tok = TokenMemory(), Token(0, 0, 8, "honey", 0.9)
    everywhere = lambda x, z: True      # noqa: E731
    mem.look([(10, 0, tok)], 1.0, everywhere)
    mem.touched(10, 0, 1.2)
    for n in range(20):                             # missed now and then, as looks go
        mem.look([(10, 0, tok)] if n % 4 else [], 2.4 + n / 5, everywhere)
    assert len(mem.duds) == 1 and not mem.spots
    for n in range(20):                             # out of view says nothing
        mem.look([], 7.0 + n / 5, lambda x, z: False)
    assert len(mem.duds) == 1
    for n in range(TokenMemory.FORGET_LOOKS):
        mem.look([], 12.0 + n / 5, everywhere)
    mem.look([(10, 0, tok)], 14.0, everywhere)
    assert not mem.duds and len(mem.spots) == 1


@pytest.mark.parametrize("name, world", [
    ("clover", sim.World(obstacle=7.0, walls="wa")),
    ("pine tree", sim.World(signs=5, hidden=0.5, speed_error=0.1)),
])
def test_the_walk_stays_in_and_keeps_moving(name, world):
    score = sim.Score()
    for seed in (3, 4, 5, 6):   # one short trip only has about 20 tokens
        score.add(sim.run_trip(name, world=world, minutes=0.7, seed=seed))
    assert score.lost == 0
    assert score.off_field_share < 1.0
    assert score.takes > 75
    # The start and lining up at the end are standing still; the walk isn't.
    assert score.standing / score.seconds < 0.12
    assert score.stops <= 24


def test_a_field_past_a_ledge_isnt_ours():
    # Another field right below ours, touching it only beside a leaf.
    m = FieldMap((104, 104))
    m.votes[:] = -3.0
    m.votes[50:80, 40:80] = 3.0
    m.votes[20:48, 20:100] = 3.0
    m.votes[48:50, 40:43] = 3.0
    m.votes[HALF, HALF] = 3.0
    assert m.on_field(*m.centre(60, 60)) and m.on_field(*m.centre(51, 60))
    assert not m.on_field(*m.centre(45, 60))


def test_our_place_is_found_from_the_flowers():
    ground = np.random.default_rng(1).integers(0, 255, (110, 180, 3), np.uint8)
    ground = np.kron(ground, np.ones((12, 12, 1), np.uint8))
    per_px = 0.057 * 2

    def at(x, y):
        return vision.flatten(vision.unflatten(ground[y:y + 764, x:x + 1280].copy()))

    m = GroundMosaic()
    assert m.find(m.picture(at(300, 200)), (0, 0), 10) is None      # nothing to go by yet
    m.add(m.picture(at(300, 200)), (0, 0))
    right, up = m.find(m.picture(at(340, 170)), (0, 0), 10)
    assert right == pytest.approx(40 * per_px, abs=0.4)
    assert up == pytest.approx(30 * per_px, abs=0.4)
    far = m.find(m.picture(at(500, 330)), (10, -10), 25)            # a long way in one go
    assert far == pytest.approx((200 * per_px, -130 * per_px), abs=0.5)
    noise = np.random.default_rng(2).integers(0, 255, (764, 1280, 3), np.uint8)
    assert m.find(m.picture(noise), (0, 0), 10) is None


def test_flattening_undoes_the_cameras_lean():
    shape = (764, 1280)
    assert vision.flat_point(640, 382, shape) == pytest.approx((640, 382))
    x, y = vision.flat_point(200, 100, shape)
    assert x < 200 and y < 100                  # farther away than it looks
    assert vision.flat_point(x, y, shape, back=True) == pytest.approx((200, 100))


def test_a_bees_info_card_is_found_by_its_red_x():
    f = field_frame()
    assert vision.info_card(f) is None
    f[228:249, 563:727] = (255, 232, 100)
    f[228:249, 563:584] = (225, 60, 45)
    x, y = vision.info_card(f)
    assert abs(x - 573) <= 1 and abs(y - 238) <= 1


def test_our_health_bar_is_read():
    f = np.full((1529, 2560, 3), (60, 100, 140), np.uint8)
    assert vision.health(f) is None
    f[28:42, 2425:2541] = (45, 45, 50)
    f[28:42, 2425:2483] = (250, 240, 40)
    assert vision.health(f) == pytest.approx(0.5, abs=0.06)
    f[28:42, 2425:2541] = np.random.default_rng(0).integers(0, 255, (14, 116, 3))
    assert vision.health(f) is None


def test_the_snails_shell_shows_as_brown_on_the_flowers():
    f = field_frame(left=-60, right=60, up=40, down=-40)
    f[200:340, 700:880] = (125, 95, 75)
    ground, xs, ys = vision.ground_grid(f)
    brown = vision.brown_blocks(f, xs, ys)
    rows, cols = np.nonzero(brown)
    assert len(rows) >= 40
    assert xs[cols].mean() == pytest.approx(790, abs=15)
    assert ys[rows].mean() == pytest.approx(270, abs=15)


def _lost(looks, tracked=lambda t: t, honey=False):
    """Feed (time, flower share, red share, place known, on the field) looks."""
    from types import SimpleNamespace

    r = SimpleNamespace(
        flowerless=None, closed_at=float("-inf"), had_flowers=False, elsewhere=None, fallen=None, field="clover", signs=deque(maxlen=9), first_signs=[],
        LOST_SECONDS=Roamer.LOST_SECONDS, LOST_PLACE=Roamer.LOST_PLACE, ELSEWHERE_SECONDS=Roamer.ELSEWHERE_SECONDS, FALLEN=Roamer.FALLEN,
        mover=SimpleNamespace(offset=(0, 0)), _earning=lambda now: honey,
        map=SimpleNamespace(flower_share=1.0, restarts=0, view=True, colour="mixed", on_field=lambda x, z: on[0]))
    on = [True]
    for t, share, sign, located, on[0] in looks:
        r.map.flower_share, r.tracked_at = share, tracked(t)
        Roamer._lost(r, sign, located, t)


CLOVER, BLUE = 0.55, 0.05


def test_waking_up_at_the_hive_ends_the_trip():
    _lost([(t / 5, 0.5 if t % 20 else 0.1, CLOVER, False, True) for t in range(200)])
    with pytest.raises(LeaveField, match="walked off"):
        _lost([(t / 5, 0.5 if t < 50 else 0.1, CLOVER, False, True) for t in range(80)],
              tracked=lambda t: min(t, 10.0))


def test_balloons_over_the_flowers_arent_the_hive():
    """Live, Dec 26: three trips in an hour ended in the middle of the field."""
    covered = [(t / 5, 0.5 if t < 50 else 0.1, CLOVER, False, True) for t in range(85)]
    _lost(covered)                                      # our place was known just before
    _lost([(t / 5, 0.5 if t < 50 else 0.1, CLOVER, True, True) for t in range(900)], honey=True)


def test_what_a_quest_counts_comes_first():
    """andrew, Dec 26: bombs or boost tokens, while a quest asks for them, and the usual
    order after that. For petals see test_a_petal_quest_knows_nothing_but_blooms."""
    r = _walker([0.0])
    r.prio = {"petal": 80, "bloom": 70, "bomb": 60, "token link": 150, "honey": 5}
    usual = {kind: r._priority(kind) for kind in r.prio}
    assert usual == r.prio
    r.game.quest_tokens = frozenset({"bomb"})
    assert r._priority("bomb") >= 150 and r._priority("petal") == 80


def test_only_blooms_a_quest_counts_are_gone_for(make_game):
    from types import SimpleNamespace

    from bssmacro.questdata import Objective, Quest

    game = make_game()          # a real one: live, Dec 29, its quests weren't what a pretend one had
    game.cfg.quests.bucko_bee, game.quest_tokens = True, frozenset({"blue petal"})
    r = Roamer(game, GatherTrip(game, FieldSlot("rose")), "rose", None, looker=object(), eyes=object())

    def worth(*hues, leaves=()):
        return r._petals_of(SimpleNamespace(hues=hues, leaves=leaves))
    assert worth(113) == worth() == 1                                   # its leaves may be covered up
    assert worth(0) == worth(58) == worth(93) == worth(131) == 0        # red, green, cyan, violet: not blue
    assert 1 == worth(113, leaves=((113, 0.6),)) > worth(113, leaves=((113, 0.3),)) \
        > worth(58, 113, leaves=((58, 0.5), (113, 0.1))) > 0
    # Petals of Clover don't count in Rose, but blue ones of any field do.
    clover = Objective("petals", "clover", tokens="blue petal")
    game.quests = {"bucko_bee": Quest("bucko_bee", "petals", [clover])}
    assert r._petal_wanted() is None
    r.field = "clover"
    assert r._petal_wanted() == "blue"
    r.field, clover.what = "rose", "blue"
    assert r._petal_wanted() == "blue"
    # Not while a quest counts other tokens here, nor for a quest we don't do.
    boosts = Objective("collect", "any", tokens="blue boost")
    game.quests["polar_bear"] = Quest("polar_bear", "booster", [boosts])
    game.cfg.quests.polar_bear = True
    assert r._petal_wanted() is None
    boosts.done = True
    assert r._petal_wanted() == "blue"
    del game.quests["polar_bear"]
    # The quest that ran when it crashed live asks for no petals at all.
    game.quests["bucko_bee"] = Quest("bucko_bee", "abilities", [Objective("collect", "any", tokens="ability")])
    game.quest_tokens = frozenset({"ability"})
    assert r._petal_wanted() is None
    game.quests["bucko_bee"] = Quest("bucko_bee", "petals", [clover])
    clover.done = True
    r.game.quest_tokens = frozenset()
    assert r._petal_wanted() is None


@pytest.mark.parametrize("reason, goes", [("disconnected", False), ("backpack 100%", True)])
def test_a_disconnect_ends_the_trip_without_the_way_to_the_start(make_game, monkeypatch, reason, goes):
    # Nobody walks any more under Roblox's box, and it cost up to 22 s before we rejoined.
    game, went = make_game(), []
    trip = GatherTrip(game, FieldSlot("rose", return_method="walk"))
    idle = type("Idle", (), {"close": lambda self: None})()
    r = Roamer(game, trip, "rose", None, looker=idle, eyes=idle)
    trip.walks_home = True

    def step():
        raise LeaveField(reason)
    monkeypatch.setattr(r, "step", step)
    monkeypatch.setattr(r, "_go_home", lambda: went.append("start"))
    monkeypatch.setattr(r, "_walk_out", lambda: None)
    with pytest.raises(LeaveField):
        r.run()
    assert bool(went) == goes


def test_few_flowers_where_we_know_our_place_is_not_the_hive():
    # Used up round us, by night, on blue flower (simulator, Dec 22).
    _lost([(t / 5, 0.5 if t < 50 else 0.1, CLOVER, True, True) for t in range(100)])
    with pytest.raises(LeaveField):
        _lost([(t / 5, 0.5 if t < 50 else 0.1, CLOVER, True, True) for t in range(150)])


def test_falling_into_another_field_ends_the_trip():
    here = [(t / 5, 0.5, CLOVER, False, True) for t in range(50)]
    _lost(here + [(t / 5, 0.5, CLOVER, False, False) for t in range(50, 150)])    # ours, badly placed
    _lost(here + [(t / 5, 0.5, BLUE, False, True) for t in range(50, 150)])       # tokens, bees...
    with pytest.raises(LeaveField):
        _lost(here + [(t / 5, 0.5, BLUE, False, False) for t in range(50, 100)])


def test_night_and_used_up_flowers_are_still_the_same_field():
    # Stump and pine tree, Dec 21: sunrise and eaten flowers looked like another field.
    _lost([(t / 5, 0.5, 0.05 if t % 3 else None, False, False) for t in range(50)]
          + [(t / 5, 0.5, 0.15, False, False) for t in range(50, 150)])
    f = field_frame()
    look = vision.ground_grid(f)
    day = vision.red_share(f, look)
    assert day is None or 0 <= day <= 1
    red, blue = f.copy(), f.copy()
    red[300:460:4, 400:880] = (220, 40, 40)
    blue[300:460:4, 400:880] = (40, 70, 200)
    assert vision.red_share(red, look) > vision.red_share(blue, look) + 0.25


def test_a_spot_behind_us_isnt_reached_by_running_on():
    # Live and in the simulator: a token just behind counted as reached, again
    # and again, and the held key took us over the edge.
    for seed in (2, 5):
        assert sim.run_trip("stump", minutes=0.7, seed=seed).off_field == 0


def test_it_keeps_walking_when_there_are_no_tokens(caplog):
    caplog.set_level("INFO")
    score = sim.run_trip("clover", world=sim.World(tokens_per_minute=0.1), minutes=0.7, seed=5)
    said = [r.getMessage() for r in caplog.records if "standing still" in r.getMessage()]
    assert float(said[0].split("standing still ")[1].split()[0]) < 1.5      # just the start
    assert score.turns < 110        # long sweeps, not fidgeting


def test_the_picture_itself_shows_the_edge_ahead():
    m = FieldMap((104, 104))
    m.observe(field_frame(right=10), (40.0, 40.0), 0.0)     # whatever we think our position is
    assert m.edge_ahead((1, 0), 16.0) == pytest.approx(10, abs=2.5)
    assert m.edge_ahead((-1, 0), 16.0) is None and m.edge_ahead((0, 1), 12.0) is None


def test_blue_lights_round_the_saturator_dont_move_us():
    score = sim.run_trip("clover", world=sim.World(ring=5.0, grab_seconds=0.05, look_seconds=0.05),
                         minutes=0.7, seed=4)
    assert score.lost == 0 and score.off_field_share < 0.5
    assert score.turns / score.seconds * 60 < 170       # it was over 200 while it re-aimed all the time


def test_the_trip_ends_where_the_walk_home_starts(monkeypatch, caplog):
    caplog.set_level("INFO")
    from bssmacro.tasks import gather

    ends, knew = [], []
    monkeypatch.setattr(gather, "_back_to_start",
                        lambda game, _slot, known, _sat: ends.append(game.mover.offset) or knew.append(known))
    for seed in (1, 2):
        score = sim.run_trip("clover", minutes=0.5, seed=seed)
        assert score.lost == 0
    assert all(abs(x) < 6 and abs(z) < 6 for x, z in ends) and len(ends) == 2
    assert knew == [True, True]
    said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("End of trip")]
    assert len(said) == 2 and all("(where we landed)" not in m and "known" in m for m in said)


@pytest.mark.parametrize("field, seed", [("cactus", 4), ("cactus", 6), ("pumpkin", 1)])
def test_the_walk_home_starts_right_with_a_slow_screen(field, seed):
    """Live (clover, laps 14 and 22, Dec 24) looks took up to 4 seconds: the time
    to walk back ran out with our place unseen, and we set off 30 studs away."""
    world = sim.World.live(see_seconds=1.0, hiccups=0.4)
    assert sim.run_trip(field, world=world, minutes=0.3, seed=seed).astray == 0


def test_dandelions_walk_home_starts_a_little_further_up(monkeypatch):
    # Live (lap 7, Dec 24) from where we land it came out beside hive 1 and went
    # in behind it; from 20 studs up or more the shop's fence stopped it (laps 5, 11).
    from bssmacro import constants
    from bssmacro.tasks import gather

    ends = []
    monkeypatch.setattr(gather, "_back_to_start",
                        lambda game, _slot, known, _sat: ends.append((known, game.mover.offset)))
    score = sim.run_trip("dandelion", world=sim.World(land=True), minutes=0.3, seed=1)
    assert score.astray == 0 and score.lost == 0
    (known, (x, z)), = ends
    assert known and math.hypot(x, z) < 6
    assert constants.FIELDS["dandelion"]["home"] == (0, 8)


def test_the_eyes_look_on_their_own_thread():
    import time

    from bssmacro.tasks.roam import Eyes

    def wait(e):
        end = time.time() + 5
        while time.time() < end:
            got = e.poll()
            if got is not None or e.idle:
                return got
            time.sleep(0.01)

    e = Eyes()
    e.start(lambda: "a look")
    assert not e.idle and wait(e) == "a look" and e.idle
    e.start(lambda: 1 / 0)
    assert wait(e) is None and e.idle       # one bad look, and ready for the next
    e.start(lambda: "another")
    thread = e._thread
    assert wait(e) == "another" and e._thread is thread     # the same one, not one a look
    e.close()
    assert not thread.is_alive()


def test_it_stands_still_while_the_screen_cant_be_read(monkeypatch, caplog):
    looks = []
    start = sim.PretendEyes.start

    def slow(self, see):
        start(self, see)
        looks.append(1)
        if len(looks) == 60:
            self.ready += 4.0

    walked = []
    blind = Roamer._blind

    def watch(self):
        out = blind(self)
        if out:
            assert not self.held
            walked.append(self.mover.offset)
        return out

    check = GatherTrip.check

    def on_a_look(self, force=False, frame=None):
        if walked:
            assert frame is not None        # the walk itself takes no screenshots
        check(self, force, frame)

    monkeypatch.setattr(sim.PretendEyes, "start", slow)
    monkeypatch.setattr(Roamer, "_blind", watch)
    monkeypatch.setattr(GatherTrip, "check", on_a_look)
    caplog.set_level("INFO")
    score = sim.run_trip("strawberry", minutes=0.6, seed=1)
    assert score.off_field == 0 and score.lost == 0
    assert len(set(walked)) == 1 and len(walked) > 50
    assert "can be read again" in caplog.text


def test_a_screen_that_stays_dark_ends_the_trip(monkeypatch, caplog):
    start = sim.PretendEyes.start

    def dark(self, see):
        start(self, see)
        if self.world.t > 5:
            self.ready = float("inf")

    monkeypatch.setattr(sim.PretendEyes, "start", dark)
    caplog.set_level("INFO")
    sim.run_trip("strawberry", minutes=1.0, seed=1)
    assert "ending the trip" in caplog.text


def test_trips_leave_nothing_behind(monkeypatch):
    import gc
    import threading
    import weakref

    from bssmacro.tasks import roam

    made = []
    init = Roamer.__init__

    def note(self, *a, looker=None, **k):
        # The real looker's thread, with nothing to find.
        class Nothing:
            def detect(self, frame):
                return []
        init(self, *a, looker=roam.Looker(Nothing()), **k)
        made.append(weakref.ref(self))

    monkeypatch.setattr(Roamer, "__init__", note)
    before = threading.active_count()
    for seed in range(8):
        sim.run_trip("clover", minutes=0.05, seed=seed)
        assert threading.active_count() == before
    gc.collect()
    assert len(made) == 8 and not any(r() for r in made)


def test_it_doesnt_wait_by_a_token_it_cant_reach():
    world = sim.World(signs=5, hidden=0.5, speed_error=0.1)
    score = sim.run_trip("pine tree", world=world, minutes=0.7, seed=3)
    assert score.standing < 4       # it stood by one past the edge for 8 seconds


def closer(img, times):
    """The same ground from a camera ``times`` as close."""
    import cv2
    h, w = img.shape[:2]
    move = np.float32([[times, 0, w / 2 * (1 - times)], [0, times, h / 2 * (1 - times)]])
    return cv2.warpAffine(img, move, (w, h))


@pytest.mark.parametrize("times", [1.0, 1.3, 1.8, 2.6, 3.5, 5.0])
def test_a_camera_pushed_in_close_is_noticed(times):
    flat = field_frame(-80, 80, 80, -80)
    seen_as = vision.zooms(closer(flat, times))[0]
    assert seen_as == pytest.approx(times, rel=0.03)
    if times == 1.0:
        assert vision.zooms(flat) == [1.0]
    else:                       # and it can be put back
        assert vision.zooms(vision.shrink(closer(flat, times), seen_as))[0] == 1.0


@pytest.mark.parametrize("dark", [True, False])
def test_a_honeystorms_haze_is_taken_off(dark):
    # With nothing dark in sight, the grass went with it (spider, simulator).
    clear = field_frame(-80, 80, 80, -80)
    if dark:
        clear[500:600, 450:850] = 5
    hazy = (clear * 0.5 + np.array([255, 245, 140]) * 0.5).astype(np.uint8)
    assert vision.clear_haze(clear) is clear
    back = vision.clear_haze(hazy)
    assert np.abs(back.astype(int) - clear).mean() < 12
    m = seen(back, looks=1)
    assert m.flower_share > 0.9 * seen(clear, looks=1).flower_share


def test_a_close_camera_shows_as_many_flowers():
    flat = field_frame(-80, 80, 80, -80)
    usual = seen(flat, looks=1).flower_share
    m = FieldMap((104, 104))
    m.observe(vision.shrink(closer(flat, 2.6), 2.6), (0.0, 0.0), 0.0, zoom=2.6)
    assert m.flower_share == pytest.approx(usual, rel=0.2)


def test_a_ring_past_the_edge_isnt_run_after():
    # Live the yellow peppers beside pepper passed for orange rings, again and again.
    game = bare_game(lambda: 10.0)
    r = Roamer(game, GatherTrip(game, FieldSlot("pepper")), "pepper", None, looker=object(), eyes=object())
    seen(field_frame(-30, 30, 30, -30), m=r.map)
    assert r._in_reach(0.0, 10.0) and r._in_reach(28.0, 0.0)
    assert not r._in_reach(45.0, 0.0)


def test_on_stump_it_steps_onto_the_rim_for_a_ring():
    # Its purple rings mostly land there, and we left them (live, Dec 23).
    clock = [10.0]
    r = _walker(clock, "stump")
    r.tracked, r.tracked_at, r._run_on = True, 99.0, lambda: r.mover.offset
    edge = max(x for x in range(0, 80) if r.map.on_field(float(x), 0.0))
    assert r._in_reach(edge + 4.0, 0.0) and not r._in_reach(edge + 12.0, 0.0)
    r.precision.look([(edge - 20.0, 0.0, "orange"), (edge - 10.0, 0.0, "orange"), (edge + 4.0, 0.0, "purple")],
                     clock[0])
    r.mover.offset = (edge - 24.0, 0.0)
    r._plan()
    x, z = r.path[-1]
    assert r.precision.TOUCH > math.dist((x, z), (edge + 4.0, 0.0)) and x <= edge + r.rim
    r.mover.offset = (edge + 1.0, 0.0)              # past the flowers on the way there
    r._feet(1.0, clock[0])
    r._feet(1.0, clock[0])
    r._plan()
    assert r.off_since is None and r.path[-1] == (x, z)
    r.precision.throws.clear()
    r._plan()
    assert r.map.is_safe(*r.path[0])                # and straight back in
    r.rim = 0.0                                     # other fields end in a drop or a wall
    assert not r._in_reach(edge + 4.0, 0.0)


def test_not_knowing_its_place_it_goes_back_to_where_it_did():
    game = bare_game(lambda: 10.0)
    r = Roamer(game, GatherTrip(game, FieldSlot("mushroom")), "mushroom", None, looker=object(), eyes=object())
    seen(field_frame(-60, 60, 60, -60), m=r.map)
    r.start, r.tracked_at, r.heading = (0.0, 0.0), 0.0, (0, 0)
    r.clear, r.dim = [(-10.0, 20.0), (20.0, 4.0), (1.0, 1.0), (14.0, -14.0)], [(14.0, -14.0)]
    r._plan()       # not the last, where it's dim, nor the one before, where we are
    assert r.path[-1] == pytest.approx((20.0, 4.0), abs=2.0)
    r.path = []
    r._plan()
    assert r.path[-1] == pytest.approx((-10.0, 20.0), abs=2.0)


def test_plain_ground_shows_no_zoom():
    assert vision.zooms(np.full((764, 1280, 3), (80, 140, 55), np.uint8)) == [1.0]


def test_a_field_far_below_is_not_a_close_camera():
    # Strawberry's flowers, seen from cactus, passed for ours from close by.
    from bssmacro.training.land import LandField

    cv2 = pytest.importorskip("cv2")
    flat = vision.flatten(LandField("clover", Config(), sim.World.live(night=0.0, storm=0.0), 1).frame())
    h, w = flat.shape[:2]
    small = cv2.resize(flat, None, fx=0.56, fy=0.56, interpolation=cv2.INTER_AREA)
    far = np.tile(small, (2, 2, 1))[:h, :w]
    near, *others = vision.zooms(far)
    assert near == 1.0 and others == [pytest.approx(0.56, abs=0.03)]


def test_it_keeps_its_place_while_the_camera_is_close(monkeypatch):
    lost = []
    flatten = vision.flatten

    looks = []

    def close_for_a_while(frame, **how):
        looks.append(1)
        flat = flatten(frame, **how)
        return closer(flat, 1.6) if 80 < len(looks) < 160 else flat

    track = Roamer._track

    def watch(self, look):
        track(self, look)
        if 85 < len(looks) < 160:
            lost.append(not self.tracked)

    monkeypatch.setattr(vision, "flatten", close_for_a_while)
    monkeypatch.setattr(Roamer, "_track", watch)
    score = sim.run_trip("sunflower", minutes=0.7, seed=2)
    assert score.lost == 0 and score.off_field_share < 1.0
    assert len(lost) > 50 and np.mean(lost) < 0.3


def test_one_wrong_reading_of_a_full_bag_doesnt_end_the_trip(make_game, monkeypatch):
    from bssmacro.config import FieldSlot
    from bssmacro.tasks import gather
    says = iter([100, 0, 0, 100, 100])
    monkeypatch.setattr(vision, "backpack_percent", lambda *a, **k: next(says))
    game = make_game()
    trip = gather.GatherTrip(game, FieldSlot(name="mushroom", max_backpack=95))
    with pytest.raises(LeaveField, match="backpack 100%"):
        for n in range(200):
            trip.check()
            game.control.sleep(0.1)
    assert game.control.now() - trip.start > 4


def test_going_back_to_the_start_follows_the_map():
    # On cactus the map changed on the way back. We went to the new spot and
    # stood there for 7 seconds, waiting to be at the old one (Dec 22).
    from types import SimpleNamespace

    r = Roamer.__new__(Roamer)
    clock = [0.0]
    r.now, r.start, r.tracked_at, r.held = lambda: clock[0], None, 0.0, {"w"}
    r.came, r.arrive, r.home, r.landed = [], None, (0.0, 0.0), None
    r.mover = SimpleNamespace(offset=(10.0, -20.0))
    r.map = SimpleNamespace(nearest_safe=lambda x, z: (0.0, 0.0) if clock[0] < 1 else (0.0, -12.0),
                            is_safe=lambda x, z: True, avoiding=False)

    def step():
        clock[0] += 0.1
        r.mover.offset = r.map.nearest_safe(0, 0) if clock[0] > 1.5 else (10.0, -20.0)

    r.step, r._settle, r._run_on = step, lambda: None, lambda: r.mover.offset
    r._go_home()
    assert clock[0] < 3.0


def test_nothing_in_the_gatherer_is_defined_twice():
    # The later one wins without a word: LATE and ASIDE each stood for two things.
    import ast
    from pathlib import Path

    from bssmacro.tasks import roam
    for c in ast.parse(Path(roam.__file__).read_text(encoding="utf-8")).body:
        if isinstance(c, ast.ClassDef):
            names = [t.id for n in c.body if isinstance(n, ast.Assign)
                     for t in n.targets if isinstance(t, ast.Name)]
            names += [f.name for f in c.body if isinstance(f, ast.FunctionDef)]
            assert sorted(names) == sorted(set(names)), c.name


def test_the_crab_is_known_by_its_eyes():
    f = field_frame(left=-60, right=60, up=40, down=-40)
    assert vision.crab_eyes(f) is None
    f[100:112, 600:612] = f[100:112, 660:672] = (251, 6, 1)     # too small: petals, tokens
    assert vision.crab_eyes(f) is None
    f[90:130, 580:610] = f[90:130, 645:675] = (251, 6, 1)
    x, y = vision.crab_eyes(f)
    assert abs(x - 627) < 2 and abs(y - 109.5) < 2


def test_a_mob_at_the_start_is_run_past_only_at_the_very_end():
    # Stump, Dec 22: the snail stood by the start, so the trip ended 18 studs
    # from it and the walk home missed the hive.
    from types import SimpleNamespace

    m = seen(field_frame(left=-40, right=40, up=34, down=-34))
    m.avoid(0.0, 10.0, 20.0, 60.0)
    assert m.avoiding and not m.is_safe(0, 0)
    r = Roamer.__new__(Roamer)
    clock, near = [0.0], []
    r.now, r.start, r.tracked_at, r.held = lambda: clock[0], (0.0, 0.0), 0.0, {"w"}
    r.came, r.arrive, r.home, r.landed = [], None, (0.0, 0.0), None
    r.map, r.dash = m, False
    r.mover = SimpleNamespace(offset=(30.0, -20.0))

    def step():
        clock[0] += 0.1
        r.tracked_at = clock[0]
        near.append(r.dash)
        x, z = r.mover.offset
        to = m.nearest_safe(0, 0)
        d = math.hypot(to[0] - x, to[1] - z)
        k = min(1.0, 3.0 / max(d, 1e-6))
        r.mover.offset = x + (to[0] - x) * k, z + (to[1] - z) * k

    r.step, r._settle, r._run_on = step, lambda: None, lambda: r.mover.offset
    r._go_home()
    assert math.hypot(*r.mover.offset) <= 2.5 and near[0] is False and r.dash
    assert clock[0] < 5.0


def round_field(mid, w=1280, h=764, only=None):
    """Stump's field from above: flowers, a rim of sand round them, water beyond."""
    k = 2560 / w * 0.057
    v = vision.view()
    xx, zz = np.meshgrid((np.arange(w) - v["player"][0] * w) * k,
                         (v["player"][1] * h - np.arange(h)) * k / v["vscale"])
    img = field_frame(left=-200, right=200, up=200, down=-200)
    far = np.hypot(xx - mid[0], zz - mid[1])
    img[far > 54] = (201, 166, 120)
    img[far > 60] = (50, 90, 140)
    if only is not None:
        img[(far > 54) & ~only(xx, zz)] = (50, 90, 140)
    return img


@pytest.mark.live_case("stump-home-1222-trip-end")
@pytest.mark.parametrize("mid", ((0, 0), (18, -26), (-35, 20)))
def test_stumps_rim_says_where_its_middle_is(mid):
    x, z = vision.stump_middle(round_field(mid))
    assert math.hypot(x - mid[0], z - mid[1]) < 1.5


def test_too_little_rim_says_nothing():
    assert vision.stump_middle(field_frame()) is None
    corner = round_field((0, 0), only=lambda x, z: (x > 52) & (abs(z) < 12))
    assert vision.stump_middle(corner) is None


@pytest.mark.live_case("stump-home-1222-trip-end")
def test_the_rim_overrules_flowers_and_glows_that_say_otherwise():
    # Stump, Dec 22: a wrong match put us 45 studs off for the rest of the trip.
    from types import SimpleNamespace

    r = Roamer.__new__(Roamer)
    r.middles = deque([(18.0, -26.0)] * 9)
    assert r._by_the_rim(SimpleNamespace(middle=(0.0, 0.0))) is None       # not sure of it yet
    r.middles.append((18.0, -26.0))
    assert r._by_the_rim(SimpleNamespace(middle=None)) is None
    assert r._by_the_rim(SimpleNamespace(middle=(28.0, 14.0))) == (-10.0, -40.0)


def test_the_saturator_check_isnt_asked_when_the_place_is_known(monkeypatch):
    # It calls 6 studs off lined up, and half the time walked at something
    # else that glows: the walks home then started off the spot (Dec 22).
    from types import SimpleNamespace

    from bssmacro.tasks import gather

    asked, walked = [], []
    monkeypatch.setattr(gather, "correct_drift", lambda game: asked.append(1))
    mover = SimpleNamespace(offset=(1.5, -7.0), jump=lambda: None,
                            walk_to=lambda x, z: walked.append((x, z)))
    gather._back_to_start(SimpleNamespace(mover=mover), None, True)
    assert walked == [(0, 0)] and not asked
    gather._back_to_start(SimpleNamespace(mover=mover), None, False)
    assert asked and len(walked) == 1           # 7 studs unseen on a guess: no
    asked.clear()
    mover.offset = (3.0, 1.0)
    gather._back_to_start(SimpleNamespace(mover=mover), None, False, None)
    assert not asked and walked[-1] == (0, 0)


@pytest.mark.parametrize("saturator, ends", [
    ((0.0, 0.0), (0.0, 0.0)),
    ((17.0, 2.0), (0.0, 0.0)),      # we landed 17 studs off the usual spot: walk on to it
    ((40.0, 0.0), (40.0, 0.0)),     # too far to walk unseen: from the saturator, like Natro
])
def test_with_our_place_lost_the_saturator_says_where_we_are(monkeypatch, saturator, ends):
    """Live (clover, laps 14 and 22, Dec 24) the walk home started 30 studs off."""
    from types import SimpleNamespace

    from bssmacro.tasks import gather

    class Mover:
        x, z = -30.0, 6.0               # where we think we are
        real = [-12.0, 9.0]             # where we are

        @property
        def offset(self):
            return self.x, self.z

        def jump(self):
            pass

        def walk_to(self, x, z):
            self.real = [self.real[0] + x - self.x, self.real[1] + z - self.z]
            self.x, self.z = x, z
    mover = Mover()

    def lines_up(game):
        mover.real = list(saturator)
        mover.x = mover.z = 0.0
        return True
    monkeypatch.setattr(gather, "correct_drift", lines_up)
    gather._back_to_start(SimpleNamespace(mover=mover), None, False, saturator)
    assert mover.real == pytest.approx(ends)


def test_the_way_out_is_the_way_in_backwards():
    from bssmacro.tasks.roam import way_out

    # In round a rock: 12 studs along its side first, then across.
    came = [(0.0, float(z)) for z in range(13)] + [(-float(x), 12.0) for x in range(1, 31)]
    out = way_out(came, lambda x, z: x <= -20.0)
    assert out[0] == (-20.0, 12.0) and out[-1] == (0.0, 0.0)
    assert len(out) == 3 and max(abs(out[1][0]), abs(out[1][1] - 12.0)) <= 1.5
    ring = came[:13] + [(4.0, 12.0), (8.0, 8.0), (4.0, 4.0), (1.0, 7.0)] + came[8:]
    assert way_out(ring, lambda x, z: x <= -20.0) == out        # not round it again
    assert way_out(came, lambda x, z: True) == []               # landed in the field
    assert way_out(came[:5] + came[25:], lambda x, z: x <= -20.0) == []     # our place jumped


def test_jumps_on_the_way_back_to_a_landing_beside_the_field():
    from types import SimpleNamespace

    from bssmacro.tasks import gather

    walked, jumps = [], []
    mover = SimpleNamespace(offset=(-21.0, 12.0), jump=lambda: jumps.append(1),
                            walk_to=lambda x, z: walked.append((x, z)))
    gather._back_to_start(SimpleNamespace(mover=mover), None, True)
    assert walked == [(-10.5, 6.0), (0.0, 0.0)] and len(jumps) == 2


def test_the_crab_is_only_dodged_when_asked():
    from bssmacro.config import Config

    def on(field, ask):
        cfg = Config()
        assert cfg.ai.dodge_crab is False
        cfg.ai.dodge_crab = ask
        game = bare_game(cfg=cfg)
        r = Roamer(game, GatherTrip(game, FieldSlot(field)), field, None, looker=object(), eyes=object())
        return r.crabby, r.map.margin

    assert on("coconut", False) == (False, 2)
    assert on("coconut", True) == (True, 2)
    assert on("clover", True) == (False, 3)


def test_a_token_that_goes_out_of_sight_is_counted_once():
    # Sunflower's trip report said 1,275 tokens in three minutes (Dec 22).
    mem, tok = TokenMemory(), Token(0, 0, 8, "honey", 0.9)
    everywhere = lambda x, z: True      # noqa: E731

    def look(t, *spots):
        mem.look([(x, z, tok) for x, z in spots], t, everywhere)
        return sum(mem.count(s) for s in mem.spots if not s.counted and s.hits >= 2)

    assert look(1.0, (10, 0)) == 0 and look(1.2, (10, 0)) == 1
    for t in (1.4, 1.5, 1.6, 1.7, 1.8, 1.9):
        look(t)                                     # behind a bee
    assert not mem.spots
    look(2.0, (10.5, 0)), look(2.2, (10.5, 0))
    assert mem.apart == (1, 0)
    mem.touched(10, 0, 3.0)
    assert mem.apart == (1, 1)
    look(9.5, (10, 0)), look(9.7, (10, 0))          # a new one on the same spot
    assert mem.apart == (2, 1)
    mem.touched(10, 0, 10.0)
    look(11.5, (10, 0))                             # walked over and still there: a sign
    assert mem.apart == (1, 1)


def test_the_crab_is_logged_even_when_it_isnt_dodged(caplog):
    from types import SimpleNamespace

    caplog.set_level("INFO")
    for crabby in (False, True):
        r = Roamer.__new__(Roamer)
        r.crabby, r.snail_at, r.replan = crabby, float("-inf"), False
        r.map = seen(field_frame(left=-60, right=60, up=40, down=-40))
        look = SimpleNamespace(flat=field_frame(), crab=(640.0, 120.0))
        r._crab(look, (0.0, 0.0), 0.0)
        assert r.map.avoiding == crabby == r.replan
    said = [m.getMessage() for m in caplog.records if "Coconut Crab is at" in m.getMessage()]
    assert len(said) == 2 and "keeping away" in said[1] and "keeping away" not in said[0]


def test_a_field_is_never_taken_to_be_bigger_than_it_is():
    # Cactus drops into strawberry past its top edge, and with the edge hidden
    # by light and plants the two looked like one field (Dec 22).
    f = field_frame(left=-30, right=30, up=43, down=-20)
    f[(f == (90, 170, 97)).all(axis=2)] = (90, 170, 97)
    m = seen(f, m=FieldMap((60, 40)))
    assert m.is_safe(0, 0) and m.is_safe(0, -14)
    rows, cols = np.nonzero(m.field)
    assert np.ptp(rows) * 2 <= 60 + 10 and np.ptp(cols) * 2 <= 60 + 10
    assert min(np.ptp(rows), np.ptp(cols)) * 2 <= 40 + 10


def test_once_settled_ours_isnt_swapped_for_a_field_farther_off():
    # Cactus' flowers were used up and in pieces, so two other fields were
    # compared, and we walked over the grass to one of them (Dec 22).
    m = seen(two_beds(), looks=12, m=FieldMap((144, 72), None, False))
    assert m.home[0] > HALF and m.is_safe(0, 20)
    patch = slice(HALF + 4, HALF + 15), slice(HALF - 5, HALF + 6)
    home, left = m.home, m.votes[patch].copy()
    m.votes[:HALF + 15] = -1.0                  # all but one patch, which is too small
    m.votes[patch] = left                       # to pass for a field
    for _ in range(12):
        m.observe(two_beds(up_white=0.2, down_white=0.95), (0.0, 75.0), 0.0)
    assert m.home == home and m.is_safe(0, 20) and not m.on_field(0, 95)


def test_the_edge_shows_on_one_side_when_a_plant_hides_it_on_the_other():
    # Cactus and strawberry above it: the strip between them only showed on the
    # right, and the box slid up to take in strawberry's first row (Dec 22).
    m = FieldMap((132, 72), 3)
    m.votes[:] = -1.0
    o = HALF
    m.votes[o - 2:o + 54, o - 30:o + 37] = 1.0      # bottom at -4, strawberry joined on top
    m.votes[o + 34:o + 37, o + 4:o + 37] = -1.0     # the strip, where it shows: from 68 up
    m.votes[o - 2:o + 1, o - 30:o + 4] = 0.0        # used up, or under a glow
    assert m.is_safe(0, 58) and not m.on_field(-20, 72) and not m.is_safe(-20, 66)


def test_the_next_fields_flowers_are_left_out():
    # Joined to ours at one side, where a plant hides the strip between them.
    f = two_beds(up_white=0.5, down_white=0.5, strip=(16, 20))
    k, h = 2560 / 1280 * 0.057, 764
    zz = (h / 2 - np.arange(h)) * k
    whole = field_frame(left=-50, right=50, up=34, down=-34)
    f[(zz > 15) & (zz < 21), 330:560] = whole[(zz > 15) & (zz < 21), 330:560]
    m = seen(f, m=FieldMap((100, 50)))
    assert m.is_safe(0, 0) and m.is_safe(0, -26)
    assert not m.on_field(0, 30) and not m.on_field(-20, 28)


def test_a_place_must_fit_the_edges_in_sight():
    m = FieldMap((120, 100))
    f = field_frame(left=-30, right=60, up=40, down=-10)
    for _ in range(8):
        m.observe(f, (0.0, 0.0), 0.0)
    ground = vision.ground_grid(f)
    assert m.agrees(ground, f.shape, (0.0, 0.0)) > 0.9
    assert m.agrees(ground, f.shape, (2.0, -2.0)) > 0.9      # give or take a little
    assert m.agrees(ground, f.shape, (0.0, 34.0)) < 0.55
    inside = vision.ground_grid(field_frame(left=-90, right=90, up=60, down=-60))
    assert m.agrees(inside, f.shape, (15.0, 15.0)) > 0.55     # no edge in sight: can't tell


def test_fast_walking_keeps_farther_from_the_edge():
    m = seen(field_frame())
    before = m.safe.sum()
    m.keep_off(m.margin + 1)
    assert m.safe.sum() < before and m.is_safe(0, 0)


def test_a_drop_in_haste_is_believed_when_the_walking_shows_it():
    from types import SimpleNamespace

    from bssmacro.core.buffs import SpeedBuffs

    said, denied = [], []
    speed = SimpleNamespace(doubt=SpeedBuffs(0), buffs=SpeedBuffs(8), walkspeed=33.0,
                            believe=lambda: said.append(1), deny=lambda: denied.append(1))
    r = Roamer.__new__(Roamer)
    r.mover, r.slow = SimpleNamespace(speed=speed), 0
    assert r._slowed(1.0) and r._slowed(0.55) and r._slowed(0.95) and not said
    assert len(denied) == 2             # as fast as ever: a misread
    assert r._slowed(0.55) and r._slowed(0.6) and said == [1]
    speed.doubt = None
    assert not r._slowed(0.5)


def _dim_roamer():
    from types import SimpleNamespace

    r = Roamer.__new__(Roamer)
    r.tracked, r.tracked_at, r.closed_at, r.lost_from, r.dim = True, 0.0, float("-inf"), None, []
    r.flowerless, r.had_flowers, r.signs, r.first_signs = None, True, [], []
    r.map = SimpleNamespace(flower_share=0.0)
    return r


def test_a_spot_where_the_camera_closes_in_and_loses_us_is_kept_off():
    r = _dim_roamer()
    for i in range(20):                         # close, but we still know our place
        r._dims(3.0, (5.0, 5.0), i * 0.1)
    assert not r.dim
    r.tracked = False
    for i in range(20, 60):
        r._dims(3.0, (i - 20.0, 5.0), i * 0.1)
    assert r.dim == [(0.0, 5.0)] and r._is_dim(3, 5) and not r._is_dim(9, 5)
    r = _dim_roamer()
    r.tracked = False
    for i in range(40):                         # lost with the camera where it should be
        r._dims(1.0, (0.0, 0.0), i * 0.1)
    assert not r.dim


def test_another_fields_flowers_end_the_trip_wherever_we_think_we_are():
    # Cactus, Dec 23: in strawberry from 00:57:44 to 00:58:46, and every few
    # seconds the place it took itself for lay on cactus' map again.
    from collections import deque

    from bssmacro.tasks.gather import LeaveField
    r = _dim_roamer()
    r.map.flower_share, r.map.restarts, r.map.on_field = 0.4, 0, lambda x, z: True
    r.map.colour = "mixed"
    r.signs, r.elsewhere, r.fallen, r.golds, r.field = deque(maxlen=9), None, None, [], "cactus"
    r.mover = type("M", (), {"offset": (0.0, 0.0)})
    for i in range(30):
        r._lost(0.4, True, i * 0.3)
    r.tracked_at = 9.0
    for i in range(40):                     # one look here and there still says little
        r._lost(0.98 if i % 3 == 0 else 0.4, False, 9.0 + i * 0.1)
    with pytest.raises(LeaveField):
        for i in range(40):
            # Every tenth look seems to fit, and every fourth tells nothing.
            r._lost(None if i % 4 == 0 else 0.98, i % 10 == 9, 13.0 + i * 0.3)
    assert i * 0.3 < 8.0


def test_no_flowers_under_a_mushroom_cap_doesnt_end_the_trip_so_soon():
    # Mushroom, Dec 22: ended twice in three trips, one of them on the field.
    from bssmacro.tasks.gather import LeaveField

    def ends(zoom):
        r, t = _dim_roamer(), 0.0
        r.tracked, r._earning = False, lambda now: False
        while t < 30:
            r._dims(zoom, (0.0, 0.0), t)
            try:
                r._lost(None, False, t)
            except LeaveField:
                return t
            t += 0.1
        return None

    assert 5.0 <= ends(1.0) < 5.3
    assert 10.0 <= ends(3.4) < 10.3


def _walker(clock, field="mushroom", walkspeed=33.0):
    """A walker on a wide open field whose clock and steps we set by hand."""
    game = bare_game(lambda: clock[0], walkspeed=walkspeed)
    r = Roamer(game, GatherTrip(game, FieldSlot(field)), field, None, looker=object(), eyes=object())
    seen(field_frame(-60, 60, 60, -60), m=r.map)
    r.start, r.tracked_at = (0.0, 0.0), 0.0
    return r


def test_a_part_of_the_field_left_for_long_pulls_us_there():
    # Tokens fall round us, so going for tokens alone keeps us in one place.
    clock = [0.0]
    r = _walker(clock)
    r._speed = lambda: 33.0

    def stay(until, at=(0.0, 0.0)):
        while clock[0] < until:
            r.lately.append((clock[0], *at))
            clock[0] += 0.5

    stay(20.0)
    assert r._pull((0.0, 0.0)) == 0.0
    stay(35.0)
    soon, there = r._pull((0.0, 0.0)), r.away
    assert soon > 0 and math.hypot(there.x, there.z) >= r.PART and r.map.is_safe(there.x, there.z)
    r.bound = True                              # on our way: for that one, ever more
    stay(45.0)
    assert r._pull((0.0, 0.0)) > soon and r.away is there
    stay(300.0)
    assert r._pull((0.0, 0.0)) == r.MOST
    stay(301.0, (there.x, there.z))             # there we are: on to another part
    assert r._pull((there.x, there.z)) > 0
    assert r.away is not there and math.dist((r.away.x, r.away.z), (there.x, there.z)) >= r.PART
    assert r.roamed and max(r.roamed) < 0.5     # we never got round much


def test_of_the_parts_left_long_it_goes_to_the_one_with_balloons():
    clock = [0.0]
    r = _walker(clock)
    r._speed = lambda: 33.0
    while clock[0] < 45.0:
        r.lately.append((clock[0], 0.0, 0.0))
        clock[0] += 0.5
    plain = r._pull((0.0, 0.0))
    r.away, r.part = None, -math.inf
    r.balloons = [(-40.0, -40.0, clock[0]), (-36.0, -44.0, clock[0])]
    assert r._pull((0.0, 0.0)) == pytest.approx(plain)      # no reason to pass over more tokens on the way
    assert r._by_balloons(r.away.x, r.away.z) == 2


def test_walking_in_from_beside_the_field_is_no_step_off_it(caplog):
    from types import SimpleNamespace

    from bssmacro.core import vision

    caplog.set_level("INFO")
    r = _walker([0.0])
    r.counters = SimpleNamespace(trips=0)
    grass, flowers = vision.OFF_FIELD_SCORE + 1, 0.0

    def feet(at, *scores):
        r.mover.offset, r.tracked = at, True
        for s in scores:
            r._feet(s, 0.0)

    feet((0.0, 75.0), grass, grass)         # the way there ended below the field
    assert "Landed beside the field" in caplog.text and "Off the field" not in caplog.text
    assert r.counters.trips == 0 and r.replan
    feet((0.0, 0.0), flowers, flowers)
    feet((0.0, 75.0), grass, grass)         # and this time we did walk off it
    assert "Off the field at (0, 75)" in caplog.text and r.counters.trips == 1


def test_haste_the_buff_bar_doesnt_show_is_seen_in_our_steps():
    from types import SimpleNamespace

    r = Roamer.__new__(Roamer)
    shown = [1.0]
    r.mover, r.unread = SimpleNamespace(speed=lambda: shown[0]), (1.0, 1.0, 0.0)
    assert r._factor() == 1.0
    assert r._hasty(1.8) and r._factor() == 1.0         # once can be anything
    assert r._hasty(1.9) and r._factor() == 1.8
    assert not r._hasty(1.0) and r._factor() == 1.8
    shown[0] = 1.8                                      # now it shows: not twice over
    assert r._factor() == 1.8


def test_only_a_late_picture_stops_us_near_an_edge():
    # Any picture over 0.3 s old did, and at 3 to 4 a second they all get that
    # old: 7 seconds a minute of standing still near sunflower's edges.
    clock = [10.0]
    r = _walker(clock)
    r._run_on = lambda: (0.0, 0.0)
    r.tracked = True
    r.heading, r.turned = (1, 0), 9.0
    r.path = [(12.0, 0.0)]
    r._clear_ahead = lambda studs=9.0: studs < 0.5      # an edge right ahead
    for old, held in ((0.4, {"d"}), (1.0, set())):
        r.looked_before = clock[0] - old
        r._steer()
        assert r.held == held, old


def test_it_turns_where_the_leg_ends_however_short_the_leg_was():
    clock = [10.0]
    r = _walker(clock)
    r._run_on = lambda: (0.0, 0.0)
    # Just turned right, and the token beside us is now straight up: go up now,
    # not once this heading has been held long enough.
    r.heading, r.turned = (1, 0), clock[0] - 0.05
    r.path = [(0.0, 12.0)]
    r._steer()
    assert r.heading == (0, 1)
    # Still well to the right of us as well as up: that can wait a moment.
    r.heading, r.turned = (1, 0), clock[0] - 0.05
    r.path = [(8.0, 12.0)]
    r._steer()
    assert r.heading == (1, 0)


@pytest.mark.parametrize("late", [0.0, 0.1, 0.16])
def test_it_learns_how_late_the_picture_shows_a_key(late):
    clock = [0.0]
    r = _walker(clock)
    steps, x, z = [(0.0, 0.0, 0.0)], 0.0, 0.0
    for i in range(1, 600):                     # turn a corner every 0.4 s, for 18 s
        t = i * 0.03
        way = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(t / 0.4) % 4]
        x, z = x + way[0] * 33 * 0.03, z + way[1] * 33 * 0.03
        steps.append((t, x, z))
        r.trail.append((t, x, z))
        r.keys_at = t - t % 0.4
        if i % 4 == 0:
            then = min(steps, key=lambda s: abs(s[0] - (t - late)))
            r._how_late(t, then[1:])
    assert r.late == pytest.approx(late, abs=0.021)


def test_how_fast_we_walk_shows_through_a_turn():
    # Looks 0.33 s apart seldom lie on one leg, so a misread haste was never
    # put right by the walking, and four fields were lost (simulator).
    r = Roamer.__new__(Roamer)
    r.late = 0.1
    # Our steps: right at 50 studs a second until t = 0.2, then up.
    r._gone_at = lambda t: (50.0 * min(t, 0.2), 50.0 * max(0.0, t - 0.2))
    was = (0.1, 0.0, 0.0)
    a, b = r._gone_at(0.0), r._gone_at(0.3)
    went = b[0] - a[0], b[1] - a[1]
    assert r._how_fast(was, 0.4, went) == pytest.approx(1.0)
    assert r._how_fast(was, 0.4, (went[0] * 0.6, went[1] * 0.6)) == pytest.approx(0.6)
    assert r._how_fast(was, 0.4, (went[0], 0.0)) is None         # slid along a wall
    assert r._how_fast(was, 0.9, went) is None and r._how_fast(None, 0.4, went) is None


def test_rings_arent_placed_while_we_dont_know_our_place(monkeypatch):
    # They were put 10 studs off, passed for another throw, and we ran there.
    from bssmacro.tasks.choose import Precision

    walk, lost = [], []
    seen, look, track = Roamer._seen, Precision.look, Roamer._track

    def _track(self, view):
        track(self, view)
        if int(view.at) % 3 == 0:
            self.tracked = False

    def _seen(self, view):
        walk[:] = [self, view]
        seen(self, view)

    def _look(self, found, now, in_view=None):
        if walk[1].rings and not walk[0].tracked:
            lost.append(found)
            assert in_view is None      # nor can we tell that one is gone
        return look(self, found, now, in_view)

    monkeypatch.setattr(Roamer, "_seen", _seen)
    monkeypatch.setattr(Precision, "look", _look)
    monkeypatch.setattr(Roamer, "_track", _track)
    sim.run_trip("spider", world=sim.World.live(), minutes=0.6, seed=3000)
    assert lost and not any(lost)


def test_the_way_to_a_ring_starts_where_a_key_takes_hold(monkeypatch):
    # Planned from where we were, its first corner lay behind us by the time the
    # game acted on it, and we zigzagged to every ring (simulator, Dec 23).
    from bssmacro.tasks.choose import Precision

    walk, off = [], []
    go, plan = Roamer._go_for_rings, Precision.plan

    def _go(self, here):
        walk[:] = [self]
        return go(self, here)

    def _plan(self, here, *rest):
        order = plan(self, here, *rest)
        if order:
            off.append(math.dist(here, walk[0]._run_on()))
        return order

    monkeypatch.setattr(Roamer, "_go_for_rings", _go)
    monkeypatch.setattr(Precision, "plan", _plan)
    sim.run_trip("spider", world=sim.World.live(), minutes=0.6, seed=3000)
    assert off and max(off) < 0.01


def test_tokens_are_picked_up_with_the_camera_a_step_too_close(monkeypatch):
    # Even when zooming out does nothing.
    from bssmacro.training import land

    closer = land.LandField._closer
    monkeypatch.setattr(land.LandField, "_closer", lambda self, *a: max(1.29, closer(self, *a)))
    score = sim.run_trip("cactus", world=sim.World.live(), minutes=0.6, seed=6007)
    # A trip with several throws: seeds with only one say little about the rings.
    assert score.taken >= 15 and score.rings >= score.sets >= 3 and not score.left


def test_the_fields_middle_shows_from_two_of_its_edges():
    m = FieldMap((80, 60))
    row, col = m.cell(10.0, -20.0)          # its middle, in studs from where we landed
    m.votes[row - 22:row + 23, col - 30:col + 31] = -1.0
    m.home = row, col
    m.votes[row - 15:row + 15, col - 20:col + 20] = 1.0
    x, z = m.lies()
    assert abs(x - 10.0) <= 2.0 and abs(z + 20.0) <= 2.0
    m.votes[:, col + 5:] = 0.0              # the right and the upper part not seen
    m.votes[row + 5:] = 0.0
    m._field = None
    x, z = m.lies()
    assert abs(x - 10.0) <= 2.0 and abs(z + 20.0) <= 2.0
    m.votes[:, :col - 15] = 0.0             # nor the left one: it could lie anywhere that way
    m._field = None
    x, z = m.lies()
    assert x is None and abs(z + 20.0) <= 2.0


def _lying(r, kind, x, z):
    from bssmacro.tasks.roam import Spot

    r.memory.spots.append(Spot(x, z, kind, 0.9, r.now(), r.now(), hits=3))
    return r.memory.spots[-1]


def test_rings_come_before_a_token_link_and_the_last_one_gets_a_second():
    """andrew, Dec 23: finish the rings before anything else, stay a second at
    the last one for the tokens there, and only then go on."""
    clock = [10.0]
    r = _walker(clock)
    r.tracked, r.tracked_at, r._run_on = True, 99.0, lambda: r.mover.offset
    r.trip.backpack = 0
    link = _lying(r, "token link", -20.0, 0.0)
    r.precision.look([(12.0, 0.0, "orange"), (24.0, 0.0, "orange"), (24.0, 14.0, "purple")], clock[0])
    r._plan()
    assert len(r.targets) == 3 and r.goal is None
    for was, here in (((0, 0), (12, 0)), ((12, 0), (24, 0)), ((24, 0), (24, 14))):
        clock[0] += 0.4
        assert r.precision.walked(was, *here, clock[0])
    r.mover.offset, r.held = (24.0, 14.0), {"w"}
    held = []
    r._keys = held.append
    r._plan()
    assert r.path == [] and r.goal is None
    r._go()
    assert held == [set()]                          # stands on it
    r.held, r.last_step, r.trip.idle, r.trip.stayed = set(), clock[0] - 0.2, 0.0, 0.0
    r._count()
    assert r.trip.idle == 0.0 and r.trip.stayed == pytest.approx(0.2)       # as it means to
    honey = _lying(r, "honey", 28.0, 18.0)
    r._plan()
    assert r.goal is honey                          # or takes what lies right there
    clock[0] += 1.1
    r.memory.spots.remove(honey)
    r._plan()
    assert r.goal is link


def test_it_turns_off_for_target_practice_or_a_link_at_once():
    r = _walker([10.0])
    r.tracked, r.tracked_at, r._run_on = True, 99.0, lambda: r.mover.offset
    r.trip.backpack = 0
    boost = _lying(r, "red boost", 14.0, 0.0)
    r._plan()
    assert r.goal is boost
    _lying(r, "focus", -12.0, 0.0)
    r._plan()
    assert r.goal is boost                          # about as good: keep to it
    link = _lying(r, "token link", -12.0, 4.0)
    r._plan()
    assert r.goal is link
    target = _lying(r, "target practice", 0.0, 12.0)
    r._plan()
    assert r.goal is target


def test_baby_love_that_still_runs_is_passed_over_for_a_honey_token():
    from collections import Counter

    from bssmacro.tasks.roam import Spot, Tally

    clock = [100.0]
    r = _walker(clock)
    r.trip.skipped = Counter()

    def spot(kind, x):
        return Spot(x, 0.0, kind, 0.9, 99.0, 100.0, hits=3, counted=True, entry=Tally(x, 0.0, 100.0))

    love, melody = spot("baby love", 20.0), spot("melody", 30.0)
    honey = r._worth(spot("honey", 5.0))
    assert r._worth(love) > 5 * honey and r._worth(melody) > 5 * honey
    r.memory.spots = [love, melody]
    r._took("token link")                           # took them both, wherever they lay
    assert r._worth(love) < honey and r._worth(melody) < honey
    assert r.trip.skipped == {"baby love adds little": 1, "melody adds little": 1}
    clock[0] = 125.0
    assert r._worth(love) > 5 * honey


def test_tokens_that_a_quest_counts_are_never_too_many():
    clock = [10.0]
    r = _walker(clock)
    for _ in range(12):
        r._took("blue boost")
    assert r._priority("blue boost") == 35
    r.game.quest_tokens = frozenset({"blue boost"})
    assert r._priority("blue boost") == 150 and r._priority("honey") < 100
    r.game.quest_tokens = frozenset({"ability"})
    assert r._priority("blue boost") == r._priority("melody") == 150 and r._priority("honey") < 100


def test_a_boost_that_fades_before_we_get_there_is_left_for_a_honey_token():
    # Boosts, focus and links lie there for 4 seconds, honey for 10 (wiki, and our films of Dec 22-23).
    clock = [10.0]
    r = _walker(clock)
    r.tracked, r.tracked_at, r._run_on = True, 99.0, lambda: r.mover.offset
    r.trip.backpack = 0
    boost, honey = _lying(r, "red boost", 36.0, 0.0), _lying(r, "honey", -30.0, 0.0)
    r._plan()
    assert r.goal is boost
    clock[0] = 13.4
    r._plan()
    assert r.goal is honey


def test_a_token_is_remembered_for_as_long_as_its_kind_lasts():
    mem = TokenMemory()
    mem.look([(10, 0, Token(0, 0, 8, "focus", 0.9)), (20, 0, Token(0, 0, 8, "honey", 0.9))], 1.0, lambda x, z: False)
    kinds = lambda t: [mem.look([], t, lambda x, z: False), sorted(s.kind for s in mem.spots)][1]      # noqa: E731
    assert kinds(4.5) == ["focus", "honey"] and kinds(5.5) == ["honey"] and kinds(11.5) == []
    # Seen long after its time it's one that lasts longer, such as a duped one.
    for t in (20.0, 22.0, 24.0, 25.0):
        mem.look([(10, 0, Token(0, 0, 8, "focus", 0.9))], t, lambda x, z: True)
    assert len(mem.spots) == 1


def test_a_token_link_takes_the_ability_tokens_off_the_ground():
    r = _walker([10.0])
    for kind, x in (("token link", 0.0), ("focus", -20.0), ("honey", 9.0)):
        _lying(r, kind, x, 0.0)
    r._took("token link")
    assert [s.kind for s in r.memory.spots] == ["token link", "honey"]      # it leaves those lying


def test_a_look_in_the_quest_log_doesnt_lose_our_place(monkeypatch, caplog):
    """It stands still for it, takes no look at the field meanwhile, goes on
    from there, and walks home when the quests are done with this field."""
    caplog.set_level("INFO")
    from bssmacro.tasks import gather

    looks = []

    class Watch:
        helps = True

        def __init__(self, game, field):
            self.game, self.next = game, 12.0

        def due(self):
            return self.game.control.now() >= self.next

        def gathers(self):
            return False                # not past the field's own time

        def look(self, walking=False):
            if walking:
                return None             # not pinned
            at = self.game.mover.offset
            assert not self.game.mover.held
            self.game.control.sleep(8.0)
            assert self.game.mover.offset == at
            looks.append(at)
            self.next = self.game.control.now() + 12.0
            return len(looks) == 3

    monkeypatch.setattr(gather, "QuestWatch", Watch)
    score = sim.run_trip("pine tree", world=sim.World.live(), minutes=3.0, seed=2)
    assert len(looks) == 3 and len(set(looks)) == 3
    assert score.lost == 0 and score.astray == 0 and score.off_field_share < 1.0
    said = [r.getMessage() for r in caplog.records]
    assert any(m == "Leaving pine tree: the quests are done here" for m in said)
    assert any(m.startswith("End of trip") and "known" in m for m in said)


def test_a_pinned_quest_is_looked_at_without_standing_still(monkeypatch):
    from bssmacro.tasks import gather

    looks = []

    class Watch:
        helps = True

        def __init__(self, game, field):
            self.game, self.next = game, 12.0

        def due(self):
            return self.game.control.now() >= self.next

        def gathers(self):
            return False                # not past the field's own time

        def look(self, walking=False):
            assert walking
            looks.append(bool(self.game.mover.held))
            self.next = self.game.control.now() + 5.0
            return False

    monkeypatch.setattr(gather, "QuestWatch", Watch)
    score = sim.run_trip("pine tree", world=sim.World.live(), minutes=1.0, seed=2)
    assert len(looks) >= 8 and sum(looks) > len(looks) / 2
    assert score.lost == 0 and score.astray == 0


def _planner(clock=10.0, field="mushroom"):
    r = _walker([clock], field)
    r.tracked, r.tracked_at, r._run_on = True, clock - 1.0, lambda: r.mover.offset
    r.trip.backpack = 0
    return r


def test_a_token_that_the_last_looks_didnt_show_is_worth_less():
    # On film one that three looks had missed was there again in 1 of 7 cases (Dec 22-23), yet we
    # went for it as if we saw it lie there.
    r = _planner()
    gone, there = _lying(r, "focus", 16.0, 0.0), _lying(r, "focus", -20.0, 0.0)
    r._plan()
    assert r.goal is gone                           # the nearer one, while we see both
    gone.misses = 3
    r.goal = None
    r._plan()
    assert r.goal is there
    assert r.memory.sure(there) == 1.0 and r.memory.sure(gone) == pytest.approx(0.216)
    assert r.memory.sure(Flyer(0, 0, "lob", 1.0, 1.0, misses=3)) == 1.0         # it reckons its own way
    link = _lying(r, "token link", 16.0, 0.0)
    link.misses = 3
    assert r.memory.sure(link) == 1.0               # after the rings they come first (andrew)


def test_it_doesnt_turn_round_for_a_token_its_just_running_over():
    r = _planner()
    under, ahead = _lying(r, "focus", 3.0, 0.5), _lying(r, "honey", 25.0, 0.0)
    r._run_on = lambda: (5.0, 0.0)                  # the keys we hold carry us on to there
    r._plan()
    assert under.due and r.goal is ahead
    r.mover.offset, r._run_on = (9.0, 0.0), lambda: (14.0, 0.0)
    r._plan()                                       # past it, and we missed it
    assert not under.due and under.tries == 1


def test_a_token_out_of_reach_past_the_edge_is_left():
    r = _planner(field="pine tree")
    edge = next(x for x in range(0, 120) if math.dist(r.map.nearest_safe(float(x), 0.0), (x, 0.0)) > 3.0)
    r.mover.offset = (edge - 20.0, 0.0)
    past = _lying(r, "token link", float(edge), 0.0)
    inside = _lying(r, "honey", edge - 32.0, 0.0)
    r._plan()
    assert r.goal is inside and not past.tries


def test_one_plain_look_is_enough_for_a_link():
    # It lies there for 4 seconds, and the second look came half a second after the first on
    # average; now and then not at all (simulator, Jan 1).
    r = _planner()
    link, honey = _lying(r, "token link", 16.0, 0.0), _lying(r, "honey", -16.0, 0.0)
    link.hits, link.conf = 1, 0.6                   # most of what looks a bit like one is a bee
    r._plan()
    assert r.goal is honey
    link.conf = 0.8
    r._plan()
    assert r.goal is link
    link.kind = "focus"                             # of other kinds too many are gone a look later
    r._plan()
    assert r.goal is honey


def test_a_link_comes_before_a_bloom_among_the_balloons():
    r = _planner(field="pine tree")
    r.balloons = [(-16.0, 0.0, 10.0)] * 3
    boost, link = _lying(r, "blue boost", -14.0, 0.0), _lying(r, "token link", 24.0, 0.0)
    assert r._shade(boost.x, boost.z) > 2 * r._shade(link.x, link.z)
    r._plan()
    assert r.goal is link
    r.memory.spots.remove(link)
    honey = _lying(r, "honey", 12.0, 0.0)
    r._plan()
    assert r.goal is boost and honey in r.memory.spots      # the rest still go by the balloons


def test_a_token_where_the_map_is_still_blank_is_gone_for(monkeypatch):
    # Beside the hotbar tokens show, but the ground isn't read: by its edges that's still our field.
    r = _planner(field="pine tree")
    x = next(x for x in range(0, 120) if math.dist(r.map.nearest_safe(float(x), 0.0), (x, 0.0)) > 3.0) + 6.0
    r.map.votes[:, r.map.cell(x - 6.0, 0.0)[1]:] = 0.0
    link = _lying(r, "token link", x, 0.0)
    r._flowers = lambda here: []
    r._plan()
    assert r.goal is not link                       # we can't say how far the field goes
    monkeypatch.setattr(r.map, "lies", lambda: (x - 40.0, 0.0))
    r.map.looks += 1
    r._plan()
    assert r.goal is link
    assert all(r.map.is_safe(*p) for p in r.path)   # and no step where we haven't seen flowers
    r.map.votes[r.map.cell(x, 0.0)] = -1.0          # seen, and it's none of the field
    r.goal, r.path = None, []
    r._plan()
    assert r.goal is not link
