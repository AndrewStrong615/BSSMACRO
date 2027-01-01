"""Quests: read from a pretend quest log, done, and handed in."""

from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from bssmacro import questdata
from bssmacro.config import Config, FieldSlot
from bssmacro.core import pictures, pinned, questlog
from bssmacro.questdata import Objective, Quest
from bssmacro.scheduler import Scheduler
from bssmacro.tasks import collect, quests
from bssmacro.tasks.bugs import BugRunTask
from bssmacro.tasks.gather import (
    QUEST_REASON,
    QUEST_RESET_REASON,
    GatherTask,
    GatherTrip,
    LeaveField,
)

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
                    or ask.do == "petals" and ask.what in {*questdata.constants.FIELDS,
                                                           *questdata.COLOURS} \
                    or ask.do == "collect" and ask.what in {*questdata.constants.FIELDS,
                                                            *questdata.COLOURS, "any"} \
                    or ask.do == "kill" and ask.what in {*questdata.constants.MOB_COOLDOWNS, "all"}


@pytest.mark.parametrize("text,said", [
    ("Defeat 10 Rhino Beetles. 4/10", "4/10"), ("Defeat 10 Rhino Beetles. 5/110", "5/10"),
    ("3/10", "3/10"), ("Defeat 10 Rhino Beetles. Complete!", "")])
def test_how_many_bugs_so_far(text, said):
    assert questdata.so_far(text) == said


def test_brown_bears_names_say_the_fields():
    asks = questdata.from_name("brown_bear", "blue-mount-bluf")
    assert [a.what for a in asks] == ["blue", "mountain top", "blue flower"]
    assert [a.what for a in questdata.from_name("brown_bear", "solo-coco")] == ["coconut"]


@pytest.mark.parametrize("text,do,what", [
    ("Collect 50,000 Pollen from the Sunflower Field.", "collect", "sunflower"),
    ("Collect 630,000 Pollen from the Mountain Top Field.", "collect", "mountain top"),
    # Live, Dec 27, as Windows read it: any blue flowers, not the Blue Flower Field.
    ("Collect 162.500.000 Goo from Blue Flowers. 39.151119/162.500000", "collect", "blue"),
    ("Collect 1 Goo from the Blue Flower Field. 0/1", "collect", "blue flower"),
    ("Collect 250,000,000 Red Pollen.", "collect", "red"), ("Collect 9 Pollen.", "collect", "any"),
    ("Defeat 3 Mantises. 0/3", "kill", "mantis"), ("Defeat 2 Werewolves.", "kill", "werewolf"),
    ("Feed 25 Blueberries to your bees.", "feed", "blueberry"),
    ("Collect 50 Blueberry Tokens. 46/50", "collect", "blue"),
    ("Catch 380 Blue Bloom Petals. 0/380", "petals", "blue"), ("Defeat 40 Ants.", "ants", ""),
    ("Catch 15 Red Bloom Petals in the Clover Field. 1/15", "petals", "clover"),
    ("Use the Blue Field Booster 3 times.", "boost", "blue"),
    ("Collect 5 Blue Boost Tokens.", "collect", "any"), ("Collect 10 Ant Passes.", "unknown", ""),
    ("Pop 5 Rare Puffshrooms in the Cactus Field. 0/5", "unknown", "")])
def test_bars_are_understood_by_their_words(text, do, what):
    ask = questdata.from_words(text)
    assert (ask.do, ask.what) == (do, what)


@pytest.mark.parametrize("text,part,left", [
    ("Feed 25 Blueberries to your bees. 5/25", 0.2, 20), ("Feed 25 Blueberries. 0/25", 0, 25),
    ("Feed 1.OOO Strawberries. 98O/1.OOO", 0.98, 20), ("Feed 2,500 Blueberries. 0/2,500", 0, 2500),
    # Something in it was misread, or can't be read: better none than too many.
    ("Feed 25 Blueberries", 0, None), ("Feed Blueberries. 5/25", 0.2, None),
    ("Feed 26 Blueberries. 5/25", 0.2, None), ("Feed 25 Blueberries. 5/25", 0.6, None)])
def test_how_much_to_feed(text, part, left):
    assert questdata.amount(text, part) == left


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
            colours = (questlog.EVENT_LOG, questlog.EVENT_TITLE) if questdata.of_an_event(title) \
                else (questlog.BLUE, questlog.TITLE)
            frame[self._inside(y, 40 + 50 * len(bars)), :306] = colours[0]
            self._box(frame, y, 30, colours[1], title, slice(0, 306))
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
    parts = [bar.part for e in questlog.entries(new) for bar in e.bars if not bar.done]
    assert parts == pytest.approx([6.46 / 39, 0, 1 / 5, 25 / 50], abs=0.03)     # as they say


def test_the_log_in_beesmas():
    """Live, Dec 26: an "Always Pin" box over the first quest, and Beesmas quests in red
    with green titles. All of it went unseen, and with it Bucko Bee's quest below them."""
    top, below = real("beesmas_top"), real("beesmas")
    assert questlog.shows(top) and questlog.shows(below)
    assert [(e.top, len(e.bars)) for e in questlog.entries(top)] == \
        [(248, 1), (348, 7), (748, 9), (1248, 3)]
    assert [(e.top, len(e.bars)) for e in questlog.entries(below)] == [(625, 8), (1075, 6)]
    assert [bar.done for bar in questlog.entries(top)[1].bars] == [False] * 3 + [True] * 2 + [False] * 2
    assert not questlog.same_place(top, below) and questlog.same_place(top, top)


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
        "gather in pine tree (65%)", "defeat mantis"]
    assert [(o.do, o.what) for o in got["riley_bee"].objectives if not o.done] == [("boost", "red")]
    assert [o.what for o in got["brown_bear"].objectives] == ["red", "clover"]


ALL = ["polar_bear", "riley_bee", "brown_bear", "bucko_bee", "black_bear"]
LONG = MANY * 2 + [("Black Bear: Just Red", ["red"]), ("Bucko Bee: Pollen", ["begun"])]


@pytest.mark.parametrize("lost", [1, 2])
def test_a_slow_game_doesnt_end_the_log_early(make_game, lost):
    """andrew, Dec 26: "it doesnt scroll all the way down so it misses quests"."""
    log = Log(make_game, LONG)
    scrolled, downs = log.scrolled, []

    def slow(clicks):
        if clicks < 0:
            downs.append(clicks)
            if 2 < len(downs) <= 2 + lost:
                return
        scrolled(clicks)
    log.scrolled = slow
    got = quests.LogReader().read(log.game, ALL)
    assert set(got) >= {"polar_bear", "riley_bee", "brown_bear", "black_bear", "bucko_bee"}


def test_a_folded_quest_doesnt_hide_those_below_it(make_game):
    log = Log(make_game, [("Polar Bear: Trail Mix", [])] + LONG[7:])
    got = quests.LogReader().read(log.game, ALL)
    assert not got["polar_bear"].finished and {"black_bear", "bucko_bee"} <= set(got)


def test_a_quest_taller_than_the_window_is_ours_but_not_finished(make_game):
    title = "Riley Bee's Beesmas Feast"
    log = Log(make_game, MANY[:2] + [(title, ["done"] * 14)] + LONG[-2:])
    got = quests.LogReader().read(log.game, ALL)
    assert not got["riley_bee: beesmas feast"].finished and {"black_bear", "bucko_bee"} <= set(got)


def test_something_over_the_log_doesnt_hide_the_quests_below_it():
    """andrew, Dec 26: our own small bar lay over the open log, and only the first
    three of six quests were read."""
    covered = real("top")
    covered[648:700, 8:] = (24, 33, 29)
    assert [e.top for e in questlog.entries(covered)][-2:] == [980, 1080]


def test_scrolls_from_another_place_if_the_first_does_nothing(make_game):
    log = Log(make_game, LONG)
    scrolled, log.at = log.scrolled, 300            # nor does it get to the top at first

    def only_there(clicks):
        at = [e[1:] for e in log.game.inp.events[:log.now + 1] if e[0] == "move"][-1]
        if at != quests.SCROLL_AT:
            scrolled(clicks)
    log.scrolled = only_there
    got = quests.LogReader().read(log.game, ALL)
    assert set(got) == {"polar_bear", "riley_bee", "brown_bear", "black_bear", "bucko_bee"}


def test_the_real_log_moved_or_didnt():
    top, end = real("top"), real("end")
    night = end.copy()
    gap = (np.abs(night[:, 304:306].astype(int) - questlog.BLUE) > 12).any(axis=(1, 2)) \
        & (np.abs(night[:, 304:306].astype(int) - questlog.TITLE) > 12).any(axis=(1, 2))
    night[gap, :306] = 20
    assert questlog.same_place(end, night) and not questlog.same_place(top, end)
    assert not questlog.same_place(end, np.roll(end, -100, axis=0))


def test_beesmas_quests_dont_hide_the_usual_ones_below(make_game):
    log = Log(make_game, [(f"Robo Bear's Beesmas Feast {i}", ["done"] * 9) for i in range(4)]
              + [("Bucko Bee: Bombard", ["red", "begun", "red", "red"])], log_config("bucko_bee"))
    quests.QuestLogTask().run(log.game)
    assert log.game.quests["bucko_bee"].name == "bombard" and not log.open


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


