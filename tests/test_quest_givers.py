"""Every quest of the Brown and Black Bear, Riley Bee and Honey Bee, played from the pinned box,
against what went wrong live with Polar Bear's and Bucko Bee's (Dec 25 to 31): parts that were
missed, staying in a finished field, walks that missed, and quests that weren't handed in.

None of these four was ever played live. Their words are those of andrew's quest log (Dec 25:
Black Bear's Just Blue, Brown Bear's Red-Stump-Mush and Riley Bee's Petals) and, for the rest,
made the same way from what two wikis say they ask (Dec 31).
"""

import numpy as np
import pytest

from bssmacro import questdata
from bssmacro.config import FieldSlot
from bssmacro.core import pinned
from bssmacro.scheduler import Scheduler
from bssmacro.tasks import quests
from bssmacro.tasks.gather import GatherTrip, LeaveField

from .test_quests import Pinned, log_config, routes, visits, wait_till_due  # noqa: F401

PLACE = {"pine tree": "Pine Tree Forest", "pumpkin": "Pumpkin Patch", "pineapple": "Pineapple Patch",
         "pepper": "Pepper Patch"}


def of(field, what="Pollen"):
    return f"Collect 75,000,000 {what} from the {PLACE.get(field, field.title() + ' Field')}. 0/75,000,000"


def pollen(colour=""):
    return " ".join(f"Collect 250,000,000 {colour} Pollen. 0/250,000,000".split())


def tokens(what):
    return f"Collect 500 {what} Tokens. 0/500"


def petals(where=""):
    return f"Catch 15 Red Bloom Petals{where}. 0/15"


LADYBUGS, SCORPIONS = "Defeat 10 Ladybugs. 0/10", "Defeat 5 Scorpions. 0/5"
FIRE_ANTS, FEED = "Defeat 5 Fire Ants. 0/5", "Feed 25 Strawberries to your bees. 0/25"
RED, WHITE, BLUE = (pollen(colour) for colour in ("Red", "White", "Blue"))
ASKS = {
    "Black Bear: Just White": [WHITE], "Black Bear: Just Red": [RED], "Black Bear: Just Blue": [BLUE],
    "Black Bear: A Bit Of Both": [RED, BLUE], "Black Bear: Any Pollen": [pollen()],
    "Black Bear: The Whole Lot": [RED, BLUE, WHITE],
    "Black Bear: Between The Bamboo": [BLUE, of("bamboo")],
    "Black Bear: Play In The Pumpkins": [WHITE, of("pumpkin")],
    "Black Bear: Plundering Pineapples": [pollen(), of("pineapple")],
    "Black Bear: Stroll In The Strawberries": [RED, of("strawberry")],
    "Black Bear: Mid-Level Mission": [of("spider"), of("strawberry"), of("bamboo")],
    "Black Bear: Blue Flower Bliss": [of("blue flower")],
    "Black Bear: Delve Into Dandelions": [of("dandelion")],
    "Black Bear: Fun In The Sunflowers": [of("sunflower")],
    "Black Bear: Mission For Mushrooms": [of("mushroom")],
    "Black Bear: Leisurely Lowlands": [of("sunflower"), of("mushroom"), of("dandelion"), of("blue flower")],
    "Black Bear: Triple Treck": [of("mountain top"), of("pepper"), of("coconut")],
    "Black Bear: Pepper Patrol": [of("pepper")],
    "Brown Bear: Solo-Coco": [of("coconut")], "Brown Bear: Dand-Bamb": [of("dandelion"), of("bamboo")],
    "Brown Bear: White-Cact": [WHITE, of("cactus")],
    "Brown Bear: Red-Stump-Mush": [RED, of("stump"), of("mushroom")],
    "Brown Bear: Blue-Mount-Bluf": [BLUE, of("mountain top"), of("blue flower")],
    "Brown Bear: Sun-Rose-Spide-Pump": [of("sunflower"), of("rose"), of("spider"), of("pumpkin")],
    "Riley Bee: Abilities": [tokens("Red Ability")],
    "Riley Bee: Booster": [tokens("Red Boost"), "Use the Red Field Booster. 0/1"],
    "Riley Bee: Clean-Up": [of(f, "Goo") for f in ("mushroom", "strawberry", "rose")],
    "Riley Bee: Extraction": [of(f, "Red Pollen") for f in ("clover", "cactus", "pumpkin")],
    "Riley Bee: Goo": ["Collect 2,500,000 Goo from Red Flowers. 0/2,500,000"],
    "Riley Bee: Medley": [tokens("Red Ability"), of("strawberry", "Goo"), of("rose")],
    "Riley Bee: Mushrooms": [of("mushroom")],
    "Riley Bee: Petals": [petals(), petals(" in the Clover Field"), petals(" in the Spider Field")],
    "Riley Bee: Picnic": [of("mushroom"), tokens("Strawberry"), FEED, FIRE_ANTS],
    "Riley Bee: Pollen": [RED], "Riley Bee: Rampage": [tokens("Rage"), LADYBUGS, FIRE_ANTS],
    "Riley Bee: Roses": [of("rose")], "Riley Bee: Scavenge": [RED, tokens("Red Ability"), tokens("Strawberry")],
    "Riley Bee: Skirmish": [of("mushroom"), LADYBUGS], "Riley Bee: Strawberries": [of("strawberry")],
    "Riley Bee: Tango": [RED, tokens("Red Ability"), SCORPIONS],
    "Riley Bee: Tour": [of("mushroom"), of("strawberry"), of("rose"), LADYBUGS, SCORPIONS],
    "Honey Bee: Honey Hunt": [tokens("Honey")], "Honey Bee's Honey Hunt": [tokens("Honey")],
}
FIELDS = [f"hive_to_{field}" for field in questdata.constants.FIELDS]


