"""Tests that replay live failures: one or more per case in cases.yaml.

Rebuild what went wrong from the round's pictures (:mod:`tests.live.film`),
its log, or the pretend field (``bssmacro.training.sim``). A test that needs
neither can stand with the other tests of its module; only the mark counts.
"""

from __future__ import annotations

import pytest

from bssmacro.core import vision
from bssmacro.tasks.gather import LeaveField

from . import film


# Where the crab's eyes are in the pictures from above, 1280 pixels wide, looked
# up by hand. Its claws reach the ground some 12 studs below them.
CRAB = {"070037_157": (620, 71), "070038_303": (652, 150), "070040_738": (916, 220),
        "070041_888": (210, 219), "070044_275": (484, 121)}


@pytest.mark.live_case("coconut-stay-1222")
def test_it_isnt_safe_under_the_coconut_crab(make_game, clock):
    # It walked under the crab twice; the second hit at 07:00:51 killed it.
    safe = {}
    for name, r in film.play(make_game(), clock, "coconut", "frames/final17/coconut",
                             "runs/final17.log", until="070045"):
        if name in CRAB:
            dx, dz = film.studs(*CRAB[name])
            x, z = r.mover.offset
            safe[name] = r.map.is_safe(x + dx, z + dz - 12.0)
    assert safe == dict.fromkeys(CRAB, False)


@pytest.mark.live_case("blue-flower-home-1222")
@pytest.mark.live_case("bamboo-home-1222")
@pytest.mark.parametrize("field", ("blue flower", "bamboo"))
def test_e_waits_for_the_portal_in_blue_hq(make_game, monkeypatch, field):
    # E was pressed a few tiles short, at the shop, and the rest of the walk
    # home went round inside Blue HQ until it was given up.
    game = make_game(builtin_routes=True)
    looks, pressed = [], []

    def prompt_says(text):
        looks.append(text)
        return text != "portal" or looks.count("portal") > 5

    monkeypatch.setattr(game, "prompt_says", prompt_says)
    monkeypatch.setattr(game.inp, "press", lambda key, *_a, **_k: key == "e" and pressed.append(
        looks.count("portal")))
    game.travel(f"{field}_to_hive", from_reset=False)
    assert 6 in pressed


@pytest.mark.live_case("pumpkin-stay-1222")
def test_haste_that_goes_unseen_doesnt_take_us_over_the_edge():
    # With 8 stacks the log said none for a second or so, again and again: we
    # walked 60 studs a second and counted 33. Before the fix this very trip
    # left the field, and so did 8 of 32 like it on pumpkin and cactus.
    from bssmacro.training import sim

    world = sim.World(haste=8, haste_unseen=0.4, tokens_per_minute=60, walls="")
    score = sim.run_trip("pumpkin", None, world, minutes=1.0, seed=2)
    assert score.seconds > 50 and score.lost == 0
    assert score.off_field == 0


@pytest.mark.live_case("blue-flower-stay-1222")
def test_a_yellow_haze_doesnt_end_the_trip(make_game, clock):
    # From 11:52:18 a honeystorm laid a yellow haze over everything. No flower
    # was its colour any more, and the trip was given up in the field.
    shares = {name: r.map.flower_share for name, r in film.play(
        make_game(), clock, "blue flower", "frames/cmpA/blue_flower_off", "runs/cmpA.log",
        until="115224")}
    haze = [share for name, share in shares.items() if name > "115219"]
    assert len(haze) >= 5 and min(haze) > 0.2


@pytest.mark.live_case("mushroom-stay-1222")
def test_a_camera_close_to_the_caps_doesnt_end_the_trip(make_game, clock):
    # Under mushroom's caps the camera came in to a half and a third of the
    # way: too few flowers in sight, and our place unknown for ten seconds.
    names = [name for name, _r in film.play(
        make_game(), clock, "mushroom", "frames/cmpA/mushroom_off", "runs/cmpA.log",
        until="120505")]
    assert names[-1] > "120504"


