"""Bug runs and Mondo Chick: whom to fight where, and when it's over."""

import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from bssmacro import constants
from bssmacro.config import BUG_FIELDS, Config
from bssmacro.core import bugtimer, mobs, pictures
from bssmacro.proving import rounds
from bssmacro.scheduler import Scheduler
from bssmacro.tasks import bosses, bugs

from .window import H, W, Window

DATA = Path(__file__).parent / "data"
MOBS = ("spider", "ladybug", "rhino beetle", "mantis", "werewolf", "scorpion")


class Meadow(Window):
    """Every field has a bug in it, which dies ``lives`` seconds after we came."""

    def __init__(self, make_game, *on, lives=4.0, cfg=None):
        cfg = cfg or Config()
        cfg.character.hive_bees = 50
        cfg.collect.bug_runs.update(dict.fromkeys(on, True))
        self.lives, self.absent = lives, set()
        self.trips, self.places, self.arrived, self.rests = [], [], None, []
        self.planter = self.kills = False
        self.said = []
        super().__init__(lambda c, frame_fn: make_game(c, frame_fn=frame_fn, builtin_routes=True), cfg)
        game = self.game
        game.travel, game.interrupt_check = self.travel, lambda: False
        status, walk = game.status, game.walk_steps
        self.walked = []

        def note(text):
            if text.startswith("Searching"):        # we may have walked here
                self.arrived = game.control.now()
                self.places.append(text.split(" in ")[-1])
            self.said.append(text)
            status(text)
        game.status = note
        game.walk_steps = lambda steps, *a: (self.walked.extend(steps), walk(steps, *a))

    def travel(self, name, rest=0.0, **k):
        self.trips.append(name)
        self.rests.append(rest)
        return True

    def paint(self, frame):
        if self.arrived is None:
            return
        here = self.game.control.now() - self.arrived
        if self.kills and len(self.places) == 1 and here > 1:
            pictures.draw(frame, "news_died", W - 200, H - 60)
        elif here < self.lives and self.places[-1] not in self.absent:
            frame[300:330, 800:1000] = mobs.DAMAGE
            frame[300:330, 800:900] = mobs.HEALTH
        if self.planter:
            frame[100:130, 200:400] = mobs.HEALTH


@pytest.fixture
def meadow(make_game):
    return lambda *a, **k: Meadow(make_game, *a, **k)


@pytest.mark.parametrize("mob,fields", [
    ("spider", ["spider"]), ("ladybug", ["strawberry", "mushroom", "clover"]),
    ("rhino beetle", ["clover", "blue flower", "bamboo", "pineapple"]),
    ("mantis", ["pineapple", "pine tree"]), ("werewolf", ["pumpkin"]), ("scorpion", ["rose"])])
def test_each_bug_in_its_fields_once_it_is_back(meadow, clock, mob, fields):
    w, task = meadow(mob), bugs.BugRunTask()
    assert task.due(w.game)
    task.run(w.game)
    assert w.places == fields
    assert w.game.stats.counters[f"killed {mob}"] == len(fields)
    assert not task.due(w.game)
    clock.t += constants.MOB_COOLDOWNS[mob] + 1
    assert task.due(w.game)


def test_all_due_bugs_in_one_run_walking_on_where_natro_does(meadow):
    w = meadow(*MOBS)
    bugs.BugRunTask().run(w.game)
    assert w.places == [s.field for s in bugs.SPOTS]
    walked_to = {"strawberry", "mushroom", "blue flower"}
    assert w.trips == [f"hive_to_{f}" for f in w.places if f not in walked_to]
    assert all(w.game.state.last(f"mob:{mob}") for mob in MOBS)


@pytest.mark.parametrize("lives", [2.0, 12.0])
def test_leaves_soon_after_the_bar_is_gone(meadow, lives):
    w = meadow("spider", lives=lives)
    w.game.cfg.collect.collect_loot = False
    ends, tap = [], w.game.inp.tap
    w.game.inp.tap = lambda key, n=1: (ends.append((key, w.game.control.now())), tap(key, n))
    bugs.BugRunTask().run(w.game)
    over = next(t for key, t in ends if key == "pagedown")
    assert lives + 1.5 < over - w.arrived < lives + 3.5


