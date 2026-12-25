"""Quests: read from a pretend quest log, done, and handed in."""

from pathlib import Path

import cv2
import numpy as np
import pytest

from bssmacro import questdata
from bssmacro.config import Config, FieldSlot
from bssmacro.core import pictures, questlog
from bssmacro.questdata import Objective, Quest
from bssmacro.scheduler import Scheduler
from bssmacro.tasks import collect, quests
from bssmacro.tasks.bugs import BugRunTask
from bssmacro.tasks.gather import GatherTask

from .test_stops import with_route
from .window import H, Window

DATA = Path(__file__).parent / "data"
INK = (27, 42, 53)
RED, BEGUN = (244, 108, 85), (110, 255, 96)
DONE = [(111, 240, 140), (144, 234, 95), (137, 211, 118)]      # it keeps changing
SKY = (112, 143, 142)                   # through the gaps between quests
LOW = H - questlog.UNDER


# ------------------------------------------------------------ what they ask
@pytest.mark.parametrize("text,giver,name", [
    ("Polar Bear: Aromatic Pie", "polar_bear", "aromatic pie"),
    ("PoIar Bear; Extreme Stir-Fry", "polar_bear", "extreme stir-fry"),
    ("Riley Bee Tour", "riley_bee", "tour"),
    ("Bucko Bee: C|ean-Up", "bucko_bee", "clean-up"),
    ("Black Bear: Stroll ln The Strawberries", "black_bear", "stroll in the strawberries"),
    ("Honey Bee: Honey Hunt", "honey_bee", "honey hunt")])
def test_titles_are_understood_with_a_letter_wrong(text, giver, name):
    assert questdata.read_title(text) == (giver, name)


@pytest.mark.parametrize("text", ["", "Unintended Intimidation", "Science Bear: Red Pollen",
                                  "Mother Bear: Treat Tutorial"])
def test_quests_of_others_are_left_alone(text):
    assert questdata.read_title(text) is None


def test_every_quest_we_know_can_be_done():
    for giver, known in questdata.QUESTS.items():
        for name in known:
            for ask in questdata.from_name(giver, name):
                assert ask.do in {"ants", "boost", "feed"} \
                    or ask.do == "petals" and ask.what in questdata.constants.FIELDS \
                    or ask.do == "collect" and ask.what in {*questdata.constants.FIELDS,
                                                            *questdata.COLOURS, "any"} \
                    or ask.do == "kill" and ask.what in {*questdata.constants.MOB_COOLDOWNS, "all"}


def test_brown_bears_names_say_the_fields():
    asks = questdata.from_name("brown_bear", "blue-mount-bluf")
    assert [a.what for a in asks] == ["blue", "mountain top", "blue flower"]
    assert [a.what for a in questdata.from_name("brown_bear", "solo-coco")] == ["coconut"]


@pytest.mark.parametrize("text,do,what", [
    ("Collect 50,000 Pollen from the Sunflower Field.", "collect", "sunflower"),
    ("Collect 630,000 Pollen from the Mountain Top Field.", "collect", "mountain top"),
    ("Collect 250,000,000 Red Pollen.", "collect", "red"), ("Collect 9 Pollen.", "collect", "any"),
    ("Defeat 3 Mantises. 0/3", "kill", "mantis"), ("Defeat 2 Werewolves.", "kill", "werewolf"),
    ("Feed 25 Blueberries to your bees.", "feed", "blueberry"), ("Defeat 40 Ants.", "ants", ""),
    ("Catch 15 Red Bloom Petals in the Clover Field. 1/15", "petals", "clover"),
    ("Use the Blue Field Booster 3 times.", "boost", "blue"),
    ("Collect 5 Blue Boost Tokens.", "unknown", ""), ("Collect 10 Ant Passes.", "unknown", ""),
    ("Pop 5 Rare Puffshrooms in the Cactus Field. 0/5", "unknown", "")])
def test_bars_are_understood_by_their_words(text, do, what):
    ask = questdata.from_words(text)
    assert (ask.do, ask.what) == (do, what)


@pytest.mark.parametrize("text,left", [("Feed 25 Blueberries. 5/25", 20), ("Feed 25 Blueberries", 25),
                                       ("Feed 2,500 Blueberries", 100), ("Feed Blueberries", None),
                                       ("Feed 1.OOO Strawberries. 98O/1.OOO", 20)])
