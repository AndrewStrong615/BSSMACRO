"""Farming one material first: where it goes, what it picks up, and what it leaves alone."""

import re
from pathlib import Path

import pytest

from bssmacro import constants, materials, planting
from bssmacro.config import Config, FieldSlot, PatternCard
from bssmacro.core import tokens as finder
from bssmacro.core import vision
from bssmacro.core.tokens import Token, look_again, priorities_for
from bssmacro.proving import rounds
from bssmacro.questdata import Objective, Quest
from bssmacro.tasks import quests
from bssmacro.tasks.bosses import KingBeetleTask, StumpSnailTask
from bssmacro.tasks.bugs import BugRunTask
from bssmacro.tasks.collect import DispenserTask, GlueTask
from bssmacro.tasks.fixed import follower
from bssmacro.tasks.gather import GatherTask, GatherTrip
from bssmacro.tasks.roam import NOT_LINKED, Roamer

from .conftest import bare_game

GAME = Path(materials.__file__).parent / "web" / "game"
ITEMS = Path(__file__).parent / "data" / "items.png"


def farming(first="blueberries", own=("sunflower",), hive="blue", bees=40, **settings) -> Config:
    cfg = Config()
    cfg.gather.fields = [FieldSlot(name=name) for name in own]
    cfg.ai.hive_color, cfg.character.hive_bees = hive, bees
    cfg.material.first = first
    for name, value in settings.items():
        setattr(cfg.material, name, value)
    return cfg


# ------------------------------------------------------------- what we know
@pytest.mark.parametrize("name", materials.MATERIALS)
def test_all_we_say_of_a_material_exists(name):
    m = materials.MATERIALS[name]
    cfg = Config()
    assert m.fields and set(m.fields) <= set(constants.FIELDS)
    assert set(m.stops) <= set(cfg.collect.dispensers)
    assert set(m.bugs) <= set(cfg.collect.bug_runs) and set(m.bosses) <= set(cfg.collect.bosses)
    assert set(m.tokens) <= {*materials.FACES, "item", "treat"}
    assert list(GAME.glob(f"{m.art}.*"))
    cfg.material.first = name
    assert not cfg.validate()


def test_nothing_that_gives_it_costs_an_item():
    stops = {s for m in materials.MATERIALS.values() for s in m.stops}
    assert "glue dispenser" not in stops            # that takes a gumdrop


# ------------------------------------------------------------ where it goes
@pytest.mark.parametrize("settings, fields", [
    (dict(), ("pine tree",)),
    (dict(bees=10), ("bamboo",)),                                   # Pine Tree is still shut
    (dict(first="strawberries", hive="red"), ("pepper",)),
    (dict(first="strawberries", hive="red", bees=20), ("rose",)),
    (dict(own=("rose", "cactus", "bamboo")), ("cactus", "bamboo")),  # those of our own that drop it
    (dict(own=("rose", "cactus"), field="blue flower"), ("blue flower",)),
    (dict(first="treats", field="bamboo"), ("spider",)),            # a field left from another one
    (dict(first="coconuts", bees=20), ()),
    (dict(first="none"), ()),
])
def test_it_goes_where_it_drops(settings, fields):
    assert materials.where(farming(**settings)) == fields


def test_without_turns_it_stays_with_the_first():
    cfg = farming(own=("cactus", "bamboo"))
    cfg.gather.rotate_fields = False
    assert materials.where(cfg) == ("cactus",)


def test_the_next_trip_goes_there_and_takes_turns():
    game, task = bare_game(cfg=farming(own=("rose", "cactus", "bamboo"))), GatherTask()
    game.cfg.gather.fields[2].gather_minutes = 7
    slots = [task.next_slot(game) for _ in range(3)]
    assert [s.name for s in slots] == ["cactus", "bamboo", "cactus"] and slots[1].gather_minutes == 7


def test_a_field_not_on_the_list_is_gathered_like_the_first():
    cfg = farming()
    cfg.gather.fields = [FieldSlot(name="sunflower", gather_minutes=9, walk=PatternCard(name="snake"))]
    slot = GatherTask().next_slot(bare_game(cfg=cfg))
    assert (slot.name, slot.gather_minutes, slot.walk.name) == ("pine tree", 9, "")


def test_boosts_and_quests_only_choose_among_its_fields():
    game, task = bare_game(cfg=farming()), GatherTask()
    game.boosted_field, game.boost_until = "rose", 900
    assert task.next_slot(game).name == "pine tree"
    game.boosted_field = "bamboo"
    assert task.next_slot(game).name == "bamboo"
    game.boosted_field, game.quest_field = None, "cactus"
    assert task.next_slot(game).name == "cactus"
    game.field_override = "rose"                        # sent there by hand
    assert task.next_slot(game).name == "rose"


def test_with_no_field_open_it_gathers_as_always():
    cfg = farming("coconuts", bees=20)
    assert GatherTask().next_slot(bare_game(cfg=cfg)).name == "sunflower"
    assert cfg.out_of_reach() == ["Farming coconuts needs 35 bees"]
    assert not cfg.validate()                           # it only goes without


def test_a_quest_for_elsewhere_does_not_take_us_away():
    cfg = farming()
    cfg.quests.do_quests = cfg.quests.bucko_bee = True
    game = bare_game(cfg=cfg)
    game.quests = {"a": Quest("bucko_bee", "one", [Objective("collect", "rose"), Objective("collect", "blue")])}
    quests.plan(game)
    assert game.quest_field in ("pine tree", "bamboo", "blue flower")
    game.quests = {"a": Quest("bucko_bee", "one", [Objective("collect", "rose")])}
    quests.plan(game)
    assert game.quest_field is None
    cfg.material.first = "none"
    quests.plan(game)
    assert game.quest_field == "rose"


