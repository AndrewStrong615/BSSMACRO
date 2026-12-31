"""Two-way Discord bot: control the macro from your phone.

Revolution and Natro both let you send commands to the macro from Discord. The commands
are slash commands (``/status``), which come in over ``discord_gateway.py``. The same
ones also work as plain messages (``!status``): for those this polls the bot's channel
every few seconds. Only the user ids you allow are obeyed.

Setup (once): see "Discord bot" in the README. Plain messages also need **Message
Content Intent** switched on for the bot; slash commands don't.
"""

from __future__ import annotations

import collections
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from . import watch
from .discord_gateway import Gateway
from .webhook import API, bot_headers, encode

log = logging.getLogger(__name__)

PREFIX = "!"
COMMANDS = {
    "help": "What you can ask for",
    "status": "Runtime, what it's doing and counts",
    "report": "The hourly report, now, with a picture",
    "screenshot": "A picture of the game",
    "pause": "Pause the macro",
    "resume": "Go on after a pause",
    "stop": "Stop the macro",
    "start": "Start the macro",
    "field": "Gather only in this field, or auto for your own list",
    "logs": "The last log lines",
}
HELP = "**Honeywise Macro commands**\n" + "\n".join(
    f"`/{name}`: {about}" for name, about in COMMANDS.items())
Reply = Callable[..., None]


class LogTail(logging.Handler):
    """Keeps the last lines of the log for ``/logs``."""

    def __init__(self, size: int = 15):
        super().__init__(logging.INFO)
        self.lines: collections.deque[str] = collections.deque(maxlen=size)
        self.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))

    def emit(self, record) -> None:
        try:
            self.lines.append(self.format(record))
        except Exception:
            pass


Http = Callable[[str, str, bytes | None, dict], Any]


def _urllib_http(method: str, url: str, body: bytes | None, headers: dict) -> Any:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = resp.read()
    return json.loads(data) if data else None