def test_how_much_to_feed(text, left):
    assert questdata.amount(text, 100) == left


# ------------------------------------------------------------ a pretend log
class Log(Window):
    """The quest log: (title, [bar, ...]), a bar "red", "begun" or "done". Text is
    drawn as dots that ``read_text`` can make words of again."""

    STEP = 150

    def __init__(self, make_game, entries, cfg=None, words=None):
        self.entries, self.open, self.at, self.reads = entries, False, 0, 0
        self.words = words or {}            # (title, bar) -> its words
        self.texts, self.works, self.looks = [], True, 0
        super().__init__(make_game, cfg)
        self.game.read_text = self.read

    def clicked(self, x, y):
        if 60 < x < 110 and 110 < y < 150:
            self.open, self.at = not self.open, self.at

    def scrolled(self, clicks):
        tall = sum(50 + 50 * len(bars) for _, bars in self.entries)
        self.at = max(0, min(max(0, tall + 20 - (LOW - 170)), self.at - clicks * self.STEP))

    def _inside(self, y, high):
        """The rows of the window for ``high`` rows of the log, as far as they show."""
        y += 180 - self.at
        return slice(max(170, min(y, LOW)), max(170, min(y + high, LOW)))

    def _box(self, frame, y, high, colour, text, inside=slice(16, 304)):
        frame[self._inside(y, high), inside] = colour
        y += 180 - self.at
        if text not in self.texts:
            self.texts.append(text)
        if y >= 170 and y + high <= LOW:
            code = self.texts.index(text) + 256
            for bit in range(9):
                if code >> bit & 1:
                    frame[y + 14:y + 16, 40 + 8 * bit:44 + 8 * bit] = INK

    def paint(self, frame):
        if not self.open:
            return
        pictures.draw(frame, "questlog", 60, 100)
        self.looks += 1
        frame[170:LOW, :306] = SKY
        y = 0
        for title, bars in self.entries:
            frame[self._inside(y, 40 + 50 * len(bars)), :306] = questlog.BLUE
            self._box(frame, y, 30, questlog.TITLE, title, slice(0, 306))
            y += 40
            for i, bar in enumerate(bars):
                colour = DONE[self.looks % 3] if bar == "done" else RED
                self._box(frame, y, 40, colour, self.words.get((title, i), f"{title} {i}"))
                if bar == "begun":
                    part = frame[self._inside(y, 40), 16:200]
                    part[(part == RED).all(axis=-1)] = BEGUN
                y += 50
            y += 10

    def read(self, image, **_):
        self.reads += 1
        if not self.works:
            return ""
        rows = np.flatnonzero((image[:, 40 + 64 - 6] == INK).all(axis=-1))[::2]
        return "\n".join(self.texts[sum(
            1 << bit for bit in range(8) if (image[y, 40 + 8 * bit - 6] == INK).all())]
            for y in rows)


def log_config(*givers, **settings):
    cfg = Config()
    cfg.gather.fields = [FieldSlot(name="sunflower")]
    for name in givers:
        setattr(cfg.quests, name, True)
    for name, value in settings.items():
        setattr(cfg.quests, name, value)
    return cfg


MANY = [("Science Bear: Research", ["red"] * 4), ("Sun Bear: Sunny", ["done", "begun"]),
        ("Polar Bear: Aromatic Pie", ["done", "begun", "red", "done"]),
        ("Mother Bear: Treats", ["red"] * 5), ("Bee Bear: Snow", ["red"] * 6),
        ("Riley Bee: Booster", ["done", "red"]),
        ("Brown Bear: Red-Clove", ["red", "red"])]


def test_a_look_at_the_log(make_game):
    log = Log(make_game, MANY[1:3])
    log.open = True
    shown = questlog.entries(log.frame())
    assert [[bar.done for bar in e.bars] for e in shown] == [[True, False],
                                                             [True, False, False, True]]
    log.open = False
    assert questlog.entries(log.frame()) == [] and not questlog.shows(log.frame())


def real(name):
    return cv2.imread(str(DATA / f"questlog_{name}.png"))[..., ::-1]


def test_a_look_at_the_real_log():
    """andrew's, Dec 25, at the top and at the end."""
    def bars(frame):
        return ["".join("x" if bar.done else "." for bar in e.bars) for e in questlog.entries(frame)]
    assert bars(real("top")) == ["x", "x..", "...", "...xx", ".", "xxxxxx"]
    assert bars(real("end")) == ["...xx", ".", "xxxxxxxx.", "xxx.x"]
    # After the update of that day: faces and buttons in the titles, rounder bars.
    new = real("new_end")
    assert bars(new) == ["x..xx", "xxxxxxxx.", "xxx.x"]
    assert questlog.words(new, questlog.entries(new)[0]).shape[1] < 240     # only the words


