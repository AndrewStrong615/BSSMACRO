"""The traced fields: what the real gatherer meets on them, without Roblox."""

import dataclasses

import pytest

from bssmacro.config import Config
from bssmacro.core import vision
from bssmacro.core.fieldmap import FieldMap
from bssmacro.training import land, lands, sim

pytestmark = pytest.mark.skipif(vision.cv2 is None, reason="needs OpenCV")

# Fewer looks a second than live has, some of them late, and landings farther off.
SLOW = dict(see_seconds=0.3, picture_lag=0.08, hiccups=0.03, haste_unseen=0.25, arrival_error=14.0)


def stand(name: str, x: float, z: float, **world) -> land.LandField:
    p = land.LandField(name, Config(), sim.World.live(night=0.0, storm=0.0, haste=0, **world), 0)
    p.inp = sim._SimInput(p)
    p.x, p.z = x, z
    p.level = float(p._at(p.high, x, z))
    return p


def walk(p: land.LandField, key: str, seconds: float) -> None:
    p.inp.key_down(key)
    p.sleep(seconds)
    p.inp.key_up(key)
    p.sleep(0.2)


@pytest.mark.parametrize("name", lands.LANDS)
def test_every_field_is_there_and_shows_its_flowers(name):
    before = next(n for n, v in vision.VIEWS.items() if v is vision.view())
    vision.set_view("overview")
    try:
        p = stand(name, 0.0, 0.0)
        assert p.on_field(*p.home) and p.level == 0.0
        ground, _xs, _ys = vision.ground_grid(vision.flatten(p.frame()))
        assert (ground > 0).mean() > 0.3
    finally:
        vision.set_view(before)


def test_walking_off_cactus_top_is_a_fall_into_strawberry():
    p = stand("cactus", -30.0, 30.0)
    walk(p, "w", 1.0)
    assert p.level == lands.DROP and p.score.left == 1 and "fell" in p.score.story[0]
    walk(p, "s", 2.0)
    assert not p.on_field(p.x, p.z)     # and there's no way back up


def test_spider_is_too_high_to_walk_onto_but_not_to_jump():
    p = stand("spider", 0.0, -60.0)
    walk(p, "w", 1.0)
    assert not p.on_field(p.x, p.z)
    p.inp.key_down("w")
    p.inp.press("space")
    p.sleep(0.5)
    assert p.on_field(p.x, p.z)


def test_something_overhead_brings_the_camera_in():
    p = stand("mushroom", -52.0, -30.0)
    p.sleep(0.2)
    p.frame()
    assert p.zoom > 2.0
    p = stand("mushroom", 20.0, -20.0)
    p.sleep(0.2)
    p.frame()
    assert p.zoom == 1.0


@pytest.mark.parametrize("name, seed, minutes, why", [
    ("cactus", 103, 0.35, "by night no flower counted as white, and cactus as pumpkin"),
    ("strawberry", 3, 0.4, "haste took us past the turn, over an edge too high to walk back up"),
])
def test_stays_on_and_keeps_moving(name, seed, minutes, why):
    score = sim.run_trip(name, world=sim.World.live(), minutes=minutes, seed=seed)
    assert not score.left and not score.false_alarms and not score.astray, (why, score.story)
    assert score.standing < 0.25 * score.seconds, why


def test_walks_out_from_under_a_plant_it_landed_beneath(monkeypatch):
    bamboo = lands.LANDS["bamboo"]
    x, z = bamboo.start
    over = lands._plant(x + 1, z - 6, 9, lands.LEAF, 22, 7)
    monkeypatch.setitem(lands.LANDS, "bamboo", dataclasses.replace(bamboo, things=(*bamboo.things, over)))
    for seed in (100, 101):
        score = sim.run_trip("bamboo", world=sim.World.live(), minutes=0.35, seed=seed)
        assert not score.left and not score.false_alarms, score.story


