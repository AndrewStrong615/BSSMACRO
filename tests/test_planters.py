"""Nectar levels, which planter goes where, and the trips to place and harvest them."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from bssmacro import planting
from bssmacro.config import Config, FieldSlot, NectarGoal, PlanterTrack
from bssmacro.core import letters, messages, pictures, vision
from bssmacro.core.nectar import draw_nectar, read_nectars
from bssmacro.planterdata import FIELD_PLANTERS, NECTAR_FIELDS, PLANTERS
from bssmacro.scheduler import Scheduler
from bssmacro.tasks import planters as task_module
from bssmacro.tasks.fieldboost import GLITTER_AGAIN, glitter_used
from bssmacro.tasks.planters import PlanterTask, load_garden

from .conftest import blank_frame

HOUR = 3600.0


def settings(**goals):
    """Settings with only these goals (in this order), every planter and field allowed."""
    cfg = Config().planters
    cfg.enabled = True
    rest = [n for n in NECTAR_FIELDS if n not in goals]
    cfg.goals = [NectarGoal(n, p) for n, p in goals.items()] + [NectarGoal(n, 0) for n in rest]
    cfg.allowed_planters = dict.fromkeys(PLANTERS, True)
    cfg.allowed_fields = dict.fromkeys(FIELD_PLANTERS, True)
    return cfg


def fill(cfg, garden, levels, now=0.0):
    """Place planters until there's none to place; their plans."""
    plans = []
    while plan := planting.choose(cfg, garden, levels):
        garden.put(garden.cycles.index(None), plan.planted(now))
        plans.append(plan)
    return plans


# ------------------------------------------------------------ nectar levels
@pytest.mark.parametrize("percent", [0, 5, 50, 100])
def test_reads_nectar_levels(percent):
    frame = blank_frame(2560, 1529)
    draw_nectar(frame, "satisfying", percent)
    draw_nectar(frame, "refreshing", 30, slot=8)
    levels = read_nectars(frame)
    assert levels["satisfying"] == pytest.approx(percent, abs=1.5)
    assert levels["refreshing"] == pytest.approx(30, abs=1.5)
    assert levels["comforting"] == levels["motivating"] == levels["invigorating"] == 0


@pytest.mark.parametrize("picture,rows,planter,field,hours", [
    ("satisfying_42", {"satisfying": 16}, "tacky", "sunflower", 5.34),
    ("motivating_53", {"motivating": 20, "satisfying": 17}, "pesticide", "spider", 6.25),
])
def test_what_a_planter_gives_live(picture, rows, planter, field, hours):
    """Minutes after two harvests on Dec 25; both nectars were at 0 before."""
    live = np.array(Image.open(Path(__file__).parent / f"data/prompts/{picture}.png")
                    .convert("RGB"))
    frame = blank_frame(2560, 1529)
    frame[:live.shape[0], :live.shape[1]] = live
    levels = read_nectars(frame)
    assert {n: round(p * 38 / 100) for n, p in levels.items() if p} == rows
    planted = planting.Plan(planter, field, hours).planted(0)
    assert planted.percent == pytest.approx(levels[planted.nectar], abs=2)


def test_the_ground_behind_the_bar_is_no_nectar():
    from bssmacro.core.nectar import COLOURS, TILE, TILE_TOP

    frame = blank_frame(2560, 1529)
    frame[TILE_TOP:TILE_TOP + TILE - 4, 400:440] = COLOURS["refreshing"]    # ends above the bottom
    frame[:, 700:702] = COLOURS["motivating"]                               # too narrow
    assert not any(read_nectars(frame).values())


# ----------------------------------------------------------------- choosing
def test_the_data_covers_every_field_and_planter():
    assert sorted(f for fields in NECTAR_FIELDS.values() for f in fields) == sorted(FIELD_PLANTERS)
    for rows in FIELD_PLANTERS.values():
        assert sorted(r[0] for r in rows) == sorted(PLANTERS)


def test_each_short_nectar_gets_a_planter_highest_priority_first():
    cfg = settings(satisfying=70, motivating=80, refreshing=80, comforting=80)
    plans = fill(cfg, planting.Garden(), {"motivating": 90})
    assert [p.nectar for p in plans] == ["satisfying", "refreshing", "comforting"]
    assert plans[0].planter == "petal"          # the best there is for pineapple
    assert len({p.planter for p in plans}) == len({p.field for p in plans}) == 3