def test_the_real_quests_ask_what_their_bars_say():
    titles = ["Black Bear: Just Blue", "Brown Bear: Red-Stump-Mush", "Riley Bee: Petals",
              "Bucko Bee: Tour", "Polar Bear: Prickly Pears"]
    asked = [questdata.from_name(*questdata.read_title(t)) for t in titles]
    assert [len(a) for a in asked] == [len(e.bars) for e in questlog.entries(real("top"))[:5]]
    assert [o.what for o in asked[1]] == ["red", "stump", "mushroom"]


def test_reads_the_whole_log_and_closes_it(make_game):
    log = Log(make_game, MANY)
    got = quests.LogReader().read(log.game, ["polar_bear", "riley_bee", "brown_bear", "bucko_bee"])
    assert not log.open and set(got) == {"polar_bear", "riley_bee", "brown_bear"}
    assert [o.done for o in got["polar_bear"].objectives] == [True, False, False, True]
    assert [str(o) for o in got["polar_bear"].objectives if not o.done] == [
        "gather in pine tree", "defeat mantis"]
    assert [(o.do, o.what) for o in got["riley_bee"].objectives if not o.done] == [("boost", "red")]
    assert [o.what for o in got["brown_bear"].objectives] == ["red", "clover"]


def test_titles_are_read_only_once(make_game):
    log, reader = Log(make_game, MANY), quests.LogReader()
    reader.read(log.game, ["bucko_bee"])
    reads = log.reads
    assert 0 < reads < len(MANY)
    reader.read(log.game, ["bucko_bee"])
    assert log.reads == reads


def test_an_events_quest_doesnt_hide_the_usual_one(make_game, clock, visits):
    """Beesmas gives every giver a long one, much of it nothing we can do."""
    event = "Polar Bear's Beesmas Feast"
    log = Log(make_game, [(event, ["red"] * 4), ("Polar Bear: Trail Mix", ["done", "done"])],
              log_config("polar_bear"),
              {(event, 0): "Collect 5 Anomalies.", (event, 1): "Catch 50 Lobs.",
               (event, 2): "Collect 10 Blue Boost Tokens.",
               (event, 3): "Collect 5,000 Pollen from the Rose Field."})
    game = routes(log.game, "quest_polar_bear", "hive_to_rose", "hive_to_sunflower")
    reader, polar = quests.QuestLogTask(), quests.QuestTask("polar_bear")
    reader.run(game)
    usual, extra = game.quests.values()
    assert (usual.name, extra.extra) == ("trail mix", True)
    assert polar.due(game)              # the usual one is finished, the event's isn't
    assert game.quest_field == "rose" and not game.quest_timers
    log.entries = [(event, ["done"] * 4), ("Polar Bear: Trail Mix", ["red", "done"])]
    reader.run(game)
    assert game.quest_field == "sunflower" and polar.due(game)      # now the other way round


def test_petals_dont_hold_up_the_other_quests(make_game):
    log = Log(make_game, [("Riley Bee: Petals", ["red"] * 3),
                          ("Brown Bear: Red-Stump", ["done", "red"])],
              log_config("riley_bee", "brown_bear"))
    game = routes(log.game, "hive_to_strawberry", "hive_to_stump")
    task = quests.QuestLogTask()
    task.run(game)
    assert game.quest_field == "stump"
    log.entries[1] = ("Brown Bear: Red-Stump", ["done", "done"])
    task.run(game)
    assert game.quest_field == "strawberry"


def test_an_unknown_quest_is_done_by_its_words(make_game):
    title = "Polar Bear: Brand New Soup"
    log = Log(make_game, [(title, ["done", "red"])],
              words={(title, 1): "Collect 5,000 Pollen from the Pumpkin Patch."})
    quest = quests.LogReader().read(log.game, ["polar_bear"])["polar_bear"]
    assert [(o.do, o.what) for o in quest.left("collect")] == [("collect", "pumpkin")]