def test_a_bug_that_will_not_die_is_left_in_time(meadow):
    w = meadow("spider", lives=1e9)
    start = w.game.control.now()
    bugs.BugRunTask().run(w.game)
    assert w.trips == ["hive_to_spider"] and w.game.control.now() - start < 90
    assert not w.game.stats.counters["killed spider"]
    assert not bugs.BugRunTask().due(w.game)


def test_a_ripe_planter_in_the_field_is_no_bug(meadow):
    w = meadow("spider")
    w.planter, w.lives = True, 0.0
    bugs.BugRunTask().run(w.game)
    assert w.trips == 2 * ["hive_to_spider"] and not w.game.stats.counters["killed spider"]


def test_goes_once_more_when_nothing_is_there_or_we_died(meadow):
    w = meadow("ladybug")
    w.absent = {"strawberry"}
    bugs.BugRunTask().run(w.game)
    assert w.places == ["strawberry", "strawberry", "mushroom", "clover"]
    w = meadow("spider")
    w.kills = True
    bugs.BugRunTask().run(w.game)
    assert w.places == ["spider", "spider"] and w.game.stats.counters["killed spider"] == 1


def test_a_small_hive_rests_and_stays_out_of_what_it_cannot_enter(meadow):
    w = meadow(*MOBS)
    w.game.cfg.character.hive_bees = 12
    bugs.BugRunTask().run(w.game)
    assert w.places == [s.field for s in bugs.SPOTS if s.bees <= 12]
    assert w.rests[0] == 20 and max(w.rests) <= 20
    w.game.cfg.character.hive_bees = 3
    w.game.cfg.collect.bug_runs = {"spider": True}
    assert not bugs.BugRunTask().enabled(w.game)


def test_something_urgent_goes_first_and_the_rest_stays_due(meadow):
    w, task = meadow("spider", "scorpion"), bugs.BugRunTask()
    w.game.interrupt_check = lambda: True
    task.run(w.game)
    assert w.places == ["spider"] and task._due(w.game) == ["scorpion"]


@pytest.mark.parametrize("often", [True, False])
def test_bugs_for_a_quest_dont_break_off_their_own_run(meadow, clock, often):
    """Live, Dec 26: with "leave a field for quest bugs" on, it went to Clover 14 times."""
    w, task = meadow(), bugs.BugRunTask()
    w.game.cfg.quests.gather_interrupt = often
    w.game.quest_timers = {"mob:rhino beetle"}
    plan = Scheduler(w.game, [task])
    assert plan.gather_interrupted()            # out of a field, for these
    assert plan.step() is task
    assert w.places == ["clover", "blue flower", "bamboo", "pineapple"]
    assert plan.next_task() is None and not plan.gather_interrupted()
    clock.t += 331
    assert plan.next_task() is task


def test_a_run_that_was_broken_off_goes_on_where_it_was(meadow, clock):
    w, task = meadow("rhino beetle"), bugs.BugRunTask()
    w.game.interrupt_check = lambda: len(w.places) == 2
    task.run(w.game)
    assert w.places == ["clover", "blue flower"] and task.due(w.game)
    task.run(w.game)
    assert w.places == ["clover", "blue flower", "bamboo", "pineapple"] and not task.due(w.game)


def test_no_loot_where_a_quests_bug_was_not(meadow):
    w, task = meadow(), bugs.BugRunTask()
    w.game.quest_timers, w.absent = {"mob:werewolf"}, {"pumpkin"}
    task.run(w.game)
    assert not any("Looting" in text for text in w.said) and set(w.places) == {"pumpkin"}


def test_each_field_as_soon_as_its_bug_is_back_if_nothing_else_is_left(meadow, clock):
    """Live, Dec 26: Pineapple's mantis was beaten while Pine Tree's was still away."""
    w, task = meadow(), bugs.BugRunTask()
    game = w.game
    game.quest_timers, game.quest_field = {"mob:mantis"}, "blue flower"
    game.quests = {}
    game.state.mark("gathered:pine tree")
    task.run(game)
    assert w.places == ["pineapple"]
    clock.t += 1000
    assert not task.due(game)           # pollen comes first
    game.quest_field = None
    assert task.interrupts(game)
    game.current_field = "pine tree"    # it comes to us here
    assert not task.due(game)
    game.current_field = None
    task.run(game)
    assert w.places == ["pineapple", "pine tree"] and not task.due(game)


