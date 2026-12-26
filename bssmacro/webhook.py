"""Discord webhook notifications, with optional screenshots.

Uses only the standard library. Sending happens on a background thread so a
slow network never stalls the macro.
"""

from __future__ import annotations

import io
import json
import logging
import queue
import threading
import urllib.request
import uuid

import numpy as np

log = logging.getLogger(__name__)

COLORS = {"info": 0x3498DB, "good": 0x2ECC71, "warn": 0xF1C40F, "bad": 0xE74C3C}


class Webhook:
    def __init__(self, url: str = "", ping_user_id: str = "", screenshots: bool = True):
        self.url = url.strip()
        self.ping = ping_user_id.strip()
        self.screenshots = screenshots
        self._q: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None

    @property
    def enabled(self) -> bool:
        return self.url.startswith("https://")

    def send(self, title: str, description: str = "", level: str = "info",
             image: np.ndarray | None = None, ping: bool = False) -> None:
        if not self.enabled:
            return
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._worker, daemon=True)
            self._thread.start()
        self._q.put((title, description, level,
                     image if self.screenshots else None, ping))

    def _worker(self) -> None:
        while True:
            item = self._q.get()
            try:
                self._post(*item)
            except Exception as exc:  # network trouble must never kill the macro
                log.warning("Discord webhook failed: %s", exc)

    def build_payload(self, title: str, description: str, level: str,
                      has_image: bool, ping: bool) -> dict:
        embed = {"title": title, "description": description[:4000],
                 "color": COLORS.get(level, COLORS["info"])}
        if has_image:
            embed["image"] = {"url": "attachment://screen.png"}
        payload = {"embeds": [embed], "username": "Honeywise Macro"}
        if ping and self.ping:
            payload["content"] = f"<@{self.ping}>"
        return payload

    def _post(self, title, description, level, image, ping) -> None:
        payload = self.build_payload(title, description, level, image is not None, ping)
        if image is None:
            body = json.dumps(payload).encode()
            headers = {"Content-Type": "application/json"}
        else:
            from PIL import Image

            buf = io.BytesIO()
            Image.fromarray(image).save(buf, format="PNG")
            boundary = uuid.uuid4().hex
            body = b"".join([
                f"--{boundary}\r\n".encode(),
                b'Content-Disposition: form-data; name="payload_json"\r\n',
                b"Content-Type: application/json\r\n\r\n",
                json.dumps(payload).encode(), b"\r\n",
                f"--{boundary}\r\n".encode(),
                b'Content-Disposition: form-data; name="files[0]"; filename="screen.png"\r\n',
                b"Content-Type: image/png\r\n\r\n",
                buf.getvalue(), b"\r\n",
                f"--{boundary}--\r\n".encode(),
            ])
            headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
        req = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
        req.add_header("User-Agent", "HoneywiseMacro")
        with urllib.request.urlopen(req, timeout=15):
            pass
