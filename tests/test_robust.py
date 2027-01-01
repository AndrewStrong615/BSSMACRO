"""One thing going wrong doesn't end the macro, and what's left out is said so."""

import contextlib
import io
import json
import re
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from bssmacro import constants, experimental, questdata, webhook
from bssmacro.config import BlenderSlot, Config, FieldSlot, ShrineSlot
from bssmacro.core.control import StopRequested
from bssmacro.discord_bot import DiscordBot
from bssmacro.engine import Engine
from bssmacro.planting import Garden
from bssmacro.scheduler import Scheduler, default_tasks
from bssmacro.state import State
from bssmacro.tasks import quests
from bssmacro.tasks.base import Task
from bssmacro.tasks.bosses import BossTask
from bssmacro.tasks.bugs import MondoTask
from bssmacro.tasks.collect import BoosterTask
from bssmacro.tasks.gather import GatherTask
from bssmacro.tasks.system import ReconnectTask


class Broken(Task):
    name, priority = "broken", 1

    def __init__(self, where="run"):
        self.where, self.ran = where, 0

    def _do(self, where):
        if where == self.where:
            self.ran += 1
            raise AttributeError("'str' object has no attribute 'giver'")      # PR 276, live
        return True

    def enabled(self, game):
        return self._do("enabled")

    def due(self, game):
        return self._do("due")

    def interrupts(self, game):
        return self._do("interrupts")

    def run(self, game):
        self._do("run")


class Fine(Task):
    name, priority = "fine", 2

    def __init__(self):
        self.ran = 0

    def due(self, game):
        return True

    def run(self, game):
        self.ran += 1
        game.control.sleep(1.0)


def test_waiting_for_roblox_is_said_once(make_game, monkeypatch):
    game, said, looks = make_game(), [], []

    def focus():
        looks.append(1)
        if len(looks) > 5:
            raise StopRequested
        return False
    game.focus_roblox = focus
    game.notify = lambda title, *a, **k: said.append(title)
    engine = Engine(Config(), game_factory=lambda *_: game)
    engine.game = game
    engine._run()
    assert len(looks) == 6 and said.count("Waiting for Roblox") == 1


# ------------------------------------------------------------- a task that breaks
def test_a_task_that_keeps_failing_is_left_out_for_a_while(make_game, clock):
    game, said = make_game(), []
    game.notify = lambda title, *a, **k: said.append(title)
    bad, fine = Broken(), Fine()
    s = Scheduler(game, [bad, fine])
    for n in range(3):
        with pytest.raises(AttributeError) as e:
            s.step()
        assert e.value.set_aside is (n == 2)
    assert s.step() is fine and said == ["Leaving out broken for now"]
    clock.t += s.ASIDE_SECONDS + 1
    with pytest.raises(AttributeError):         # tried again, once
        s.step()
    assert s.step() is fine and bad.ran == 4


@pytest.mark.parametrize("where", ["enabled", "due"])
def test_a_task_that_cant_be_asked_is_left_out_too(make_game, where):
    bad, fine = Broken(where), Fine()
    s = Scheduler(make_game(), [bad, fine])
    assert [s.step() for _ in range(6)] == [fine] * 6
    assert bad.ran == 3


def test_a_failing_question_doesnt_end_a_gather_trip(make_game):
    game = make_game()
    Scheduler(game, [Broken("interrupts")])
    assert game.interrupt_check() is False


@pytest.mark.parametrize("kind", [ReconnectTask, GatherTask])
def test_reconnecting_and_gathering_are_never_left_out(make_game, kind):
    s = Scheduler(make_game(), [task := kind()])
    assert not any(s.failed(task) for _ in range(10)) and not s.aside


def test_stopping_is_no_failure(make_game):
    bad = Broken()
    bad._do = lambda where: where != "run" or (_ for _ in ()).throw(StopRequested())
    s = Scheduler(make_game(), [bad])
    with pytest.raises(StopRequested):
        s.step()
    assert not s.failures