class DiscordBot:
    """Runs commands against the current engine."""

    POLL_SECONDS = 4.0
    _shared: "DiscordBot | None" = None

    def __init__(self, token: str, channel_id: str, allowed_users: list[str],
                 http: Http | None = None):
        self.token = token.strip()
        self.channel = channel_id.strip()
        self.allowed = {u.strip() for u in allowed_users if u and u.strip()}
        self.http = http or _urllib_http
        self.engine = None
        self.last_id: str | None = None
        self.logs = LogTail()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    # ------------------------------------------------------------ setup
    @classmethod
    def for_settings(cls, discord) -> "DiscordBot | None":
        """The one bot for these settings, started if needed (or None if unset)."""
        token = getattr(discord, "bot_token", "").strip()
        channel = getattr(discord, "bot_channel_id", "").strip()
        if not token or not channel:
            if cls._shared is not None:         # it was set up until now
                cls._shared.close()
                cls._shared = None
            return None
        users = list(getattr(discord, "bot_allowed_users", [])) + [discord.ping_user_id]
        bot = cls._shared
        if bot is None or bot.token != token or bot.channel != channel:
            if bot is not None:
                bot.close()
            bot = cls(token, channel, users)
            cls._shared = bot
        bot.allowed = {u.strip() for u in users if u and u.strip()}
        bot.start()
        return bot

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.channel and self.allowed)

    def start(self) -> None:
        if not self.enabled:
            log.warning("Discord bot needs a token, a channel id and your user id")
            return
        if self._thread and self._thread.is_alive():
            return
        if not any(isinstance(h, LogTail) for h in logging.getLogger().handlers):
            logging.getLogger().addHandler(self.logs)
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="discord-bot", daemon=True)
        self._thread.start()
        threading.Thread(target=Gateway(self).loop, args=(self._stop,), name="discord-slash",
                         daemon=True).start()

    def close(self) -> None:
        self._stop.set()
        logging.getLogger().removeHandler(self.logs)

    # ------------------------------------------------------------ REST
    def call(self, method: str, path: str, payload: Any = None, image=None) -> Any:
        body, kind = (None, "application/json") if payload is None else encode(payload, image)
        return self.http(method, API + path, body,
                         {**bot_headers(self.token), "Content-Type": kind})

    def fetch(self) -> list[dict]:
        path = f"/channels/{self.channel}/messages?limit=20"
        if self.last_id:
            path += f"&after={self.last_id}"
        msgs = self.call("GET", path) or []
        msgs = sorted(msgs, key=lambda m: int(m["id"]))
        if self.last_id is None:
            # First poll: skip old history, only answer new commands.
            if msgs:
                self.last_id = msgs[-1]["id"]
            return []
        if msgs:
            self.last_id = msgs[-1]["id"]
        return msgs

    @staticmethod
    def message(text: str) -> dict:
        return {"content": text[:1900], "allowed_mentions": {"parse": []}}

    def reply(self, text: str, image=None) -> None:
        self.call("POST", f"/channels/{self.channel}/messages", self.message(text), image)

    # ------------------------------------------------------------ loop
    def _loop(self) -> None:
        delay = self.POLL_SECONDS
        while not self._stop.is_set():
            try:
                for msg in self.fetch():
                    self.handle(msg)
                delay = self.POLL_SECONDS
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403):
                    log.warning("Discord bot: token or channel permissions rejected (%s), so it "
                                "can't read ! commands", exc.code)
                    return
                delay = min(60.0, delay * 2)
                log.debug("Discord bot poll failed: %s", exc)
            except Exception as exc:  # network trouble must never kill anything
                delay = min(60.0, delay * 2)
                log.debug("Discord bot poll failed: %s", exc)
            self._stop.wait(delay)

    def handle(self, msg: dict) -> str | None:
        """Run one message if it is a command from an allowed user."""
        author = msg.get("author", {})
        if author.get("bot") or str(author.get("id")) not in self.allowed:
            return None
        text = (msg.get("content") or "").strip()
        if not text.startswith(PREFIX):
            return None
        cmd, _, arg = text[len(PREFIX):].partition(" ")
        return self.obey(cmd.lower(), arg.strip(), self.reply)

    def obey(self, cmd: str, arg: str, reply: Reply) -> str:
        """Run a command of somebody who may."""
        try:
            return self.run(cmd, arg, reply)
        except Exception as exc:
            log.exception("Discord command failed")
            reply(f"`{cmd}` failed: {type(exc).__name__}: {exc}")
            return "error"

    def run(self, cmd: str, arg: str, reply: Reply) -> str:
        eng = self.engine
        game = getattr(eng, "game", None)
        if cmd == "help":
            reply(HELP)
        elif cmd == "status":
            if game is None:
                reply("The macro isn't running.")
            else:
                state = "paused" if eng.control.paused else (
                    "running" if eng.running else "stopped")
                reply(f"**{state}**\n```\n{game.stats.summary()}\n```")
        elif cmd == "report":
            if game is None:
                reply("Nothing to report: the macro hasn't run since you opened it.")
            else:
                text = f"**Report**\n```\n{game.stats.report()[:1800]}\n```"
                try:
                    picture = game.grab()
                except Exception as exc:    # the game may be closed; the numbers still help
                    log.info("No picture for the report: %s", exc)
                    picture = None
                reply(text, image=picture)
        elif cmd in ("ss", "screenshot"):
            if game is None:
                reply("The macro isn't running, so there's no game window to capture.")
            else:
                reply("Screenshot", image=game.grab())
        elif cmd == "pause":
            if eng and eng.running and not eng.control.paused:
                eng.pause()
            reply("Paused." if eng and eng.running else "The macro isn't running.")
        elif cmd == "resume":
            if eng and eng.running and eng.control.paused:
                eng.pause()
            reply("Resumed." if eng and eng.running else "The macro isn't running.")
        elif cmd == "stop":
            if eng and eng.running:
                threading.Thread(target=eng.stop, daemon=True).start()
                reply("Stopping.")
            else:
                reply("The macro isn't running.")
        elif cmd == "start":
            if eng is None:
                reply("Open the macro on your PC first.")
            elif eng.running:
                reply("Already running.")
            else:
                eng.start()
                reply("Started.")
        elif cmd == "field":
            reply(self._set_field(arg))
        elif cmd == "logs":
            lines = "\n".join(map(watch.clean, self.logs.lines)) or "No log lines yet."
            reply(f"```\n{lines[-1800:]}\n```")
        else:
            reply(f"Unknown command `{cmd}`. Try `/help`.")
            return "unknown"
        return cmd

    def _set_field(self, name: str) -> str:
        from .constants import FIELDS, is_open

        name = name.lower().strip()
        game = getattr(self.engine, "game", None)
        if game is None:
            return "The macro isn't running."
        if name in ("", "auto", "rotation"):
            game.field_override = None
            return "Back to the normal field rotation."
        if name not in FIELDS:
            return f"Unknown field `{name}`. Fields: " + ", ".join(sorted(FIELDS))
        if not is_open(name, game.cfg.character.hive_bees):
            return (f"**{name}** opens at {FIELDS[name]['zone']} bees, and the macro is set to "
                    f"{game.cfg.character.hive_bees}.")
        game.field_override = name
        return (f"Gathering in **{name}** from the next trip. "
                "`/field auto` goes back to the rotation.")


def wait_for(cond: Callable[[], bool], timeout: float = 2.0) -> bool:
    """Small helper for tests."""
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()