class Box(Pinned):
    """The pinned box with more than one quest in it, each with its own words."""

    def __init__(self, make_game, monkeypatch, pins, *a, **k):
        self.looked_at, words = 0, quests.pinned.words

        def remember(frame, pin):
            self.looked_at = [found.top for found in quests.pinned.find(frame)].index(pin.top)
            return words(frame, pin)
        monkeypatch.setattr(quests.pinned, "words", remember)
        super().__init__(make_game, pins, *a, **k)

    def read(self, image, **_):
        if image.shape[1] != quests.pinned.ACROSS.stop - quests.pinned.ACROSS.start:
            return super().read(image)
        title, bars = self.pins[self.looked_at]
        return "\n".join([title, *(words for words, _ in bars)])


def pin(title, *left):
    """Its box with these parts still to do, or all done."""
    who = title.split(":")[0].removesuffix("'s Honey Hunt")
    return title, [(words, 0.0) for words in left] or [(f"Complete! Talk to {who}.", 1.0)]


def giver(title):
    return questdata.read_title(title)[0]


def known(title):
    return questdata.read_title(title)


@pytest.mark.parametrize("title", ASKS)
def test_every_quest_is_played_from_the_pinned_box(make_game, monkeypatch, title):
    """Read right after getting it, its parts done one by one: never a look in the log, and
    what's left is always what the box still shows."""
    who, asks = giver(title), ASKS[title]
    w = Box(make_game, monkeypatch, [pin(title, *asks)], [(title, ["red"] * len(asks))], log_config(who))
    game, reader = routes(w.game, *FIELDS), quests.QuestLogTask()
    for done in range(len(asks) + 1):
        w.pins = [pin(title, *asks[done:])]
        game.control.sleep(400)
        reader.run(game)
        quest = game.quests[who]
        assert w.opened == 0
        left = [(ask.do, ask.what, ask.tokens) for ask in quest.objectives if not ask.done]
        if asks[done:] and asks[0] != petals():
            said = [questdata.from_words(words) for words in asks[done:]]
            assert sorted(left) == sorted((ask.do, ask.what, ask.tokens) for ask in said)
        assert quest.finished == (not asks[done:]) and len(left) == len(asks[done:])
    assert not any(ask.do == "unknown" for ask in quest.objectives)