def _play(monkeypatch, game, tasks, until):
    """Run the engine on the test's own clock, until ``until()``."""
    monkeypatch.setattr("bssmacro.engine.Scheduler", lambda game: Scheduler(game, tasks))
    engine = Engine(game.cfg, game_factory=lambda c, control: game)
    engine.game, engine.control = game, game.control
    sleep = game.control._sleeper

    def sleeper(s):
        sleep(s)
        if until():
            game.control.stop()
    game.control._sleeper = sleeper
    engine._run()


def test_the_macro_goes_on_when_even_its_recovery_fails(make_game, monkeypatch):
    """A minimized window has no size, so the reset after an error failed as well, and the
    macro ended without a word."""
    game, fine = make_game(), Fine()

    def no_window():
        raise OSError("screen grab failed")
    game.reset_character = game.ensure_hive = no_window
    _play(monkeypatch, game, [Broken(), fine], lambda: fine.ran >= 5)
    assert fine.ran >= 5 and not game.inp.held


# ----------------------------------------------------------- the window and Discord
def test_no_picture_of_the_desktop_goes_to_discord(make_game):
    game, sent = make_game(), []
    game.webhook = webhook.Webhook("https://discord.com/api/webhooks/x")
    game.webhook.send = lambda title, text, level, image, *a: sent.append(image)
    game.notify("Hi", screenshot=True)
    game.screen.locate = lambda: False          # Roblox is closed
    game.notify("Hi", screenshot=True)
    game.screen.locate = lambda: True

    def fails(rect=None):
        raise OSError("screen grab failed")
    game.screen.grab = fails
    game.notify("Hi", screenshot=True)
    assert sent[0].size and sent[1:] == [None, None]


def test_a_4k_picture_fits_in_a_discord_message():
    noise = np.random.default_rng(0).integers(0, 255, (2160, 3840, 3), np.uint8)
    body, _ = webhook.encode({"embeds": []}, noise)
    assert len(body) < 10_000_000 and b"screen.jpg" in body


def _refused(code, after=None):
    return urllib.error.HTTPError("https://discord.com", code, "no",
                                  {"Retry-After": after} if after else {}, io.BytesIO())


@pytest.mark.parametrize("answers, waits", [
    ([_refused(429, "7.5"), None], [7.5]),                  # too many messages: as long as it says
    ([_refused(503), OSError("no network"), None], [2.0, 4.0]),
    ([_refused(429, "9999"), None], [60.0]),
])
def test_a_message_is_sent_again(answers, waits):
    hook, waited = webhook.Webhook("https://discord.com/api/webhooks/x"), []

    def post(*item):
        if (answer := answers.pop(0)) is not None:
            raise answer
    hook._post = post
    hook._deliver((), waited.append)
    assert waited == waits and not answers


def test_a_message_discord_turns_down_isnt_sent_again():
    hook, waited = webhook.Webhook("https://discord.com/api/webhooks/x"), []
    hook._post = lambda *item: (_ for _ in ()).throw(_refused(404))
    with contextlib.suppress(urllib.error.HTTPError):
        hook._deliver((), waited.append)
    assert not waited


def test_messages_dont_pile_up_without_a_network(monkeypatch):
    hook = webhook.Webhook("https://discord.com/api/webhooks/x")
    hook._thread = SimpleNamespace(is_alive=lambda: True)       # hangs
    for n in range(100):
        hook.send(str(n))
    assert hook._q.qsize() == webhook.WAITING
    assert hook._q.get()[1] == str(100 - webhook.WAITING)       # the oldest went


# --------------------------------------------------------------------- what's kept
@pytest.mark.parametrize("text", ["", "[]", "null", '{"timers": 3}', '{"timers": {"a": null}}',
                                  '{"data": 5}', "\x00\x00"])
def test_a_damaged_state_file_starts_fresh(tmp_path, text):
    (tmp_path / "s.json").write_text(text)
    state = State(tmp_path / "s.json", clock=lambda: 1000.0)
    state.mark("wealth clock")
    assert State(tmp_path / "s.json", clock=lambda: 1000.0).timers == {"wealth clock": 1000.0}