def test_after_the_first_time_only_our_quest_is_looked_for(make_game, clock, visits):
    """Live, Dec 26: every reading took half a minute or more, most of it for an event's
    quest with nothing in it we can do."""
    event = "Bucko Bee's Snow Machine"
    log = Log(make_game, [*LONG, (event, ["red"] * 3)], log_config("bucko_bee"),
              {(event, i): "Obtain 5 Stickers." for i in range(3)})
    game, reader = routes(log.game, "quest_bucko_bee"), quests.QuestLogTask()

    def run():
        reads, began = log.reads, game.control.now()
        clock.t += 1
        reader.run(game)
        return log.reads - reads, game.control.now() - began
    first = run()
    assert len(game.quests) == 2
    reads, seconds = run()
    assert reads == 0 and seconds < first[1] / 3 and len(game.quests) == 2
    # Handed in, and the next one is somewhere else in the log.
    log.entries = [e for e in log.entries if not e[0].startswith("Bucko Bee:")]
    log.entries.append(("Bucko Bee: Skirmish", ["red", "red"]))
    log.words["Bucko Bee: Skirmish", 1] = "Defeat 8 Rhino Beetles. 0/8"
    game.state.mark("quest:bucko_bee")
    reads, seconds = run()
    assert game.quests["bucko_bee"].name == "skirmish" and reads <= 3
    log.entries.pop()                       # none any more: that takes a look at all of it
    run()
    assert "bucko_bee" not in game.quests and any(q.extra for q in game.quests.values())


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
              words={(title, 1): "Defeat 10 Ladybugs. 7/110"})     # misread; the bar isn't
    quest = quests.LogReader().read(log.game, ["polar_bear"])["polar_bear"]
    assert [str(o) for o in quest.left("kill")] == ["defeat ladybug (7/10)"]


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
    assert (slot.name, slot.gather_minutes) == ("pine tree", FieldSlot(name="").gather_minutes)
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


def test_items_are_only_used_if_switched_on(make_game, clock):
    title = "Bucko Bee: Picnic"
    log = Log(make_game, [(title, ["done", "done", "red", "red", "red"])], log_config("bucko_bee"),
              words={(title, 2): "Feed 25 Blueberries to your bees. 0/25"})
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
    assert fed == [("Blueberry", 25)] and not feed.due(game) and reader.due(game)
    assert game.stats.counters["feed blueberry"] == 1
    clock.t += 1
    reader.run(game)
    assert not feed.due(game)                   # they didn't count: no more for now
    log.words[title, 2] = "Feed 25 Blueberries to your bees. 1/25"
    clock.t += 1
    reader.run(game)
    assert feed.due(game)                       # only those still to go
    log.words[title, 2] = "Feed 25 Blueberries to your bees."
    clock.t += feed.AGAIN
    reader.run(game)
    assert not feed.due(game)                   # nobody knows how many


def test_feeds_what_the_pinned_box_says_right_now(make_game, monkeypatch):
    """Live, Dec 26: 25 of the 30 were fed by hand, and we still went to feed 30."""
    game = make_game(log_config("bucko_bee"))
    ask = Objective("feed", "blueberry", count=30)
    game.quests = {"bucko_bee": Quest("bucko_bee", "picnic", [ask])}
    game.quest_log = quests.LogReader()
    monkeypatch.setattr(quests.LogReader, "_look_at_pins",
                        lambda self, game, those: setattr(those[0].objectives[0], "count", 5))
    fed = []
    monkeypatch.setattr(quests.menus, "feed", lambda game, name, many: fed.append(many) or True)
    quests.FeedTask("blueberry").run(game)
    assert fed == [5]


def test_a_feeding_that_failed_is_tried_again_soon(make_game, clock, monkeypatch):
    game, feed = make_game(log_config("bucko_bee")), quests.FeedTask("blueberry")
    game.quests = {"bucko_bee": Quest("bucko_bee", "picnic", [Objective("feed", "blueberry", count=5)])}
    monkeypatch.setattr(quests.menus, "feed", lambda *a: False)
    feed.run(game)
    clock.t += 1
    game.state.mark(quests.QuestLogTask.KEY)
    assert not feed.due(game)
    clock.t += feed.RETRY
    game.state.mark(quests.QuestLogTask.KEY)
    assert feed.due(game)


def test_keeps_to_the_quests_it_knows_when_the_log_wont_open(make_game, monkeypatch):
    """Live, Dec 26: a window in the way, and it went off to gather for itself."""
    log = Log(make_game, [("Bucko Bee: Picnic", ["red", "done", "red", "done", "done"])],
              log_config("bucko_bee"),
              words={("Bucko Bee: Picnic", 2): "Feed 25 Blueberries to your bees. 0/25"})
    game, reader = routes(log.game, "hive_to_blue flower"), quests.QuestLogTask()
    reader.run(game)
    assert game.quest_field == "blue flower"
    monkeypatch.setattr(quests.menus, "open_menu", lambda *a, **k: False)
    for _ in range(quests.KEEP):
        reader.run(game)
        (quest,) = game.quests.values()
        assert game.quest_field == "blue flower" and quest.objectives[2].count is None
    reader.run(game)
    assert game.quests is None and game.quest_field is None


def test_says_what_a_quest_cant_be_finished_without(make_game, caplog):
    log = Log(make_game, [("Bucko Bee: Bombard", ["red"] * 4)], log_config("bucko_bee"))
    quests.QuestLogTask().run(log.game)
    assert "can't be finished without ant passes" in caplog.text
    log.game.cfg.quests.use_ant_passes = True
    assert not quests.switched_off(log.game.cfg, log.game.quests["bucko_bee"])


def test_a_colour_is_gathered_where_another_quest_wants_to_go_anyway(make_game):
    cfg = log_config("bucko_bee", "polar_bear", priority={"bucko bee": 1})
    log = Log(make_game, [("Bucko Bee: Pollen", ["red"]),
                          ("Polar Bear: Spiced Kebab", ["done", "red", "done"])], cfg)
    game = routes(log.game, "hive_to_pine tree", "hive_to_bamboo")
    quests.QuestLogTask().run(game)
    assert game.quest_field == "bamboo"


# ------------------------------------------------------- how far it is, there
def trip_to(log, field, *others):
    """Read the log, and stand in the field it sends us to."""
    game = routes(log.game, *(f"hive_to_{f}" for f in (field, *others)))
    reader = quests.QuestLogTask()
    reader.run(game)
    trip = GatherTrip(game, FieldSlot(name=field))
    trip.first_pct = trip.backpack = 50
    return game, reader, trip


def wait_till_due(game, trip):
    began = game.control.now()
    while not trip.quests.due():
        game.control.sleep(1.0)
        assert game.control.now() - began < 1000
    return game.control.now() - began


def test_leaves_the_field_once_its_part_is_done(make_game):
    log = Log(make_game, MANY[:2] + [("Bucko Bee: Clean-Up", ["red"] * 3)] + MANY[3:],
              log_config("bucko_bee"))
    game, _, trip = trip_to(log, "blue flower", "bamboo", "pine tree")
    assert game.quest_field == "blue flower"
    assert 20 <= wait_till_due(game, trip) <= 21
    log.entries[2][1][0] = "begun"
    trip.look_at_quests()               # 65% in 20 s: the rest takes 11
    assert not log.open and 9 <= wait_till_due(game, trip) <= 15
    log.entries[2][1][0] = "done"
    with pytest.raises(LeaveField, match=QUEST_REASON):
        trip.look_at_quests()
    assert game.quest_field == "bamboo" and trip.walks_home


def test_looks_for_the_bugs_that_come_to_us_in_the_field(make_game):
    """Live, Dec 26: with only a mantis left to wait for, it filled the bag first."""
    cfg = log_config("bucko_bee")
    cfg.gather.fields = [FieldSlot(name="pine tree")]
    log = Log(make_game, [("Bucko Bee: Tour", ["done", "done", "done", "done", "red"])], cfg)
    game, _, trip = trip_to(log, "pine tree")
    assert game.quest_field is None and trip.quests.helps
    wait_till_due(game, trip)
    trip.look_at_quests()               # still there
    log.entries[0][1][4] = "done"
    assert wait_till_due(game, trip) <= 121
    with pytest.raises(LeaveField, match=QUEST_REASON):
        trip.look_at_quests()
    trip = GatherTrip(game, FieldSlot(name="rose"))
    assert not trip.quests.helps


def test_the_pace_of_a_day(make_game):
    game, reader = make_game(), quests.QuestLogTask()
    reader.began = game.control.now()
    game.control.sleep(1200)
    reader._count(game, "bucko_bee")
    assert game.quest_pace["bucko_bee"] == "1 finished in 0.3 hours"
    game.control.sleep(1200)
    reader._count(game, "bucko_bee")
    assert game.quest_pace["bucko_bee"] == "2 finished in 0.7 hours, 72 a day at this pace"


def test_the_balloon_can_wait(make_game, monkeypatch):
    game = make_game()
    waits = []
    monkeypatch.setattr(game, "_convert_balloon", waits.append)
    game.at_hive, began = True, game.last_balloon
    game.control.sleep(10)
    game.convert(balloon=False)
    assert not waits and game.last_balloon == began
    game.convert()
    assert len(waits) == 1 and game.last_balloon > began


def test_the_balloon_gets_less_time_during_a_quest(make_game, monkeypatch):
    """Live, Dec 28: ten minutes under it with 13% of the ability tokens left."""
    game, waits = make_game(), []
    monkeypatch.setattr(game, "_convert_balloon", waits.append)
    game.at_hive = True
    game.convert(longest=150.0)
    game.convert()
    game.cfg.convert.balloon_wait = 20
    game.convert(longest=150.0)
    assert waits == [150.0, 600, 20]


@pytest.mark.parametrize("a_minute,stays", [(0.029, True), (0.018, False)])
def test_stays_for_the_last_of_a_quests_tokens(make_game, monkeypatch, a_minute, stays):
    """Live, Dec 28: 30 minutes brought 87%; the way home and back for the rest, 18 minutes."""
    from bssmacro.tasks import gather

    words = "Collect 1,500 Ability Tokens. 0/1,500"
    w = Pinned(make_game, [("Bucko Bee: Abilities", [(words, 0)])], [], log_config("bucko_bee"))
    game, _, trip = trip_to(w, "pine tree")
    monkeypatch.setattr(gather.vision, "backpack_percent", lambda *_: 20)
    game.cfg.gather.stuck_timeout = 10000
    began, left = game.control.now(), None
    while left is None and (gone := game.control.now() - began) < 50 * 60:
        w.pins = [(w.pins[0][0], [(words, min(1.0, gone / 60 * a_minute))])]
        game.control.sleep(5.0)
        try:
            if trip.quests.due():
                trip.look_at_quests(walking=True)
            trip.check(force=True)
        except LeaveField as leave:
            left = leave.reason
        if gone / 60 * a_minute >= 1:
            break
    assert (gone > 34 * 60) if stays else (left and 29 * 60 < gone < 31 * 60)