@pytest.mark.live_case("cactus-stay-1222-2")
def test_cactus_stays_our_field_when_its_flowers_are_used_up(make_game, clock):
    # From 13:35:30 the field next door passed for cactus, and at 13:36:04 it
    # walked there, straight over the edge.
    far = 0.0
    for _name, r in film.play(make_game(), clock, "cactus",
                              "rounds/20261222-1313-98b99fa/failures/133607-cactus-stay",
                              "rounds/20261222-1313-98b99fa/macro.log"):
        x, z = r.map.centre(*r.map.home)
        far = max(far, abs(x - 16.0), abs(z - 14.0))
    assert far <= 30.0 and r.map.is_safe(20.0, 40.0)
    assert not r.map.on_field(90.0, 8.0)


@pytest.mark.live_case("cactus-stay-1222-3")
@pytest.mark.parametrize("trip, since, until, edge", (
    ("cactus_off1", "150410_2", "150507", 76.0), ("cactus_off2", "151520", "151608_5", 74.0)))
def test_cactus_ends_before_strawberry_begins(make_game, clock, trip, since, until, edge):
    # Both times it left over the top edge, where a cactus hides the strip of
    # grass above strawberry: the map let it walk to 2 studs from the edge.
    folder = f"rounds/20261222-1503-d612ec7/film/{trip}"
    for _name, r in film.play(make_game(), clock, "cactus", folder,
                              "rounds/20261222-1503-d612ec7/macro.log", since=since, until=until):
        pass
    top = max(z for x in range(-60, 72, 4) for z in range(40, 100, 2) if r.map.is_safe(x, z))
    assert edge - 12.0 <= top <= edge - 6.0


@pytest.mark.live_case("bamboo-stay-1222")
def test_bamboo_finds_its_place_after_coming_down_from_the_ledge(make_game, clock):
    # It walked down into the field at 18:08:06.5 and never knew its place
    # again, until it took itself for lost 14 seconds later.
    gap = longest = 0
    for name, r in film.play(make_game(), clock, "bamboo",
                             "rounds/20261222-1753-f5e8e21/failures/180823-bamboo-stay",
                             "rounds/20261222-1753-f5e8e21/macro.log",
                             since="180801_9", until="180813_2"):
        if name >= "180808_4":
            gap = 0 if r.tracked else gap + 1
            longest = max(longest, gap)
    # The film holds two pictures a second and the log's places, wrong as
    # they were, so a look here and there can't fit.
    assert longest <= 2
    assert r.map.safe.sum() > 900


@pytest.mark.live_case("pineapple-stay-1222")
def test_pineapple_goes_by_the_edges_it_sees(make_game, clock):
    # From 18:59:48.7 to 18:59:50.5 and from 18:59:53 on it stood on the grass
    # below the field, at places the map had well inside it.
    folder = "rounds/20261222-1820-7416d24/"
    for name, r in film.play(make_game(), clock, "pineapple", folder + "failures/185955-pineapple-stay",
                             folder + "macro.log", since="185903", until="185957"):
        out = "185948_9" < name < "185950_0" or name > "185953_5"
        if out:
            assert not (r.tracked and r.map.is_safe(*r.mover.offset)), name
            assert r._flowers_way()[1] > 0.5
        if name in ("185949_146", "185955_392"):
            assert r.off_since is not None


@pytest.mark.live_case("coconut-stay-1222-2")
def test_coconut_calls_a_death_a_death(make_game, clock, caplog):
    # The crab stood in the field when we arrived and killed us at 20:42:20.
    folder = "rounds/20261222-1935-85a49fe/"
    caplog.set_level("INFO")
    with pytest.raises(LeaveField):
        for name, r in film.play(make_game(), clock, "coconut", folder + "film/coconut_off",
                                 folder + "macro.log", since="204219_9", until="204236_5"):
            if name > "204224":
                assert all(g > r.HIVES for g in r.golds), name     # by the hives, in every picture
    assert "Died: the hives" in caplog.text or "No flowers in sight" in caplog.text


