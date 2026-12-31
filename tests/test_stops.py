"""Doing the job at every stop that isn't a field, against pretend windows."""

import random
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from bssmacro import beesmas, constants, menus
from bssmacro.config import BlenderSlot, Config, ShrineSlot
from bssmacro.core import bag, pictures
from bssmacro.core.routes import BUILTIN_ROUTE_DIR, Route
from bssmacro.scheduler import Scheduler
from bssmacro.tasks import collect, machines, stops
from bssmacro.tasks.memory import BACK, GOLD, INSIDE, WIDE, Board, MemoryMatchTask
from bssmacro.tasks.quests import QuestTask

from .window import H, W, Stop

def with_route(game, name):
    """A way there that takes no time, so the test is about what happens there."""
    Route(name=name, steps=[{"wait": 0.1}]).save(game.routes.directory)
    game.routes.reload()
    return game


def steps_walked(game):
    return sum(1 for e in game.inp.events if e[0] == "key" and e[1] in "wasd" and e[2])


# ----------------------------------------------------------------- arriving
@pytest.mark.parametrize("ready,note,found", [
    (True, None, "ready"), (False, "cooldown", "cooldown"),
    (False, "full", "full"), (False, "none", "none")])
def test_knows_what_a_stop_offers(make_game, ready, note, found):
    game = with_route(Stop(make_game, ready=ready, note=note).game, "x")
    assert stops.arrive(game, "x", "x") == found


def test_goes_again_when_there_is_no_e(make_game):
    stop = Stop(make_game, ready=False)
    game = with_route(stop.game, "x")
    trips, travel = [], game.travel

    def second_time_right(name, **k):
        trips.append(name)
        stop.ready = len(trips) == 2
        return travel(name, **k)

    game.travel = second_time_right
    game.read_text = lambda image, **k: ""
    assert stops.arrive(game, "x", "x") == "ready" and len(trips) == 2


def test_a_missed_stop_is_said_and_presses_nothing(make_game):
    stop = Stop(make_game, ready=False)
    game = with_route(stop.game, "dispenser_wealth clock")
    game.read_text = lambda image, **k: ""
    task = collect.DispenserTask("wealth clock")
    task.run(game)
    assert game.stats.counters["missed stops"] == 1
    assert "dispenser wealth clock" not in game.stats.counters
    assert "e" not in game.inp.pressed_keys()


def test_a_quest_giver_has_no_cooldown(make_game, monkeypatch, caplog):
    """Live, Dec 31: a red box at the end of the walk to Polar Bear passed for his cooldown."""
    game, trips = with_route(make_game(), "x"), []
    monkeypatch.setattr(game, "travel", lambda *_, **__: trips.append(1) or True)
    monkeypatch.setattr(stops, "wait_for_prompt", lambda *_: len(trips) > 1)
    monkeypatch.setattr(stops.menus, "prompt_refuses", lambda *_: True)
    monkeypatch.setattr(stops.menus, "read_prompt", lambda *_: "Beesmas Feast (59:59)")
    caplog.set_level("INFO")
    assert stops.arrive(game, "x", "polar bear", always_open=True) == "ready" and len(trips) == 2
    assert "Beesmas Feast" in caplog.text           # so that the log tells where we were
    trips.clear()
    assert stops.arrive(game, "x", "x") == "cooldown" and len(trips) == 1


def test_a_cooldown_told_only_in_words(make_game):
    game = with_route(Stop(make_game, ready=False).game, "x")
    game.read_text = lambda image, **k: "Wealth Clock\n(Cooldown: 12:31)"
    assert stops.arrive(game, "x", "x") == "cooldown"


@pytest.mark.parametrize("told,wait", [("Use the Wealth Clock (12:31)", 751 + 5),
                                       ("Cooldown", 3600)])
def test_comes_back_when_the_cooldown_told_is_over(make_game, clock, told, wait):
    """Not a whole cooldown later: someone may have used it by hand."""
    game = with_route(Stop(make_game, ready=False).game, "dispenser_wealth clock")
    game.read_text = lambda image, **k: told
    task = collect.DispenserTask("wealth clock")
    task.run(game)
    assert game.state.remaining(task.key, task.cooldown(game)) == pytest.approx(wait, abs=60)
    clock.t += wait - 120
    assert not task.due(game)
    clock.t += 121
    assert task.due(game)


@pytest.mark.parametrize("task,route,words", [
    (collect.AntPassTask("ant pass dispenser"), "dispenser_ant pass dispenser",
     "You Already Have 10 or More Ant Passes"),
    (collect.ExtraTask("robo pass"), "collect_robo pass", "You Already Have 10 or More Robo Passes")])
def test_ten_passes_arent_a_cooldown(make_game, monkeypatch, caplog, task, route, words):
    """The box is as red as on cooldown (live, Dec 25), so its words decide."""
    monkeypatch.setattr(menus, "prompt_refuses", lambda frame: True)
    game = with_route(Stop(make_game, ready=False).game, route)
    game.read_text = lambda image, **k: words
    with caplog.at_level("INFO"):
        task.run(game)
    assert "nothing to do there: full" in caplog.text
    assert game.state.remaining(task.key, task.cooldown(game)) == pytest.approx(8 * 3600, abs=60)


def test_presses_e_again_when_the_game_missed_it(make_game):
    class Deaf(Stop):
        def used(self):
            self.ready = self.uses < 3

    stop = Deaf(make_game)
    assert stops.take(stop.game, "x") and stop.uses == 3