def play(make_game, monkeypatch, *pins, on=(), **settings):
    """These quests pinned, and read once. The log has nobody's, so opening it finds nothing."""
    givers = [giver(title) for title, _ in pins]
    w = Box(make_game, monkeypatch, list(pins), [("Sun Bear: x", ["red"])],
            log_config(*givers, *on, **{"read_minutes": 1e6, **settings}))
    game = routes(w.game, *FIELDS, *(f"quest_{who}" for who in [*givers, *on]))
    reader = quests.QuestLogTask()
    reader.run(game)
    return w, game, reader


def stay(game, field, seconds):
    """Gather there as the macro does. How long until it left, or None if it didn't."""
    trip = GatherTrip(game, FieldSlot(name=field))
    trip.first_pct = trip.backpack = 50
    began = game.control.now()
    try:
        while game.control.now() - began < seconds:
            if trip.quests.due() and not trip.look_at_quests(walking=True):
                trip.look_at_quests()
            game.control.sleep(1.0)
    except LeaveField:
        return game.control.now() - began
    return None


# ------------------------------------------------ parts missed, and staying in a finished field
@pytest.mark.parametrize("title", [title for title, asks in ASKS.items() if len(asks) > 1])
def test_a_part_that_was_hidden_at_first_still_gets_done(make_game, monkeypatch, title):
    """andrew, Dec 31: of Polar Bear's new quest only the first part was seen, and it stayed
    in that field when it was done."""
    asks = ASKS[title]
    w, game, reader = play(make_game, monkeypatch, pin(title, asks[0]))
    w.pins = [pin(title, *asks[1:])]
    if game.quest_field:
        assert stay(game, game.quest_field, 120) is not None or game.quest_field
    for _ in range(2):
        game.control.sleep(400)
        reader.run(game)
    left = [ask for ask in game.quests[giver(title)].objectives if not ask.done]
    assert len(left) == len(asks) - 1 and w.opened == 0


@pytest.mark.parametrize("name", ["Brown Bear: Rcd-Stnmp-Mvsh", "Brown Bear: Red-5tu", "Brown Bear: ~"])
def test_a_brown_bears_title_read_wrong(make_game, monkeypatch, name):
    """He makes his names up, so no list mends a wrong letter. The words of the bars tell then,
    also when the title reads otherwise the next time."""
    asks = ASKS["Brown Bear: Red-Stump-Mush"]
    w, game, _ = play(make_game, monkeypatch, (name, [(words, 0) for words in asks]))
    assert {ask.what for ask in game.quests["brown_bear"].left("collect")} == {"red", "stump", "mushroom"}
    first = game.quest_field
    assert first in ("stump", "mushroom")
    w.pins = [pin("Brown Bear: Red-Stump-Mush", *(words for words in asks if first.title() not in words))]
    assert stay(game, first, 60) < 20 and game.quest_field in ("stump", "mushroom") and w.opened == 0


def test_the_story_quests_second_part_is_seen_later(make_game, monkeypatch):
    """Only its bars tell what one of the Black Bear's one-time quests asks."""
    title = "Azure Adventure"
    w, game, _ = play(make_game, monkeypatch, (title, [(of("bamboo"), 0)]))
    assert game.quest_field == "bamboo"
    w.pins = [(title, [(of("pine tree"), 0)])]          # as many bars, and just as empty
    assert stay(game, "bamboo", 60) < 35 and game.quest_field == "pine tree"
    assert [ask.done for ask in game.quests["black_bear"].objectives] == [True, False]


def test_what_the_bars_say_goes_before_our_list(make_game, monkeypatch):
    """If Natro's list is right after all, Rampage asks for mobs."""
    asks = ["Defeat 30 Mobs. 0/30", LADYBUGS, FIRE_ANTS]
    w, game, _ = play(make_game, monkeypatch, pin("Riley Bee: Rampage", *asks))
    assert [(ask.do, ask.what) for ask in game.quests["riley_bee"].objectives] == \
        [("kill", "all"), ("kill", "ladybug"), ("ants", "")]
    assert game.quest_timers == {"mob:ladybug", "mob:rhino beetle"} and w.opened == 0


