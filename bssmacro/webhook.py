"""Messages to Discord, with optional screenshots.

They go to a webhook, which has one channel. With a bot (``discord_bot.py``), reports and
problems can each have a channel of their own, and without a webhook the bot posts
everything, as in Revolution Macro's Bot mode.

Uses only the standard library. Sending happens on a background thread so a
slow network never stalls the macro.
"""

from __future__ import annotations

import io
import json
import logging
import queue
import threading
import time
import urllib.error
import urllib.request
import uuid

import numpy as np

log = logging.getLogger(__name__)

API = "https://discord.com/api/v10"
PICTURE_WIDE = 1920
TRIES, LONGEST_WAIT = 3, 60.0       # to send a message; s between two of them at most
WAITING = 20                        # messages, when Discord can't be reached: then the oldest go
COLORS = {"info": 0x3498DB, "good": 0x2ECC71, "warn": 0xF1C40F, "bad": 0xE74C3C}


def bot_headers(token: str) -> dict:
    return {"Authorization": f"Bot {token}",
            "User-Agent": "DiscordBot (https://github.com, 1.0) HoneywiseMacro"}


def encode(payload: dict, image: np.ndarray | None = None) -> tuple[bytes, str]:
    """The body of a message and its content type, with a picture attached if there is one."""
    if image is None:
        return json.dumps(payload).encode(), "application/json"
    from PIL import Image

    # Discord turns down more than 10 MB, words and all: a 4K window is over that as a PNG.
    buf, picture = io.BytesIO(), Image.fromarray(image)
    picture.thumbnail((PICTURE_WIDE, PICTURE_WIDE))
    picture.save(buf, format="JPEG", quality=85)
    boundary = uuid.uuid4().hex
    return b"".join([
        f"--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="payload_json"\r\n',
        b"Content-Type: application/json\r\n\r\n", json.dumps(payload).encode(), b"\r\n",
        f"--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="files[0]"; filename="screen.jpg"\r\n',
        b"Content-Type: image/jpeg\r\n\r\n", buf.getvalue(), b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ]), f"multipart/form-data; boundary={boundary}"


class Webhook:
    """``channels``: the ids of the bot's channels for a "report", a "problem" and
    everything else ("")."""

    def __init__(self, url: str = "", ping_user_id: str = "", screenshots: bool = True,
                 bot_token: str = "", channels: dict[str, str] | None = None):
        self.url = url.strip()
        self.ping = ping_user_id.strip()
        self.screenshots = screenshots
        self.token = bot_token.strip()
        self.channels = {k: v.strip() for k, v in (channels or {}).items() if v.strip().isdigit()}
        self._q: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None

    @classmethod
    def for_settings(cls, discord) -> Webhook:
        return cls(discord.webhook_url, discord.ping_user_id, discord.send_screenshots,
                   discord.bot_token, {"": discord.bot_channel_id,
                                       "report": discord.reports_channel_id,
                                       "problem": discord.problems_channel_id})

    def target(self, kind: str) -> tuple[str, dict] | None:
        """Where a message of this kind goes, and the headers for it."""
        hook = self.url.startswith("https://")
        channel = self.channels.get(kind) if kind else ""
        channel = channel or (not hook and self.channels.get(""))
        if self.token and channel:
            return f"{API}/channels/{channel}/messages", bot_headers(self.token)
        return (self.url, {"User-Agent": "HoneywiseMacro"}) if hook else None

    @property
    def enabled(self) -> bool:
        return any(self.target(kind) for kind in ("", "report", "problem"))

    def send(self, title: str, description: str = "", level: str = "info",
             image: np.ndarray | None = None, ping: bool = False, kind: str = "") -> None:
        """``kind``: "report", or else it's a "problem" if ``level`` says so."""
        target = self.target(kind or ("problem" if level in ("warn", "bad") else ""))
        if target is None:
            return
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._worker, daemon=True)
            self._thread.start()
        while self._q.qsize() >= WAITING:
            try:
                log.warning("Couldn't send “%s” to Discord in time.", self._q.get_nowait()[1])
            except queue.Empty:
                break
        self._q.put((target, title, description, level,
                     image if self.screenshots else None, ping))

    def _worker(self) -> None:
        while True:
            item = self._q.get()
            try:
                self._deliver(item)
            except Exception as exc:  # network trouble must never kill the macro
                log.warning("Couldn't send “%s” to Discord: %s", item[1], exc)

    def _deliver(self, item, wait=time.sleep) -> None:
        """Send it, again if Discord is busy or can't be reached."""
        for attempt in range(1, TRIES + 1):
            try:
                return self._post(*item)
            except urllib.error.HTTPError as exc:
                if exc.code != 429 and exc.code < 500 or attempt == TRIES:
                    raise
                after = exc.headers.get("Retry-After") if exc.headers else None
            except OSError:
                if attempt == TRIES:
                    raise
                after = None
            try:
                seconds = float(after or 2.0 * attempt)
            except ValueError:
                seconds = 2.0 * attempt
            wait(min(LONGEST_WAIT, max(0.5, seconds)))

    def build_payload(self, title: str, description: str, level: str,
                      has_image: bool, ping: bool) -> dict:
        embed = {"title": title, "description": description[:4000],
                 "color": COLORS.get(level, COLORS["info"])}
        if has_image:
            embed["image"] = {"url": "attachment://screen.jpg"}
        payload = {"embeds": [embed], "username": "Honeywise Macro"}
        if ping and self.ping:
            payload["content"] = f"<@{self.ping}>"
        return payload

    def _post(self, target, title, description, level, image, ping) -> None:
        url, headers = target
        body, kind = encode(self.build_payload(title, description, level, image is not None,
                                               ping), image)
        req = urllib.request.Request(url, data=body, headers={**headers, "Content-Type": kind},
                                     method="POST")
        with urllib.request.urlopen(req, timeout=15):
            pass