def test_stands_still_until_it_has_looked():
    # Landed on stump's rim, 4 studs wide: a step before the first look took
    # it down the side of the tree, for good.
    score = sim.run_trip("stump", world=sim.World.live(beside=20.0), minutes=0.15, seed=603)
    assert not score.left and score.off_field_share < 40


@pytest.mark.parametrize("name, seed", [
    ("strawberry", 601),        # between it and a white field, nearer that one
    ("pine tree", 613),         # under a tree, with nothing but leaves in sight
    ("dandelion", 743),         # between it and mushroom
    ("rose", 745),              # under a plant, with a wall to push against
    ("clover", 1016),           # between it and blue flower, which is 10 studs nearer
    ("clover", 1023),           # the same, with a tree in sight: took the camera for too close
    ("pumpkin", 5102),          # between it and pine tree
    ("pumpkin", 5105),          # the same
    ("mushroom", 1301),         # below it, with clover's flowers nearer
    ("pine tree", 1304),        # under a tree, and its first map was drawn from a look pushed in
    ("pine tree", 5405),        # under a tree, and only a corner of the field shows from beside it
    ("pepper", 2320),           # a mushroom hides the nearest flowers
    ("pepper", 5410),           # the same, on a ledge
])
def test_gets_onto_its_own_field_from_beside_it(name, seed):
    score = sim.run_trip(name, world=sim.World.live(beside=20.0), minutes=0.25, seed=seed)
    assert score.off_field_share < 40       # 80 and more in the field next to it or at the wall


def test_finds_its_place_again_after_landing_under_a_plant():
    """The first look didn't tell that the camera was pushed in, and nothing
    seen later fitted it: lost for 20 s with bamboo in plain sight."""
    world = sim.World.live(see_seconds=0.3, picture_lag=0.08, hiccups=0.03,
                           haste_unseen=0.25, arrival_error=14)
    score = sim.run_trip("bamboo", world=world, minutes=0.4, seed=712)
    assert not score.left and not score.false_alarms and score.takes


def test_rings_glow_at_night():
    # Live they're as bright as by day; here they were dimmed, and no trip by
    # night ever tried the way we walk over them.
    from bssmacro.core.rings import find_rings

    p = land.LandField("spider", Config(), sim.World.live(night=1.0, storm=0.0), 0)
    p._throw()
    p.sleep(0.6)
    vision.set_view("overview")
    try:
        found = find_rings(vision.flatten(p.frame()))
    finally:
        vision.set_view("tilted")
    assert found


@pytest.mark.parametrize("name, seed, minutes, world, why", [
    ("spider", 902, 1.0, {}, "the flowers all look alike there, and it didn't know its place for 15 s"),
    ("pine tree", 912, 0.15, SLOW, "ran on by a place reckoned while the last look had shown the edge"),
    ("pine tree", 914, 0.15, SLOW, "the same, over the top edge"),
    ("pine tree", 2003, 0.15, SLOW, "didn't see its haste, and the first steps were twice as long as it thought"),
    ("spider", 1003, 0.4, dict(beside=20.0), "lost its place in the first looks and walked round until it gave up"),
    ("spider", 1006, 0.4, dict(beside=20.0), "pushed against the field's side for 12 s and counted the steps"),
    ("spider", 1605, 0.25, dict(beside=20.0), "slid along its side, and looked for its place 100 studs on"),
    ("cactus", 2030, 0.3, dict(beside=20.0), "a blue field 90 studs off became ours after 13 s on cactus"),
    ("cactus", 2050, 0.3, dict(beside=20.0), "home moved into the field, and strawberry came within its size"),
    ("mushroom", 2203, 0.3, dict(beside=20.0), "stood under a cap for 5 s with gathered flowers beside it"),
    ("cactus", 2324, 0.3, dict(beside=20.0), "pine tree next door passed for it, having less white"),
    ("clover", 2322, 0.3, dict(beside=20.0), "110 studs from where it landed it was off its own map"),
    ("sunflower", 2322, 0.3, dict(beside=20.0), "a corner of it had too much red to be a white field's"),
    ("blue flower", 2401, 0.6, SLOW, "at night the top of the blue wall passed for flowers"),
    ("strawberry", 1902, 0.4, {}, "slid along its side below the edge for 2 s before it jumped"),
    # Live, Dec 26: both trips of a night. Here it was 16 of 16.
    ("clover", 5, 0.3, dict(haste=6), "blue flower's flowers below its edge passed for more of it"),
    ("clover", 6, 0.3, dict(haste=6), "the same"),
])
def test_stays_on_after_losing_its_place(name, seed, minutes, world, why):
    score = sim.run_trip(name, world=sim.World.live(**world), minutes=minutes, seed=seed)
    assert not score.left and not score.false_alarms, (why, score.story)