@pytest.mark.parametrize("words", ["Collect 75,000,000 Pollen from the Strwberry Field. 0/75,000,000",
                                   "Collect 75,000,000 Pollen from the ~~. 0/75,000,000"])
def test_a_fields_name_read_wrong_isnt_any_field(words):
    assert questdata.from_words(words).what in ("strawberry", "")
    assert questdata.from_words("Collect 2 Goo from Blue Flwers. 0/2").what == "blue"


def test_words_read_wrong_dont_change_what_a_quest_asks(make_game, monkeypatch):
    title = "Black Bear: Delve Into Dandelions"
    w, game, _ = play(make_game, monkeypatch, (title, [("Collect 2 Pollen frorn the Dndeion Feld. 0/2", 0)]))
    assert w.opened and "black_bear" not in game.quests     # the log would tell, if it had it


def test_rage_tokens_are_wanted_for_rampage(make_game, monkeypatch):
    _, game, _ = play(make_game, monkeypatch, pin("Riley Bee: Rampage", *ASKS["Riley Bee: Rampage"]))
    assert game.quest_tokens == {"rage"} and "mob:rhino beetle" not in game.quest_timers


def test_the_second_quest_in_a_field_is_done_first(make_game, monkeypatch):
    """Its last bar stays and only says so, and we only watched the first quest's."""
    first, second = "Black Bear: Just Red", "Riley Bee: Mushrooms"
    w, game, _ = play(make_game, monkeypatch, pin(first, RED), pin(second, of("mushroom")))
    game.cfg.gather.fields = [FieldSlot(name="mushroom")]       # so the first has no better one
    w.pins[1] = pin(second)
    assert stay(game, "mushroom", 30) is None and w.opened == 0
    assert game.quests["riley_bee"].finished and not game.quests["black_bear"].finished
    assert quests.QuestTask("riley_bee").due(game) and quests.QuestTask("riley_bee").interrupts(game)


def test_a_full_bar_of_the_second_quest_isnt_read_all_the_time(make_game, monkeypatch):
    first, second = "Black Bear: Just Red", "Riley Bee: Mushrooms"
    w, game, reader = play(make_game, monkeypatch, pin(first, RED), pin(second, of("mushroom")))
    w.pins[1] = (second, [("Gizmo!", 1.0)])
    reading, seen = quests.LogReader._read_pin, []
    monkeypatch.setattr(quests.LogReader, "_read_pin", lambda *a: seen.append(1) or reading(*a))
    stay(game, "mushroom", 100)
    assert 2 <= len(seen) <= 8                  # both boxes, and again a minute later


def test_quests_of_all_givers_at_once():
    """Six boxes under each other, on andrew's screen further down than we used to look.
    Something like one far below them all isn't one."""
    frame = np.zeros((1529, 2560, 3), np.uint8)
    frame[:] = 112, 143, 142

    def paint(y, high, colour):
        what, through = colour
        frame[y:y + high, 6:256] = np.array(what) + through * frame[y:y + high, 6:256]
        return y + high + 3
    y, boxes = 180, [6, 4, 5, 5, 4, 1]
    for bars in boxes:
        y = paint(y, 20, pinned.PALE)
        for i in range(bars):
            y = paint(y, 20 if i % 2 else 33, pinned.RED)
        y += 17
    assert y > 1000
    assert [len(pin.bars) for pin in pinned.find(frame)] == boxes
    paint(paint(y + 90, 20, pinned.PALE), 33, pinned.RED)
    assert [len(pin.bars) for pin in pinned.find(frame)] == boxes


# ------------------------------------------------ bugs
@pytest.mark.parametrize("title", ["Riley Bee: Skirmish", "Riley Bee: Tour", "Riley Bee: Tango",
                                   "Riley Bee: Rampage"])