def test_a_log_that_looks_different_is_not_an_empty_one(make_game, monkeypatch):
    """Live, Dec 25: the game changed it, and Polar Bear got a visit for nothing."""
    log = Log(make_game, MANY)
    monkeypatch.setattr(questlog, "entries", lambda frame, real=questlog.entries: [
        questlog.Entry(e.top, e.bottom) for e in real(frame)])
    assert quests.LogReader().read(log.game, ["polar_bear"]) is None and not log.open


def test_says_how_many_bugs_it_got(make_game):
    title = "Polar Bear: Ladybug Poppers"
    log = Log(make_game, [(title, ["done", "begun"])],
              words={(title, 1): "Defeat 10 Ladybugs. 3/10"})
    quest = quests.LogReader().read(log.game, ["polar_bear"])["polar_bear"]
    assert [str(o) for o in quest.left("kill")] == ["defeat ladybug (3/10)"]


def test_no_words_no_quests(make_game):
    log = Log(make_game, MANY)
    log.works = False
    assert quests.LogReader().read(log.game, ["polar_bear"]) is None and not log.open


# ----------------------------------------------------------------- doing them
def routes(game, *names):
    for name in names:
        with_route(game, name)
    return game


def test_gathers_where_the_quest_wants_it(make_game):
    log = Log(make_game, MANY, log_config("polar_bear", "brown_bear"))
    game = routes(log.game, "hive_to_pine tree", "hive_to_clover", "hive_to_sunflower")
    quests.QuestLogTask().run(game)
    slot = GatherTask().next_slot(game)
    assert (slot.name, slot.gather_minutes) == ("pine tree", 5.0)
    game.cfg.quests.priority["brown bear"] = 1
    quests.QuestLogTask().run(game)
    assert game.quest_field == "clover"         # its field before its colour
    game.cfg.quests.polar_bear = game.cfg.quests.brown_bear = False
    assert not quests.QuestLogTask().enabled(game)
    assert GatherTask().next_slot(game).name == "sunflower"


@pytest.mark.parametrize("own,bees,field", [("pumpkin", 35, "pepper"), ("rose", 35, "rose"),
                                            ("pumpkin", 15, "rose"), ("pumpkin", 4, "mushroom")])
def test_a_colour_is_gathered_in_our_own_field_of_it(make_game, own, bees, field):
    cfg = log_config()
    cfg.gather.fields, cfg.character.hive_bees = [FieldSlot(name=own)], bees
    game = routes(make_game(cfg), "hive_to_rose", "hive_to_pepper", "hive_to_mushroom")
    red = Quest("black_bear", "just red", [Objective("collect", "red")])
    assert quests.field_wanted(game, [red]) == field


def test_bugs_and_boosters_only_for_as_long_as_a_quest_wants_them(make_game):
    log = Log(make_game, MANY, log_config("polar_bear", "riley_bee"))
    game = routes(log.game, "hive_to_pineapple", "hive_to_pine tree", "booster_red field booster",
                  "hive_to_strawberry")
    bugs, booster, reader = BugRunTask(), collect.BoosterTask("red field booster"), \
        quests.QuestLogTask()
    assert not bugs.enabled(game) and not booster.enabled(game)
    reader.run(game)
    assert bugs._due(game) == ["mantis"] and booster.enabled(game) and booster.due(game)
    assert not bugs.interrupts(game)
    game.cfg.quests.gather_interrupt = True
    assert bugs.interrupts(game)
    game.control.sleep(1)
    assert not reader.due(game)
    game.state.mark("mob:mantis")
    assert reader.due(game), "looks whether that did it"
    log.entries = [("Polar Bear: Aromatic Pie", ["done"] * 4), ("Riley Bee: Booster", ["done"] * 2)]
    reader.run(game)
    assert not bugs.enabled(game) and not booster.enabled(game)


def test_items_are_only_used_if_switched_on(make_game):
    title = "Bucko Bee: Picnic"
    log = Log(make_game, [(title, ["done", "done", "red", "red", "red"])], log_config("bucko_bee"),
              words={(title, 2): "Feed 25 Blueberries to your bees. 5/25"})
    game, ants = routes(log.game, "dispenser_ant pass dispenser"), \
        collect.AntPassTask("ant pass dispenser")
    reader, feed = quests.QuestLogTask(), quests.FeedTask("blueberry")
    reader.run(game)
    assert game.quest_timers == set() and not ants.enabled(game) and not feed.enabled(game)
    game.cfg.quests.use_ant_passes = game.cfg.quests.feed_bees = True
    reader.run(game)
    assert ants.enabled(game) and ants.due(game) and feed.enabled(game) and feed.due(game)
    fed = []
    monkey = pytest.MonkeyPatch()
    monkey.setattr(quests.menus, "feed", lambda game, name, many: fed.append((name, many)) or True)
    feed.run(game)
    monkey.undo()
    assert fed == [("Blueberry", 20)] and not feed.due(game) and reader.due(game)
    assert game.stats.counters["feed blueberry"] == 1