def test_goals_change_what_is_grown():
    cfg = settings(invigorating=60)
    assert {p.nectar for p in fill(cfg, planting.Garden(), {})} == {"invigorating"}
    assert fill(cfg, planting.Garden(), {"invigorating": 65}) == []
    cfg.build_nectars, cfg.maintain_nectars = 2, 1
    assert [p.upkeep for p in fill(cfg, planting.Garden(), {"invigorating": 65})] == [True]


def test_only_what_is_allowed():
    cfg = settings(motivating=80)
    cfg.allowed_planters = {"pesticide": True, "plastic": True}
    cfg.allowed_fields = {"spider": True, "rose": True}
    cfg.blocked = [planting.pair("pesticide", "spider")]
    plans = fill(cfg, planting.Garden(), {})
    assert [(p.planter, p.field) for p in plans] == [("plastic", "spider"), ("pesticide", "rose")]


def test_fields_take_turns():
    cfg = settings(satisfying=80)
    garden = planting.Garden(last_field={"satisfying": "pineapple"})
    assert planting.choose(cfg, garden, {}).field == "sunflower"
    assert planting.choose(cfg, garden, {}, taken=["sunflower"]).field == "pumpkin"


def test_harvest_settings():
    cfg = settings(motivating=80)
    full = planting.traits("pesticide", "spider")[2]
    cfg.harvest = "full"
    assert planting.grow_hours(cfg, "pesticide", "spider", 0, 80) == full
    cfg.harvest, cfg.min_hours, cfg.max_hours = "hours", 2, 2
    assert planting.grow_hours(cfg, "pesticide", "spider", 0, 80) == 2
    cfg.harvest = "auto"
    assert planting.grow_hours(cfg, "pesticide", "spider", 75, 80) < full


@pytest.mark.parametrize("goal", [40, 60, 80, 100])
def test_automatic_never_harvests_what_it_just_placed(goal):
    """Natro's harvest times could take a nectar past what it calls overfull."""
    for field, rows in FIELD_PLANTERS.items():
        nectar = planting.FIELD_NECTAR[field]
        cfg = settings(**{nectar: goal})
        for planter, *_ in rows:
            for have in range(0, 91, 10):
                hours = planting.grow_hours(cfg, planter, field, have, goal)
                planted = planting.Plan(planter, field, hours).planted(0)
                garden = planting.Garden([planted, None, None])
                assert planting.early(cfg, garden, {nectar: have}) == []
                assert have + planted.percent <= planting.OVERFULL + 0.1


def test_three_nectars_hold_near_their_goals():
    cfg = settings(satisfying=60, motivating=60, refreshing=60)
    bars, course = planting.forecast(cfg, planting.Garden(), {}, 0, 96)
    for nectar in ("satisfying", "motivating", "refreshing"):
        late = course[nectar][192:]
        assert 50 <= sum(late) / len(late) <= 85, nectar
    for bar in bars:            # never the same planter or field twice at once
        for other in bars:
            if other is not bar and other.start < bar.end and bar.start < other.end:
                assert other.planter != bar.planter and other.field != bar.field


def test_plants_where_we_gather():
    """Natro's "Gather Field Nectar Sipping"."""
    cfg, gather = settings(satisfying=70, motivating=80), Config().gather
    gather.fields = [FieldSlot("pineapple"), FieldSlot("coconut")]
    assert planting.gathered(cfg, gather) == ()
    cfg.where_gathering = True
    here = planting.gathered(cfg, gather)
    assert here == ("pineapple", "coconut")
    gather.rotate_fields = False
    assert planting.gathered(cfg, gather) == ("pineapple",)

    cfg.allowed_fields["pineapple"] = False                 # as in Natro, it doesn't matter
    garden = planting.Garden(last_field={"satisfying": "pineapple"})
    first = planting.choose(cfg, garden, {}, here=here)
    assert first.field == "pineapple"
    garden.put(0, first.planted(0))
    assert planting.early(cfg, garden, {}, here) == []
    second = planting.choose(cfg, garden, {}, here=here)
    assert second.nectar == "motivating"                    # not gathered in: any allowed field
    garden.put(1, second.planted(0))
    garden.put(2, planting.Plan("candy", "sunflower", 4).planted(0))
    assert planting.early(cfg, garden, {}, here) == [2]     # that nectar belongs in pineapple
    cfg.harvest = "full"
    assert planting.early(cfg, garden, {}, here) == []
    cfg.harvest = "auto"
    bars, _ = planting.forecast(cfg, garden, {}, 0, 48, here=here)
    assert {b.field for b in bars if b.start and b.field in NECTAR_FIELDS["satisfying"]} \
        == {"pineapple"}