def test_petals_of_a_certain_field_come_before_those_of_any(make_game):
    """Live, Dec 28: 630 blue petals of any field and 45 in Clover; those count for both."""
    game = routes(make_game(log_config("bucko_bee")), *(f"hive_to_{f}" for f in ("clover", "pineapple", "pine tree")))
    game.cfg.gather.fields = [FieldSlot(name="pine tree")]
    quest = questdata.Quest("bucko_bee", "petals", questdata.from_name("bucko_bee", "petals"))
    went = []
    for ask in (1, 2, 0):
        went.append(quests.field_wanted(game, [quest]))
        assert quest.left_in(went[-1]) == [quest.objectives[ask]]
        assert quest.objectives[ask].tokens == "blue petal"
        quest.objectives[ask].part, quest.objectives[ask].done = 1.0, True
    assert went == ["clover", "pineapple", "pine tree"] and quest.finished
    quest.objectives[0].part, quest.objectives[0].done = 0.43, False
    quest.objectives[0].so_far = "271/630"
    assert str(quest.objectives[0]) == "catch blue petals (271/630)"


def test_a_nearly_empty_bag_isnt_walked_home(make_game):
    log = Log(make_game, [("Bucko Bee: Flowers", ["red"])], log_config("bucko_bee"))
    game, _, trip = trip_to(log, "blue flower")
    trip.backpack = 5
    log.entries[0][1][0] = "done"
    with pytest.raises(LeaveField, match=QUEST_RESET_REASON):
        trip.look_at_quests()
    assert not trip.walks_home and game.quests["bucko_bee"].finished
    assert quests.QuestTask("bucko_bee").due(routes(game, "quest_bucko_bee"))


def test_looks_less_often_when_nothing_happens_and_stops_when_its_gone(make_game):
    log = Log(make_game, [("Bucko Bee: Flowers", ["red"])], log_config("bucko_bee"))
    game, _, trip = trip_to(log, "blue flower")
    waits = []
    for _ in range(4):
        waits.append(wait_till_due(game, trip))
        trip.look_at_quests()
    assert waits[1] > 1.5 * waits[0] and waits[2] > 1.5 * waits[1] and waits[3] <= 121
    log.entries = MANY
    for _ in range(3):
        wait_till_due(game, trip)
        trip.look_at_quests()
    assert trip.quests.next == float("inf")


def test_a_look_is_quicker_than_reading_it_all(make_game):
    log = Log(make_game, LONG, log_config("bucko_bee"))
    game, reader, trip = trip_to(log, "pine tree")
    began = game.control.now()
    trip.look_at_quests()
    look = game.control.now() - began
    began = game.control.now()
    reader.reader.read(game, ["bucko_bee"])
    assert 2.5 * look < game.control.now() - began


def test_a_trip_for_a_quest_is_followed_by_a_read(make_game, clock):
    log = Log(make_game, [("Bucko Bee: Flowers", ["red"])], log_config("bucko_bee"))
    game, reader, trip = trip_to(log, "blue flower")
    assert trip.quests.helps and not GatherTrip(game, FieldSlot(name="rose")).quests.helps
    clock.t += 1
    assert not reader.due(game)
    game.state.mark(quests.GATHERED)
    assert reader.due(game)


def test_bugs_that_live_where_we_gather_come_after_that(make_game, clock):
    title = "Bucko Bee: Tour"
    log = Log(make_game, [(title, ["red"] * 5)], log_config("bucko_bee"))
    game = routes(log.game, *(f"hive_to_{f}" for f in (
        "blue flower", "bamboo", "pine tree", "clover", "pineapple")))
    reader, bugs = quests.QuestLogTask(), BugRunTask()
    reader.run(game)
    assert bugs._due(game) == ["mantis"]        # those take 20 minutes to come back
    log.entries = [(title, ["done"] * 3 + ["begun", "done"])]
    game.state.mark("gathered:bamboo")
    reader.run(game)
    assert bugs._due(game) == ["rhino beetle"]
    fields = [s.field for s in bugs._spots(game, ["rhino beetle"])]
    assert fields == ["clover", "blue flower", "pineapple"]     # bamboo's are beaten
    game.cfg.collect.bug_runs["rhino beetle"] = True
    assert "bamboo" in [s.field for s in bugs._spots(game, ["rhino beetle"])]


FIGHTS = [(giver, name) for giver, known in questdata.QUESTS.items()
          for name, asked in known.items() if "kill" in asked]


@pytest.mark.parametrize("giver,name", FIGHTS, ids=[f"{g} {n}" for g, n in FIGHTS])
def test_every_quest_goes_for_all_its_bugs(make_game, giver, name):
    """From the words in the log to the run: all its bugs once the pollen is done, and
    those that take long to come back also before."""
    asks = questdata.from_name(giver, name)
    log = Log(make_game, [(f"{giver.replace('_', ' ').title()}: {name.title()}",
                           ["red"] * len(asks))], log_config(giver))
    game = routes(log.game, *(f"hive_to_{f}" for f in questdata.constants.FIELDS))
    game.cfg.character.hive_bees = 35
    reader, task = quests.QuestLogTask(), BugRunTask()
    bugs = {mob for ask in asks if ask.do == "kill" for mob in quests._bugs(ask.what)}
    reader.run(game)
    assert {mob for mob in bugs if questdata.constants.MOB_COOLDOWNS[mob] > 600} <= set(task._due(game))
    log.entries = [(log.entries[0][0], ["red" if ask.do == "kill" else "done" for ask in asks])]
    game.state.mark(quests.GATHERED)
    reader.run(game)
    assert set(task._due(game)) == bugs
    plan = Scheduler(game, [reader, task, GatherTask()])
    assert plan.next_task() is task and task.interrupts(game)


@pytest.mark.parametrize("words,mob", [
    ("Defeat 1 Spider. 0/1", "spider"), ("Defeat 2 Spiders. 0/2", "spider"),
    ("Defeat 4 Ladybugs. 0/4", "ladybug"), ("Defeat 4 Rhino Beetles. 0/4", "rhino beetle"),
    ("Defeat 2 Mantises. 0/2", "mantis"), ("Defeat 1 Mantis. 0/1", "mantis"),
    ("Defeat 2 Scorpions. 0/2", "scorpion"), ("Defeat 1 Werewolf. 0/1", "werewolf"),
    ("Defeat 2 Werewolves. 0/2", "werewolf")])
def test_each_bug_is_known_by_its_words(words, mob):
    said = questdata.from_words(words)
    assert (said.do, said.what) == ("kill", mob)


def test_says_when_a_quests_bug_cant_be_fought(make_game):
    log = Log(make_game, [("Polar Bear: Spider Pot-Pie", ["done", "red"])],
              log_config("polar_bear"))
    game = routes(log.game, "hive_to_spider")
    quests.QuestLogTask().run(game)
    assert not game.quest_waits
    game.cfg.collect.bug_skip = ["spider in spider"]
    quests.plan(game)
    assert game.quest_waits == "a way to fight the spider for Polar Bear's Spider Pot-Pie"


def test_a_bug_run_ends_once_the_quest_has_enough(make_game, monkeypatch):
    title = "Bucko Bee: Skirmish"
    log = Log(make_game, [(title, ["done", "red"])], log_config("bucko_bee"))
    game = routes(log.game, *(f"hive_to_{f}" for f in (
        "blue flower", "bamboo", "clover", "pineapple")))
    quests.QuestLogTask().run(game)
    went = []

    def visit(self, game, spot, what, before):
        went.append(spot.field)
        if len(went) == 2:
            log.entries = [(title, ["done", "done"])]
        return "dead"
    monkeypatch.setattr(BugRunTask, "visit", visit)
    BugRunTask().run(game)
    assert went == ["clover", "blue flower"] and game.quests["bucko_bee"].finished


def test_ants_for_a_quest_come_back_soon_but_not_without_a_pass(make_game, clock):
    game = routes(make_game(), "dispenser_ant pass dispenser")
    game.quest_timers = {"quest ants"}
    ants, passes = collect.AntPassTask("ant pass dispenser"), [True, False]
    ants.challenge = lambda game: passes.pop(0)
    ants.after(game, "full")
    clock.t += 1
    assert not ants.enabled(game)               # first see in the log how many are left
    game.state.mark(quests.QuestLogTask.KEY)
    assert ants.enabled(game) and ants.due(game)
    ants.after(game, "none")
    clock.t += ants.NEXT_TRY
    game.state.mark(quests.QuestLogTask.KEY)
    assert not ants.enabled(game)


def test_no_more_passes_for_fights_that_dont_count(make_game, clock):
    game = routes(make_game(), "dispenser_ant pass dispenser")
    game.quest_timers = {"quest ants"}
    ask = Objective("ants")
    game.quests = {"bucko_bee": Quest("bucko_bee", "bombard", [ask])}
    ants = collect.AntPassTask("ant pass dispenser")
    ants.challenge = lambda game: True

    def fight():
        ants.after(game, "cooldown")
        clock.t += 1
        game.state.mark(quests.QuestLogTask.KEY)
        return ants.enabled(game)

    assert fight()
    ask.part = 0.4
    assert fight() and fight()      # one can end before any of the quest's ants died
    ask.part = 0.5
    assert fight() and fight() and fight() and not fight()
    clock.t += ants.NEXT_PASS
    assert ants.enabled(game)


@pytest.mark.parametrize("slot, name, used", [(0, "Goo", 0), (3, "Goo", 3), (3, "Pollen", 0)])
def test_gumdrops_every_five_seconds_for_goo(make_game, clock, slot, name, used):
    cfg = log_config("bucko_bee", gumdrop_slot=slot)
    game = routes(Log(make_game, [(f"Bucko Bee: {name}", ["red"])], cfg).game, "hive_to_pine tree")
    quests.QuestLogTask().run(game)
    keys, press = [], game.inp.press
    game.inp.press = lambda key, **k: (keys.append(key), press(key, **k))
    for _ in range(14):
        quests.use_gumdrops(game, "pine tree")
        clock.t += 1
    assert keys == [str(slot)] * used and game.stats.counters["gumdrops used"] == used
    quests.use_gumdrops(game, "sunflower")      # no blue goo there
    assert len(keys) == used