def test_every_stop_that_can_be_switched_on_has_a_way_there(make_game):
    cfg = Config()
    c = cfg.collect
    for group in (c.dispensers, c.field_boosters, c.extras, c.memory_match, c.beesmas):
        for name in group:
            group[name] = True
    c.blender, c.wind_shrine = [BlenderSlot("oil")], [ShrineSlot("oil")]
    c.sticker_printer, c.sticker_stack, c.beesmas_time = "basic", "both", "on"
    game = make_game(cfg, builtin_routes=True)
    tasks = [t for t in Scheduler(game).tasks if isinstance(t, stops.TimedRouteTask)]
    assert len(tasks) >= 9 + 3 + 2 + 4 + 10 + 4
    assert [t.name for t in tasks if not t.enabled(game)] == []
    assert len({t.key for t in tasks}) == len(tasks)


def test_nothing_that_spends_is_on_by_default(make_game):
    game = make_game(Config(), builtin_routes=True)
    on = {t.kind for t in Scheduler(game).tasks
          if isinstance(t, stops.TimedRouteTask) and t.enabled(game)}
    assert on <= {"dispenser", "booster"}
    assert not game.cfg.collect.dispensers["glue dispenser"]     # takes a gumdrop


# --------------------------------------------------------------- dispensers
class Lair(Stop):
    """The glue dispenser: its E shows once a gumdrop was dropped and we walked in."""

    def __init__(self, make_game, gumdrops=1):
        self.gumdrops, self.dropped, self.open = gumdrops, False, False
        super().__init__(make_game, ready=False)

    def paint(self, frame):
        super().paint(frame)
        if self.open:
            pictures.draw(frame, "itemmenu", 10, 108)
            for i in range(5):
                y = menus.BAG_TOP + 90 * i
                frame[y:y + 32, 96:306] = bag.HEAD
            if self.gumdrops:
                pictures.draw(frame, "bag_Gumdrops", 98, menus.BAG_TOP + 92)

    def clicked(self, x, y):
        if y < 200 and abs(x - menus.TABS["itemmenu"]) < 25:
            self.open = not self.open

    def dragged(self, start, end):
        self.gumdrops -= 1
        self.dropped = True

    def pressed(self, key):
        super().pressed(key)
        if key == "w" and self.dropped and not self.uses:
            self.ready = True


def test_glue_takes_a_gumdrop_and_walks_in(make_game):
    lair = Lair(make_game)
    game = with_route(lair.game, "dispenser_glue dispenser")
    collect.GlueTask("glue dispenser").run(game)
    assert lair.uses == 1 and lair.gumdrops == 0 and not lair.open
    assert game.stats.counters["dispenser glue dispenser"] == 1


def test_no_gumdrop_no_glue(make_game):
    lair = Lair(make_game, gumdrops=0)
    game = with_route(lair.game, "dispenser_glue dispenser")
    collect.GlueTask("glue dispenser").run(game)
    assert lair.uses == 0 and not lair.open
    assert game.stats.counters["dispenser glue dispenser (failed)"] == 1


def test_ten_ant_passes_can_wait(make_game, clock):
    game = with_route(Stop(make_game, ready=False, note="full").game,
                      "dispenser_ant pass dispenser")
    task = collect.AntPassTask("ant pass dispenser")
    task.run(game)
    clock.t += 7 * 3600
    assert not task.due(game)
    clock.t += 3601
    assert task.due(game)


def test_ant_challenge_after_the_pass(make_game, monkeypatch):
    class Ants(Stop):
        def pressed(self, key):
            super().pressed(key)
            if key == "d" and self.uses == 1:
                self.ready = True           # the challenge's own E, further on

    cfg = Config()
    cfg.collect.ant_challenge = True
    ants = Ants(make_game, cfg)
    game = with_route(ants.game, "dispenser_ant pass dispenser")
    began = game.control.now()
    looked = []

    def amulet(frame):
        """It shows in one look at first, and then only later on."""
        at = game.control.now() - began
        if ants.uses < 2:
            return None
        looked.append(at)
        return (1, 1) if at > 90 or at > 60 and not any(60 < t for t in looked[:-1]) else None
    monkeypatch.setattr(collect.vision, "amulet_keep_old", amulet)
    collect.AntPassTask("ant pass dispenser").run(game)
    assert ants.uses == 2 and game.stats.counters["ant challenges"] == 1
    assert looked[-1] > 90          # live, Dec 28: it left at the first, with the window open
    assert not game.inp.mouse_held and not game.inp.held


@pytest.mark.parametrize("buying", [True, False])
def test_buys_a_pass_for_a_quest_only_if_switched_on(make_game, buying):
    class Ants(Stop):
        """The dispenser on cooldown and the challenge without a pass; six tiles left and
        ten back the shop, where E gets one."""
        def pressed(self, key):
            if key == "e" and self.ready:
                self.sold = True
            super().pressed(key)
            if key == "a":
                self.ready = not getattr(self, "sold", False)
            elif key == "w" and getattr(self, "sold", False):
                self.ready = True

    cfg = Config()
    cfg.quests.use_ant_passes, cfg.quests.buy_ant_passes = True, buying
    ants = Ants(make_game, cfg, ready=False, note="none")
    game = ants.game
    game.quest_timers = {"quest ants"}
    task = collect.AntPassTask("ant pass dispenser")
    walked, walk = [], game.walk_steps
    game.walk_steps = lambda steps: (walked.extend(steps), walk(steps))
    if buying:
        assert task.buy(game) and game.stats.counters["ant passes bought"] == 1
        assert walked == [("a", 6), ("sa", 10), ("wd", 10), ("d", 6)]       # and back again
        game.quest_timers = set()
    assert not task.buy(game)