def test_clover_ends_where_the_red_flowers_do():
    before = next(n for n, v in vision.VIEWS.items() if v is vision.view())
    vision.set_view("overview")
    try:
        p = stand("clover", 0.0, -40.0)
        p.sleep(1.0)                    # the picture comes a little late
        m = FieldMap((104, 116), 3, None, "mixed", ledge=True)
        for _ in range(5):
            m.observe(vision.flatten(p.frame()), (p.x, p.z), 0.0)
    finally:
        vision.set_view(before)
    assert m.under is not None and abs(m.centre(m.under, 0)[1] + 58) <= 4     # its edge
    assert m.on_field(0.0, -50.0) and not m.on_field(0.0, -66.0)


def test_gets_back_on_from_just_below_an_edge():
    # Stood just below strawberry's left edge and took itself for 52 studs
    # farther right, until the trip was given up.
    score = sim.run_trip("strawberry", world=sim.World.live(**SLOW), minutes=0.6, seed=940)
    assert score.off_field_share < 25, score.story      # 31% before


@pytest.mark.parametrize("name, seed, minutes, why", [
    ("spider", 1629, 0.25, "stood under the field's side and pushed"),
    ("mushroom", 1301, 0.35, "stopped 3 studs from the spot, too far to be there and too near to walk"),
])
def test_is_back_at_the_start_of_the_way_home_in_time(name, seed, minutes, why, caplog):
    with caplog.at_level("INFO"):
        sim.run_trip(name, world=sim.World.live(beside=20.0), minutes=minutes, seed=seed)
    assert "in time" not in caplog.text, why


@pytest.mark.parametrize("name, seed, why", [
    ("cactus", 2100, "a plant stood between it and the landing spot"),
    ("pumpkin", 2102, "the landing spot is higher than the field's edge"),
    ("clover", 2103, "ended across a giant leaf from it, 52 studs off"),
])
def test_goes_back_to_where_it_landed_beside_the_field(name, seed, why):
    score = sim.run_trip(name, world=sim.World.live(beside=20.0), minutes=0.3, seed=seed)
    assert not score.astray and not score.left, (why, score.story)


@pytest.mark.parametrize("name, seed, minutes", (
    ("clover", 2322, 0.3), ("pine tree", 2321, 0.3), ("strawberry", 51, 0.3),
    ("blue flower", 5103, 0.5), ("sunflower", 5404, 0.5)))      # by night, when grass tells little
def test_the_way_home_starts_where_the_route_usually_ends(name, seed, minutes):
    # Live, landings on one field lay up to 30 studs apart, and so did the
    # starts of the way home (Dec 22-23). On pine tree we landed under the big
    # tree, where nothing shows, and it began 87 studs off (simulator).
    import math

    from bssmacro.training import lands

    ends = []
    finish = land.LandField.finish
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(land.LandField, "finish",
                      lambda self: ends.append((self.x, self.z, self.home)) or finish(self))
        score = sim.run_trip(name, world=sim.World.live(beside=20.0), minutes=minutes, seed=seed)
    (x, z, landed), usual = ends[0], lands.LANDS[name].start
    assert math.dist(landed, usual) > 15.0          # or this proves nothing
    assert math.dist((x, z), usual) < 6.0 and not score.astray