# ----------------------------------------------------------------- handing in
@pytest.fixture
def visits(monkeypatch):
    """Which givers were visited; each has something to say."""
    seen = []
    monkeypatch.setattr(quests, "arrive", lambda game, route, who, **_: seen.append(who) or "ready")
    monkeypatch.setattr(quests, "wait_for_prompt", lambda game: True)
    monkeypatch.setattr(quests, "press_e", lambda *_: None)
    monkeypatch.setattr(quests.menus, "talk", lambda game: 1)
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
    assert game.quest_pace["polar_bear"].startswith("1 finished in")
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


def test_a_giver_who_said_nothing_is_tried_again_soon(make_game, clock, visits, monkeypatch):
    log = Log(make_game, [("Sun Bear: x", ["red"])], log_config("bucko_bee", read_minutes=1e6))
    game = routes(log.game, "quest_bucko_bee")
    quests.QuestLogTask().run(game)
    bucko = quests.QuestTask("bucko_bee")
    monkeypatch.setattr(quests.menus, "talk", lambda game: 0)
    for _ in range(3):
        bucko.run(game)
        clock.t += quests.MISSED_AGAIN + 1
        assert bucko.due(game) and bucko.interrupts(game)
    bucko.run(game)
    clock.t += quests.MISSED_AGAIN + 1
    assert not bucko.due(game)


def test_a_missed_walk_to_polar_bear_is_walked_again_at_once(make_game, clock, monkeypatch):
    """andrew, Dec 31: it missed the way there, and went on gathering in pine tree."""
    log = Log(make_game, [("Polar Bear: Trail Mix", ["done", "done"]),
                          ("Bucko Bee: Pollen", ["begun"])],
              log_config("polar_bear", "bucko_bee", read_minutes=1e6))
    game = routes(log.game, "quest_polar_bear", "quest_bucko_bee", "hive_to_pine tree")
    polar, told, found = quests.QuestTask("polar_bear"), [], ["missed", "missed", "ready"]
    monkeypatch.setattr(quests, "arrive", lambda *_, **__: found.pop(0))
    monkeypatch.setattr(quests, "wait_for_prompt", lambda game: True)
    monkeypatch.setattr(quests, "press_e", lambda *_: None)
    monkeypatch.setattr(quests.menus, "talk", lambda game: 1)
    monkeypatch.setattr(game, "notify", lambda title, *_: told.append(title))
    plan = Scheduler(game, [quests.QuestLogTask(), polar, quests.QuestTask("bucko_bee")])
    plan.step()
    assert game.quest_field == "pine tree"          # for Bucko Bee
    assert plan.gather_interrupted()                # it's complete: hand it in first
    for _ in range(2):
        clock.t += 1
        assert plan.step() is polar
    assert told == ["Can't get to Polar Bear"]
    clock.t += 1
    assert plan.next_task() is None                 # two walks of two tries missed: gather a little
    clock.t += quests.MISSED_AGAIN
    assert plan.gather_interrupted() and plan.step() is polar and polar.failed == 0


@pytest.mark.parametrize("giver,title", [("polar_bear", "Polar Bear: Trail Mix"),
                                         ("black_bear", "Black Bear: Just Red")])
def test_a_quest_that_is_still_there_after_the_visit_is_handed_in_again(make_game, clock, visits,
                                                                        giver, title):
    """He talked, but the log still has it all done: no reason to wait half an hour or more."""
    log = Log(make_game, [(title, ["done", "done"][:len(questdata.from_name(
        *questdata.read_title(title)))])], log_config(giver, read_minutes=1e6))
    game = routes(log.game, f"quest_{giver}")
    reader, bear = quests.QuestLogTask(), quests.QuestTask(giver)
    reader.run(game)
    for _ in range(5):
        bear.run(game)
        clock.t += 1
        reader.run(game)
        assert game.quests[giver].finished
        clock.t += quests.MISSED_OFTEN
        assert bear.due(game)


DONE_PIN = [("Bucko Bee: Petals", [("Complete! Talk to Gifted Bucko Bee.", 1.0)])]
NEXT_PIN = [("Bucko Bee: Flowers", [("Collect 1 Pollen from the Blue Flower Field. 0/1", 0)])]


@pytest.mark.parametrize("taken_at,talks", [(2, 2), (3, 3), (4, 4)])
def test_asks_until_the_next_quest_is_in_the_box(make_game, clock, visits, monkeypatch,
                                                 taken_at, talks):
    """Live, Dec 29: Petals was handed in, but the second talk was the first one's again."""
    w = Pinned(make_game, DONE_PIN, [("Bucko Bee's Snow Machine", ["red"] * 3)],
               log_config("bucko_bee"))
    game, said = routes(w.game, "quest_bucko_bee", "hive_to_blue flower"), []

    def talk(*_):
        said.append(1)
        w.pins = NEXT_PIN if len(said) >= taken_at else []
    monkeypatch.setattr(quests, "press_e", talk)
    reader, bucko = quests.QuestLogTask(), quests.QuestTask("bucko_bee")
    reader.run(game)
    clock.t += 1
    bucko.run(game)
    assert len(said) == talks and w.opened == 0
    clock.t += 1
    reader.run(game)
    assert game.quest_field == "blue flower" and reader.finished["bucko_bee"] == 1
    assert not bucko.due(game)


def test_goes_back_for_the_quest_after_one_handed_in(make_game, clock, visits, monkeypatch):
    """Else it gathers for half an hour with no quest at all (live, Dec 29)."""
    event = ("Bucko Bee's Snow Machine", ["red"] * 3)
    w = Pinned(make_game, DONE_PIN, [event], log_config("bucko_bee", read_minutes=1e6),
               {(event[0], i): "Obtain 5 Stickers." for i in range(3)})
    game = routes(w.game, "quest_bucko_bee", "hive_to_blue flower")
    reader, bucko = quests.QuestLogTask(), quests.QuestTask("bucko_bee")

    def talk(*_):
        w.pins = []
    monkeypatch.setattr(quests, "press_e", talk)
    reader.run(game)

    def visit():
        clock.t += 1
        bucko.run(game)
        assert not bucko.due(game)              # what the log says comes first
        clock.t += 1
        reader.run(game)
    visit()
    assert reader.finished["bucko_bee"] == 1    # it was handed in all the same
    assert "bucko_bee" not in game.quests and bucko.due(game) and bucko.interrupts(game)
    for _ in range(2):
        visit()
        assert not bucko.due(game)
        clock.t += quests.MISSED_AGAIN
        assert bucko.due(game)
    visit()
    clock.t += quests.MISSED_AGAIN
    assert not bucko.due(game)                  # he may really have none
    clock.t += quests.NOTHING_NEW
    assert bucko.due(game)
    w.pins = NEXT_PIN
    clock.t += 1
    reader.run(game)
    assert game.quest_field == "blue flower" and not bucko.due(game)
    assert bucko.no_next is None and reader.finished["bucko_bee"] == 1


def test_goes_back_for_the_next_quest_when_the_log_cant_be_read(make_game, clock, visits,
                                                               monkeypatch, caplog):
    """Live in the app, Dec 29: Medley was handed in without a next quest, the log couldn't
    be read right after, and it gathered on for a quest it no longer had."""
    w = Pinned(make_game, DONE_PIN, [], log_config("bucko_bee", read_minutes=1e6))
    game = routes(w.game, "quest_bucko_bee", "hive_to_blue flower")
    monkeypatch.setattr(quests, "press_e", lambda *_: w.pins.clear())
    w.pins = list(DONE_PIN)
    reader, bucko = quests.QuestLogTask(), quests.QuestTask("bucko_bee")
    reader.run(game)
    clock.t += 1
    caplog.set_level("INFO")
    bucko.run(game)
    assert caplog.text.count("The talk before began with") == 2
    monkeypatch.setattr(quests.menus, "open_menu", lambda *_: False)
    clock.t += 1
    reader.run(game)
    assert game.quests["bucko_bee"].finished            # all it knows is the old one
    assert bucko.due(game) and bucko.interrupts(game)
    monkeypatch.setattr(quests, "press_e", lambda *_: w.pins.extend(NEXT_PIN[:1 - len(w.pins)]))
    clock.t += 1
    bucko.run(game)
    clock.t += 1
    reader.run(game)
    assert game.quest_field == "blue flower" and reader.finished["bucko_bee"] == 1
    assert not bucko.due(game)


def test_says_what_holds_a_quest_up_and_gathers_on(make_game, caplog):
    cfg = log_config("bucko_bee")
    log = Log(make_game, [("Bucko Bee: Picnic", ["done", "red", "red", "done", "done"])], cfg)
    game, reader = routes(log.game, "hive_to_pine tree"), quests.QuestLogTask()
    reader.run(game)
    assert game.quest_field == "pine tree" and not game.quest_waits     # still something to do
    log.entries = [("Bucko Bee: Picnic", ["done", "done", "red", "done", "done"])]
    reader.run(game)
    assert game.quest_field is None
    assert game.quest_waits == "fruit for the bees for Bucko Bee's Picnic"
    assert "Gathering in your own field until then" in caplog.text
    log.entries = [("Bucko Bee: Bombard", ["done", "done", "red", "red"])]
    cfg.quests.use_ant_passes, game.no_ant_pass = True, True
    reader.run(game)
    assert game.quest_waits == "an ant pass for Bucko Bee's Bombard"
    game.no_ant_pass = False
    reader.run(game)
    assert not game.quest_waits


def test_stocks_up_on_free_ant_passes_for_bucko(make_game):
    game = routes(make_game(), "dispenser_ant pass dispenser")
    ants = collect.AntPassTask("ant pass dispenser")
    game.cfg.quests.bucko_bee = True
    assert not ants.enabled(game)
    game.cfg.quests.use_ant_passes = True
    assert ants.enabled(game) and ants.due(game) and not ants.interrupts(game)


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


