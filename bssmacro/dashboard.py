"""Live view: the web page in ``web/``, from this PC, with Pause and Stop on it.

The window opens it, at http://localhost:8765. To watch from your phone on the same
Wi-Fi, turn on ``dashboard.lan``; the page then needs a key, which is in the address the
window shows for the phone (``http://<pc-ip>:8765/?key=...``).
Standard library only. For the page that opens from anywhere, see ``watch.py``.
"""

from __future__ import annotations

import json
import logging
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .watch import picture

log = logging.getLogger(__name__)

WEB = Path(__file__).parent / "web"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".woff2": "font/woff2", ".png": "image/png",
         ".jpg": "image/jpeg"}


def _own_ip() -> str:
    """This PC's address on the Wi-Fi. Nothing is sent: it only asks which way out it'd take."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return "localhost"


class Dashboard:
    _shared: "Dashboard | None" = None

    def __init__(self, port: int = 8765, lan: bool = False):
        self.port = port
        self.lan = lan
        self.key = secrets.token_urlsafe(8) if lan else ""
        self.engine = None
        self.server: ThreadingHTTPServer | None = None
        self.view = None        # what the page shows (watch.View)
        self._shot: tuple[float, bytes] = (0.0, b"")

    @classmethod
    def for_settings(cls, settings) -> "Dashboard | None":
        if not getattr(settings, "enabled", False):
            return None
        dash = cls._shared
        if dash is None or dash.port != settings.port or dash.lan != settings.lan:
            if dash is not None:
                dash.close()
            dash = cls(settings.port, settings.lan)
            if not dash.start():
                return None
            cls._shared = dash
        return dash

    # ---------------------------------------------------------------- server
    def start(self) -> bool:
        host = "0.0.0.0" if self.lan else "127.0.0.1"
        dash = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # keep the macro log clean
                pass

            def do_GET(self):
                dash.handle(self, "GET")

            def do_POST(self):
                dash.handle(self, "POST")

        try:
            self.server = ThreadingHTTPServer((host, self.port), Handler)
        except OSError as exc:
            log.warning("Live view couldn't start on port %s: %s", self.port, exc)
            return False
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, name="dashboard",
                         daemon=True).start()
        log.info("Live tracker: %s%s", self.address(),
                 f"  (on your phone: {self.address(phone=True)})" if self.lan else "")
        return True

    def address(self, phone: bool = False) -> str:
        """Where to open the page, on this PC or on a phone on the same Wi-Fi."""
        host = _own_ip() if phone else "localhost"
        return f"http://{host}:{self.port}/" + (f"?key={self.key}" if self.key else "")

    def close(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()

    # ---------------------------------------------------------------- routes
    def handle(self, req: BaseHTTPRequestHandler, method: str) -> None:
        url = urlparse(req.path)
        path = url.path
        if method == "GET" and not path.startswith("/api/"):
            return self._file(req, path)        # the page itself holds nothing of yours
        if self.key and parse_qs(url.query).get("key", [""])[0] != self.key:
            return self._send(req, 403, b"Open the address the macro's window shows.", "text/plain")
        if method == "GET" and path == "/api/local":
            doc = {**(self.view() if self.view else {"state": "stopped", "hours": []}),
                   "local": True}
            return self._send(req, 200, json.dumps(doc).encode(), "application/json")
        if method == "GET" and path == "/api/local/picture":
            data = self.picture()
            return self._send(req, 200 if data else 204, data, "image/jpeg")
        if method == "POST" and path in ("/api/pause", "/api/stop"):
            eng = self.engine
            if eng is not None and eng.running:
                if path == "/api/pause":
                    eng.pause()
                else:
                    threading.Thread(target=eng.stop, daemon=True).start()
            return self._send(req, 200, b"{}", "application/json")
        self._send(req, 404, b"Not found", "text/plain")

    @staticmethod
    def _send(req, code: int, body: bytes, ctype: str) -> None:
        req.send_response(code)
        req.send_header("Content-Type", ctype)
        req.send_header("Cache-Control", "no-store")
        req.send_header("Content-Length", str(len(body)))
        req.end_headers()
        if body:
            req.wfile.write(body)

    def _file(self, req, path: str) -> None:
        files = {f.relative_to(WEB).as_posix(): f for f in WEB.rglob("*") if f.is_file()}
        file = files.get(path.lstrip("/") or "index.html")
        if not file:
            return self._send(req, 404, b"Not found", "text/plain")
        self._send(req, 200, file.read_bytes(), TYPES.get(file.suffix, "text/plain"))

    def picture(self) -> bytes:
        """The last picture the macro took of the game."""
        at, frame = self.view.newest() if self.view else (0.0, None)
        if frame is not None and at > self._shot[0]:
            self._shot = at, picture(frame)
        return self._shot[1]