def test_not_over_and_over_to_where_it_cannot_go(meadow, clock):
    w, task = meadow(), bugs.BugRunTask()
    w.game.quests, w.game.quest_timers = {}, {"mob:werewolf"}
    w.game.travel = lambda *a, **k: False
    w.game.go_to_field = lambda *a, **k: False
    task.run(w.game)
    assert not task.due(w.game)
    clock.t += 301
    assert task.due(w.game)


@pytest.mark.parametrize("mob", MOBS)
@pytest.mark.parametrize("went", ["absent", "missed", "too long", "dead"])
def test_a_quests_bug_we_didnt_beat_is_tried_again_soon(meadow, clock, mob, went):
    """andrew, Dec 31: "the spider was spawned ... and it didn't kill the spider". One empty
    look or a missed cannon counted as beaten: half an hour, an hour for the werewolf."""
    w, task = meadow(lives=1e9 if went == "too long" else 4.0), bugs.BugRunTask()
    game, fields = w.game, {s.field for s in bugs.SPOTS if mob in s.mobs}
    game.quests, game.quest_timers, game.quest_field = {}, {f"mob:{mob}"}, "sunflower"
    if went == "absent":
        w.absent = fields
    there = game.go_to_field
    if went == "missed":
        game.go_to_field = lambda *a, **k: False
    task.run(game)
    clock.t += bugs.BugRunTask.MISSED_AGAIN - 60        # it took a while to get back home
    assert not task.due(game)
    clock.t += 61
    assert task.due(game) == (went != "dead")
    if went != "dead":              # and then it's there, and beaten for good
        w.absent, w.lives, w.places, game.go_to_field = set(), 4.0, [], there
        task.run(game)
        assert set(w.places) == fields and not task.due(game)
        clock.t += bugs.BugRunTask.MISSED_AGAIN + 1
        assert not task.due(game)


def sign(name):
    """A game window with the sign of a bug that isn't back, from andrew's pictures of Dec 31."""
    frame = np.full((1529, 2560, 3), (20, 90, 20), np.uint8)
    look = cv2.imread(str(DATA / f"bug_sign_{name}.png"))[..., ::-1]
    frame[490:490 + look.shape[0], 1160:1160 + look.shape[1]] = look
    return frame


@pytest.mark.parametrize("name", ["spider", "ladybug"])
def test_the_sign_where_a_bug_comes_back_is_all_thats_read(name):
    sheet = bugtimer.blocks(sign(name))
    assert sheet.shape[0] < 60 and sheet.shape[1] < 160
    rows = (sheet[..., 0] < 120).any(axis=1)            # two lines, and nothing else
    assert (np.diff(rows.astype(int)) == 1).sum() == 2
    assert bugtimer.blocks(np.full((1529, 2560, 3), (20, 90, 20), np.uint8)) is None


@pytest.mark.parametrize("text,mob,left", [
    ("Spider:\n1:42", "spider", 102), ("Spider: 1:42", "spider", 102), ("Spicler:\n1.42", "spider", 102),
    ("Ladybug:\n25s", "ladybug", 25), ("Rhino Beetle:\n4:05", "rhino beetle", 245),
    ("Ladybug:\n25s\nRhino Beetle:\n4:05", "rhino beetle", 245),
    ("Ladybug:\n25s", "spider", None), ("Pesticide Planter (8.0%)\n0 / 250", "spider", None),
    ("Spider:", "spider", None), ("", "spider", None)])
def test_what_the_sign_says(text, mob, left):
    assert bugtimer.seconds(text, mob) == left


def test_back_when_the_sign_says(meadow, clock, monkeypatch):
    """andrew's picture, Dec 31: in the Spider cave it said 1:42, and we came back after 5 min."""
    w, task = meadow(), bugs.BugRunTask()
    game, w.absent = w.game, {"spider"}
    game.quests, game.quest_timers, game.quest_field = {}, {"mob:spider"}, "sunflower"
    monkeypatch.setattr(bugtimer, "blocks", lambda frame: frame)
    game.read_text = lambda *a, **k: "Spider:\n1:42"
    task.run(game)
    assert w.places == ["spider"] and not task.due(game)        # no second look: it isn't there
    clock.t += 85
    assert not task.due(game)
    clock.t += 17
    assert task.due(game)


