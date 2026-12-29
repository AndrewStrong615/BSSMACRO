"""Slash commands: the connection Discord sends them over.

Discord only hands out slash commands over a socket the bot keeps open (its Gateway), so
nothing on the PC has to be reachable from the internet. Written from Discord's own docs:
https://discord.com/developers/docs/events/gateway and .../interactions/receiving-and-responding
"""

from __future__ import annotations

import json
import logging
import random
import struct
import sys
import threading
import time
from typing import TYPE_CHECKING, Callable

from .constants import FIELDS

if TYPE_CHECKING:
    from .discord_bot import DiscordBot

log = logging.getLogger(__name__)

URL = "wss://gateway.discord.gg/?v=10&encoding=json"
DISPATCH, HEARTBEAT, IDENTIFY, RECONNECT, INVALID, HELLO, HEARTBEAT_ACK = 0, 1, 2, 7, 9, 10, 11
CLOSED = 8                      # the socket's own opcode for the end of it
BAD_TOKEN = 4004
REFUSED = (BAD_TOKEN, 4010, 4011, 4012, 4013, 4014)     # connecting again won't help
ONLY_YOU = 64                   # a reply nobody else sees
FIELD = {"type": 3, "name": "name", "description": "The field, or auto for your own list",
         "required": True,
         "choices": [{"name": n.title(), "value": n} for n in ("auto", *sorted(FIELDS))]}


class Refused(Exception):
    pass


def connect(url: str):
    import websocket            # not in the standard library

    return websocket.create_connection(url, timeout=30)


def commands(told: dict[str, str]) -> list[dict]:
    return [{"name": name, "description": about, "type": 1,
             "options": [FIELD] if name == "field" else []} for name, about in told.items()]


class Gateway:
    def __init__(self, bot: DiscordBot, connect: Callable = connect):
        self.bot, self.connect = bot, connect
        self.app = ""           # the bot's application id
        self.told = False       # Discord has our commands

    def loop(self, stop: threading.Event) -> None:
        delay = 5.0
        while not stop.is_set():
            began = time.monotonic()
            try:
                self.session(stop)
            except Refused as exc:
                log.warning("No slash commands from Discord: %s.", exc)
                return
            except ImportError as exc:
                log.warning("No slash commands from Discord (%s); ! commands still work.", exc)
                return
            except Exception as exc:  # network trouble must never kill anything
                log.debug("Discord connection lost: %s", exc)
            # Discord allows 1000 connections a day, and wants a few seconds between them.
            delay = 5.0 if time.monotonic() - began > 60 else min(300.0, delay * 2)
            stop.wait(delay * random.uniform(0.8, 1.2))

    def session(self, stop: threading.Event) -> None:
        """One connection, until it ends."""
        ws = self.connect(URL)
        try:
            hello = json.loads(ws.recv_data()[1])
            every = hello["d"]["heartbeat_interval"] / 1000
            self._send(ws, IDENTIFY, {
                "token": self.bot.token, "intents": 0,
                "properties": {"os": sys.platform, "browser": "honeywise", "device": "honeywise"}})
            due, last, answered = time.monotonic() + every * random.random(), None, True
            while not stop.is_set():
                if time.monotonic() >= due:
                    if not answered:
                        return              # it's gone, without saying so
                    self._send(ws, HEARTBEAT, last)
                    due, answered = time.monotonic() + every, False
                ws.settimeout(max(0.05, min(1.0, due - time.monotonic())))
                try:
                    kind, raw = ws.recv_data()
                except TimeoutError:
                    continue
                except Exception as exc:    # the package has a class of its own for it
                    if type(exc).__name__ == "WebSocketTimeoutException":
                        continue
                    raise
                if kind == CLOSED:
                    code = struct.unpack("!H", raw[:2])[0] if len(raw) >= 2 else 0
                    if code in REFUSED:
                        raise Refused("it doesn't know this bot token" if code == BAD_TOKEN
                                      else f"it refused with code {code}")
                    return
                msg = json.loads(raw)
                last = msg.get("s") or last
                op = msg["op"]
                if op == HEARTBEAT:
                    self._send(ws, HEARTBEAT, last)
                elif op == HEARTBEAT_ACK:
                    answered = True
                elif op in (RECONNECT, INVALID):
                    return
                elif op == DISPATCH:
                    self.event(msg["t"], msg["d"])
        finally:
            ws.close()

    @staticmethod
    def _send(ws, op: int, data) -> None:
        ws.send(json.dumps({"op": op, "d": data}))

    # ------------------------------------------------------------ events
    def event(self, name: str, data: dict) -> None:
        try:
            if name == "READY":
                self.app = data["application"]["id"]
                if not self.told:
                    self._tell_commands()
            elif name == "INTERACTION_CREATE" and data.get("type") == 2:
                self.command(data)
        except Exception as exc:
            log.warning("Discord bot: %s: %s", name, exc)

    def _tell_commands(self) -> None:
        """Only in the server with the bot's channel, where they show up at once."""
        from .discord_bot import COMMANDS

        guild = self.bot.call("GET", f"/channels/{self.bot.channel}")["guild_id"]
        self.bot.call("PUT", f"/applications/{self.app}/guilds/{guild}/commands",
                      commands(COMMANDS))
        self.told = True
        log.info("Connected to Discord. Try /help in the bot's channel.")

    def command(self, data: dict) -> None:
        user = str(((data.get("member") or data).get("user") or {}).get("id"))
        answer = f"/interactions/{data['id']}/{data['token']}/callback"
        no = ("Only the macro's owner can do that." if user not in self.bot.allowed else
              f"Use the commands in <#{self.bot.channel}>."
              if str(data.get("channel_id")) != self.bot.channel else "")
        if no:
            self.bot.call("POST", answer, {"type": 4, "data": {"content": no, "flags": ONLY_YOU}})
            return
        # An answer has to come within 3 seconds, and a screenshot can take longer.
        self.bot.call("POST", answer, {"type": 5})

        def reply(text: str, image=None) -> None:
            self.bot.call("PATCH", f"/webhooks/{self.app}/{data['token']}/messages/@original",
                          self.bot.message(text), image)
        options = data["data"].get("options") or [{}]
        self.bot.obey(data["data"]["name"], str(options[0].get("value", "")), reply)