def test_zooms_out_when_the_setup_didnt():
    # Cactus, live, Dec 23: 1.29 times too close all trip, and not one token.
    score = sim.run_trip("cactus", world=sim.World.live(near=1.29), minutes=0.4, seed=4)
    plain = sim.run_trip("cactus", world=sim.World.live(), minutes=0.4, seed=4)
    assert not score.left and score.taken >= 0.7 * plain.taken > 3


def test_a_ledge_under_a_wall_is_no_field_by_night():
    # Only a strip of the wall showed, and strawberry's top edge lay 3 studs too high.
    score = sim.run_trip("strawberry", world=sim.World.live(beside=20.0), minutes=0.3, seed=5302)
    assert not score.left, score.story


def test_zooms_out_after_landing_under_a_plant():
    world = sim.World.live(near=1.33, arrival_error=14, haste_every=4.0, haste=9, haste_unseen=0.15,
                           see_seconds=0.24)
    score = sim.run_trip("bamboo", world=world, minutes=0.4, seed=6105)
    assert not score.left and not score.false_alarms, score.story


@pytest.mark.parametrize("field, seed", [
    ("clover", 6300),       # blue flower's flowers in the first looks hid that we were too close
    ("blue flower", 6402),  # the usual spot lay past the part of the field we had seen
    ("spider", 6401),       # held by the field's side; the zoom read a hair different each look
    ("coconut", 6401),      # stood under a palm, and up close one red flower looked like another field
    ("cactus", 6800),       # landed on pumpkin with but a strip of cactus in sight
    ("pumpkin", 6803),      # went for the saturator, 40 studs from where the way home starts
])
def test_everything_hard_at_once(field, seed):
    world = sim.World.live(beside=20.0, near=1.2, haste_every=4.0, haste=9, haste_unseen=0.2,
                           see_seconds=0.27, picture_lag=0.06, hiccups=0.02)
    score = sim.run_trip(field, world=world, minutes=0.6, seed=seed)
    assert not score.left and not score.astray, score.story


@pytest.mark.parametrize("field, seed", [
    ("clover", 7700),       # landed under a leaf beside it, with only blue flower in sight
    ("blue flower", 7805),  # used up, by night: every second flower lined up better than every one
    ("pineapple", 8104),    # used-up flowers in a honeystorm passed for bare ground
    ("clover", 8101),       # the map was drawn 8 studs from where the saturator had been noted
    ("bamboo", 8104),       # the last steps before the walk home, forgotten 2 s later
    ("coconut", 9205),      # under a palm, five times too close passed for as usual
    ("coconut", 9234),      # going any way at all to get out from under it, over the top edge
    ("strawberry", 9300),   # 47 studs a second, a margin for walking: over its lower edge
    ("blue flower", 8304),  # used-up flowers by night passed for grass and cut the map in two
])
def test_a_slow_screen_by_night(field, seed):
    world = sim.World.live(beside=20.0, about=30.0, near=1.2, haste_every=4.0, haste=9,
                           haste_unseen=0.2, see_seconds=0.27, picture_lag=0.08, hiccups=0.03,
                           night=0.5, storm=0.3)
    score = sim.run_trip(field, world=world, minutes=0.6, seed=seed)
    assert not score.left and not score.astray, score.story


