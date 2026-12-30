"""The page that opens from anywhere: what's sent, to where, and what never is."""

import gzip
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import numpy as np
import pytest

from bssmacro import watch
from bssmacro.config import Config
from bssmacro.history import History, Recorder


@pytest.fixture
def site():
    """Our website, as far as the macro sees it (site/src/index.js)."""
    got = SimpleNamespace(puts=[], watched=False)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_PUT(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got.puts.append((self.path, self.headers["Authorization"], body))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"watched": got.watched}).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    got.url = f"http://127.0.0.1:{server.server_port}"
    yield got
    server.shutdown()
    server.server_close()


@pytest.fixture
def view(make_game, tmp_path, monkeypatch):
    game = make_game(Config())
    game.stats.current_task = "Gathering in pine tree (AI smart)"
    game.stats.backpack = 40
    engine = SimpleNamespace(game=game, cfg=game.cfg, running=True,
                             control=SimpleNamespace(paused=False))
    past = History(tmp_path / "history.json")
    engine.recorder = Recorder(engine, past)
    engine.recorder.tick(1.0)
    monkeypatch.setattr(watch, "log_lines", lambda: ["10:00:00 Gathering in pine tree"])
    return watch.View(engine, past)


@pytest.fixture
def keys(tmp_path):
    return watch.Keys(tmp_path / "watch.json")


def test_the_link_shows_but_cant_send(keys):
    link = keys.link("https://example.com/")
    assert link == f"https://example.com/#{hashlib.sha256(keys.secret.encode()).hexdigest()[:32]}"
    assert keys.secret not in link
    assert watch.Keys(keys.path).secret == keys.secret      # the same after a restart
    old = keys.room
    keys.renew()
    assert keys.room != old and watch.Keys(keys.path).room == keys.room


def test_it_sends_what_the_page_shows(site, view, keys):
    sender = watch.Sender(site.url, view, keys=keys)
    sender.send()
    (path, auth, body), = site.puts                 # nobody looks: no picture
    assert path == f"/api/{keys.room}" and auth == f"Bearer {keys.secret}"
    doc = json.loads(gzip.decompress(body))
    assert (doc["state"], doc["doing"], doc["where"]) == ("running", "Gathering in", "Pine Tree")
    assert doc["bag"] == 40 and doc["hours"][-1]["secs"] == {"g": 1.0}


def test_the_picture_goes_only_while_somebody_looks_and_only_once(site, view, keys):
    game, site.watched = view.engine.game, True
    sender = watch.Sender(site.url, view, keys=keys)
    sender.send()
    assert len(site.puts) == 1                      # the macro hasn't looked yet
    game.newest = 5.0, np.zeros((1529, 2560, 3), np.uint8)
    sender.send()
    sender.send()
    pictures = [body for path, _, body in site.puts if path.endswith("/picture")]
    assert len(pictures) == 1 and pictures[0][:2] == b"\xff\xd8"
    off = watch.Sender(site.url, view, pictures=False, keys=keys)
    site.puts.clear()
    off.send()
    assert len(site.puts) == 1 and "picture" not in json.loads(gzip.decompress(site.puts[0][2]))


def test_no_addresses_leave_the_pc():
    assert watch.clean("Launching roblox://placeID=1&linkCode=2 now") == "Launching (link) now"
    assert watch.clean("Live view: http://localhost:8765/?key=abc") == "Live view: (link)"
    assert watch.clean(r"Saved C:\Users\me\x.png") == "Saved (link)"
    assert watch.clean("10:00:00 Honey: 12, Travelling: a_to_b") == "10:00:00 Honey: 12, Travelling: a_to_b"


def test_a_stopped_macro_says_so(view):
    view.engine.recorder.stop()         # its thread may still be tidying up
    doc = view()
    assert doc["state"] == "stopped" and doc["session"]["ended"]
    view.engine.game = None
    assert view()["state"] == "stopped"


def test_the_sender_follows_the_settings(site, view, keys, monkeypatch):
    monkeypatch.setattr(watch, "Keys", lambda: keys)
    cfg = Config().dashboard
    try:
        assert watch.Sender.for_settings(cfg, view) is None         # off unless asked for
        cfg.remote = True
        assert watch.Sender.for_settings(cfg, view) is None         # nor without a website
        cfg.site = site.url + "/"
        sender = watch.Sender.for_settings(cfg, view)
        assert sender.site == site.url
        assert watch.Sender.for_settings(cfg, view) is sender
        cfg.remote = False
        assert watch.Sender.for_settings(cfg, view) is None and sender._closed
    finally:
        cfg.remote = False
        watch.Sender.for_settings(cfg, view)


def test_no_internet_is_only_a_note(view, keys, monkeypatch):
    sender = watch.Sender("http://127.0.0.1:9", view, keys=keys)
    waits = []

    def wait(seconds):
        waits.append(seconds)
        if len(waits) == 4:
            sender.close()

    monkeypatch.setattr(sender._wake, "wait", wait)
    sender._loop()
    assert sender.problem and waits == [0.0, 30.0, 60.0, 120.0]
