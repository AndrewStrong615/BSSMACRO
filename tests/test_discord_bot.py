"""The two-way Discord bot, with a fake Discord API."""

import json
from types import SimpleNamespace

import numpy as np

from bssmacro.discord_bot import DiscordBot


class FakeDiscord:
    def __init__(self):
        self.inbox = []      # messages the channel returns
        self.sent = []       # (content, has_image)

    def __call__(self, method, url, body, headers):
        assert headers["Authorization"] == "Bot tok"
        if method == "GET":
            after = int(url.split("after=")[1]) if "after=" in url else 0
            return [m for m in self.inbox if int(m["id"]) > after]
        if headers["Content-Type"].startswith("multipart"):
            start = body.index(b"{")
            payload = json.loads(body[start:body.index(b"\r\n", start)])
            self.sent.append((payload["content"], True))
        else:
            self.sent.append((json.loads(body)["content"], False))


def msg(i, text, user="42", bot=False):
    return {"id": str(i), "content": text, "author": {"id": user, "bot": bot}}


class FakeEngine:
    def __init__(self, game=None):
        self.game = game
        self.control = SimpleNamespace(paused=False)
        self.running = game is not None
        self.calls = []

    def pause(self):
        self.control.paused = not self.control.paused
        self.calls.append("pause")

    def start(self):
        self.running = True
        self.calls.append("start")

    def stop(self):
        self.running = False
        self.calls.append("stop")


def make_bot():
    api = FakeDiscord()
    bot = DiscordBot("tok", "100", ["42"], http=api)
    return bot, api


def test_first_poll_skips_history_then_answers_new_commands():
    bot, api = make_bot()
    api.inbox = [msg(1, "!stop")]
    assert bot.fetch() == []           # old message is ignored
    api.inbox.append(msg(2, "!help"))
    new = bot.fetch()
    assert [m["id"] for m in new] == ["2"]
    bot.handle(new[0])
    assert "commands" in api.sent[-1][0]


def test_only_allowed_users_can_command():
    bot, api = make_bot()
    bot.engine = FakeEngine(SimpleNamespace(stats=None))
    assert bot.handle(msg(5, "!pause", user="999")) is None
    assert bot.handle(msg(6, "!pause", user="42", bot=True)) is None
    assert bot.handle(msg(7, "hello", user="42")) is None
    assert api.sent == [] and bot.engine.calls == []


def test_status_screenshot_pause_resume_and_field(make_game):
    game = make_game(frame_fn=lambda: np.zeros((50, 80, 3), np.uint8))
    bot, api = make_bot()
    bot.engine = eng = FakeEngine(game)

    bot.handle(msg(1, "!status"))
    assert "Runtime" in api.sent[-1][0] and "running" in api.sent[-1][0]
    bot.handle(msg(2, "!ss"))
    assert api.sent[-1][1] is True
    bot.handle(msg(3, "!pause"))
    assert eng.control.paused and api.sent[-1][0] == "Paused."
    bot.handle(msg(4, "!pause"))               # already paused: no toggle
    assert eng.calls == ["pause"]
    bot.handle(msg(5, "!resume"))
    assert not eng.control.paused

    bot.handle(msg(6, "!field Rose"))
    assert game.field_override == "rose"
    bot.handle(msg(7, "!field moon"))
    assert "Unknown field" in api.sent[-1][0] and game.field_override == "rose"
    bot.handle(msg(8, "!field auto"))
    assert game.field_override is None
    bot.handle(msg(9, "!dance"))
    assert "Unknown command" in api.sent[-1][0]


def test_start_when_stopped():
    bot, api = make_bot()
    bot.engine = eng = FakeEngine(None)
    bot.handle(msg(1, "!start"))
    assert eng.calls == ["start"] and api.sent[-1][0] == "Started."


def test_field_override_picks_that_field(make_game):
    from bssmacro.config import Config, FieldSlot
    from bssmacro.tasks.gather import GatherTask

    cfg = Config()
    cfg.gather.fields = [FieldSlot(name="pine tree", pattern="xsnake"),
                         FieldSlot(name="rose")]
    game = make_game(cfg)
    task = GatherTask()
    game.field_override = "rose"
    assert task.next_slot(game).name == "rose"
    game.field_override = "clover"
    slot = task.next_slot(game)
    assert slot.name == "clover" and slot.pattern == "xsnake"
    assert cfg.gather.fields[0].name == "pine tree"   # preset untouched


def test_bot_off_without_settings():
    from bssmacro.config import Config

    assert DiscordBot.for_settings(Config().discord) is None