# ------------------------------------------------------ pinned to the window's edge
def test_the_pinned_quest_on_real_pictures():
    """andrew's, Dec 26: a new quest, by night, and as it fills; and one that wants bugs."""
    pictures_ = cv2.imread(str(DATA / "pinned_quest.png"))[..., ::-1]
    parts = []
    for x in range(0, 1080, 270):
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[160:260, :270] = pictures_[:, x:x + 270]
        (pin,) = pinned.find(frame)
        assert [bar.lines for bar in pin.bars] == [2]
        parts.append(round(pin.bars[0].part, 2))
    assert parts == [0, 0, 0, pytest.approx(94.6 / 480, abs=0.02)]
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[160:240, :270] = cv2.imread(str(DATA / "pinned_quest_bugs.png"))[..., ::-1]
    (pin,) = pinned.find(frame)
    assert [bar.lines for bar in pin.bars] == [1] and abs(pin.bars[0].part - 0.4) < 0.02
    ink = pinned.words(frame, pin)[..., 0] < 100
    assert 0.01 < ink.mean() < 0.2          # only its words
    assert pinned.find(real("top")) == []


def test_a_pinned_quest_with_something_blue_behind_it():
    """Live, Dec 26, 9:33 PM CT: its red was half purple, and it wasn't found."""
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[160:300, :270] = cv2.imread(str(DATA / "pinned_quest_picnic.png"))[..., ::-1]
    (pin,) = pinned.find(frame)
    assert [(bar.lines, round(bar.part, 2)) for bar in pin.bars] == [(2, 0), (1, 0.93), (1, 0.84)]


def test_a_pinned_quest_with_the_skys_edge_behind_its_title():
    """Live, Dec 31: "it isn't pinned", 20 times in a day, and the log was opened each time."""
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[160:260, :270] = cv2.imread(str(DATA / "pinned_quest_sky.png"))[..., ::-1]
    (pin,) = pinned.find(frame)
    assert [(bar.lines, round(bar.part, 2)) for bar in pin.bars] == [(1, 0)] and not pin.more


@pytest.mark.parametrize("till", range(30, 46))
def test_big_letters_behind_the_pinned_title(till):
    """The name on a neighbour's hive, in yellow on teal, behind Polar Bear's quest that day:
    where its letters end at the title's last row, the title wasn't found."""
    back = np.full((100, 270, 3), (40, 150, 150), np.uint8)
    for x in range(0, 270, 54):
        back[:till + 1, x:x + 23] = 255, 255, 60
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[160:260, :270] = back
    for y, (paint, through) in ((179, pinned.PALE), (201, pinned.RED)):
        behind = frame[y:y + 19, 6:256].astype(float)
        frame[y:y + 19, 6:256] = np.clip(np.array(paint) + through * behind, 0, 255)
    assert len(pinned.find(frame)) == 1


class Pinned(Log):
    """The log, and next to it what's pinned: (title, [(words, how full), ...])."""

    def __init__(self, make_game, pins, *a, **k):
        self.pins, self.opened = pins, 0
        super().__init__(make_game, *a, **k)

    def clicked(self, x, y):
        self.opened += not self.open and 60 < x < 110 and 110 < y < 150
        super().clicked(x, y)

    def paint(self, frame):
        super().paint(frame)
        y = 180
        for _, bars in self.pins if not self.open else ():
            behind = frame[y + 20, 100].astype(float)
            for i, (paint, through, till) in enumerate(
                    [(*pinned.PALE, 1), *((*pinned.RED, part) for _, part in bars)]):
                frame[y:y + 20, 6:256] = np.array(paint) + through * behind
                if i:
                    frame[y:y + 20, 6:6 + int(250 * till)] = \
                        np.array(pinned.GREEN[0]) + pinned.GREEN[1] * behind
                y += 23
            y += 20

    def read(self, image, **_):
        if image.shape[1] != pinned.ACROSS.stop - pinned.ACROSS.start:
            return super().read(image)
        return "\n".join([self.pins[0][0], *(words for words, _ in self.pins[0][1])])


def test_a_quest_done_while_we_gather_for_none_is_noticed(make_game, clock):
    """andrew, Dec 31: Polar Bear's quest was complete, and it went on gathering in pine tree."""
    title, ladybug = "Polar Bear: Ladybug Poppers", ("Defeat 5 Ladybugs. 3/5", 0.6)
    w = Pinned(make_game, [(title, [("Collect 1 Pollen from the Blue Flower Field. 0/1", 0.2), ladybug])],
               [(title, ["red"] * 2)], log_config("polar_bear"))
    game, reader = routes(w.game, "quest_polar_bear"), quests.QuestLogTask()
    reader.run(game)
    w.pins = [(title, [ladybug])]
    reader.run(game)
    quest = game.quests["polar_bear"]
    assert [ask.what for ask in quest.objectives if not ask.done] == ["ladybug"]
    watch = quests.QuestWatch(game, "pine tree")
    assert not watch.helps and not watch.due()
    clock.t += watch.IDLE
    assert watch.due() and watch.look(walking=True) is False and not watch.due()
    w.pins = [(title, [("Complete! Talk to Polar Bear.", 1.0)])]
    clock.t += watch.IDLE
    for _ in range(watch.HIDDEN):
        assert watch.look(walking=True) is False
        clock.t += 1
    assert watch.look(walking=True) is None and watch.look() is True
    assert game.quests["polar_bear"].finished and w.opened == 0


def test_a_part_of_a_new_quest_that_wasnt_seen_isnt_done(make_game, monkeypatch):
    """andrew, Dec 31: Strawberry was finished, and it didn't go on to Pumpkin."""
    done, title = [("Complete! Talk to Polar Bear.", 1.0)], "Polar Bear: Thick Smoothie"
    asks = [(f"Collect 1 Pollen from the {field} Field. 0/1", 0) for field in ("Strawberry", "Pumpkin")]
    w = Pinned(make_game, [("Polar Bear: Prickly Pears", done)], [], log_config("polar_bear"))
    game, reader = routes(w.game, "hive_to_strawberry", "hive_to_pumpkin"), quests.QuestLogTask()
    reader.run(game)
    game.control.sleep(5)
    game.state.mark("quest:polar_bear")
    w.pins = [(title, asks[:1])]            # the second one is there, but can't be told
    reader.run(game)
    quest = game.quests["polar_bear"]
    assert game.quest_field == "strawberry" and [ask.done for ask in quest.objectives] == [False, False]
    trip = GatherTrip(game, FieldSlot(name="strawberry"))
    trip.first_pct = trip.backpack = 50
    began = game.control.now()
    w.pins = [(title, asks[1:])]            # as many bars as before, and just as empty
    with pytest.raises(LeaveField):
        while game.control.now() - began < 60:
            wait_till_due(game, trip)
            trip.look_at_quests()
    assert game.quest_field == "pumpkin" and game.control.now() - began < 30 and w.opened == 0


def test_a_bar_that_stands_still_is_read_again(make_game):
    """andrew, Dec 31: begun with Mushroom and a spider to do, but only Mushroom's bar was seen;
    once that was done the spider's passed for it."""
    title = "Polar Bear: Spider Pot-Pie"
    mushroom = "Collect 1 Pollen from the Mushroom Field. 0/1"
    w = Pinned(make_game, [(title, [(mushroom, 0)])], [], log_config("polar_bear"))
    game, _, trip = trip_to(w, "mushroom")
    began = game.control.now()
    w.pins = [(title, [("Defeat 3 Spiders. 0/3", 0)])]
    with pytest.raises(LeaveField):
        while game.control.now() - began < 60:
            wait_till_due(game, trip)
            trip.look_at_quests()
    assert game.control.now() - began < 35 and w.opened == 0
    assert [ask.done for ask in game.quests["polar_bear"].objectives] == [True, False]


TOUR = ["Collect 1 Pollen from the Blue Flower Field. 0/1", "Collect 1 Pollen from the Bamboo Field. 0/1",
        "Collect 1 Pollen from the Pine Tree Forest. 0/1", "Defeat 5 Rhino Beetles. 0/5",
        "Defeat 3 Mantises. 0/3"]


def test_a_pinned_quest_is_read_without_opening_the_log(make_game):
    title = "Bucko Bee: Tour"
    w = Pinned(make_game, [(title, [(words, 0) for words in TOUR])],
               [(title, ["red"] * 5)], log_config("bucko_bee"))
    game = routes(w.game, *(f"hive_to_{f}" for f in ("blue flower", "bamboo", "pine tree")))
    reader = quests.QuestLogTask()
    reader.run(game)
    assert w.opened == 0 and game.quest_field == "blue flower"      # not even at the start
    # What isn't there any more is done; how full a bar is needs no reading.
    w.pins = [(title, [(TOUR[1], 0.5), ("Defeat 5 Rhino Beetles. 3/5", 0.6)])]
    reads = w.reads
    quest = game.quests["bucko_bee"]
    assert not reader.reader.glance(game, [quest])      # three bars are gone
    assert reader.reader.look(game, [quest]) and w.opened == 0
    assert [ask.done for ask in quest.objectives] == [True, False, True, False, True]
    assert quest.objectives[3].so_far == "3/5"
    w.pins[0][1][1] = (TOUR[3], 0.8)
    assert reader.reader.glance(game, [quest]) and quest.objectives[3].so_far == "4/5"
    assert w.reads == reads
    # Nothing left: then the log has the last word.
    w.pins, w.entries = [], [(title, ["done"] * 5)]
    assert reader.reader.look(game, [quest]) and w.opened == 1 and quest.finished


def test_the_next_quest_is_read_from_the_box_too(make_game):
    """andrew, Dec 26: once one is pinned, all future quests of that giver are."""
    w = Pinned(make_game, [("Bucko Bee: Pine Trees", [("Complete! Talk to Gifted Bucko Bee.", 1.0)])],
               [], log_config("bucko_bee"))
    game, reader = routes(w.game, "hive_to_blue flower"), quests.QuestLogTask()
    reader.run(game)
    assert game.quests["bucko_bee"].finished
    game.control.sleep(5)
    game.state.mark("quest:bucko_bee")
    w.pins = [("Bucko Bee: Flowers", [("Collect 1 Pollen from the Blue Flower Field. 0/1", 0)])]
    game.control.sleep(2 * quests.READ_ALL)
    reader.run(game)
    assert game.quest_field == "blue flower" and reader.finished["bucko_bee"] == 1
    assert w.opened == 0