def test_timers_from_a_clock_that_was_ahead_dont_hold_a_stop_up(tmp_path):
    (tmp_path / "s.json").write_text(json.dumps(
        {"timers": {"year ahead": 1000.0 + 365 * 86400, "waits": 1000.0 + 7200}, "data": {}}))
    state = State(tmp_path / "s.json", clock=lambda: 1000.0)
    assert state.timers == {"year ahead": 1000.0, "waits": 8200.0}


def test_a_full_disk_doesnt_end_the_macro(tmp_path, monkeypatch):
    state = State(tmp_path / "s.json")
    monkeypatch.setattr(Path, "replace", lambda *a: (_ for _ in ()).throw(PermissionError()))
    state.mark("wealth clock")
    assert "wealth clock" in state.timers


def test_planters_noted_by_another_version_are_kept():
    p = {"planter": "pesticide", "field": "spider", "placed": 1.0, "harvest_at": 2.0}
    garden = Garden.load({"cycles": [p | {"of a later version": 1}, p | {"field": "moon"},
                                      {"planter": "pesticide"}]})
    assert garden.cycles[0].planter == "pesticide" and garden.cycles[1:] == [None, None]


def test_the_scheduled_restart_waits_its_hours_from_start(make_game, clock):
    game, task = make_game(), ReconnectTask()
    game.cfg.reconnect.scheduled_restart_hours = 2
    game.state.mark("restart", clock.t - 10 * 3600)     # it last ran yesterday
    assert not task._restart_due(game)
    clock.t += 2 * 3600
    assert task._restart_due(game)
    game.state.mark("restart")
    assert not task._restart_due(game)


def test_failed_rejoins_ping_once(make_game):
    game, pings = make_game(), []
    game.notify = lambda title, *a, ping="", **k: pings.append(ping)
    game.rejoin = lambda: False
    task = ReconnectTask()
    task.run(game)
    task.run(game)
    assert [p for p in pings if p] == ["disconnect", "failed rejoin"]


@pytest.mark.parametrize("how", ["closed", "disconnected"])
def test_rejoins_at_once_when_roblox_is_gone_on_the_way(make_game, clock, monkeypatch, how):
    """andrew's log, Dec 30, 9:15 AM: Roblox closed on the way to the Wealth Clock, and for 14
    min it went on resetting and looking for the cannon before it joined again."""
    game, rejoined = make_game(builtin_routes=True), []
    there = {"roblox": True}
    if how == "closed":
        game.screen.locate = game.screen.is_foreground = lambda: there["roblox"]
    else:
        game.disconnected = lambda: not there["roblox"]

    class Clock(Fine):
        name, priority = "wealth clock", 30

        def due(self, game):
            return not self.ran

        def run(self, game):
            there["roblox"] = False
            game.travel("dispenser_wealth clock")
            self.ran += 1

    def rejoin():
        rejoined.append(clock.t)
        there["roblox"] = True
        raise StopRequested
    game.rejoin, game.ensure_hive = rejoin, lambda: True
    engine = Engine(Config(), game_factory=lambda *_: game)
    engine.game, begin = game, clock.t
    monkeypatch.setattr("bssmacro.engine.Scheduler", lambda g: Scheduler(g, [ReconnectTask(), Clock()]))
    engine._run()
    assert len(rejoined) == 1 and rejoined[0] - begin < 45
    assert not any("Something went wrong" in str(c) for c in game.stats.counters)


def test_without_rejoining_nothing_breaks_off(make_game):
    game = make_game()
    game.screen.locate = game.screen.is_foreground = lambda: False
    game.reset_character()
    assert not game.gone


# ------------------------------------------------------- a hive with few bees
def test_a_field_that_isnt_open_is_said_before_start():
    cfg = Config()
    cfg.character.hive_bees, cfg.gather.fields = 20, [FieldSlot("pepper")]
    assert "Pepper opens at 35 bees" in cfg.validate()[0]
    cfg.character.hive_bees = 35
    assert not cfg.validate()