def test_no_pass_told_only_in_words_is_bought(make_game, monkeypatch):
    """Live, Dec 28: no pass was ever bought, as Natro's picture for "none" never matched."""
    cfg = Config()
    cfg.quests.use_ant_passes = cfg.quests.buy_ant_passes = True
    stop = Stop(make_game, cfg, ready=False)
    game, task = stop.game, collect.AntPassTask("ant pass dispenser")
    game.quest_timers = {"quest ants"}
    game.read_text = lambda image, **k: "You need an Ant Pass"
    bought = []

    def buy(game):
        bought.append(1)
        stop.ready = True
        return True
    monkeypatch.setattr(task, "buy", buy)
    monkeypatch.setattr(collect.vision, "amulet_keep_old", lambda frame: (1, 1))
    assert task.challenge(game) and bought == [1] and not game.no_ant_pass


# ----------------------------------------------------------------- boosters
def test_a_missed_booster_is_tried_again_soon(make_game, clock):
    game = with_route(Stop(make_game, ready=False).game, "booster_blue field booster")
    game.read_text = lambda image, **k: ""
    task = collect.BoosterTask("blue field booster")
    task.run(game)
    assert not task.due(game)
    clock.t += task.MISSED_AGAIN + 1
    assert task.due(game)


def test_a_used_booster_waits_out_its_cooldown(make_game, clock):
    stop = Stop(make_game)
    game = with_route(stop.game, "booster_blue field booster")
    game.read_text = lambda image, **k: ""
    task = collect.BoosterTask("blue field booster")
    task.run(game)
    clock.t += constants.FIELD_BOOSTERS["blue field booster"] - 200
    assert stop.uses == 1 and not task.due(game)


# ------------------------------------------------------------------ Beesmas
@pytest.mark.parametrize("item", list(constants.BEESMAS_COOLDOWNS))
def test_beesmas_stops_are_used_and_swept(make_game, item):
    stop = Stop(make_game)
    game = with_route(stop.game, f"collect_{item}")
    collect.BeesmasTask(item).run(game)
    assert stop.uses == 1 and game.stats.counters[f"collect {item}"] == 1
    if collect.BEESMAS_LOOT.get(item, (0, []))[1] or item == "snow machine":
        assert steps_walked(game) >= 3
    assert not game.inp.held and not game.inp.mouse_held


def beesmas_game(make_game, stop="candles", **collect_settings):
    cfg = Config()
    cfg.collect.beesmas[stop] = True
    for name, value in collect_settings.items():
        setattr(cfg.collect, name, value)
    return with_route(Stop(make_game, cfg).game, f"collect_{stop}")


@pytest.mark.parametrize("when,natro,visits", [
    ("auto", "1", True), ("auto", "0", False), ("auto", "", False), ("auto", None, False),
    ("auto", "<html>", False), ("on", "0", True), ("off", "1", False)])
def test_beesmas_stops_wait_for_beesmas(make_game, natro_says, when, natro, visits):
    natro_says.text = natro
    game = beesmas_game(make_game, beesmas_time=when)
    task = collect.BeesmasTask("candles")
    task.enabled(game)                  # asks; the answer is there at the next look
    assert task.enabled(game) == visits
    assert natro_says.asked == (when == "auto")


def test_the_last_word_on_beesmas_counts_without_network(make_game, clock, natro_says):
    game = beesmas_game(make_game)
    task = collect.BeesmasTask("candles")
    task.enabled(game)
    assert task.enabled(game) and natro_says.asked == 1
    natro_says.text = None
    clock.t += beesmas.ASK_AGAIN + 1
    for _ in range(5):
        assert task.enabled(game)
    assert natro_says.asked == 2        # and doesn't keep asking
    natro_says.text = "0"
    clock.t += beesmas.RETRY + 1
    task.enabled(game)
    assert not task.enabled(game)


def test_nothing_is_asked_without_a_beesmas_stop(make_game, natro_says):
    Scheduler(make_game(Config(), builtin_routes=True)).next_task()
    assert natro_says.asked == 0


@pytest.mark.parametrize("stop,cut,leaves", [
    ("candles", True, True), ("candles", False, False), ("honey wreath", True, False),
    ("winter memory match", True, True), ("winter memory match", False, False)])
def test_leaving_the_field_for_a_beesmas_stop(make_game, stop, cut, leaves):
    game = beesmas_game(make_game, stop, beesmas_time="on", beesmas_interrupt=cut)
    with_route(game, "memory_winter")
    game.cfg.collect.dispensers = dict.fromkeys(game.cfg.collect.dispensers, False)
    assert Scheduler(game).gather_interrupted() == leaves


@pytest.mark.parametrize("on,since,there,taken", [
    (True, 3590, True, True), (True, 3000, True, False),
    (False, 9999, True, False), (True, 3590, False, False)])
def test_stockings_on_the_way_from_the_clock(make_game, clock, on, since, there, taken):
    class Clock(Stop):
        def pressed(self, key):
            super().pressed(key)
            if key == "d" and self.uses == 1:
                self.ready = there          # the stockings' own E, to the right

    clock.t = 1e6
    cfg = Config()
    cfg.collect.beesmas_time, cfg.collect.beesmas["stockings"] = "on", on
    stop = Clock(make_game, cfg)
    game = with_route(stop.game, "dispenser_wealth clock")
    with_route(game, "collect_stockings")
    name = "collect_stockings_from_clock.yaml"
    (game.routes.directory / name).write_text((BUILTIN_ROUTE_DIR / name).read_text())
    game.routes.reload()
    before = clock.t - since
    game.state.mark("collect:stockings", before)
    collect.DispenserTask("wealth clock").run(game)
    assert game.stats.counters["dispenser wealth clock"] == 1
    assert game.stats.counters.get("collect stockings", 0) == taken
    # Missed or skipped, the timer stays as it was, so that their own trip follows.
    assert (game.state.last("collect:stockings") == before) != taken
    assert not game.inp.held