def test_a_bug_that_wasnt_there_isnt_counted_as_beaten(make_game, monkeypatch, title):
    """andrew, Dec 31: Polar Bear's spider wasn't fought for an hour after one empty look."""
    from bssmacro.tasks.bugs import BugRunTask

    bugs = [words for words in ASKS[title] if words in (LADYBUGS, SCORPIONS)]
    w, game, _ = play(make_game, monkeypatch, pin(title, *bugs))
    run, seen = BugRunTask(), []
    monkeypatch.setattr(BugRunTask, "visit", lambda self, game, spot, *_: seen.append(spot.field) or "absent")
    monkeypatch.setattr(game, "reset_character", lambda *_, **__: None)
    monkeypatch.setattr(game, "_save_debug_frame", lambda *_: None)
    assert run.due(game)
    run.run(game)
    first, was = set(seen), len(seen)
    assert not run.due(game)
    game.control.sleep(BugRunTask.MISSED_AGAIN + 1)
    for timer in list(game.state.timers):
        game.state.timers[timer] -= BugRunTask.MISSED_AGAIN + 1
    assert run.due(game)
    run.run(game)
    assert set(seen[was:]) == first and not game.quests["riley_bee"].finished


# ------------------------------------------------ missed walks, and handing in
@pytest.fixture
def box(monkeypatch):
    """The red box of something else, where the walk to a giver ended."""
    from bssmacro.tasks import stops
    monkeypatch.setattr(stops, "wait_for_prompt", lambda *_, **__: False)
    monkeypatch.setattr(stops.menus, "prompt_note", lambda *_: "cooldown")
    monkeypatch.setattr(stops.menus, "read_prompt", lambda *_: "Use the Red Booster (12:34)")


@pytest.mark.parametrize("title", ["Black Bear: Just Red", "Brown Bear: Solo-Coco", "Riley Bee: Pollen",
                                   "Honey Bee: Honey Hunt"])
def test_a_missed_walk_isnt_a_cooldown(make_game, clock, monkeypatch, box, title):
    """Live, Dec 31: 4 of 7 visits to Polar Bear ended so, with his quest done."""
    who = giver(title)
    _, game, _ = play(make_game, monkeypatch, pin(title))
    walks = []
    monkeypatch.setattr(type(game), "travel", lambda self, route, **_: walks.append(route) or True)
    monkeypatch.setattr(type(game), "note_the_way", lambda *_: None)
    task = quests.QuestTask(who)
    assert task.due(game) and quests.waits_for_us(game)
    task.run(game)
    assert walks == [f"quest_{who}"] * 2 and task.failed == 1 and task.due(game) and task.interrupts(game)
    for _ in range(3):
        task.run(game)
        clock.t += 1
        assert not task.due(game) and not quests.waits_for_us(game)     # gather a little
        clock.t += quests.MISSED_OFTEN
        assert task.due(game) and quests.waits_for_us(game)


def test_the_bears_hour_runs_from_when_we_got_the_quest(make_game, clock, visits, monkeypatch):
    """The wiki: "After initiating a quest, a new one will be available in 1 hour". Done before
    that, nothing waits for him and nobody leaves a field for him, again and again."""
    title, other = "Brown Bear: Solo-Coco", "Riley Bee: Abilities"
    w, game, reader = play(make_game, monkeypatch, pin(other, tokens("Red Ability")), on=["brown_bear"])
    game.cfg.gather.fields = [FieldSlot(name="sunflower")]
    brown = quests.QuestTask("brown_bear")
    clock.t += 1
    assert brown.due(game)
    brown.run(game)
    w.pins.append(pin(title, of("coconut")))
    clock.t += 1
    reader.run(game)
    assert game.quest_field == "coconut"
    clock.t += 600
    w.pins[1] = pin(title)
    reader.run(game)
    assert game.quests["brown_bear"].finished and not brown.due(game) and not quests.waits_for_us(game)
    watch = quests.QuestWatch(game, "sunflower")            # for Riley Bee's, as long as it likes
    assert watch.helps and watch.look() is False
    clock.t += 3600 - 600
    assert brown.due(game) and brown.interrupts(game) and quests.waits_for_us(game)
    assert watch.look() is True