def test_what_a_small_hive_cant_reach_is_left_out_and_said(make_game):
    cfg = Config()
    cfg.character.hive_bees = 20
    cfg.collect.bosses["coconut crab"] = cfg.collect.bosses["king beetle"] = True
    cfg.collect.field_boosters["mountain top booster"] = True
    cfg.collect.mondo = "kill"
    game = make_game(cfg, builtin_routes=True)

    def on():
        return [t for t in default_tasks(game) if isinstance(t, (BossTask, MondoTask, BoosterTask))
                and t.enabled(game)]
    assert len(cfg.out_of_reach()) == 3 and [t.name for t in on()] == ["king beetle"]
    cfg.character.hive_bees = 50
    assert not cfg.out_of_reach() and len(on()) == 4


def test_discord_cant_pick_a_field_that_isnt_open(make_game):
    bot, game = DiscordBot("tok", "100", ["42"], http=None), make_game()
    game.cfg.character.hive_bees = 20
    bot.engine = SimpleNamespace(game=game)
    assert "opens at 35 bees" in bot._set_field("coconut") and game.field_override is None
    bot._set_field("rose")
    assert game.field_override == "rose"


# ----------------------------------------------- everything on, with the real quests
def everything() -> Config:
    c = Config()
    for switches in (c.collect.dispensers, c.collect.bug_runs, c.collect.bosses,
                     c.collect.field_boosters, c.collect.extras, c.collect.memory_match,
                     c.collect.beesmas, c.planters.allowed_planters):
        switches.update(dict.fromkeys(switches, True))
    c.collect.ant_challenge, c.collect.mondo = True, "kill"
    c.collect.sticker_printer, c.collect.sticker_stack = constants.PRINTER_EGGS[0], "both"
    c.collect.blender = [BlenderSlot(next(iter(constants.BLENDER_ITEMS)), 2, 0)]
    c.collect.wind_shrine = [ShrineSlot(next(iter(constants.SHRINE_ITEMS)), 2, 0)]
    for giver in questdata.GIVERS:
        setattr(c.quests, giver, True)
    for name in "one_time", "use_ant_passes", "buy_ant_passes", "feed_bees":
        setattr(c.quests, name, True)
    c.quests.gumdrop_slot, c.character.hive_bees = 7, 50
    c.planters.enabled = c.vichop.enabled = c.mondo_hop.enabled = c.server_hop.enabled = True
    c.field_boost.enabled, c.field_boost.dice_slot, c.field_boost.glitter_slot = True, 5, 6
    return c


REAL_QUESTS = [(giver, name) for giver, names in questdata.QUESTS.items() for name in names] + [
    ("black_bear", next(iter(questdata.STORY_QUESTS)))]


def test_every_task_takes_every_quest(make_game):
    """PR 276 passed its tests with a made-up list of quests, and crashed on every trip. So
    each quest there is goes through everything that looks at quests, part by part."""
    game = make_game(everything(), builtin_routes=True)
    tasks = default_tasks(game)
    game.quest_log = next(t for t in tasks if isinstance(t, quests.QuestLogTask)).reader
    game.quest_log.look = lambda *a, **k: False
    other = questdata.Quest(questdata.OTHERS, "x", [questdata.Objective("collect", "any")], extra=True)
    for giver, name in REAL_QUESTS:
        asks = questdata.from_name(giver, name) or [
            questdata.from_words("Collect 500 Pollen from the Rose Field. 3/500")]     # a story's
        game.quests = {giver: questdata.Quest(giver, name, asks), "one_time: x": other}
        for done in [None, *asks]:
            if done is not None:
                done.done = True
            quests.plan(game)
            for task in tasks:
                task.enabled(game), task.due(game), task.interrupts(game)
            watch = quests.QuestWatch(game, game.quest_field or "pine tree")
            watch.gathers(), watch.only_tokens(), watch.seconds_left(), watch.dried_up()