def test_waits_there_for_a_bug_thats_almost_back(meadow, monkeypatch):
    """... and over the ladybugs in Strawberry 25 s."""
    w, task = meadow(), bugs.BugRunTask()
    game, w.absent = w.game, {"strawberry"}
    game.cfg.collect.bug_skip = ["ladybug in mushroom", "ladybug in clover"]
    game.quests, game.quest_timers, game.quest_field = {}, {"mob:ladybug"}, "sunflower"
    monkeypatch.setattr(bugtimer, "blocks", lambda frame: frame)

    def read(*_a, **_k):
        w.arrived, w.absent = game.control.now() + 25, set()    # then it's there
        return "Ladybug:\n25s"
    game.read_text, paint = read, w.paint
    w.paint = lambda frame: None if w.arrived and game.control.now() < w.arrived else paint(frame)
    task.run(game)
    assert w.trips == ["hive_to_strawberry"] and game.stats.counters["killed ladybug"] == 1
    assert not task.signs and not task.due(game)


def test_a_bug_that_stays_away_is_looked_for_less_and_less(meadow, clock):
    """andrew's log, Dec 31: six times to the werewolf in half an hour, for nothing."""
    w, task = meadow(), bugs.BugRunTask()
    game, w.absent = w.game, {"pumpkin"}
    game.quests, game.quest_timers, game.quest_field = {}, {"mob:werewolf"}, "pine tree"
    came, begin = [], clock.t
    while clock.t - begin < 3600:
        if task.due(game):
            came.append((clock.t - begin) / 60)
            task.run(game)
        clock.t += 10
    assert [round(b - a) for a, b in zip(came, came[1:])] == [5, 10, 20, 20]


def test_only_the_field_where_the_quests_bug_was_not_is_tried_again(meadow, clock):
    w, task = meadow(), bugs.BugRunTask()
    game, w.absent = w.game, {"pineapple"}
    game.quests, game.quest_timers, game.quest_field = {}, {"mob:mantis"}, "sunflower"
    task.run(game)
    assert w.places == ["pineapple", "pineapple", "pine tree"]
    clock.t += 301
    w.places.clear()
    task.run(game)
    assert w.places == ["pineapple"]            # and only one look, since it wasn't there before


def test_a_quests_bugs_only_for_their_number(meadow):
    """No rest and no loot, except where Natro walks on from the loot's end."""
    w, task = meadow(), bugs.BugRunTask()
    w.game.cfg.character.hive_bees = 35
    w.game.quest_timers = {"mob:rhino beetle", "mob:mantis"}
    task.run(w.game)
    assert w.places == ["clover", "blue flower", "bamboo", "pineapple", "pine tree"]
    assert not any(w.rests)
    assert [text for text in w.said if "Looting" in text] == ["Looting clover"]
    w = meadow()
    w.game.cfg.character.hive_bees, w.kills = 10, True
    w.game.quest_timers = {"mob:spider"}
    bugs.BugRunTask().run(w.game)
    assert w.rests == [0, 20]               # it killed us, so rest first


@pytest.mark.parametrize("sides,steps", [
    (1, [("s", 4.5), ("a", 4.5)]), (2, [("s", 4.5), ("d", 4.5)]),
    (3, [("w", 4.5), ("d", 4.5)]), (4, [("w", 4.5), ("a", 4.5)])])
def test_from_any_corner_of_the_werewolfs_square_to_its_middle(sides, steps):
    task, spot = bugs.BugRunTask(), next(s for s in bugs.SPOTS if s.field == "pumpkin")
    task._sides = sides
    assert task._to_loot(spot) == steps


# -------------------------------------------------------------- Mondo Chick
HOUR = time.mktime((2026, 12, 20, 21, 0, 0, 0, 0, -1))


@pytest.fixture
def mondo(meadow, clock):
    """He's there at 9:03 PM; the clock on the wall goes with the macro's."""
    def make(**k):
        w = meadow(**k)
        w.game.cfg.collect.mondo = "kill"
        start = clock.t
        w.game.wall_clock = lambda: HOUR + 180 + clock.t - start
        w.game.disconnected = lambda: False
        return w, bugs.MondoTask()
    return make