def test_moves_a_planter_to_the_field_we_gather_in(world):
    cfg = settings(satisfying=70)
    cfg.build_nectars = 1
    cfg.allowed_fields["pineapple"] = False
    w, task = world(cfg), PlanterTask()
    w.game.cfg.gather.fields = [FieldSlot("pineapple")]
    task.run(w.game)
    assert list(w.fields) == ["sunflower"] and not task.due(w.game)
    cfg.where_gathering = True
    assert task.due(w.game)
    task.run(w.game)
    assert list(w.fields) == ["pineapple"] and not task.due(w.game)


def test_says_what_is_wrong_with_the_settings():
    assert planting.problems(settings(comforting=50)) == []
    assert "goals are zero" in planting.problems(settings())[0]
    cfg = settings(comforting=50, satisfying=50)
    cfg.allowed_fields["dandelion"] = cfg.allowed_fields["bamboo"] = False
    cfg.allowed_fields["pine tree"] = False
    assert "comforting" in planting.problems(cfg)[0]
    cfg.allowed_planters = {}
    assert "which planters you have" in planting.problems(cfg)[0]
    cfg.mode = "manual"
    assert "which planters you have" in planting.problems(cfg)[0]
    cfg.allowed_planters = {"candy": True}
    assert "empty" in planting.problems(cfg)[0]
    cfg.cycles[0].tracks = [PlanterTrack("tacky", "rose")]
    assert "don't have" in planting.problems(cfg)[0]


@pytest.mark.parametrize("mode", ["auto", "manual"])
def test_uses_no_planter_until_you_say_which_you_have(world, caplog, mode):
    cfg = Config().planters
    cfg.enabled, cfg.mode = True, mode
    cfg.cycles[0].tracks = [PlanterTrack("tacky", "sunflower"), PlanterTrack("candy", "rose")]
    w, task = world(cfg), PlanterTask()
    assert not task.enabled(w.game) and not task.enabled(w.game)
    assert caplog.text.count("which planters you have") == 1
    cfg.allowed_planters["candy"] = True
    assert task.enabled(w.game)
    task.run(w.game)
    assert [p for p, _ in w.fields.values()] == ["candy"]


def test_settings_survive_saving_and_old_presets_load(tmp_path):
    cfg = Config()
    cfg.planters = settings(refreshing=55)
    cfg.planters.cycles[1].tracks.append(PlanterTrack("candy", "rose", 2.5, True))
    cfg.save(tmp_path / "p.yaml")
    assert Config.load(tmp_path / "p.yaml").planters == cfg.planters
    old = Config.from_dict({"planters": {"enabled": False, "planters": [{"planter": "festive"}]}})
    assert old.planters == Config().planters
    assert Config().validate() == []
    cfg.planters.goals[0].nectar = "sweet"
    cfg.planters.maintain_nectars = 1
    assert len(cfg.validate()) == 2