def test_no_test_plays_with_a_pretend_game():
    """Use ``make_game`` or ``bare_game``: they notice what the real one hasn't got."""
    pretend = re.compile(r"\bgame\s*=\s*(types\.)?SimpleNamespace\(|Roamer\((types\.)?SimpleNamespace")
    found = [f"{p.name}:{n}" for p in Path(__file__).parent.glob("test_*.py") if p != Path(__file__)
             for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
             if pretend.search(line)]
    assert not found


def test_numbers_of_a_quest_can_be_misread():
    # A stray "/" the reader saw before the first number ended the look at the quest log.
    assert questdata.so_far("Defeat/ 10 Ladybugs. 3/10") == "3/10"
    assert questdata.still_going("Catch/ 380 Blue Bloom Petals. 377/380", 0.99) == 377 / 380


# ---------------------------------------------------------------- never tried live
def test_what_was_never_tried_in_roblox_exists_and_is_said():
    import dataclasses

    import bssmacro.config as config

    for name in experimental.SETTINGS:
        cls, setting, *key = name.split(".")
        cls = getattr(config, cls)
        assert setting in {f.name for f in dataclasses.fields(cls)}, name
        assert not key or key[0] in getattr(cls(), setting), name
    assert not experimental.switched_on(Config())
    red = Config()
    red.ai.hive_color = "red"
    assert experimental.switched_on(red) == ["Red hive"]
    said = experimental.switched_on(everything())
    assert {"Auto Field Boost", "Vic Hop", "Blender", "Beesmas stops", "Glue Dispenser",
            "Coconut Crab", "Riley Bee"} <= set(said)
    assert not {"Wealth Clock", "Bucko Bee", "King Beetle"} & set(said)


# ------------------------------------------------ what only the player can put right
def test_misses_in_a_row_are_said_once(make_game, caplog):
    """A wrong walk speed shows as nothing but misses: for hives 1 and 2 the walk along the
    row fits almost any speed."""
    game = make_game()
    game.missed("field")
    game.missed("field")
    game.reached("field")
    game.missed("field")
    game.missed("field")
    assert not game.troubles
    for _ in range(3):
        game.missed("field")
    game.missed("cannon")                   # ten tries went before it
    assert list(game.troubles) == ["Keeps missing the field", "Can't reach the cannon"]
    assert "walk speed 28" in game.troubles["Keeps missing the field"][1]
    assert sum("Keeps missing" in m for m in caplog.messages) == 1


@pytest.mark.parametrize("text, wrong", [
    ("character: {walkspeed: }", ["character.walkspeed"]),
    ("character: {walkspeed: '31.5', hive_bees: x}", ["character.hive_bees"]),
    ("character: \ngather: {fields: }", []),
    ("gather: {fields: [{name: rose}, null], rotate_fields: maybe}", ["gather.fields 2", "gather.rotate_fields"]),
    ("gather: 5\nhotbar: none\ncapture: {backpack_offset: [1]}", ["gather", "hotbar", "capture.backpack_offset"]),
    ("collect: {bosses: {king beetle: soon}}\nold_thing: 3", ["collect.bosses.king beetle"]),
])
def test_a_setting_that_cant_be_right_goes_back_to_normal(tmp_path, text, wrong):
    """Live they'd stop the macro at Start with a TypeError, or cost every other setting."""
    path, found = tmp_path / "p.yaml", []
    path.write_text(text)
    cfg = Config.load(path, found)
    assert found == wrong and not cfg.validate()
    cfg.save(path)
    again: list = []
    assert Config.load(path, again).to_dict() == cfg.to_dict() and not again


def test_a_game_it_cant_read_is_said_in_the_window_too(make_game, control):
    """It only went to Discord, which a new player hasn't set up."""
    game = make_game(frame_fn=lambda: np.zeros((720, 1280, 3), np.uint8))
    engine = Engine(Config(), game_factory=lambda cfg, control: game)
    engine._see_the_bars(game)
    assert "Join Bee Swarm Simulator" in game.troubles["Can't read the game"][1]
