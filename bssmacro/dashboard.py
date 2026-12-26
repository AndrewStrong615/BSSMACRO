"""Live view: a small web page with the macro's status, stats and screen.

Open http://localhost:8765 on the PC. To watch from your phone on the same
Wi-Fi, turn on ``dashboard.lan``; the page then needs the access key that the
macro writes to the log when it starts (``http://<pc-ip>:8765/?key=...``).
Standard library only.
"""

from __future__ import annotations

import io
import json
import logging
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

log = logging.getLogger(__name__)

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Honeywise Macro live</title>
<style>
 body{font:15px system-ui,sans-serif;margin:0;background:#16181d;color:#e8e8e8}
 header{padding:12px 16px;background:#22252c;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
 h1{font-size:18px;margin:0} .pill{padding:2px 10px;border-radius:12px;background:#3a3f4b}
 .running{background:#1f7a46}.paused{background:#8a6d1a}.stopped{background:#7a2b2b}
 main{display:grid;grid-template-columns:minmax(0,2fr) minmax(260px,1fr);gap:12px;padding:12px}
 @media(max-width:800px){main{grid-template-columns:1fr}}
 section{background:#22252c;border-radius:8px;padding:12px}
 img{width:100%;border-radius:6px;background:#000;min-height:120px}
 table{width:100%;border-collapse:collapse} td{padding:3px 0;border-bottom:1px solid #2e323b}
 td:last-child{text-align:right;font-variant-numeric:tabular-nums}
 pre{white-space:pre-wrap;font-size:12px;margin:0;max-height:260px;overflow:auto}
 button{background:#3a3f4b;color:#e8e8e8;border:0;border-radius:6px;padding:6px 12px;cursor:pointer}
 button:hover{background:#4a5060}
</style></head><body>
<header><h1>Honeywise Macro</h1><span id="state" class="pill">...</span>
<span id="task"></span><span id="runtime" style="margin-left:auto"></span>
<button onclick="act('pause')">Pause / resume</button>
<button onclick="act('stop')">Stop</button></header>
<main>
<section><img id="screen" alt="Game screen"></section>
<section><h3 style="margin-top:0">This session</h3><table id="counts"></table>
<h3>Fields</h3><table id="fields"></table>
<h3>Log</h3><pre id="log"></pre></section>
</main>
<script>
const key = new URLSearchParams(location.search).get('key') || '';
const q = key ? '?key=' + encodeURIComponent(key) : '';
function rows(el, obj){
  el.replaceChildren(...Object.entries(obj).map(([k,v])=>{
    const tr=document.createElement('tr');
    for (const x of [k,v]){const td=document.createElement('td');td.textContent=x;tr.append(td);}
    return tr;}));
}
async function tick(){
  try{
    const s = await (await fetch('/api/status'+q)).json();
    const st = document.getElementById('state');
    st.textContent = s.state; st.className = 'pill ' + s.state;
    document.getElementById('task').textContent = s.task;
    document.getElementById('runtime').textContent = s.runtime;
    rows(document.getElementById('counts'), s.counters);
    rows(document.getElementById('fields'), s.fields);
    document.getElementById('log').textContent = s.log.join('\\n');
    document.getElementById('screen').src = '/screen.jpg' + q + (q?'&':'?') + 't=' + Date.now();
  }catch(e){ document.getElementById('state').textContent='offline'; }
}
async function act(a){ await fetch('/api/'+a+q,{method:'POST'}); tick(); }
tick(); setInterval(tick, 3000);
</script></body></html>"""


class Dashboard:
    _shared: "Dashboard | None" = None

    def __init__(self, port: int = 8765, lan: bool = False):
        self.port = port
        self.lan = lan
        self.key = secrets.token_urlsafe(8) if lan else ""
        self.engine = None
        self.server: ThreadingHTTPServer | None = None
        self._shot: tuple[float, bytes] = (0.0, b"")
        from .discord_bot import LogTail

        self.logs = LogTail(30)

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
        logging.getLogger().addHandler(self.logs)
        url = f"http://localhost:{self.port}/"
        if self.lan:
            url += f"?key={self.key}  (from your phone use this PC's IP instead of localhost)"
        log.info("Live view: %s", url)
        return True

    def close(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        logging.getLogger().removeHandler(self.logs)

    # ---------------------------------------------------------------- routes
    def handle(self, req: BaseHTTPRequestHandler, method: str) -> None:
        url = urlparse(req.path)
        if self.key and parse_qs(url.query).get("key", [""])[0] != self.key:
            return self._send(req, 403, b"Add ?key=... from the macro log.", "text/plain")
        path = url.path
        if method == "GET" and path == "/":
            return self._send(req, 200, PAGE.encode(), "text/html; charset=utf-8")
        if method == "GET" and path == "/api/status":
            return self._send(req, 200, json.dumps(self.status()).encode(), "application/json")
        if method == "GET" and path == "/screen.jpg":
            data = self.screenshot()
            if not data:
                return self._send(req, 204, b"", "image/jpeg")
            return self._send(req, 200, data, "image/jpeg")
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

    # ---------------------------------------------------------------- data
    def status(self) -> dict:
        eng = self.engine
        game = getattr(eng, "game", None)
        if eng is None or game is None:
            state = "stopped"
        elif not eng.running:
            state = "stopped"
        else:
            state = "paused" if eng.control.paused else "running"
        out = {"state": state, "task": "", "runtime": "", "counters": {}, "fields": {},
               "log": list(self.logs.lines)}
        if game is not None:
            st = game.stats
            h, rem = divmod(int(st.runtime()), 3600)
            out.update(task=st.current_task, runtime=f"{h}h {rem // 60}m",
                       counters={k: v for k, v in sorted(st.counters.items())},
                       fields={k: f"{int(v // 60)} min"
                               for k, v in st.field_seconds.most_common(8)})
        return out

    def screenshot(self, max_age: float = 2.0) -> bytes:
        """A JPEG of the game, at most one grab every ``max_age`` seconds."""
        game = getattr(self.engine, "game", None)
        if game is None:
            return b""
        t, data = self._shot
        if time.time() - t < max_age and data:
            return data
        try:
            from PIL import Image

            img = Image.fromarray(game.grab())
            img.thumbnail((960, 960))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=70)
            data = buf.getvalue()
        except Exception as exc:
            log.debug("Live view screenshot failed: %s", exc)
            return data
        self._shot = (time.time(), data)
        return data