@pytest.mark.parametrize("field, seed, night, storm", [
    ("mushroom", 8501, 0.3, 1.0),   # planks below the field looked like its edge
    ("dandelion", 8503, 0.3, 1.0),  # so did the end of the picture
    ("cactus", 8508, 1.0, 0.5),     # stopped looking for its place after one look that didn't fit
    ("mountain top", 8603, 0.5, 0.3),   # two flower tiles off, past where we looked
])
def test_the_walk_home_begins_right_by_night(field, seed, night, storm):
    world = sim.World.live(beside=20.0, about=30.0, near=1.2, haste_every=4.0, haste=9,
                           haste_unseen=0.2, see_seconds=0.27, picture_lag=0.08, hiccups=0.03,
                           night=night, storm=storm)
    score = sim.run_trip(field, world=world, minutes=0.6, seed=seed)
    assert not score.left and not score.astray, score.story


def test_waits_for_the_screen_before_the_walk_home():
    # In a honeystorm the screen stalled for a second just as we stopped there.
    world = sim.World.live(beside=20.0, about=30.0, near=1.2, haste_every=4.0, haste=9,
                           haste_unseen=0.2, see_seconds=0.27, picture_lag=0.06, hiccups=0.02,
                           storm=1.0)
    score = sim.run_trip("spider", world=world, minutes=0.6, seed=7300)
    assert not score.left and not score.astray, score.story


@pytest.mark.parametrize("field, ended_in, seed", [
    ("mushroom", "clover", 7), ("strawberry", "spider", 9), ("rose", "bamboo", 12),
    ("blue flower", "strawberry", 8)])
def test_notices_that_the_way_here_ended_in_another_field(field, ended_in, seed, caplog):
    # Blocked on its way to mushroom, it gathered elsewhere for 80 seconds (live, Dec 23).
    caplog.set_level("INFO")
    world = sim.World.live(missed=ended_in, night=0.0)
    score = sim.run_trip(field, world=world, minutes=0.5, seed=seed)
    assert score.lost and score.seconds < 12.0
    assert "the way here ended in another field" in caplog.text


def test_haste_that_builds_up_on_the_way():
    # Live, we arrive with none to three stacks and get one every ten seconds.
    world = sim.World.live(haste=9, haste_every=3.0, haste_unseen=0.15)
    field = land.LandField("spider", Config(), world, 1)
    speeds = []
    for field.t in (1000.0, 1029.0, 1040.0):        # none, all nine, and gone again
        speeds.append(round(field.speed / field.own_speed, 1))
    assert speeds == [1.0, 1.9, 1.0]
    score = sim.run_trip("spider", world=world, minutes=0.6, seed=5900)
    assert not score.left and not score.astray, score.story


def test_settles_where_the_way_home_starts():
    # Going by where it was, not by where it would come to rest, it rocked to and
    # fro over the spot at 45 studs a second and began the way home 7 studs off.
    score = sim.run_trip("mountain top", world=sim.World.live(), minutes=1.0, seed=906)
    assert not score.astray, score.story


def test_each_kind_of_token_lasts_as_long_as_in_the_game():
    p = land.LandField("pine tree", Config(), sim.World.live(tokens_per_minute=600.0), 1)
    p.t += 60.0
    p._drop_tokens()
    lasts = {}
    for d in p.drops:
        lasts.setdefault(d.kind, set()).add(round(d.dies - d.born, 3))
    assert lasts["token link"] == lasts["focus"] == {4.0} and lasts["honey"] == {10.0} and lasts["other"] == {4.0, 12.0}


def test_balloons_over_the_field_arent_holes_in_it():
    """Live (41,530 looks on a blue hive, Dec 25) the ground under them hardly ever read as plain."""
    before = next(n for n, v in vision.VIEWS.items() if v is vision.view())
    vision.set_view("overview")
    try:
        p = stand("pine tree", 0.0, 0.0)
        p.sleep(1.0)                # until the camera is there too
        plain = []
        for p.balloons in [], [(x, z, 9e9) for x in (-24, 0, 24) for z in (-12, 12)]:
            plain.append(float((vision.ground_grid(vision.flatten(p.frame()))[0] < 0).mean()))
        assert plain[1] - plain[0] < 0.01
    finally:
        vision.set_view(before)