# ------------------------------------------------------------ in the game
class World:
    """Planters in a bag and in fields, behind the menus and prompts the task uses."""

    def __init__(self, game, monkeypatch, bag):
        self.game, self.bag, self.fields = game, list(bag), {}
        self.asks_when_growing = self.readable = True
        self.glitter, self.sprinkled = 1, []        # left in the bag; the fields it was used in
        self.log: list[str] = []
        self.at = self.dialog = self.dragged = None
        self.prompt = False
        self.popup = None
        monkeypatch.setattr(game, "travel", self.travel)
        monkeypatch.setattr(game, "reset_character", self.reset)
        monkeypatch.setattr(game.inp, "press", self.press)
        monkeypatch.setattr(task_module, "prompt_shows", lambda frame: self.prompt)
        monkeypatch.setattr(task_module, "search", lambda game: False)
        monkeypatch.setattr(task_module, "popup", lambda frame: self.popup)
        for name in ("find_item", "drag_item", "drag_until_asked", "press_yes", "press_no", "close_menus",
                     "bag_unreadable"):
            monkeypatch.setattr(task_module.menus, name, getattr(self, name))

    def reset(self):
        self.at, self.prompt = "hive", False

    def travel(self, route, from_reset=True):
        self.log.append(route)
        if route != "planter_loot":
            self.at = route.removeprefix("planter_")
            self.prompt = self.at in self.fields
        return True

    def find_item(self, game, item, **_):
        there = self.readable and (self.glitter if item == "Glitter" else
                                   item in map(task_module.bag_name, self.bag))
        return (30, 200) if there else None

    def bag_unreadable(self, game):
        return not self.readable

    def drag_item(self, game, item):
        """The game only takes the first; Glitter has a cooldown."""
        assert item == "Glitter"
        if self.at not in self.sprinkled:
            self.glitter -= 1
            self.sprinkled.append(self.at)
        return True

    def drag_until_asked(self, game, item):
        self.dragged = next((p for p in self.bag if task_module.bag_name(p) == item), None)
        return self.dragged is not None

    def press(self, key, hold=None):
        if key == "e" and self.prompt:
            planter, grown_at = self.fields[self.at]
            self.prompt = False
            if self.game.state.clock() < grown_at:
                self.dialog = "early"
            else:
                self.pick_up()

    def pick_up(self):
        self.bag.append(self.fields.pop(self.at)[0])

    def press_yes(self, game, seconds=1.0):
        if self.dialog == "early":
            self.dialog = None
            self.pick_up()
        elif self.dragged:
            if len(self.fields) == 3:
                self.popup = "full"
            elif self.at in self.fields:
                self.popup = "taken"
            else:
                self.popup = None
                self.bag.remove(self.dragged)
                full = planting.traits(self.dragged, self.at)[2]
                self.fields[self.at] = self.dragged, self.game.state.clock() + full * HOUR
            self.dragged = None
        else:
            return False
        return True

    def press_no(self, game, seconds=1.0):
        was, self.dialog = self.dialog, None
        return was == "early"

    def close_menus(self, game):
        pass


@pytest.fixture
def world(make_game, monkeypatch):
    def factory(cfg_planters, bag=("pesticide", "tacky", "candy")):
        cfg = Config()
        cfg.planters = cfg_planters
        return World(make_game(cfg), monkeypatch, bag)
    return factory


def test_places_harvests_loots_and_places_again(world, clock):
    w = world(settings(motivating=80, satisfying=60, refreshing=60))
    w.game.cfg.planters.allowed_planters = {p: p in w.bag for p in PLANTERS}
    task = PlanterTask()
    assert task.enabled(w.game) and task.due(w.game)
    task.run(w.game)
    assert len(w.fields) == 3 and not w.bag
    assert not task.due(w.game)
    garden = load_garden(w.game.state)
    assert {p.field: p.planter for p in garden.out} == {f: p for f, (p, _) in w.fields.items()}

    first = min(garden.out, key=lambda p: p.harvest_at)
    clock.t = first.harvest_at + 1
    w.log.clear()
    assert task.due(w.game)
    task.run(w.game)
    assert w.log[:2] == [f"planter_{first.field}", "planter_loot"]
    assert len(w.fields) == 3 and first.field not in w.fields       # its fields take turns
    assert w.game.stats.counters["planters harvested"] >= 1


def test_a_planter_we_do_not_have_costs_no_trip(world):
    w = world(settings(motivating=80), bag=["candy"])
    w.game.cfg.planters.allowed_planters = {"pesticide": True, "candy": True}
    task = PlanterTask()
    task.run(w.game)
    assert task.missing == {"pesticide"}
    assert len(w.log) == 1 and [p for p, _ in w.fields.values()] == ["candy"]
    assert not task.due(w.game)