@pytest.mark.live_case("cactus-stay-1223")
def test_cactus_doesnt_walk_to_strawberrys_flowers(make_game, clock):
    folder = "rounds/20261223-0055-345aca5/"
    way = {}
    for name, r in film.play(make_game(), clock, "cactus", folder + "failures/005744-cactus-stay",
                             folder + "macro.log", since="005710"):
        way[name] = r._flowers_way()
    assert way["005738_752"] and way["005741_651"]                  # cactus' own
    assert way["005743_168"] is None and way["005743_632"] is None  # only strawberry's left


@pytest.mark.live_case("cactus-home-1223")
def test_a_fall_from_cactus_into_strawberry_is_noticed(make_game, clock, caplog):
    # In it from 00:57:44 until the bag was full at 00:58:46.
    folder = "rounds/20261223-0055-345aca5/"
    caplog.set_level("INFO")
    with pytest.raises(LeaveField):
        for _name, _r in film.play(make_game(), clock, "cactus", folder + "film/cactus_off",
                                   folder + "macro.log", since="005710", until="005755"):
            pass
    assert "another field" in caplog.text


@pytest.mark.live_case("bamboo-stay-1223")
def test_our_own_pack_isnt_a_dirt_path(make_game, clock):
    folder = "rounds/20261223-0538-ee41d1e/"
    scores = {}
    for name, r in film.play(make_game(), clock, "bamboo", folder + "failures/064014-bamboo-stay",
                             folder + "macro.log", since="064013_5"):
        look = r._see()
        for zoom, flat in look.others:      # what else the camera's distance may be
            if zoom >= r.CLOSE:
                scores[name, round(zoom, 2)] = r._read(flat, zoom)[6]
    assert any(name == "064014_396" for name, _ in scores)          # under the stalk
    assert max(scores.values()) < vision.OFF_FIELD_SCORE, scores


@pytest.mark.parametrize("field, folder", (
    ("bamboo", "20261222-1407-e680d12/failures/143829-bamboo-moving"),
    ("pumpkin", "20261222-1753-f5e8e21/failures/180505-pumpkin-tokens")))
def test_the_fields_edges_say_the_same_all_trip(make_game, clock, field, folder):
    # The way home is counted from the field's middle. A film's own places are
    # only good to its first picture, so all it can show is that nothing moves.
    said = [r.map.lies() for n, (_, r) in enumerate(film.play(
        make_game(), clock, field, f"rounds/{folder}", f"rounds/{folder.split('/')[0]}/macro.log"))
        if n in (45, 65, 85, 105, 125)]
    for way in zip(*said):
        assert len(said) == 5 and None not in way and max(way) - min(way) <= 4.0


@pytest.mark.live_case("pumpkin-stay-1223")
def test_a_star_over_the_flowers_doesnt_move_us(make_game, clock):
    # At 13:50:50 a bee's see-through star hid most of the flowers in sight. By
    # the edges of what was left we stood 40 studs farther up, and walked off
    # pumpkin's lower edge from there. The log's own places are wrong from here on.
    real = {"135049_569": (33, -27), "135050_122": (27, -26), "135050_648": (29, -36)}
    seen = {}
    for name, r in film.play(make_game(), clock, "pumpkin",
                             "rounds/20261223-1252-564793f/failures/135051-pumpkin-stay",
                             "rounds/20261223-1252-564793f/macro.log",
                             since="135044_700", until="135051", real=real):
        seen[name] = r.mover.offset
    for name, (x, z) in real.items():
        assert abs(seen[name][0] - x) < 12 and abs(seen[name][1] - z) < 12, seen


@pytest.mark.live_case("coconut-stay-1223")
def test_notices_that_it_is_back_at_the_hives(make_game, clock):
    # Killed as it landed (13:58:12), it took the pads and leaves by the hives
    # for flowers and walked about there until the time was up.
    folder = "rounds/20261223-1252-564793f/failures/135924-coconut-stay"
    with pytest.raises(LeaveField):
        for name, _r in film.play(make_game(), clock, "coconut", folder,
                                  "rounds/20261223-1252-564793f/macro.log", until="135845"):
            last = name
    assert last < "135842"