def test_ants_for_a_quest_come_back_soon_but_not_without_a_pass(make_game, clock):
    game = routes(make_game(), "dispenser_ant pass dispenser")
    game.quest_timers = {"quest ants"}
    ants, passes = collect.AntPassTask("ant pass dispenser"), [True, False]
    ants.challenge = lambda game: passes.pop(0)
    ants.after(game, "full")
    assert not ants.enabled(game)
    clock.t += ants.NEXT_FIGHT
    assert ants.enabled(game) and ants.due(game)
    ants.after(game, "none")
    clock.t += ants.NEXT_FIGHT
    assert not ants.enabled(game)


# ----------------------------------------------------------------- handing in
@pytest.fixture
def visits(monkeypatch):
    """Which givers were visited; each has something to say."""
    seen = []
    monkeypatch.setattr(quests, "arrive", lambda game, route, who: seen.append(who) or "ready")
    monkeypatch.setattr(quests, "wait_for_prompt", lambda game: False)
    return seen


def test_a_finished_quest_is_handed_in_and_the_next_one_read(make_game, clock, visits):
    cfg = log_config("polar_bear", "bucko_bee")
    log = Log(make_game, [("Polar Bear: Trail Mix", ["done", "done"]),
                          ("Bucko Bee: Pollen", ["begun"])], cfg)
    game = routes(log.game, "quest_polar_bear", "quest_bucko_bee", "hive_to_cactus",
                  "hive_to_pine tree")
    plan = Scheduler(game, [quests.QuestLogTask(), quests.QuestTask("polar_bear"),
                            quests.QuestTask("bucko_bee")])
    assert plan.step().name == "read quests" and game.quest_field == "pine tree"
    clock.t += 1
    assert plan.step().name == "quest: polar bear" and visits == ["polar bear"]
    log.entries[0] = ("Polar Bear: Prickly Pears", ["red"])
    clock.t += 1
    assert plan.step().name == "read quests" and game.quest_field == "cactus"
    assert game.stats.counters["quests finished"] == 1
    assert plan.next_task() is None


def test_a_giver_with_nothing_new_is_asked_again_later(make_game, clock, visits):
    log = Log(make_game, [("Sun Bear: x", ["red"])], log_config("riley_bee", read_minutes=1e6))
    game = routes(log.game, "quest_riley_bee")
    reader, riley = quests.QuestLogTask(), quests.QuestTask("riley_bee")
    reader.run(game)
    assert riley.due(game)
    riley.run(game)
    assert not riley.due(game)
    clock.t += quests.NOTHING_NEW
    assert riley.due(game)


def test_black_bear_gets_his_hour(make_game, clock, visits):
    log = Log(make_game, [("Black Bear: Just Red", ["red"])], log_config("black_bear"))
    game = routes(log.game, "quest_black_bear")
    reader, black = quests.QuestLogTask(), quests.QuestTask("black_bear")
    game.state.mark(black.key)
    reader.run(game)
    assert not black.due(game)
    log.entries = [("Black Bear: Just Red", ["done"])]
    clock.t += 600
    reader.run(game)
    assert not black.due(game)
    clock.t += 3000
    assert black.due(game)


def test_givers_are_visited_on_a_timer_if_the_log_cant_be_read(make_game, clock, visits):
    log = Log(make_game, MANY, log_config("polar_bear"))
    log.works = False
    game = routes(log.game, "quest_polar_bear")
    quests.QuestLogTask().run(game)
    polar = quests.QuestTask("polar_bear")
    assert game.quests is None and polar.due(game)
    polar.run(game)
    clock.t += 19 * 60
    assert not polar.due(game)
    clock.t += 61
    assert polar.due(game)


def test_old_presets_still_load():
    cfg = Config.from_dict({"quests": {"follow_quests": False, "polar_bear": True}})
    assert cfg.quests.polar_bear and cfg.quests.do_quests and not cfg.quests.feed_bees