def test_a_bag_it_cant_read_changes_nothing(world, clock):
    """After an update of the game: no planter counts as gone, and none is forgotten."""
    w = world(settings(motivating=80, satisfying=80), bag=["pesticide", "tacky"])
    w.game.cfg.planters.allowed_planters = {p: p in w.bag for p in PLANTERS}
    task = PlanterTask()
    w.readable = False
    task.run(w.game)
    assert not w.log and not task.missing and not task.due(w.game)
    clock.t += task_module.LATER + 1
    w.readable = True
    assert task.due(w.game)
    task.run(w.game)
    assert len(load_garden(w.game.state).out) == 2

    w.fields.clear()                    # neither in the field nor, for all we know, in the bag
    w.readable = False
    for _ in range(2 * task_module.TRIES):
        clock.t += 20 * HOUR
        task.run(w.game)
    assert len(load_garden(w.game.state).out) == 2


def test_a_field_with_someone_elses_planter_is_left_alone(world):
    w = world(settings(motivating=80), bag=["candy"])
    w.game.cfg.planters.allowed_planters = {"candy": True}
    w.fields["stump"] = "plastic", 0
    PlanterTask().run(w.game)
    assert w.log == ["planter_stump", "planter_spider"]
    assert w.fields["spider"][0] == "candy"


def test_three_planters_already_out(world, monkeypatch):
    w = world(settings(motivating=80))
    monkeypatch.setattr(task_module.menus, "press_yes", lambda game, seconds: True)
    w.popup = "full"
    task = PlanterTask()
    task.run(w.game)
    assert len(w.log) == 1 and not load_garden(w.game.state).out
    assert not task.due(w.game)


def test_works_round_a_planter_someone_else_put_out(world, clock, caplog, monkeypatch):
    """Live, Dec 24: with a candy planter still at stump, the third one was refused."""
    w = world(settings(motivating=80, satisfying=60, refreshing=60),
              bag=("pesticide", "tacky", "blue clay"))
    w.game.cfg.planters.allowed_planters = {p: p in w.bag for p in PLANTERS}
    w.fields["stump"] = "candy", clock.t + 1000 * HOUR
    monkeypatch.setattr(task_module, "OTHERS_FOR", 24 * HOUR)   # longer than ours take to grow
    w.game.cfg.planters.allowed_fields["stump"] = False
    task = PlanterTask()
    task.run(w.game)
    assert len(load_garden(w.game.state).out) == 2 and len(w.log) == 3
    assert "Three planters are already out" in caplog.text
    clock.t += HOUR
    assert not task.due(w.game)                 # no more trips for nothing
    clock.t = min(p.harvest_at for p in load_garden(w.game.state).out) + 1
    w.log.clear()
    task.run(w.game)
    assert len(w.fields) == 3 and w.fields["stump"][0] == "candy"
    assert len(w.log) == 3                      # harvest, loot, and one planter placed
    del w.fields["stump"]                       # picked up by hand: noticed later
    clock.t += task_module.OTHERS_FOR + 1
    task.run(w.game)
    assert len(load_garden(w.game.state).out) == 3


def test_a_planter_that_is_not_fully_grown_is_left(world, clock):
    cfg = settings(motivating=80)
    cfg.harvest = "full"
    cfg.build_nectars = 1
    w = world(cfg)
    task = PlanterTask()
    task.run(w.game)
    (field, (planter, _)), = w.fields.items()
    w.fields[field] = planter, clock.t + 100 * HOUR         # it grows slower than we thought
    clock.t = load_garden(w.game.state).cycles[0].harvest_at + 1
    task.run(w.game)
    assert field in w.fields
    assert not task.due(w.game)
    clock.t += task_module.NOT_READY + 1
    assert task.due(w.game)


@pytest.mark.parametrize("on", [True, False])
def test_brings_every_planter_home(world, on, caplog):
    w = world(settings(motivating=80, satisfying=60, refreshing=60))
    w.game.cfg.planters.allowed_planters = {p: p in w.bag for p in PLANTERS}
    w.game.cfg.planters.harvest = "full"        # would ask before it takes an ungrown one
    task = PlanterTask()
    task.run(w.game)
    assert len(w.fields) == 3 and not task.due(w.game)
    w.game.cfg.planters.bring_home, w.game.cfg.planters.enabled = True, on
    assert task.enabled(w.game) and task.due(w.game) and task.interrupts_gather
    with caplog.at_level("INFO"):
        task.run(w.game)
    assert caplog.text.count("Harvested the ") == 3
    assert "No planters are out any more" in caplog.text
    assert not w.fields and sorted(w.bag) == ["candy", "pesticide", "tacky"]
    assert not task.enabled(w.game) and not task.interrupts_gather