def test_mondo_once_an_hour_until_he_is_dead(mondo, clock):
    w, task = mondo(lives=200.0)
    assert task.enabled(w.game) and task.due(w.game)
    task.run(w.game)
    assert w.trips == ["planter_mountain top"]
    assert w.game.stats.counters["mondo chick"] == 1 and "Looting Mondo Chick" in w.said
    assert not task.due(w.game)
    clock.t = clock.t + 3600 - (w.game.wall_clock() - HOUR) + 60       # 10:01
    assert task.due(w.game)
    clock.t += 30 * 60
    assert not task.due(w.game)


def test_mondo_leaves_a_quarter_past(mondo):
    w, task = mondo(lives=1e9)
    task.run(w.game)
    assert time.localtime(w.game.wall_clock()).tm_min in (15, 16)
    assert w.game.stats.counters["mondo chick (failed)"] == 1
    assert "Looting Mondo Chick" not in w.said


def test_mondo_again_after_he_killed_us_but_not_for_a_planter(mondo):
    w, task = mondo(lives=60.0)
    w.kills = True
    task.run(w.game)
    assert len(w.trips) == 2 and w.game.stats.counters["mondo chick"] == 1
    w, task = mondo(lives=0.0)
    w.planter = True
    task.run(w.game)
    assert len(w.trips) == 1 and not w.game.stats.counters["mondo chick"]


def test_no_trip_with_mondos_buff(mondo):
    w, task = mondo()
    paint = w.paint
    w.paint = lambda f: (paint(f), pictures.draw(f, "mondo_buff", 300, 60))
    task.run(w.game)
    assert w.trips == [] and not task.due(w.game)


def test_mondo_only_for_the_buff(mondo):
    w, task = mondo(lives=1e9)
    w.game.cfg.collect.mondo = "buff"
    start = w.game.control.now()
    task.run(w.game)
    assert 60 <= w.game.control.now() - start < 150
    assert w.game.stats.counters["mondo chick hit for the buff"] == 1
    assert "Looting Mondo Chick" not in w.said and not task.due(w.game)


def test_mondo_waits_for_the_trip_if_asked(mondo):
    w, task = mondo()
    assert task.interrupts(w.game)
    w.game.cfg.collect.mondo_interrupt = False
    assert not task.interrupts(w.game) and task.due(w.game)


def test_a_bug_is_left_alone_where_asked(meadow, clock):
    w, task = meadow("mantis", "ladybug"), bugs.BugRunTask()
    w.game.cfg.collect.bug_skip = ["mantis in pine tree", "ladybug in clover"]
    w.game.cfg.collect.bug_wait_minutes = 10
    task.run(w.game)
    assert w.places == ["strawberry", "mushroom", "pineapple"]
    clock.t += constants.MOB_COOLDOWNS["ladybug"] + 1
    assert not task.due(w.game)
    clock.t += 600
    assert task.due(w.game)


def test_the_settings_know_every_field_of_every_bug():
    assert set(BUG_FIELDS) == {f"{mob} in {s.field}" for s in bugs.SPOTS for mob in s.mobs}
    cfg = Config()
    cfg.collect.bug_skip = [*BUG_FIELDS]
    assert not cfg.validate()
    cfg.collect.bug_skip = ["mantis in rose"]
    assert "mantis in rose" in cfg.validate()[0]


# --------------------------------------------------------------- around them
def test_one_task_for_all_bugs_off_until_switched_on(make_game):
    game = make_game(Config(), builtin_routes=True)
    tasks = [t for t in Scheduler(game).tasks if isinstance(t, (bugs.BugRunTask, bugs.MondoTask))]
    assert len(tasks) == 3 and not any(t.enabled(game) for t in tasks)
    assert set(MOBS) == set(game.cfg.collect.bug_runs) == {m for s in bugs.SPOTS for m in s.mobs}


def test_bugs_and_mondo_can_be_tried_like_any_stop():
    cfg, timers = rounds.stops_config(Config(), ["ladybug", "mondo chick"])
    assert timers == {"ladybug": "mob:ladybug", "mondo chick": "mob:mondo chick"}
    assert cfg.collect.bug_runs["ladybug"] and cfg.collect.mondo == "kill"


def test_a_fight_ignores_full_bars_only_when_told(meadow):
    w = meadow("spider")
    w.planter, w.arrived, w.lives, w.places = True, 0.0, 0.0, ["spider"]
    assert bosses.Fight(w.game).find(0) == "found"
    assert bosses.Fight(w.game, hurt=True).find(0) is None
    assert bosses.Fight(w.game, planters=True).find(0) is None
