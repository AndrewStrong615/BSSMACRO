"""Two-way Discord bot: control the macro from your phone.

Revolution and Natro both let you send commands to the macro from Discord.
This bot uses Discord's plain REST API (standard library only, no gateway):
it polls one channel every few seconds and answers commands from the user ids
you allow. Nobody else's messages do anything.

Setup (once): create an application at https://discord.com/developers,
add a bot, turn on **Message Content Intent**, invite it to your server with
Send Messages, Read Message History and Attach Files, then put its token,
the channel id and your user id in the Discord settings.

Commands: ``!help``, ``!status``, ``!ss`` (screenshot), ``!pause``,
``!resume``, ``!stop``, ``!start``, ``!field <name>``, ``!logs``.
"""

from __future__ import annotations

import collections
import io
import json
import logging
import threading
import time
import urllib.error
import urllib.request
import uuid
from typing import Any, Callable

log = logging.getLogger(__name__)

API = "https://discord.com/api/v10"
PREFIX = "!"
HELP = (
    "**Honeywise Macro commands**\n"
    "`!status`: runtime, current task and counts\n"
    "`!ss`: screenshot of the game\n"
    "`!pause` / `!resume`: pause or resume the macro\n"
    "`!stop` / `!start`: stop or start the macro\n"
    "`!field <name>`: gather only in this field (`!field auto` to undo)\n"
    "`!logs`: the last log lines"
)


class LogTail(logging.Handler):
    """Keeps the last lines of the log for ``!logs``."""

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
    """Polls a channel and runs commands against the current engine."""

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

    def close(self) -> None:
        self._stop.set()
        logging.getLogger().removeHandler(self.logs)

    # ------------------------------------------------------------ REST
    def _headers(self, content_type: str = "application/json") -> dict:
        return {"Authorization": f"Bot {self.token}", "Content-Type": content_type,
                "User-Agent": "DiscordBot (https://github.com, 1.0) HoneywiseMacro"}

    def fetch(self) -> list[dict]:
        url = f"{API}/channels/{self.channel}/messages?limit=20"
        if self.last_id:
            url += f"&after={self.last_id}"
        msgs = self.http("GET", url, None, self._headers()) or []
        msgs = sorted(msgs, key=lambda m: int(m["id"]))
        if self.last_id is None:
            # First poll: skip old history, only answer new commands.
            if msgs:
                self.last_id = msgs[-1]["id"]
            return []
        if msgs:
            self.last_id = msgs[-1]["id"]
        return msgs

    def reply(self, text: str, image=None) -> None:
        url = f"{API}/channels/{self.channel}/messages"
        payload = {"content": text[:1900], "allowed_mentions": {"parse": []}}
        if image is None:
            self.http("POST", url, json.dumps(payload).encode(), self._headers())
            return
        from PIL import Image

        buf = io.BytesIO()
        Image.fromarray(image).save(buf, format="PNG")
        boundary = uuid.uuid4().hex
        body = b"".join([
            f"--{boundary}\r\n".encode(),
            b'Content-Disposition: form-data; name="payload_json"\r\n',
            b"Content-Type: application/json\r\n\r\n", json.dumps(payload).encode(), b"\r\n",
            f"--{boundary}\r\n".encode(),
            b'Content-Disposition: form-data; name="files[0]"; filename="screen.png"\r\n',
            b"Content-Type: image/png\r\n\r\n", buf.getvalue(), b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ])
        self.http("POST", url, body,
                  self._headers(f"multipart/form-data; boundary={boundary}"))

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
                    log.warning("Discord bot: token or channel permissions rejected (%s); "
                                "bot stopped", exc.code)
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
        cmd, arg = cmd.lower(), arg.strip()
        try:
            return self.run(cmd, arg)
        except Exception as exc:
            log.exception("Discord command failed")
            self.reply(f"`!{cmd}` failed: {type(exc).__name__}: {exc}")
            return "error"

    def run(self, cmd: str, arg: str) -> str:
        eng = self.engine
        game = getattr(eng, "game", None)
        if cmd == "help":
            self.reply(HELP)
        elif cmd == "status":
            if game is None:
                self.reply("The macro isn't running.")
            else:
                state = "paused" if eng.control.paused else (
                    "running" if eng.running else "stopped")
                self.reply(f"**{state}**\n```\n{game.stats.summary()}\n```")
        elif cmd in ("ss", "screenshot"):
            if game is None:
                self.reply("The macro isn't running, so there's no game window to capture.")
            else:
                self.reply("Screenshot", image=game.grab())
        elif cmd == "pause":
            if eng and eng.running and not eng.control.paused:
                eng.pause()
            self.reply("Paused." if eng and eng.running else "The macro isn't running.")
        elif cmd == "resume":
            if eng and eng.running and eng.control.paused:
                eng.pause()
            self.reply("Resumed." if eng and eng.running else "The macro isn't running.")
        elif cmd == "stop":
            if eng and eng.running:
                threading.Thread(target=eng.stop, daemon=True).start()
                self.reply("Stopping.")
            else:
                self.reply("The macro isn't running.")
        elif cmd == "start":
            if eng is None:
                self.reply("Open the macro on your PC first.")
            elif eng.running:
                self.reply("Already running.")
            else:
                eng.start()
                self.reply("Started.")
        elif cmd == "field":
            self.reply(self._set_field(arg))
        elif cmd == "logs":
            lines = "\n".join(self.logs.lines) or "No log lines yet."
            self.reply(f"```\n{lines[-1800:]}\n```")
        else:
            self.reply(f"Unknown command `!{cmd}`. Try `!help`.")
            return "unknown"
        return cmd

    def _set_field(self, name: str) -> str:
        from .constants import FIELDS

        name = name.lower().strip()
        game = getattr(self.engine, "game", None)
        if game is None:
            return "The macro isn't running."
        if name in ("", "auto", "rotation"):
            game.field_override = None
            return "Back to the normal field rotation."
        if name not in FIELDS:
            return f"Unknown field `{name}`. Fields: " + ", ".join(sorted(FIELDS))
        game.field_override = name
        return (f"Gathering in **{name}** from the next trip. "
                "`!field auto` goes back to the rotation.")


def wait_for(cond: Callable[[], bool], timeout: float = 2.0) -> bool:
    """Small helper for tests."""
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()