def test_a_planter_that_is_gone_is_forgotten(world, clock):
    cfg = settings(motivating=80)
    cfg.build_nectars = 1
    w = world(cfg)
    task = PlanterTask()
    task.run(w.game)
    (field, (planter, _)), = w.fields.items()
    clock.t = load_garden(w.game.state).cycles[0].harvest_at + 1
    del w.fields[field]
    for _ in range(task_module.TRIES):          # neither there nor in the bag
        assert load_garden(w.game.state).cycles[0].field == field
        task.run(w.game)
    now_out = load_garden(w.game.state).cycles[0]
    assert now_out is None or now_out.field != field

    clock.t += 100 * HOUR
    if now_out:                                 # picked up by hand: known after one trip
        w.bag.append(w.fields.pop(now_out.field)[0])
        task.run(w.game)
        assert load_garden(w.game.state).cycles[0].field != now_out.field


def test_a_schedule_made_by_hand(world, clock):
    cfg = settings()
    cfg.mode = "manual"
    cfg.cycles[0].tracks = [PlanterTrack("tacky", "sunflower", 1), PlanterTrack("candy", "rose")]
    cfg.cycles[1].tracks = [PlanterTrack("tacky", "clover"), PlanterTrack("pesticide", "spider", 2, True)]
    w = world(cfg)
    task = PlanterTask()
    task.run(w.game)
    assert {f: p for f, (p, _) in w.fields.items()} == {"sunflower": "tacky", "spider": "pesticide"}
    clock.t += HOUR + 1
    assert task.enabled(w.game) and task.due(w.game) and not task.interrupts_gather
    task.run(w.game)
    assert {f: p for f, (p, _) in w.fields.items()} == {"rose": "candy", "spider": "pesticide"}
    clock.t += HOUR
    sched = Scheduler(w.game, [task])
    assert sched.gather_interrupted()           # the pesticide planter asked for that


def test_every_planter_has_its_picture_of_the_bag():
    for planter in PLANTERS:
        assert pictures.size(f"bag_{task_module.bag_name(planter)}")


@pytest.mark.parametrize("name, result", task_module.POPUPS.items())
@pytest.mark.parametrize("wide", [0.97, 1.0, 1.04])
def test_reads_the_message_after_placing(name, result, wide):
    words = Image.fromarray(pictures.load(name)[0])
    words = np.array(words.resize((round(words.width * wide), words.height), Image.BILINEAR))
    h, w = words.shape[:2]
    for x, says in ((300, None), (2200, result)):       # the left half is the chat's
        frame = blank_frame(2560, 1529)
        frame[1200:1221, x:x + 340] = messages.RED
        frame[1200:1200 + h, x + 90:x + 90 + w] = words
        assert task_module.popup(frame) == says


def test_reads_a_live_refusal():
    """Strawberry, Dec 24, 11:47 PM: a few seconds old, so it's fading."""
    live = np.array(Image.open(Path(__file__).parent / "data/prompts/three_planters.png")
                    .convert("RGB"))
    frame = blank_frame(2560, 1529)
    frame[-live.shape[0]:, -live.shape[1]:] = live
    assert task_module.popup(frame) == "full"


def test_other_messages_are_no_refusal():
    """The live messages after placing and harvesting, and the same ones in red."""
    for name in ("placed", "harvested"):
        live = np.array(Image.open(Path(__file__).parent / f"data/prompts/{name}.png")
                        .convert("RGB"))
        frame = blank_frame(2560, 1529)
        frame[1160:1160 + live.shape[0], 2190:2190 + live.shape[1]] = live
        assert task_module.popup(frame) is None
        assert len(list(messages._lines(frame, messages.BLUE))) >= 4
        assert messages.shown(frame, ("hiveballoon",), messages.BLUE) is None
        blue, white = np.array([34, 87, 168]), np.array([255, 255, 255])
        inked = letters.ink(live, blue, white)[..., None]
        message = np.abs(blue * (1 - inked) + white * inked - live).max(axis=2) < 25
        frame[1160:1160 + live.shape[0], 2190:2190 + live.shape[1]][message] = \
            (np.array(messages.RED) * (1 - inked) + white * inked)[message]
        assert len(list(messages._lines(frame))) >= 4
        assert task_module.popup(frame) is None


