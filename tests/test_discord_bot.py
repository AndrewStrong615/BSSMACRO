"""The two-way Discord bot, with a fake Discord API."""

import json
import re
import struct
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from bssmacro.config import Config
from bssmacro.discord_bot import COMMANDS, DiscordBot
from bssmacro.discord_gateway import Gateway, Refused
from bssmacro.webhook import Webhook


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


def test_the_log_keeps_the_way_into_a_private_server_to_itself():
    bot, api = make_bot()
    bot.logs.lines.append("Launching roblox://placeID=1&linkCode=secret")
    bot.handle(msg(1, "!logs"))
    assert "Launching" in api.sent[-1][0] and "secret" not in api.sent[-1][0]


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
    from bssmacro.config import FieldSlot
    from bssmacro.tasks.gather import GatherTask

    cfg = Config()
    cfg.gather.fields = [FieldSlot(name="pine tree", style="hop"),
                         FieldSlot(name="rose")]
    game = make_game(cfg)
    task = GatherTask()
    game.field_override = "rose"
    assert task.next_slot(game).name == "rose"
    game.field_override = "clover"
    slot = task.next_slot(game)
    assert slot.name == "clover" and slot.style == "hop"
    assert cfg.gather.fields[0].name == "pine tree"   # preset untouched


def test_bot_off_without_settings():
    assert DiscordBot.for_settings(Config().discord) is None


# ----------------------------------------------------------- slash commands
class Socket:
    """Discord's end of the gateway: says these things, then hangs up."""

    def __init__(self, *says, code=1000):
        self.says = [json.dumps({"op": 10, "d": {"heartbeat_interval": 41250}}),
                     *map(json.dumps, says)]
        self.code, self.got, self.closed = code, [], False

    def recv_data(self):
        if self.says:
            return 1, self.says.pop(0).encode()
        return 8, struct.pack("!H", self.code)

    def send(self, text):
        self.got.append(json.loads(text))

    def settimeout(self, _seconds):
        pass

    def close(self):
        self.closed = True


class FakeRest:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, body, headers):
        assert headers["Authorization"] == "Bot tok"
        path = url.removeprefix("https://discord.com/api/v10")
        if headers["Content-Type"].startswith("multipart"):
            start = body.index(b"{")
            body = body[start:body.index(b"\r\n", start)]
            path += " +picture"
        self.calls.append((method, path, json.loads(body) if body else None))
        return {"guild_id": "7"} if method == "GET" else None


READY = {"op": 0, "s": 1, "t": "READY", "d": {"application": {"id": "9"}}}


def slash(name, value=None, user="42", channel="100"):
    options = [{"name": "name", "value": value}] if value else []
    return {"op": 0, "s": 2, "t": "INTERACTION_CREATE", "d": {
        "id": "5", "token": "it", "type": 2, "channel_id": channel,
        "member": {"user": {"id": user}}, "data": {"name": name, "options": options}}}


def play(engine, *says, code=1000):
    rest, ws = FakeRest(), Socket(*says, code=code)
    bot = DiscordBot("tok", "100", ["42"], http=rest)
    bot.engine = engine
    gate = Gateway(bot, connect=lambda _url: ws)
    try:
        gate.session(threading.Event())
    finally:
        assert ws.closed
    return rest.calls, ws, gate


def test_slash_commands_are_registered_and_answered(make_game):
    game = make_game(frame_fn=lambda: np.zeros((50, 80, 3), np.uint8))
    game.stats.add("Trips", 3)
    eng = FakeEngine(game)
    calls, ws, _ = play(eng, READY, slash("pause"), slash("field", "rose"), slash("report"))
    assert ws.got[0]["op"] == 2 and ws.got[0]["d"]["token"] == "tok"
    told = next(c for c in calls if c[0] == "PUT")
    assert told[1] == "/applications/9/guilds/7/commands"
    assert {c["name"] for c in told[2]} == set(COMMANDS)
    assert all(re.fullmatch(r"[a-z]{1,32}", c["name"]) and 1 <= len(c["description"]) <= 100
               and all(len(o["choices"]) <= 25 for o in c["options"]) for c in told[2])
    assert ("POST", "/interactions/5/it/callback", {"type": 5}) in calls
    answers = [c for c in calls if c[0] == "PATCH"]
    assert answers[0][1] == "/webhooks/9/it/messages/@original"
    assert answers[0][2]["content"] == "Paused." and eng.control.paused
    assert game.field_override == "rose"
    assert answers[2][1].endswith("+picture") and "Trips: 3" in answers[2][2]["content"]
    assert game.stats.last_hour_counters["Trips"] == 3      # the hourly one still gets it


def test_slash_commands_only_for_the_owner_and_only_in_the_channel(make_game):
    eng = FakeEngine(make_game())
    calls, _, _ = play(eng, slash("stop", user="999"), slash("stop", channel="101"))
    assert eng.calls == [] and len(calls) == 2
    assert all(c[2]["type"] == 4 and c[2]["data"]["flags"] == 64 for c in calls)


def test_the_gateway_answers_heartbeats_and_gives_up_on_a_bad_token():
    _, ws, _ = play(None, READY, {"op": 1, "d": None}, {"op": 11}, {"op": 7})
    assert {"op": 1, "d": 1} in ws.got
    with pytest.raises(Refused):
        play(None, code=4004)


def test_taking_the_settings_away_stops_the_bot(monkeypatch):
    bot, _ = make_bot()
    monkeypatch.setattr(DiscordBot, "_shared", bot)
    assert DiscordBot.for_settings(Config().discord) is None
    assert bot._stop.is_set() and DiscordBot._shared is None


# ---------------------------------------------------- channels and pings
def test_reports_and_problems_can_have_their_own_channel():
    d = Config().discord
    assert not Webhook.for_settings(d).enabled
    d.webhook_url = "https://discord.com/api/webhooks/x"
    d.reports_channel_id, d.problems_channel_id = "11", "12"
    hook = Webhook.for_settings(d)          # no bot to post there
    assert {hook.target(k)[0] for k in ("", "report", "problem")} == {d.webhook_url}
    d.bot_token, d.bot_channel_id = "tok", "10"
    hook = Webhook.for_settings(d)
    assert hook.target("")[0] == d.webhook_url and "Authorization" not in hook.target("")[1]
    assert hook.target("report")[0].endswith("/channels/11/messages")
    assert hook.target("problem")[0].endswith("/channels/12/messages")
    d.webhook_url, d.problems_channel_id = "", ""
    hook = Webhook.for_settings(d)
    assert hook.target("")[0] == hook.target("problem")[0]
    assert hook.target("")[0].endswith("/channels/10/messages")


def test_a_message_goes_where_its_kind_belongs_and_pings_if_asked(make_game, monkeypatch):
    game = make_game()
    d = game.cfg.discord
    d.bot_token, d.bot_channel_id, d.problems_channel_id, d.ping_user_id = "tok", "10", "12", "42"
    game.webhook = Webhook.for_settings(d)
    sent = []
    done = threading.Event()

    def post(target, title, _text, _level, _image, ping):
        sent.append((title, target[0].split("/")[-2], ping))
        if len(sent) == 4:
            done.set()
    monkeypatch.setattr(game.webhook, "_post", post)
    game.notify("Rejoining", level="warn", ping="disconnect")
    game.notify("Died in a field", level="warn", ping="death")
    game.notify("Macro stopped", level="warn", kind="report")
    game.notify("Rejoined", level="good")
    assert done.wait(5)
    assert sent == [("Rejoining", "12", True), ("Died in a field", "12", False),
                    ("Macro stopped", "10", False), ("Rejoined", "10", False)]