# ------------------------------------------------------------------- quests
class Giver(Stop):
    """Hands in a quest, then gives the next: two talks, then no more E."""

    def __init__(self, make_game, talks=2, lines=4):
        self.talks, self.length, self.lines = talks, lines, 0
        super().__init__(make_game)

    def paint(self, frame):
        super().paint(frame)
        if self.lines:
            pictures.draw(frame, "dialog", W // 2 - 10, 600)

    def used(self):
        self.lines = self.length

    def clicked(self, x, y):
        if self.lines and abs(x - W // 2) < 100 and 540 < y < 610:
            self.lines -= 1
            self.ready = not self.lines and self.uses < self.talks


@pytest.mark.parametrize("talks", [1, 2])
def test_quest_givers_are_heard_out(make_game, talks):
    giver = Giver(make_game, talks)
    game = with_route(giver.game, "quest_black_bear")
    QuestTask("black_bear").run(game)
    assert giver.uses == talks and giver.lines == 0
    assert game.stats.counters["quest visits black_bear"] == 1


# ------------------------------------------------------------- memory match
PRIZES = [n for n in constants.MEMORY_ITEMS.values() if n != "Stinger"]


class Match(Stop):
    """A memory match board that plays by the game's rules."""

    def __init__(self, make_game, kind="normal", turns=5, seed=1, cfg=None, opens=True):
        self.wide, self.opens = kind in WIDE, opens
        self.n = 20 if self.wide else 16
        self.prizes = 2 * PRIZES[:self.n // 2]
        random.Random(seed).shuffle(self.prizes)
        self.turns, self.up, self.won, self.playing = turns, [], [], False
        self.looked: list[int] = []
        self.hide_at = None
        super().__init__(make_game, cfg)
        self.board = Board(self.game, self.wide)

    def used(self):
        self.playing = self.opens

    def paint(self, frame):
        super().paint(frame)
        now = self.game.control.now() if hasattr(self, "game") else 0
        if self.hide_at and now >= self.hide_at:    # both seen: won, or turned back
            self.up, self.hide_at = [], None
            self.playing = self.turns > 0
        if self.playing:
            self.paint_board(frame)

    def paint_board(self, frame):
        mx, my = W // 2, H // 2
        pictures.draw(frame, "MMTitleWide" if self.wide else "MMTitle",
                      mx - (200 if self.wide else 150), my - 200)
        if self.turns <= 2:
            pictures.draw(frame, f"Chances{max(1, self.turns)}",
                          mx - 260 - self.board.left, my - 130)
        for i, (x, y) in enumerate(self.board.tiles):
            frame[y - 40:y + 42, x - 40:x + 42] = GOLD
            frame[y - 32:y + 32, x - 32:x + 32] = BACK
            if i in self.up + self.won:
                frame[y - 36:y + 36, x - 36:x + 36] = BACK
                frame[y - 30:y + 30, x - 30:x + 30] = INSIDE
                pictures.draw(frame, "MMBorder", x - 34, y - 15)
                pictures.draw(frame, f"MM{self.prizes[i]}1", x - 5, y - 5)

    def clicked(self, x, y):
        if not self.playing or self.hide_at:
            return
        for i, (tx, ty) in enumerate(self.board.tiles):
            if abs(x - tx) < 35 and abs(y - ty) < 35 and i not in self.up + self.won:
                self.up.append(i)
                self.looked.append(i)
                if len(self.up) == 2:
                    self.turns -= 1
                    self.hide_at = self.game.control.now() + 1.0
                    if len({self.prizes[j] for j in self.up}) == 1:
                        self.won += self.up
                return


@pytest.mark.parametrize("kind", ["normal", "mega", "extreme", "winter"])
def test_plays_the_whole_board(make_game, kind):
    match = Match(make_game, kind)
    game = with_route(match.game, f"memory_{kind}")
    MemoryMatchTask(kind).run(game)
    assert match.uses == 1 and match.turns == 0 and not match.playing
    assert not game.inp.mouse_held


def test_takes_a_pair_it_has_seen(make_game):
    """With 30 turns the whole board can be won, so it must use what it saw."""
    match = Match(make_game, turns=30)
    with_route(match.game, "memory_normal")
    MemoryMatchTask("normal").run(match.game)
    assert match.game.stats.counters["memory match pairs"] == len(match.won) // 2 >= 6
    # every pair whose two tiles were both seen before the last turn is won
    seen = match.looked[:-2]
    both = {match.prizes[i] for i in seen
            if any(j != i and match.prizes[j] == match.prizes[i] for j in seen)}
    assert both <= {match.prizes[i] for i in match.won}


def test_leaves_prizes_we_dont_want(make_game):
    match = Match(make_game)
    match.uses, match.playing = 1, True
    board = Board(match.game, False, ["Treats"])
    treats = [i for i, prize in enumerate(match.prizes) if prize == "Treat"]
    others = [i for i, prize in enumerate(match.prizes) if prize == "Blueberry"]
    for pair in (treats, others):
        for i in pair:
            assert board._turn_over(i)
        match.game.control.sleep(2)
        match.frame()
        if pair is treats:
            assert board.unwanted == set(treats) and board._known_pair() is None
            assert set(board._known_pair(unwanted_too=True)) == set(treats)
    assert set(board._known_pair()) == set(others)


def board_with(match, *pairs, **choice):
    """A board on which these pairs have been seen, by the names of their pictures."""
    match.prizes[:2 * len(pairs)] = [p for p in pairs for _ in range(2)]
    match.uses, match.playing, match.turns = 1, True, 30
    board = Board(match.game, False, **choice)
    for i in range(2 * len(pairs)):
        assert board._turn_over(i)
        match.up, match.won, match.hide_at = [], [], None
    return board


def test_takes_the_prizes_picked_first_before_others(make_game):
    board = board_with(Match(make_game), "Treat", "Blueberry", "Ticket", first=["tickets"])
    assert board._known_pair() == (4, 5)
    board.won |= {4, 5}
    assert board._known_pair() == (0, 1)        # then the rest as before


def test_goes_only_for_the_prizes_picked_for_a_board(make_game):
    board = board_with(Match(make_game), "Treat", "Blueberry", "Ticket", only=["Blueberries"])
    assert board._known_pair() == (2, 3) and board.unwanted == {0, 1, 4, 5}
    board = board_with(Match(make_game), "Treat", "Ticket", only=["treats", "tickets"],
                        skip=["treats"], first=["treats"])
    assert board._known_pair() == (2, 3) and board.unwanted == {0, 1}   # never is never


@pytest.mark.parametrize("kind", ["normal", "mega", "extreme", "winter"])
def test_each_board_has_its_own_picks(make_game, kind, monkeypatch):
    from bssmacro.tasks import memory
    cfg = Config()
    for board in constants.MEMORY_PRIZES:
        setattr(cfg.collect, f"memory_{board}", ["treats"] if board == kind else ["oil"])
    cfg.collect.memory_first, cfg.collect.memory_skip = ["glitter"], ["tickets"]
    boards = []
    monkeypatch.setattr(memory, "Board", lambda *a, **k: boards.append(Board(*a, **k)) or boards[-1])
    match = Match(make_game, kind, cfg=cfg)
    MemoryMatchTask(kind).run(with_route(match.game, f"memory_{kind}"))
    assert [(b.only, b.first, b.skip) for b in boards] == [({"Treat"}, {"Glitter"}, {"Ticket"})]
    assert match.turns == 0 and {boards[0].items[i] for i in boards[0].seen} <= set(match.prizes)


@pytest.mark.parametrize("only", [[], ["treats"]])
def test_picking_one_prize_still_plays_whole_boards(make_game, only):
    """Every turn is used, and a pair of what was picked is never left lying."""
    for seed in range(4):
        cfg = Config()
        cfg.collect.memory_normal = only
        match = Match(make_game, turns=6, seed=seed, cfg=cfg)
        MemoryMatchTask("normal").run(with_route(match.game, "memory_normal"))
        assert match.turns == 0
        treats = [i for i in match.looked[:-2] if match.prizes[i] == "Treat"]
        assert len(set(treats)) < 2 or "Treat" in {match.prizes[i] for i in match.won}


MEMORY = {path.stem: np.asarray(Image.open(path).convert("RGB"))
          for path in (Path(__file__).parent / "data" / "memory").glob("*.png")}
LIVE_ITEMS = ["Enzyme", "Gumdrop", "Honeysuckle", "MoonCharm", "Pineapple", "Ticket"]


class LiveMatch(Match):
    """The same rules on the board as Roblox drew it (live, Dec 24)."""

    def __init__(self, make_game, **k):
        super().__init__(make_game, **k)
        self.prizes = 2 * (LIVE_ITEMS + ["Enzyme", "Ticket"])
        random.Random(3).shuffle(self.prizes)

    def paint_board(self, frame):
        def paste(name, x, y):
            cut = MEMORY[name]
            frame[y:y + cut.shape[0], x:x + cut.shape[1]] = cut
        mx, my = W // 2, H // 2
        paste("board", mx - 295, my - 214)
        if self.turns <= 2:
            paste(f"chances_{max(1, self.turns)}", mx - 272, my - 146)
        for i in self.up + self.won:
            x, y = self.board.tiles[i]
            paste(self.prizes[i], x - 41, y - 41)


@pytest.mark.parametrize("turns,pairs", [(6, 1), (30, 6)])
def test_plays_the_live_board(make_game, turns, pairs):
    """It paid for this board and then didn't see it, with the title a bit off."""
    match = LiveMatch(make_game, turns=turns)
    match.playing = True
    board = Board(match.game, False)
    assert pictures.find(match.frame(), "MMTitle", 8) is None and board.is_open(match.frame())
    match.playing = False
    with_route(match.game, "memory_normal")
    MemoryMatchTask("normal").run(match.game)
    assert match.uses == 1 and (match.turns == 0 or turns == 30)
    assert match.game.stats.counters["memory match pairs"] == len(match.won) // 2 >= pairs


def test_takes_a_pair_drawn_a_bit_differently(make_game, monkeypatch):
    """Two Enzymes, one of them still growing when we look: it's still a pair."""
    smaller = MEMORY["Enzyme"].copy()
    smaller[:] = BACK
    smaller[4:79, 4:79] = np.asarray(Image.fromarray(MEMORY["Enzyme"]).resize((75, 75)))
    monkeypatch.setitem(MEMORY, "Smaller", smaller)
    match = LiveMatch(make_game, turns=2)
    match.prizes[:4] = ["Enzyme", "Ticket", "Pineapple", "Smaller"]
    match.uses, match.playing = 1, True
    board = Board(match.game, False)
    for i in (0, 1, 2, 3):
        assert board._turn_over(i)
        match.game.control.sleep(1.1)
        match.frame()
    assert not pictures.same(board.seen[0], board.seen[3], 10)
    assert board._known_pair() == (0, 3)


def test_two_that_only_look_like_a_pair_are_tried_once(make_game, monkeypatch):
    """The game says what a pair is: if the tiles go back, don't take them again."""
    match = LiveMatch(make_game, turns=6)
    monkeypatch.setitem(MEMORY, "Other", MEMORY["Enzyme"])
    match.prizes[:12] = ["Enzyme", "Other", "Ticket", "Pineapple", "Gumdrop", "MoonCharm",
                         "Honeysuckle", "Ticket", "Pineapple", "Gumdrop", "MoonCharm", "Honeysuckle"]
    monkeypatch.setattr(Board, "_fresh", lambda self, but=None: next(
        i for i in range(16) if i not in self.seen and i != but))
    with_route(match.game, "memory_normal")
    MemoryMatchTask("normal").run(match.game)
    assert match.looked[:2] == [0, 1] and not {0, 1} & set(match.looked[2:])
    assert match.game.stats.counters["memory match pairs"] == len(match.won) // 2 > 0


def test_a_board_without_a_pair_is_played_too(make_game, monkeypatch):
    match = LiveMatch(make_game, turns=3)
    match.prizes[:6] = LIVE_ITEMS
    order = iter(range(6))          # three turns, six different prizes
    monkeypatch.setattr(Board, "_fresh", lambda self, but=None: next(order))
    with_route(match.game, "memory_normal")
    MemoryMatchTask("normal").run(match.game)
    assert match.uses == 1 and not match.won
    assert "memory normal (failed)" not in match.game.stats.counters


@pytest.mark.parametrize("item", LIVE_ITEMS)
def test_names_the_live_prizes(make_game, item):
    match = LiveMatch(make_game)
    match.uses, match.playing = 1, True
    skip = next(name for name, picture in constants.MEMORY_ITEMS.items() if picture == item)
    board = Board(match.game, False, [skip])
    i, other = match.prizes.index(item), next(
        j for j, prize in enumerate(match.prizes) if prize != item)
    assert board._turn_over(i) and board._turn_over(other)
    assert board.items == {i: item, other: match.prizes[other]} and board.unwanted == {i}


@pytest.mark.parametrize("item", LIVE_ITEMS)
def test_a_prize_it_cant_name_is_always_wanted(make_game, monkeypatch, item):
    """There's no picture of a Star Treat, the rarest on the winter board. So take away
    the picture of a live prize: it isn't taken for another, and goes first."""
    from bssmacro.tasks import memory
    monkeypatch.setattr(memory, "PICTURES", {
        k: v for k, v in memory.PICTURES.items() if v != item})
    other = next(i for i in LIVE_ITEMS if i != item)
    board = board_with(LiveMatch(make_game), other, item, only=["treats"],
                       first=[constants.MEMORY_OTHER])
    assert board.items == {0: other, 1: other, 2: "?", 3: "?"} and board.unwanted == {0, 1}
    assert board._known_pair() == (2, 3)


def test_pressed_e_but_no_board(make_game):
    match = Match(make_game, opens=False)
    with_route(match.game, "memory_normal")
    MemoryMatchTask("normal").run(match.game)
    assert match.game.stats.counters["memory normal (failed)"] == 1
    assert not match.looked


# ----------------------------------------------------------------- machines
class Blender(Stop):
    """The blender's window: pages of items, an amount, and a craft that takes a while."""

    def __init__(self, make_game, cfg, state="empty", have=True):
        self.items = list(machines.BlenderTask.items.values())
        self.state, self.have, self.open = state, have, False
        self.at, self.amount, self.choosing, self.made, self.handed = 0, 1, False, [], 0
        super().__init__(make_game, cfg)

    def used(self):
        self.open, self.choosing = True, self.state == "empty"

    def spot(self, x, y):
        return W // 2 + x, int(0.48 * H) + y

    def paint(self, frame):
        super().paint(frame)
        if not self.open:
            return
        pictures.draw(frame, "CloseGUI", *self.spot(-260, -215))
        if self.state in ("busy", "done"):
            pictures.draw(frame, "EndCraftR" if self.state == "busy" else "EndCraftG",
                          *self.spot(-150, 110))
        elif self.choosing:
            pictures.draw(frame, f"blender_{self.items[self.at]}", *self.spot(-255, -100))
            if not self.have:
                pictures.draw(frame, "NoItems", *self.spot(-60, 80))

    def clicked(self, x, y):
        def near(px, py):
            sx, sy = self.spot(px, py)
            return abs(x - sx) < 20 and abs(y - sy) < 15
        if not self.open:
            return
        if near(-248, -200):
            self.open = False
        elif self.state == "done" and near(-120, 120):
            self.state, self.handed, self.choosing = "empty", self.handed + 1, True
        elif self.state == "empty" and near(230, 110):
            self.at = (self.at + 1) % len(self.items)
        elif self.state == "empty" and near(-60, 140):
            self.amount += 1
        elif self.state == "empty" and near(70, 130):
            self.made.append((self.items[self.at], self.amount))
            self.state = "busy"


def blend(make_game, *slots, **k):
    cfg = Config()
    cfg.collect.blender = list(slots)
    b = Blender(make_game, cfg, **k)
    with_route(b.game, "collect_blender")
    return b, machines.BlenderTask()


def test_blends_what_was_asked_and_takes_turns(make_game, clock):
    b, task = blend(make_game, BlenderSlot("glue", 3, 1), BlenderSlot("oil", 2, 0))
    game = b.game
    assert task.enabled(game) and task.due(game)
    task.run(game)
    assert b.made == [("Glue", 3)] and not b.open
    assert not task.due(game)                       # 5 minutes for each
    clock.t += 3 * 300
    assert task.due(game)
    b.state, b.ready, b.amount, b.at = "done", True, 1, 0
    task.run(game)
    assert b.handed == 1 and b.made[1:] == [("Oil", 2)]
    assert [slot.item for _, slot in task.to_do(game)] == ["oil"]    # glue was asked once


def test_a_busy_blender_is_left_alone(make_game, clock):
    b, task = blend(make_game, BlenderSlot("glue"), state="busy")
    task.run(b.game)
    assert b.made == [] and not b.open and not task.due(b.game)
    clock.t += task.IN_USE_AGAIN + 1
    assert task.due(b.game)


def test_blender_without_the_ingredients(make_game):
    b, task = blend(make_game, BlenderSlot("glue"), have=False)
    task.run(b.game)
    assert b.made == [] and not b.open and not task.enabled(b.game)


class Shrine(Stop):
    def __init__(self, make_game, cfg):
        self.items = list(machines.WindShrineTask.items.values())
        self.stage, self.at, self.amount, self.lines, self.given = None, 0, 1, 0, []
        super().__init__(make_game, cfg)

    def used(self):
        self.stage = "ask"

    def spot(self, x, y):
        return int(0.515 * W) + x, int(0.535 * H) + y

    def paint(self, frame):
        super().paint(frame)
        if self.stage == "choose":
            pictures.draw(frame, f"shrine_{self.items[self.at]}", *self.spot(-40, -60))
            pictures.draw(frame, "CancelCraft", *self.spot(47, 112))
        elif self.lines:
            pictures.draw(frame, "dialog", W // 2 - 10, 600)

    def clicked(self, x, y):
        def near(px, py):
            sx, sy = self.spot(px, py)
            return abs(x - sx) < 15 and abs(y - sy) < 15
        if self.stage == "ask" and abs(y - 0.74 * H) < 15:
            self.stage = "choose"
        elif self.stage == "choose":
            if near(157, -45):
                self.at = (self.at + 1) % len(self.items)
            elif near(157, 40):
                self.amount += 1
            elif near(78, 126):
                self.stage = None
            elif near(-72, 116):
                self.given.append((self.items[self.at], self.amount))
                self.stage, self.lines = "thanks", 3
        elif self.lines and y > 540:
            self.lines -= 1


def test_donates_to_the_wind_shrine(make_game):
    cfg = Config()
    cfg.collect.wind_shrine = [ShrineSlot("blueberries", 5, 1)]
    shrine = Shrine(make_game, cfg)
    game = with_route(shrine.game, "collect_wind shrine")
    task = machines.WindShrineTask()
    task.run(game)
    assert shrine.given == [("Blueberry", 5)] and shrine.lines == 0
    assert steps_walked(game) > 10                  # picked up what it gave
    assert not task.enabled(game)                   # asked for one time


class Stickers(Stop):
    """Either sticker machine: its window, and the questions it asks."""

    def __init__(self, make_game, cfg, printer=False, cooldown=False, eggs=("basic",),
                 stickers=1, tickets=1, questions=1):
        self.printer, self.cooldown, self.eggs = printer, cooldown, eggs
        self.stickers, self.tickets, self.questions = stickers, tickets, questions
        self.open, self.egg, self.left, self.spent = False, None, 0, []
        super().__init__(make_game, cfg)

    def used(self):
        self.open = True

    def spot(self, x, y):
        return W // 2 + x, 4 * H // 10 + y

    def paint(self, frame):
        super().paint(frame)
        if not self.open:
            return
        pictures.draw(frame, "CloseGUI", *self.spot(-262, -172))
        if self.left:
            pictures.draw(frame, "yes", W // 2 - 100, H // 2 + 30)
            pictures.draw(frame, "no", W // 2 + 70, H // 2 + 30)
        elif self.printer:
            if self.cooldown or self.spent:
                pictures.draw(frame, "stickerprinterCD", *self.spot(170, 180))
            elif self.egg in self.eggs:
                pictures.draw(frame, "stickerprinterConfirm", *self.spot(200, 180))
        else:
            x, y = self.spot(60, 12)
            frame[y - 5:y + 20, x - 20:x + 60] = (33, 87, 168)
            for at, c in zip((0, 7, 21, 28), "1510"):       # "(15:10)", 7 pixels each
                pictures.draw(frame, f"digit_{c}", x + at, y)
            pictures.draw(frame, "digit_close", x + 36, y)
            if self.stickers:
                pictures.draw(frame, "stickernormal", *self.spot(-200, 90))

    def clicked(self, x, y):
        def near(px, py):
            sx, sy = self.spot(px, py)
            return abs(x - sx) < 20 and abs(y - sy) < 15
        if self.left:
            if abs(y - H // 2 - 37) < 12:
                self.left = self.left - 1 if x < W // 2 else 0
                if not self.left and x < W // 2:
                    self.spent.append(self.asking)
        elif near(-250, -157):
            self.open = False
        elif self.printer:
            for egg, ex in machines.StickerPrinterTask.EGG_X.items():
                if near(ex, -20):
                    self.egg = egg
            if near(225, 195) and self.egg in self.eggs and not self.spent:
                self.ask(self.egg)
        elif self.stickers and near(-174, 80):
            self.stickers -= 1
            self.ask("sticker")
        elif self.tickets and near(105, -78):
            self.tickets -= 1
            self.ask("ticket")

    def ask(self, what):
        self.asking, self.left = what, self.questions


def sticker(make_game, task, **k):
    cfg = Config()
    for name in ("sticker_printer", "sticker_stack"):
        setattr(cfg.collect, name, k.pop(name, "off"))
    m = Stickers(make_game, cfg, printer=isinstance(task, machines.StickerPrinterTask), **k)
    game = with_route(m.game, task.route)
    assert task.enabled(game)
    task.run(game)
    assert not m.open and not m.left
    return m


def test_prints_a_sticker_with_the_chosen_egg(make_game):
    task = machines.StickerPrinterTask()
    m = sticker(make_game, task, sticker_printer="gold", eggs=("basic", "gold"))
    assert m.spent == ["gold"] and task.enabled(m.game) and not task.due(m.game)


@pytest.mark.parametrize("eggs,cooldown", [(("basic",), False), (("gold",), True)])
def test_no_egg_left_or_still_cooling_down(make_game, clock, eggs, cooldown):
    """The printer's button looks the same for both, so it's asked again later."""
    task = machines.StickerPrinterTask()
    m = sticker(make_game, task, sticker_printer="gold", eggs=eggs, cooldown=cooldown)
    assert m.spent == [] and task.enabled(m.game) and not task.due(m.game)
    clock.t += 3601
    assert task.due(m.game)


@pytest.mark.parametrize("mode,stickers,tickets,spent", [
    ("stickers", 1, 1, ["sticker"]), ("tickets", 1, 1, ["ticket"]),
    ("both", 1, 1, ["sticker"]), ("both", 0, 1, ["ticket"]),
    ("stickers", 0, 1, []), ("tickets", 1, 0, [])])
def test_stacks_what_was_asked(make_game, clock, mode, stickers, tickets, spent):
    task = machines.StickerStackTask()
    m = sticker(make_game, task, sticker_stack=mode, stickers=stickers, tickets=tickets)
    assert m.spent == spent
    assert task.enabled(m.game) == bool(spent)      # with nothing left it stops asking
    if spent:                                       # "(15:10)": back when that's over
        lasts = 910 + (10 if spent == ["sticker"] else 0)
        assert task.cooldown(m.game) == lasts
        clock.t += lasts
        assert task.due(m.game)


def test_a_sticker_the_game_keeps_asking_about_is_kept(make_game):
    m = sticker(make_game, machines.StickerStackTask(), sticker_stack="stickers", questions=9)
    assert m.spent == []


# ---------------------------------------------------------- looking, not using
def first(items, n):
    return dict(list(items.items())[:n])


@pytest.mark.parametrize("kind,items", [("blender", constants.BLENDER_ITEMS),
                                        ("shrine", constants.SHRINE_ITEMS)])
def test_no_item_is_taken_for_another(kind, items):
    names = [f"{kind}_{item}" for item in items.values()]
    for name in names:
        w, h = pictures.size(name)
        frame = np.full((h + 40, w + 40, 3), (34, 87, 168), np.uint8)
        pictures.draw(frame, name, 20, 20)
        assert [n for n in names if pictures.alike(frame, n)] == [name]


def look_at(place, task, caplog):
    game = with_route(place.game, task.route)
    assert not task.enabled(game)               # it's off in the settings
    game.only_look.add(task.item)
    assert task.enabled(game) and task.due(game)
    with caplog.at_level("INFO"):
        task.run(game)
    assert not task.enabled(game) and game.stats.counters[f"looked at {task.item}"] == 1
    assert task.key not in game.state.timers
    return sorted(p.name for p in game.debug_dir.glob("look_*.png"))


def test_looks_at_every_blender_item_without_blending(make_game, caplog, monkeypatch):
    monkeypatch.setattr(machines.BlenderTask, "items", first(constants.BLENDER_ITEMS, 6))
    b = Blender(make_game, Config())
    assert len(look_at(b, machines.BlenderTask(), caplog)) == 1 + 6 + 4
    assert b.made == [] and not b.open
    assert "6 of 6 items known" in caplog.text


def test_looks_at_every_shrine_item_without_donating(make_game, caplog, monkeypatch):
    monkeypatch.setattr(machines.WindShrineTask, "items", first(constants.SHRINE_ITEMS, 5))
    shrine = Shrine(make_game, Config())
    look_at(shrine, machines.WindShrineTask(), caplog)
    assert shrine.stage is None             # its window is closed again
    assert shrine.given == [] and "5 of 5 items known" in caplog.text


def test_looks_at_the_sticker_machines_without_using_them(make_game, caplog):
    printer = Stickers(make_game, Config(), printer=True, eggs=("basic",))
    look_at(printer, machines.StickerPrinterTask(), caplog)
    assert "a basic egg chosen it can print" in caplog.text
    stack = Stickers(make_game, Config())
    look_at(stack, machines.StickerStackTask(), caplog)
    assert "reads 910 seconds" in caplog.text
    assert printer.spent == stack.spent == [] and not printer.open and not stack.open


# ----------------------------------------------------------------- settings
def test_settings_for_stops_are_checked_and_kept(tmp_path):
    cfg = Config()
    cfg.collect.blender = [BlenderSlot("oil", 2, 0), BlenderSlot("bread")]
    cfg.collect.wind_shrine = [ShrineSlot("ant pass", 0, 1)]
    cfg.collect.memory_skip = ["Treats", "honey"]
    cfg.collect.memory_mega, cfg.collect.memory_extreme = ["treats"], ["oil", "bread rolls"]
    cfg.collect.memory_first = ["pies", constants.MEMORY_OTHER]
    cfg.collect.sticker_printer, cfg.collect.sticker_stack = "wooden", "skins"
    said = "\n".join(cfg.validate())
    for word in ("bread", "amount", "honey", "wooden", "sticker_stack", "bread rolls", "pies",
                 "for the mega memory match"):
        assert word in said
    assert "'treats'" not in said and "'oil'" not in said and "extreme memory" not in said
    assert constants.MEMORY_OTHER not in said
    cfg.save(tmp_path / "x.yaml")
    assert Config.load(tmp_path / "x.yaml").collect == cfg.collect