def test_a_nectar_that_is_nearly_gone_is_zero():
    """Live, a minute after the harvest gave 12 minutes of satisfying nectar."""
    live = np.array(Image.open(Path(__file__).parent / "data/prompts/satisfying_12_min.png")
                    .convert("RGB"))
    frame = blank_frame(2560, 1529)
    frame[:live.shape[0], :live.shape[1]] = live
    assert not any(read_nectars(frame).values())


def test_sees_a_planters_prompt_in_the_strip_grabbed_on_the_move():
    live = np.array(Image.open(Path(__file__).parent / "data/prompts/harvest_planter.png")
                    .convert("RGB"))
    live[vision.PROMPT_BOX_ROWS[1]:] = 0        # Game.grab_prompt
    assert task_module.prompt_shows(live)


def test_walks_a_spiral_when_the_prompt_does_not_show(make_game, monkeypatch):
    game = make_game()
    looks = []

    def prompt(frame):
        looks.append(1)
        return len(looks) > 400
    monkeypatch.setattr(task_module, "prompt_shows", prompt)
    assert task_module.search(game)
    keys = game.inp.pressed_keys()
    assert "w" in keys and keys.count(".") >= 2 and not game.inp.held


# ----------------------------------------------------- Glitter and the clock
def by_hand(*cycles, clock=False):
    cfg = settings()
    cfg.mode, cfg.follow_clock = "manual", clock
    for cycle, tracks in zip(cfg.cycles, cycles):
        cycle.tracks = list(tracks)
    return cfg


def at_hour(hour, day=10):
    """Seconds of that hour of a day, where this PC is."""
    return time.mktime((2026, 12, day, int(hour), round(hour % 1 * 60), 0, 0, 0, -1))


def test_glitter_goes_on_the_planter_and_saves_a_quarter(world, clock):
    w = world(by_hand([PlanterTrack("tacky", "sunflower", glitter=True)]))
    PlanterTask().run(w.game)
    planted, = load_garden(w.game.state).out
    full = planting.traits("tacky", "sunflower")[2] * HOUR
    assert w.sprinkled == ["sunflower"] and w.glitter == 0
    assert planted.harvest_at - clock.t == pytest.approx(0.75 * full, abs=60)
    assert w.log == ["planter_sunflower"]           # while we're there, so no trip of its own
    assert w.game.stats.counters["glitter used"] == 1


def test_no_glitter_unless_asked_for(world):
    w = world(by_hand([PlanterTrack("tacky", "sunflower")]))
    PlanterTask().run(w.game)
    assert not w.sprinkled and w.glitter == 1


def test_the_second_glitter_waits_for_the_first(world, clock):
    w = world(by_hand([PlanterTrack("tacky", "sunflower", glitter=True)],
                      [PlanterTrack("pesticide", "spider", glitter=True)]))
    w.glitter, task = 5, PlanterTask()
    task.run(w.game)
    assert w.sprinkled == ["sunflower"] and len(w.fields) == 2 and not task.due(w.game)
    clock.t += GLITTER_AGAIN + 1
    assert task.due(w.game)
    task.run(w.game)
    assert w.sprinkled == ["sunflower", "spider"] and not task.due(w.game)


def test_a_glitter_that_comes_too_late_is_kept(world, clock):
    w = world(by_hand([PlanterTrack("pesticide", "spider", glitter=True)]))
    glitter_used(w.game.state)                      # by Auto Field Boost
    task = PlanterTask()
    task.run(w.game)
    clock.t += planting.traits("pesticide", "spider")[2] * HOUR * 0.6
    assert not task.due(w.game) and not w.sprinkled


def test_without_glitter_the_planters_go_on(world, caplog):
    w = world(by_hand([PlanterTrack("tacky", "sunflower", glitter=True)],
                      [PlanterTrack("pesticide", "spider", glitter=True)]))
    w.glitter, task = 0, PlanterTask()
    task.run(w.game)
    assert len(w.fields) == 2 and caplog.text.count("No Glitter in the bag") == 1
    assert not task.due(w.game)