@pytest.mark.parametrize("title,following", [
    ("Black Bear: Just Red", "Black Bear: Pepper Patrol"), ("Brown Bear: Solo-Coco", "Brown Bear: White-Cact"),
    ("Riley Bee: Pollen", "Riley Bee: Petals"), ("Honey Bee: Honey Hunt", "Honey Bee: Honey Hunt")])
@pytest.mark.parametrize("taken_at", [2, 3, 5])
def test_hands_in_and_comes_back_with_the_next(make_game, clock, visits, monkeypatch, title, following,
                                               taken_at):
    """Live, Dec 29: Bucko Bee's was handed in, but the next not taken. The two bears had us
    gather for an hour without one then."""
    who = giver(title)
    w, game, reader = play(make_game, monkeypatch, pin(title))
    talks = []

    def talk(*_):
        talks.append(1)
        w.pins = [pin(following, *ASKS[following])] if len(talks) >= taken_at else []
    monkeypatch.setattr(quests, "press_e", talk)
    plan = Scheduler(game, [reader, quests.QuestTask(who)])
    for _ in range(6):
        clock.t += 1
        plan.step()
    quest = game.quests[who]
    assert len(talks) <= max(taken_at, 5) + 1 and reader.finished[who] == 1
    assert (quest.giver, quest.name) == known(following) and not quest.finished


def test_a_bear_who_says_later_isnt_asked_again_right_away(make_game, clock, visits, monkeypatch):
    """Handed in before his hour was up, which we can't know of a quest we had at the start."""
    w, game, reader = play(make_game, monkeypatch, pin("Black Bear: Just Red"))
    monkeypatch.setattr(quests, "press_e", lambda *_: w.pins.clear())
    monkeypatch.setattr(quests.QuestTask, "_words", staticmethod(
        lambda *_: "I can give you 1 quest an hour! Check back with me later."))
    black = quests.QuestTask("black_bear")
    clock.t += 1
    black.run(game)
    clock.t += 1
    reader.run(game)
    assert reader.finished["black_bear"] == 1 and "black_bear" not in game.quests
    clock.t += quests.MISSED_AGAIN
    assert not black.due(game)
    clock.t += quests.NOTHING_NEW
    assert black.due(game)


def test_a_giver_without_a_quest_doesnt_have_the_log_read_each_time(make_game, clock, monkeypatch):
    """The two bears have none for most of an hour. Then all of the log was read after every
    trip for anyone else's (30 to 60 s each, live Dec 26)."""
    w, game, reader = play(make_game, monkeypatch, pin("Riley Bee: Roses", of("rose")),
                           on=["black_bear", "brown_bear"])
    game.control.sleep(5)
    reader.run(game)
    opened = w.opened
    for _ in range(5):
        game.control.sleep(60)
        clock.t += 60
        reader.run(game)
        assert game.quest_field == "rose"
    assert w.opened == opened
    w.pins.append(pin("Black Bear: Pepper Patrol", of("pepper")))       # andrew got one by hand
    reader.run(game)
    assert w.opened == opened and "black_bear" in game.quests
    game.control.sleep(quests.READ_ALL)
    reader.run(game)
    assert w.opened == opened + 1       # the Brown Bear's may be in the log


def test_an_event_quest_is_handed_in_within_the_hour(make_game, clock, monkeypatch):
    _, game, _ = play(make_game, monkeypatch, pin("Black Bear: Just Red", RED))
    game.state.mark(quests.got("black_bear"))
    black = quests.QuestTask("black_bear")
    game.quests["black_bear: feast"] = questdata.Quest("black_bear", "feast", [], extra=True)
    assert black.due(game) and quests.waits_for_us(game)