def test_begun_with_parts_that_were_done_before(make_game):
    """What isn't in the box is done, once a second look shows the same."""
    w = Pinned(make_game, [("Bucko Bee: Tour", [(TOUR[1], 0.5), (TOUR[4], 0)])], [],
               log_config("bucko_bee"))
    game, reader = routes(w.game, "hive_to_bamboo"), quests.QuestLogTask()
    reader.run(game)
    done = [ask.done for ask in game.quests["bucko_bee"].objectives]
    assert done == [True, False, True, True, False] and w.opened == 0


def test_a_box_that_cant_be_read_in_one_go_is_read_bar_by_bar(make_game):
    w = Pinned(make_game, [("Bucko Bee: Flowers", [])], [], log_config("bucko_bee"))
    pin = pinned.Pin(180, 196, [pinned.Bar(202, 222, 0.0), pinned.Bar(225, 258, 0.0)])
    texts = iter(["Bucko Bee: Picnic Feed 5", "Bucko Bee: Picnic", "Feed 5", "Collect\n1 Pollen."])
    w.game.read_text = lambda image, **_: next(texts)
    assert quests.LogReader()._read_pin(w.game, w.game.grab(), pin) \
        == (("bucko_bee", "picnic"), ["Feed 5", "Collect 1 Pollen."])


@pytest.mark.parametrize("pins", [
    [("Bucko Bee: Tour", [("Collect 1 Pollen.", 0)] * 5)],      # not what Tour asks
    [("Science Bear: Tour", [(words, 0) for words in TOUR])], []])
def test_the_log_is_opened_if_the_pinned_box_leaves_a_doubt(make_game, pins):
    w = Pinned(make_game, pins, [("Bucko Bee: Tour", ["red"] * 5)], log_config("bucko_bee"))
    reader = quests.QuestLogTask()
    reader.run(w.game)
    reader.run(w.game)
    assert w.opened == 2 and len(w.game.quests["bucko_bee"].left("collect")) == 3


def test_a_bar_whose_words_take_all_of_its_width():
    """Live, Dec 26: Medley's last bar wasn't seen, so the log was opened each time."""
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[160:300, :270] = cv2.imread(str(DATA / "pinned_quest_medley.png"))[..., ::-1]
    (pin,) = pinned.find(frame)
    assert [bar.lines for bar in pin.bars] == [1, 2, 2] and not pin.more
    frame[251:283, 100:190] = 255                       # as if something bright hid it
    (pin,) = pinned.find(frame)
    assert len(pin.bars) == 2 and pin.more              # so nobody takes it for done


def test_the_box_over_a_bright_field():
    """Live, Dec 26: right after a hand-in, in front of the hive and a green field."""
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[160:310, :270] = cv2.imread(str(DATA / "pinned_quest_petals.png"))[..., ::-1]
    (pin,) = pinned.find(frame)
    assert [(bar.lines, bar.part) for bar in pin.bars] == [(1, 0), (2, 0), (2, 0)] and not pin.more


def test_the_box_with_an_edge_behind_it():
    """Live, Dec 31: in front of the hive a neighbour's green one began right behind the bars."""
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[160:260, :270] = cv2.imread(str(DATA / "pinned_quest_edge.png"))[..., ::-1]
    (pin,) = pinned.find(frame)
    assert [(bar.lines, round(bar.part, 1)) for bar in pin.bars] == [(1, 0.7), (1, 0.5)] and not pin.more


@pytest.mark.parametrize("lines", [(1, 1), (2, 2), (2, 1), (1, 2)])
def test_no_bar_goes_missing_wherever_the_edge_is(lines):
    for edge in range(180, 280):
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[:], frame[edge:] = (185, 165, 93), (73, 230, 101)
        y = 180
        for i, (paint, through) in enumerate([pinned.PALE] + [pinned.RED] * len(lines)):
            rows = 20 if not i or lines[i - 1] == 1 else 33
            frame[y:y + rows, 6:256] = np.array(paint) + through * frame[y:y + rows, 6:256]
            y += rows + 3
        for pin in pinned.find(frame):
            assert pin.more or len(pin.bars) == len(lines), edge


def test_the_box_over_white():
    """Live, Dec 26, in Clover: the title is as white as what's behind it."""
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[160:310, :270] = cv2.imread(str(DATA / "pinned_quest_white.png"))[..., ::-1]
    (pin,) = pinned.find(frame)
    assert (pin.top, pin.bottom) == (179, 195) and not pin.more
    assert [bar.lines for bar in pin.bars] == [1, 2, 2]
    assert pin.bars[0].part > 0.98 and not any(bar.part for bar in pin.bars[1:])
    assert pinned.find(np.full((720, 1280, 3), 255, np.uint8)) == []


def test_the_tokens_a_pinned_quest_counts(make_game):
    asks = ["Collect 515 Blue Ability Tokens. 101/515", "Collect 1 Goo from the Bamboo Field. 0/1",
            "Collect 1 Pollen from the Pine Tree Forest. 0/1"]
    w = Pinned(make_game, [("Bucko Bee: Medley", [(text, 0.1) for text in asks])], [],
               log_config("bucko_bee"))
    game = routes(w.game, "hive_to_bamboo", "hive_to_pine tree")
    quests.QuestLogTask().run(game)
    assert game.quest_tokens == {"ability"} and game.quest_field == "bamboo" and w.opened == 0


def test_goo_from_blue_flowers_is_read_from_the_box(make_game):
    asks = [("Collect 162500.000 Goo from Blue Flowers. 6.450.361/162.500.OOO", 0.04)]
    w = Pinned(make_game, [("Bucko Bee: Goo", asks)], [], log_config("bucko_bee"))
    game = routes(w.game, "hive_to_pine tree")
    quests.QuestLogTask().run(game)
    ask, = game.quests["bucko_bee"].objectives
    assert (ask.what, ask.goo, round(ask.part, 2)) == ("blue", True, 0.04)
    assert game.quest_field == "pine tree" and w.opened == 0


def test_petals_are_watched_and_wanted(make_game):
    asks = ["Catch 380 Blue Bloom Petals. 0/380", "Catch 20 Blue Bloom Petals in the Clover Field. 0/20",
            "Catch a Blue Bloom Petal in the Pineapple Patch. 0/1"]
    w = Pinned(make_game, [("Bucko Bee: Petals", [(text, 0) for text in asks])], [],
               log_config("bucko_bee"))
    game, _, trip = trip_to(w, "pine tree", "clover", "pineapple")
    assert game.quest_tokens == {"blue petal"} and w.opened == 0
    assert str(game.quests["bucko_bee"].objectives[1]) == "catch petals in clover (0/20)"
    assert trip._for_tokens()                           # they count with a full bag too
    assert wait_till_due(game, trip) <= 6 and trip.look_at_quests(walking=True)
    w.pins[0] = (w.pins[0][0], w.pins[0][1][1:])
    with pytest.raises(LeaveField, match=QUEST_REASON):
        while True:
            wait_till_due(game, trip)
            if not trip.look_at_quests(walking=True):
                trip.look_at_quests()
    assert game.quest_field == "clover"


def test_a_full_bag_goes_home_while_pollen_is_asked_for_too(make_game):
    asks = ["Collect 515 Blue Ability Tokens. 101/515", "Collect 1 Pollen from the Bamboo Field. 0/1",
            "Collect 1 Pollen from the Pine Tree Forest. 0/1"]
    w = Pinned(make_game, [("Bucko Bee: Medley", [(text, 0) for text in asks])], [],
               log_config("bucko_bee"))
    _, _, trip = trip_to(w, "bamboo", "pine tree")
    assert not trip._for_tokens()


def test_words_that_say_nothing_to_us_in_a_pinned_quest_we_know(make_game):
    title, tokens = "Bucko Bee: Booster", ("Collect 740 Gizmos. 370/740", 0.5)
    w = Pinned(make_game, [(title, [tokens])], [(title, ["begun", "red"])], log_config("bucko_bee"))
    reader = quests.LogReader()
    quest = reader.read(w.game, ["bucko_bee"])["bucko_bee"]
    w.entries = [(title, ["begun", "done"])]
    assert not reader._look_at_pins(w.game, [quest])        # which of the two is it?
    assert reader.look(w.game, [quest]) and w.opened == 2
    assert reader.look(w.game, [quest]) and w.opened == 2 and reader.glance(w.game, [quest])
    assert [ask.done for ask in quest.objectives] == [False, True]


def test_while_walking_only_the_pinned_box_counts(make_game):
    title = "Bucko Bee: Tour"
    w = Pinned(make_game, [(title, [(words, 0) for words in TOUR])],
               [(title, ["red"] * 5)], log_config("bucko_bee"))
    game, reader, trip = trip_to(w, "blue flower", "bamboo", "pine tree")
    wait_till_due(game, trip)
    w.pins[0][1][0] = (TOUR[0], 0.7)
    assert trip.look_at_quests(walking=True) and w.opened == 0
    assert game.quests["bucko_bee"].objectives[0].part == pytest.approx(0.7, abs=0.02)
    assert wait_till_due(game, trip) <= 6
    bars = w.pins[0][1]
    w.pins[0] = (title, bars[:-1])                      # a bubble behind the last one
    assert trip.look_at_quests(walking=True) and wait_till_due(game, trip) <= 2
    w.pins[0] = (title, bars[1:])
    assert trip.look_at_quests(walking=True)
    assert not trip.look_at_quests(walking=True)        # it is really gone
    with pytest.raises(LeaveField, match=QUEST_REASON):
        trip.look_at_quests()
    assert game.quest_field == "bamboo" and w.opened == 0


@pytest.mark.parametrize("says,opened", [("Complete! Talk to Gifted Bucko Bee.", 0), ("Gizmo!", 1)])
def test_a_pinned_quest_that_says_its_done(make_game, says, opened):
    """andrew, Dec 26: "the pinned quest says its done but it isnt stopping"."""
    title, words = "Bucko Bee: Pine Trees", "Collect 1 Pollen from the Pine Tree Forest. 0/1"
    w = Pinned(make_game, [(title, [(words, 0.1)])], [(title, ["red"])], log_config("bucko_bee"))
    game, reader, trip = trip_to(w, "pine tree")
    wait_till_due(game, trip)
    trip.look_at_quests()
    before = w.opened
    w.pins, w.entries = [(title, [(says, 1.0)])], [(title, ["done"])]
    for _ in range(3):
        wait_till_due(game, trip)
        if not trip.look_at_quests(walking=True):
            break
    with pytest.raises(LeaveField, match=QUEST_REASON):
        trip.look_at_quests()
    assert game.quests["bucko_bee"].finished and w.opened - before == opened