@pytest.mark.parametrize("left, leaves", [(["rose"], False), ([], True)])
def test_a_quest_done_here_ends_the_trip_only_to_hand_it_in(left, leaves):
    cfg = farming()
    cfg.quests.do_quests = cfg.quests.bucko_bee = True
    game = bare_game(cfg=cfg)
    here = Objective("collect", "pine tree")
    game.quests = {"a": Quest("bucko_bee", "one", [here, *(Objective("collect", f) for f in left)])}

    class Log:
        def may_open(self, *a):
            return True

        def knows(self, *a):
            return False

        def look(self, *a):
            here.done = True
            return True

    game.quest_log = Log()
    assert quests.QuestWatch(game, "pine tree").look() is leaves


# --------------------------------------------------------- what it picks up
def cuts():
    sheet = vision.cv2.imread(str(ITEMS))[..., ::-1].copy()
    return [sheet[:, x:x + 64].copy() for x in range(0, sheet.shape[1], 64)]


def test_fruit_gets_its_name_only_while_farming():
    """Tokens of andrew's game: three each of the fruit, a coin on its edge and two
    sunflower seeds, and three abilities."""
    def names(**how):
        return [look_again(cut, [Token(32, 32, 32, "generic", 0.5)], **how)[0].kind for cut in cuts()]
    assert names(items=True) == [*["blueberry"] * 3, *["strawberry"] * 2, "item", *["pineapple"] * 3,
                                 *["item"] * 3, *["generic"] * 3]
    assert set(names()) == {"generic"}


def test_what_has_a_name_keeps_it():
    named = [Token(32, 32, 32, "treat", 0.5)]
    assert look_again(cuts()[0], named, items=True) == named


@pytest.mark.parametrize("name", materials.MATERIALS)
def test_it_comes_after_the_links_and_before_the_rest(name):
    cfg = farming(name, bees=50)
    field = materials.where(cfg)[0]
    prio = priorities_for(cfg.ai) | materials.priorities(cfg, field)
    wanted = {prio[t] for t in materials.MATERIALS[name].tokens}
    assert wanted == {materials.WANTED}
    assert prio["token link"] > materials.WANTED >= max(
        p for t, p in prio.items() if t not in ("target practice", "precise mark", "token link"))
    assert cfg.ai.min_priority <= materials.NOT_IT      # other fruit when there's nothing better


def test_the_walk_knows_what_it_is_after():
    cfg = farming()
    game = bare_game(cfg=cfg)
    trip = GatherTrip(game, FieldSlot())
    assert Roamer(game, trip, "pine tree", None, looker=object()).prio["blueberry"] == materials.WANTED
    assert "blueberry" not in Roamer(game, trip, "sunflower", None, looker=object()).prio
    cfg.material.first = "none"
    assert Roamer(game, trip, "pine tree", None, looker=object()).prio == priorities_for(cfg.ai)


def test_a_link_leaves_the_items_lying():
    assert {"item", *materials.FACES} <= set(NOT_LINKED) and {"item", *materials.FACES} <= set(finder.LASTS)


def test_the_ai_goes_for_it_instead_of_a_pattern():
    cfg = farming(own=("pine tree",))
    cfg.gather.fields[0].walk.name = "snake"
    game = bare_game(cfg=cfg)
    assert follower(game, cfg.gather.fields[0]) is None
    cfg.material.first = "none"
    assert follower(game, cfg.gather.fields[0]) is not None


# -------------------------------------------------------- stops and fights
def test_the_free_dispensers_for_it():
    game = bare_game(cfg=farming())
    berries, straw = DispenserTask("blueberry dispenser"), DispenserTask("strawberry dispenser")
    assert berries.wanted(game) and not straw.wanted(game)
    game.cfg.material.stops = False
    assert not berries.wanted(game)
    game.cfg.material.first, game.cfg.material.stops = "glue", True
    assert not GlueTask("glue dispenser").wanted(game)


def test_fights_only_when_asked():
    game = bare_game(cfg=farming("glue"))
    assert not BugRunTask().enabled(game) and not KingBeetleTask().enabled(game)
    game.cfg.material.fights = True
    assert BugRunTask()._wanted(game) == ["spider"] and KingBeetleTask().enabled(game)
    assert not BugRunTask._only_for_quests(game, "spider") and not StumpSnailTask().enabled(game)


# --------------------------------------------------------------- the rest
def test_planters_go_where_it_gathers():
    cfg = farming()
    cfg.planters.where_gathering, cfg.planters.mode = True, "auto"
    assert planting.gathered(cfg.planters, cfg.gather, materials.where(cfg)) == ("pine tree",)
    assert planting.gathered(cfg.planters, cfg.gather) == ("sunflower",)


def test_no_dice_for_a_field_we_are_not_in():
    cfg = farming(own=("sunflower",))
    cfg.field_boost.enabled = True
    game = bare_game(cfg=cfg)
    assert not game.field_boost._ours_next()
    cfg.material.first = "sunflower seeds"
    assert game.field_boost._ours_next()


def test_a_test_round_leaves_it_out():
    assert rounds.round_config(farming(), ["rose"], 1).material.first == "none"


def test_a_wrong_name_is_said():
    cfg = farming("honeysuckle", field="moon")
    assert [re.search("honeysuckle|moon", p)[0] for p in cfg.validate()] == ["honeysuckle", "moon"]
    assert materials.where(cfg) == ()