def test_the_clock_says_what_is_planted():
    cfg = by_hand([PlanterTrack("candy", "rose", 3.0, start=8.0),
                   PlanterTrack("tacky", "clover", 2.0, start=23.0)], clock=True)

    def now(hour):
        found = planting.clock_track(cfg, 0, at_hour(hour), planting.Garden())
        return found and (found[1].planter, (found[1].ends - at_hour(hour)) / HOUR)
    assert now(8) == ("candy", 3) and now(10.5) == ("candy", 0.5)
    assert now(23.5) == ("tacky", 1.5) and now(0.5) == ("tacky", 0.5)       # past midnight
    assert now(7.75) is None and now(12) is None and now(1) is None         # gaps
    assert now(10.9) is None                                                # not worth a trip


def test_until_grown_only_starts_in_its_first_half():
    cfg = by_hand([PlanterTrack("pesticide", "spider", start=6.0)], clock=True)     # 6.25 h
    _, plan = planting.clock_track(cfg, 0, at_hour(9), planting.Garden())
    assert plan.grown and plan.ends is None and plan.hours == 6.25
    assert planting.clock_track(cfg, 0, at_hour(9.25), planting.Garden()) is None


def test_a_day_by_the_clock(world, clock):
    w = world(by_hand([PlanterTrack("candy", "rose", 2.0, start=8.0, glitter=True),
                       PlanterTrack("tacky", "clover", 3.0, True, start=14.0)], clock=True))
    task = PlanterTask()
    clock.t = at_hour(7)
    assert task.enabled(w.game) and not task.due(w.game)
    clock.t = at_hour(8.25)
    assert task.enabled(w.game) and task.due(w.game) and not task.interrupts_gather
    task.run(w.game)
    planted, = load_garden(w.game.state).out        # saved, so also after a restart
    assert w.sprinkled == ["rose"]
    assert planted.harvest_at == pytest.approx(at_hour(10), abs=1)      # the clock's, all the same
    clock.t = at_hour(10) + 1
    assert task.due(w.game)
    task.run(w.game)
    assert not w.fields and not task.due(w.game)    # nothing until two in the afternoon
    clock.t = at_hour(14) + 1
    assert task.enabled(w.game) and task.due(w.game) and task.interrupts_gather
    task.run(w.game)
    assert list(w.fields) == ["clover"]
    clock.t = at_hour(8, day=11) + 1
    w.sprinkled.clear()
    task.run(w.game)
    assert list(w.fields) == ["rose"]               # the next day, the same again


def test_the_forecast_goes_by_the_clock():
    cfg = by_hand([PlanterTrack("candy", "rose", 3.0, start=8.0)], clock=True)
    bars, _ = planting.forecast(cfg, planting.Garden(), {}, at_hour(6), 48)
    assert [(b.start, b.end) for b in bars] == [(2, 5), (26, 29)]


def test_says_what_clashes_by_the_clock():
    cfg = by_hand([PlanterTrack("candy", "rose", 3.0, start=23.0),
                   PlanterTrack("tacky", "clover", 1.0, start=1.0)],
                  [PlanterTrack("candy", "spider", 1.0, start=0.5)], clock=True)
    row, planter = planting.clashes(cfg)
    assert "Cycle 1" in row and "overlap" in row and "candy planter" in planter
    cfg.cycles[0].tracks[0].hours = 1.5
    assert planting.clashes(cfg) == []
    cfg.follow_clock = False
    assert planting.clashes(cfg) == []


def test_a_field_it_never_reaches_doesnt_cost_the_others_their_planter(world, monkeypatch):
    """It went to the same field ten times, and nothing was planted anywhere."""
    w = world(settings(motivating=80), bag=["candy"])
    w.game.cfg.planters.allowed_planters = {"candy": True}
    travel = w.travel
    monkeypatch.setattr(w.game, "travel", lambda route, *a, **k: travel(route, *a, **k)
                        and route != "planter_stump")
    PlanterTask().run(w.game)
    assert w.log.count("planter_stump") == task_module.MISSES
    assert [p for p, _ in w.fields.values()] == ["candy"] and "stump" not in w.fields


def test_nothing_is_planted_where_a_small_hive_cant_go(world):
    w = world(settings(motivating=80), bag=["candy"])
    w.game.cfg.planters.allowed_planters = {"candy": True}
    w.game.cfg.planters.allowed_fields = {"stump": True, "spider": True}
    w.game.cfg.character.hive_bees = 5
    PlanterTask().run(w.game)
    assert w.log == ["planter_spider"]