@pytest.mark.parametrize("text,done", [
    ("Complete! Talk to Gifted Bucko Bee.", True), ("Return to Bucko Bee", True), ("Talk to Bucko Bee.", True),
    ("Complete 2 Ant Challenges. 1/2", False), ("Complete an Ant Challenge.", False), ("", False)])
def test_what_says_that_a_quest_is_complete(text, done):
    assert questdata.says_complete(text) == done


def test_a_part_that_leaves_the_box_ends_the_gathering_soon(make_game):
    """andrew, Dec 26: "the quest sub section dissapears when it gets completed unless
    it is the last one". Live we looked again only after up to two minutes."""
    w = Pinned(make_game, [("Bucko Bee: Tour", [(words, 0) for words in TOUR])], [],
               log_config("bucko_bee"))
    game, _, trip = trip_to(w, "blue flower", "bamboo", "pine tree")
    began = game.control.now()
    assert wait_till_due(game, trip) <= 6 and trip.look_at_quests(walking=True)
    trip.look_at_quests()                               # reading it changes nothing
    w.pins[0] = (w.pins[0][0], w.pins[0][1][1:])
    with pytest.raises(LeaveField, match=QUEST_REASON):
        while True:
            assert wait_till_due(game, trip) <= 6
            if not trip.look_at_quests(walking=True):
                trip.look_at_quests()
    assert game.quest_field == "bamboo" and w.opened == 0
    assert game.control.now() - began < 20


def test_pins_the_quest_it_works_on(make_game, monkeypatch):
    """andrew, Dec 26: "the macro should also pin quests that it is grinding"."""
    class Button(Log):
        pinned = False

        def paint(self, frame):
            super().paint(frame)
            if self.open:
                frame[188:203, 284:299] = (60, 200, 90) if self.pinned else questlog.UNPINNED

        def clicked(self, x, y):
            super().clicked(x, y)
            if self.open and 284 <= x < 299 and 188 <= y < 203:
                self.presses = getattr(self, "presses", 0) + 1
                self.pinned = self.takes

    # Our dots for words start further left than a real title's.
    monkeypatch.setattr(questlog, "words", lambda frame, box: frame[box.top:box.bottom, 9:304])
    for takes, presses in (True, 1), (False, 3):
        w = Button(make_game, [("Bucko Bee: Tour", ["red"] * 5)], log_config("bucko_bee"))
        w.takes, reader = takes, quests.QuestLogTask()
        for _ in range(6):
            reader.run(w.game)
        assert w.presses == presses and w.pinned == takes
    assert questlog.unpinned(real("new_end"), questlog.entries(real("new_end"))[0])
    # andrew's, Dec 26: Bucko Bee's is ticked, the next one isn't.
    ticked, not_yet = questlog.Entry(10, 40), questlog.Entry(160, 190)
    assert questlog.unpinned(real("pin"), ticked) is None
    assert questlog.unpinned(real("pin"), not_yet) == (questlog.BUTTON_AT, 175)


def test_a_quest_that_counts_tokens(make_game):
    """andrew's, Dec 26: "Collect 740 Blue Boost Tokens. 11/740" is Booster's first part."""
    asked = questdata.from_words("Collect 740 Blue Boost Tokens. 11/740")
    assert asked == replace(questdata.from_name("bucko_bee", "booster")[0], what="any")
    assert str(asked) == "blue boost tokens"
    assert questdata.from_words("Collect 500 Tokens from Planters. 412/500").tokens == ""
    assert questdata.from_name("riley_bee", "booster")[0].tokens == "red boost"
    assert questdata.from_name("riley_bee", "abilities")[0].tokens == "ability"
    log = Log(make_game, [("Bucko Bee: Booster", ["begun", "done"])], log_config("bucko_bee"))
    reader = quests.QuestLogTask()
    reader.run(log.game)
    assert log.game.quest_tokens == {"blue boost"}
    log.entries = [("Bucko Bee: Booster", ["done", "done"])]
    log.game.state.mark(quests.GATHERED)
    log.game.control.sleep(1)
    reader.run(log.game)
    assert not log.game.quest_tokens


@pytest.mark.parametrize("bag, waited, walks", [(5, 60, False), (60, 60, True), (5, 40 * 60, True)])
def test_resets_to_go_on_with_a_quest_elsewhere(make_game, bag, waited, walks):
    """Live, Dec 28: three walks home with an empty bag between Skirmish's rhino beetles.
    Now and then the balloon still gets its turn."""
    game = make_game()
    game.quests = {"tour": questdata.Quest("bucko_bee", "tour", [questdata.Objective("kill", "rhino beetle")])}
    trip = GatherTrip(game, FieldSlot(name="pine tree", gather_minutes=100))
    trip.first_pct = trip.backpack = bag
    game.last_balloon = game.control.now() - waited
    game.interrupt_check = lambda: True
    with pytest.raises(LeaveField, match="another task is due"):
        trip.check(force=True, frame=np.zeros((1529, 2560, 3), np.uint8))
    assert trip.walks_home is walks


def test_a_quests_pollen_goes_before_the_fields_time(make_game, monkeypatch):
    """Live, Dec 28: Scavenge went home at 36% and at 78%, both times with an empty bag."""
    from bssmacro.tasks import gather

    words = "Collect 725,000,000 Pollen from the Pine Tree Forest. 0/725,000,000"
    w = Pinned(make_game, [("Bucko Bee: Pine Trees", [(words, 0.36)])], [], log_config("bucko_bee"))
    game, _, trip = trip_to(w, "pine tree")
    bag = [20]
    monkeypatch.setattr(gather.vision, "backpack_percent", lambda *_: bag[0])
    game.cfg.gather.stuck_timeout = 10000
    trip.slot.gather_minutes = 10
    game.control.sleep(20 * 60)
    trip.check(force=True)
    bag[0] = 100
    with pytest.raises(LeaveField, match="backpack 100%"):
        trip.check(force=True)
    bag[0] = 20
    trip._full = 0
    game.control.sleep(11 * 60)
    with pytest.raises(LeaveField, match="time limit"):
        trip.check(force=True)


def test_a_wait_for_a_quests_bugs_keeps_the_fields_time(make_game):
    game = make_game()
    trip = GatherTrip(game, FieldSlot(name="pine tree", gather_minutes=10))
    trip.quests._quests = lambda: [questdata.Quest(
        "bucko_bee", "tango", [questdata.Objective("kill", "mantis")])]
    assert trip.quests._asks(trip.quests._quests()[0]) and not trip.quests.gathers()


def test_stays_for_tokens_with_a_full_bag(make_game):
    log = Log(make_game, [("Bucko Bee: Booster", ["begun", "done"])], log_config("bucko_bee"))
    log.game.cfg.gather.fields = [FieldSlot(name="pine tree")]
    game, _, trip = trip_to(log, "pine tree")
    trip.slot.gather_minutes = 10
    game.control.sleep(20 * 60)
    trip.check(force=True)
    game.control.sleep(11 * 60)
    with pytest.raises(LeaveField, match="time limit"):
        trip.check(force=True)
    trip = GatherTrip(game, FieldSlot(name="pine tree", gather_minutes=10))
    game.quest_tokens = frozenset()
    trip.quests._quests = lambda: []
    game.control.sleep(11 * 60)
    with pytest.raises(LeaveField, match="time limit"):
        trip.check(force=True)


@pytest.mark.parametrize("words, first, then, leaves", [
    ("Collect 740 Blue Boost Tokens. 0/740", 0.04, 0.001, True),    # live, Dec 27
    ("Collect 740 Blue Boost Tokens. 0/740", 0.04, 0.03, False),    # they still come
    ("Collect 740 Blue Boost Tokens. 0/740", 0.005, 0.005, False),  # slow from the start
    ("Catch 380 Blue Bloom Petals. 0/380", 0.04, 0.001, False)])    # those come from the blooms
def test_goes_home_once_a_quests_tokens_dry_up(make_game, monkeypatch, words, first, then, leaves):
    from bssmacro.tasks import gather

    name = "Petals" if "Petals" in words else "Booster"
    w = Pinned(make_game, [(f"Bucko Bee: {name}", [(words, 0)])], [], log_config("bucko_bee"))
    game, _, trip = trip_to(w, "pine tree")
    monkeypatch.setattr(gather.vision, "backpack_percent", lambda *_: 20)
    game.cfg.gather.stuck_timeout = 10000       # this bag never changes
    began, part, left = game.control.now(), 0.0, None
    while left is None and (gone := game.control.now() - began) < 20 * 60:
        w.pins = [(w.pins[0][0], [(words, part)])]
        part += (first if gone < 10 * 60 else then) / 12
        game.control.sleep(5.0)
        if trip.quests.due():
            trip.look_at_quests(walking=True)
        try:
            trip.check(force=True)
        except LeaveField as leave:
            left = leave.reason
    assert left == (gather.DRY_REASON if leaves else None)
    if leaves:
        assert 11 * 60 < gone < 13 * 60


def test_the_tokens_come_after_other_parts_of_the_quest(make_game):
    """Tango's blue pollen filled up in a minute, and its tokens began at 7% (live)."""
    asks = [("Collect 1 Blue Pollen. 0/1", 0.0), ("Collect 515 Blue Ability Tokens. 0/515", 0.0)]
    w = Pinned(make_game, [("Bucko Bee: Medley", asks)], [], log_config("bucko_bee"))
    game, _, trip = trip_to(w, "pine tree")
    game.control.sleep(300)
    now = game.control.now()
    ask = questdata.Objective("collect", "any", tokens="ability")
    ask.part = 0.07
    trip.quests._quests = lambda: [questdata.Quest("bucko_bee", "tango", [ask])]
    trip.quests.parts = [(now - 200, "", 0.1), (now - 150, "", 0.8), (now - 5, "ability", 0.07)]
    assert not trip.quests.dried_up()


def test_a_box_that_cant_be_read_doesnt_keep_opening_the_log(make_game):
    """andrew, Dec 26, 11:52 PM: "it's like spamming the button". A glance every 5 s,
    and the log opened after each that didn't do."""
    title = "Bucko Bee: Tour"
    w = Pinned(make_game, [(title, [(words, 0) for words in TOUR])],
               [(title, ["red"] * 5)], log_config("bucko_bee"))
    game, reader, trip = trip_to(w, "blue flower", "bamboo", "pine tree")
    w.pins = [(title, [("~ .,", 0.3), ("~~", 0.2)])]
    began, looks, opened = game.control.now(), 0, []
    while game.control.now() - began < 600:
        before = w.opened
        if trip.quests.due() and not trip.look_at_quests(walking=True):
            looks += 1
            trip.look_at_quests()
        if w.opened > before:
            opened.append(game.control.now() - began)
        game.control.sleep(1.0)
    assert 1 <= len(opened) <= 4 and np.diff(opened).min(initial=999) >= 115
    assert looks <= 30                                  # nor stand still all the time
    # As soon as the box can be read again, it goes by that.
    opened = w.opened
    w.pins = [(title, [(words, 0) for words in TOUR[1:]])]
    with pytest.raises(LeaveField, match=QUEST_REASON):
        while game.control.now() - began < 800:
            if trip.quests.due() and not trip.look_at_quests(walking=True):
                trip.look_at_quests()
            game.control.sleep(1.0)
    assert w.opened == opened


def test_three_petals_to_go_is_not_done(make_game):
    """andrew, Dec 26: "there's still like three more to gather". 377 of 380 looked full,
    in the box, which opened the log, and in the log, which sent us to Clover."""
    title = "Bucko Bee: Petals"
    asks = ["Catch 380 Blue Bloom Petals. 377/380", "Catch 20 Blue Bloom Petals in the Clover Field. 0/20",
            "Catch a Blue Bloom Petal in the Pineapple Patch. 0/1"]
    w = Pinned(make_game, [(title, list(zip(asks, (0.999, 0, 0))))], [(title, ["done", "red", "red"])],
               log_config("bucko_bee"), {(title, i): text for i, text in enumerate(asks)})
    game, _, trip = trip_to(w, "pine tree", "clover", "pineapple")
    quest = game.quests["bucko_bee"]
    assert not quest.objectives[0].done and not w.opened
    for _ in range(5):                                      # and no reading or log for it
        wait_till_due(game, trip)
        assert trip.look_at_quests(walking=True)
    # The log says the same.
    w.pins = []
    assert game.quest_log.look(game, [quest]) and w.opened == 1
    assert not quest.objectives[0].done and quest.objectives[0].part == pytest.approx(377 / 380)
    w.words[title, 0] = "Catch 380 Blue Bloom Petals. 380/380"
    game.control.sleep(1000)
    assert game.quest_log.look(game, [quest]) and quest.objectives[0].done


def test_the_last_part_nearly_done_goes_by_its_words(make_game):
    title, ask = "Bucko Bee: Pine Trees", "Collect 1,000 Pollen from the Pine Tree Forest. 998/1,000"
    w = Pinned(make_game, [(title, [(ask, 1.0)])], [], log_config("bucko_bee"))
    game, _, _ = trip_to(w, "pine tree")
    assert not game.quests["bucko_bee"].finished and w.opened == 0


@pytest.mark.parametrize("text, part, says", [
    ("Catch 380 Blue Bloom Petals. 377/380", 1.0, 377 / 380),
    ("Catch 380 Blue Bloom Petals. 380/380", 1.0, None),
    ("Catch 380 Blue Bloom Petals. 37/380", 1.0, None),         # misread
    ("Defeat 10 Ladybugs. 9/110", 1.0, None),
    ("Catch a Blue Bloom Petal in the Pineapple Patch. 0/1", 0.0, 0.0), ("", 1.0, None)])
def test_still_going_by_the_numbers(text, part, says):
    assert questdata.still_going(text, part) == (says if says is None else pytest.approx(says))


# ------------------------------------------------------------ one-time quests
@pytest.mark.parametrize("text,name", [
    ("Sunflower Start", "sunflower start"), ("Pollen Fetcher 5", "pollen fetcher"),
    ("Red + Blue = Gold", "red blue gold"), ("Can't Without Ants", "can t without ants"),
    ("Black Bear, Why?", "black bear why"), ("Bouncing Around Biornes", "bouncing around biomes"),
    ("Bamboo Boogie 2: Bamboo Boogaloo", "bamboo boogie bamboo boogaloo")])
def test_the_black_bears_story_is_known_by_its_titles(text, name):
    assert questdata.read_title(text) == ("black_bear", name)
    assert Quest(*questdata.read_title(text)).one_time


def test_no_quest_that_comes_back_is_taken_for_the_story():
    for giver, known in questdata.QUESTS.items():
        for name in known:
            title = f"{giver.replace('_', ' ')}: {name}"
            assert questdata.read_title(title) == (giver, name)
            assert not Quest(giver, name).one_time


def test_the_next_part_of_the_story_doesnt_wait_an_hour(make_game, clock, visits):
    log = Log(make_game, [("Sunflower Start", ["done"])], log_config("black_bear"),
              {("Sunflower Start", 0): "Collect 100 Pollen from the Sunflower Field."})
    with_route(log.game, "quest_black_bear")
    tasks = quests.QuestLogTask(), quests.QuestTask("black_bear")
    log.game.state.mark(tasks[1].key)                       # he was visited a moment ago
    clock.t += 60
    tasks[0].run(log.game)
    assert log.game.quests["black_bear"].finished and tasks[1].due(log.game)


OTHER = "Treat Trouble 2"
OTHER_WORDS = {(OTHER, 0): "Collect 5,000 Pollen from the Rose Field. 0/5,000",
               (OTHER, 1): "Collect 25 Soft Waxes. 0/25"}


def test_one_time_quests_of_others_come_after_the_usual_ones(make_game):
    bars = [(OTHER, ["red", "red"]), ("Polar Bear: Prickly Pears", ["red"])]
    log = Log(make_game, bars, log_config("polar_bear"), OTHER_WORDS)
    task = quests.QuestLogTask()
    task.run(log.game)
    assert list(log.game.quests) == ["polar_bear"]          # off unless switched on
    log.game.cfg.quests.one_time = True
    task = quests.QuestLogTask()
    task.run(log.game)
    first, second = quests.in_order(log.game, log.game.quests)
    assert first.giver == "polar_bear" and second.name == "treat trouble 2" and second.extra
    assert [(a.do, a.what) for a in second.objectives] == [("collect", "rose"), ("unknown", "")]
    routes(log.game, "hive_to_cactus", "hive_to_rose")
    quests.plan(log.game)
    assert log.game.quest_field == "cactus"
    first.objectives[0].done = True
    quests.plan(log.game)
    assert log.game.quest_field == "rose"
    second.objectives[0].done = True                        # the rest is up to the player
    quests.plan(log.game)
    assert log.game.quest_field is None


def test_only_one_time_quests(make_game, clock):
    log = Log(make_game, [(OTHER, ["red", "red"])], log_config(one_time=True), OTHER_WORDS)
    task = quests.QuestLogTask()
    assert task.enabled(log.game)
    task.run(log.game)
    log.entries.append(("Another One", ["red"]))
    log.words[("Another One", 0)] = "Defeat 3 Mantises. 0/3"
    for quest in log.game.quests.values():
        for ask in quest.objectives:
            ask.done = True
    task.run(log.game)
    assert len(log.game.quests) == 2


def test_says_once_who_a_done_quest_goes_to(make_game, monkeypatch):
    log = Log(make_game, [(OTHER, ["done", "done"])], log_config(one_time=True),
              {(OTHER, 1): "Collect 25 Soft Waxes. Complete! Talk to Mother Bear."})
    said = []
    monkeypatch.setattr(log.game, "notify", lambda *a, **k: said.append(a))
    task = quests.QuestLogTask()
    task.run(log.game)
    task.run(log.game)
    assert len(said) == 1 and "Mother Bear" in said[0][1]


def test_a_bug_our_bees_beat_on_the_way_isnt_gone_for_at_once(make_game, clock):
    """Live, Dec 31: a planter's spider counted, and minutes later we went for one in vain."""
    title, pollen = "Polar Bear: Spider Pot-Pie", "Collect 1 Pollen from the Mushroom Field. 0/1"
    w = Pinned(make_game, [(title, [(pollen, 0), ("Defeat 3 Spiders. 1/3", 0.33)])], [], log_config("polar_bear"))
    game, reader = routes(w.game, "hive_to_spider", "hive_to_mushroom"), quests.QuestLogTask()
    reader.run(game)
    assert game.state.last("mob:spider") == 0 and BugRunTask()._due(game) == ["spider"]
    first = game.state.clock()
    clock.t += 600
    w.pins[0][1][1] = ("Defeat 3 Spiders. 2/3", 0.67)
    reader.run(game)
    assert abs(game.state.last("mob:spider") - first) < 30 and not BugRunTask()._due(game)
    # One that we beat ourselves counts from then.
    beaten = game.state.clock()
    game.state.mark("mob:spider", beaten)
    w.pins[0][1][1] = ("Defeat 3 Spiders. 3/3", 0.99)
    clock.t += 60
    reader.run(game)
    assert game.state.last("mob:spider") == beaten


def test_the_balloon_is_cut_short_for_a_quests_bug(make_game):
    game = make_game(log_config("polar_bear"))
    routes(game, "hive_to_spider")
    spider = questdata.Objective("kill", "spider")
    game.quests = {"polar_bear": questdata.Quest("polar_bear", "spider pot-pie", [spider])}
    quests.plan(game)
    assert quests.waits_for_us(game)
    for timer in "mob:spider", "mob:spider in spider":
        game.state.mark(timer)
    assert not quests.waits_for_us(game)
    spider.done = True
    assert quests.waits_for_us(game)            # to hand it in
