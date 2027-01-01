"""The page that opens on any device: what's sent, to where, and what never is."""

import gzip
import json
import os
import queue
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
import websocket

from bssmacro import watch
from bssmacro.config import Config
from bssmacro.history import History, Recorder
from bssmacro.relay import LETTERS


class Website:
    """Our website, as far as the macro sees it (site/src/index.js)."""

    def __init__(self):
        self.got, self.lines, self.refuse = [], [], None
        self.says = queue.Queue()

    def connect(self, url, secret):
        if self.refuse:
            raise self.refuse
        self.lines.append((url, secret))
        return self

    def settimeout(self, _seconds):
        pass

    def ping(self):
        self.got.append("ping")

    def close(self, timeout=0):
        pass

    def send(self, text):
        self.got.append(text)

    send_binary = send

    def recv_data_frame(self, _control):
        try:
            code, data = self.says.get(timeout=0.01)
        except queue.Empty:
            raise websocket.WebSocketTimeoutException from None
        return code, SimpleNamespace(data=data)

    def tell(self, text):
        self.says.put((websocket.ABNF.OPCODE_TEXT, text))

    def hang_up(self):
        self.says.put((websocket.ABNF.OPCODE_CLOSE, b""))

    def numbers(self):
        return [json.loads(gzip.decompress(x)) for x in self.got if x[:2] == b"\x1f\x8b"]

    def pictures(self):
        return [x for x in self.got if x[:2] == b"\xff\xd8"]


@pytest.fixture
def site(monkeypatch):
    site = Website()
    monkeypatch.setattr(watch, "connect", site.connect)
    return site


@pytest.fixture
def start():
    """Starts a sender as the macro does, and stops it at the end."""
    going = []

    def go(sender):
        thread = threading.Thread(target=sender.run, daemon=True)
        going.append((sender, thread))
        thread.start()
        return sender

    yield go
    for sender, thread in going:
        sender.close()
        thread.join(5)
        assert not thread.is_alive()


def soon(so):
    end = time.monotonic() + 5
    while not so() and time.monotonic() < end:
        time.sleep(0.005)
    assert so()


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


def test_the_passcode_shows_but_cant_send(keys):
    assert len(keys.code) == watch.CODE and set(keys.code) <= set(LETTERS)
    assert keys.link("https://example.com/watch") == f"https://example.com/watch/#{keys.code}"
    assert keys.shown.replace("-", "") == keys.code and keys.code not in keys.secret
    assert watch.Keys(keys.path).__dict__ == keys.__dict__      # the same after a restart
    old = keys.code, keys.secret
    keys.renew()
    assert keys.code != old[0] and keys.secret != old[1] and watch.Keys(keys.path).code == keys.code


def test_a_link_from_before_the_passcodes_gets_one(tmp_path):
    (tmp_path / "watch.json").write_text(json.dumps({"secret": "ab" * 24}))
    assert len(watch.Keys(tmp_path / "watch.json").code) == watch.CODE


def test_it_sends_what_the_page_shows_and_rests(site, view, keys, start):
    sender = start(watch.Sender("https://example.com/watch", view, keys=keys))
    soon(lambda: sender.sent)
    assert site.lines == [(f"wss://example.com/api/live/{keys.code}", keys.secret)]
    site.tell(b"rest")
    time.sleep(0.1)
    doc, = site.numbers()                           # nobody looks: once, and no picture
    assert (doc["state"], doc["doing"], doc["where"]) == ("running", "Gathering in", "Pine Tree")
    assert doc["bag"] == 40 and doc["hours"][-1]["secs"] == {"g": 1.0}
    assert not site.pictures() and not sender.problem


def test_start_pause_and_stop_are_sent_at_once(site, view, keys, start):
    sender = start(watch.Sender("https://example.com", view, keys=keys))
    soon(lambda: sender.sent)
    view.engine.control.paused = True
    sender.wake()
    soon(lambda: [doc["state"] for doc in site.numbers()] == ["running", "paused"])


def test_the_picture_goes_only_while_somebody_looks_and_only_once(site, view, keys, start, monkeypatch):
    monkeypatch.setattr(watch, "WATCHED", 0.02)
    view.engine.game.newest = 5.0, np.zeros((1529, 2560, 3), np.uint8)
    sender = start(watch.Sender("https://example.com", view, keys=keys))
    soon(lambda: sender.sent)
    assert not site.pictures()
    site.tell(b"watch")
    soon(lambda: len(site.numbers()) > 5)
    assert len(site.pictures()) == 1
    site.tell(b"watch")                             # a second one looks, who hasn't seen it
    soon(lambda: len(site.pictures()) == 2)
    site.tell(b"rest")
    soon(lambda: not sender.watched)


def test_the_picture_can_stay_home(site, view, keys, start):
    view.engine.game.newest = 5.0, np.zeros((90, 160, 3), np.uint8)
    start(watch.Sender("https://example.com", view, pictures=False, keys=keys))
    site.tell(b"watch")
    soon(lambda: len(site.numbers()) > 1)
    assert not site.pictures() and "picture" not in site.numbers()[-1]


def test_a_new_passcode_throws_the_old_one_out(site, view, keys, start):
    sender = start(watch.Sender("https://example.com", view, keys=keys))
    soon(lambda: sender.sent)
    old = keys.code
    sender.renew()
    soon(lambda: len(site.lines) == 2)
    assert "forget" in site.got and site.lines[1] == (f"wss://example.com/api/live/{keys.code}", keys.secret)
    assert keys.code != old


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
        sender = watch.Sender.for_settings(cfg, view)
        assert sender.site == watch.SITE
        assert watch.Sender.for_settings(cfg, view) is sender
        cfg.site = "https://example.com/"
        own = watch.Sender.for_settings(cfg, view)
        assert own.site == "https://example.com" and sender._closed and sender._forget
        cfg.remote_picture = False
        blind = watch.Sender.for_settings(cfg, view)
        assert own._closed and not own._forget      # still the same page
        soon(lambda: blind.sent)
        cfg.remote = False
        assert watch.Sender.for_settings(cfg, view) is None
        soon(lambda: site.got[-1] == "forget")      # switched off: nothing of it stays online
    finally:
        cfg.remote = False
        watch.Sender.for_settings(cfg, view)


def test_no_internet_is_only_a_note(site, view, keys, monkeypatch):
    sender = watch.Sender("https://example.com", view, keys=keys)
    site.refuse = OSError("no route")
    monkeypatch.setattr(watch.random, "uniform", lambda a, b: 1.0)
    waits = []

    def wait(seconds):
        waits.append(seconds)
        if len(waits) == 7:
            sender.close()

    monkeypatch.setattr(sender._wake, "wait", wait)
    sender.run()
    assert sender.problem == "no connection to the website"
    assert waits == [0.0, 15.0, 30.0, 60.0, 120.0, 240.0, 300.0]


def test_a_line_that_drops_is_opened_again(site, view, keys, start, monkeypatch):
    monkeypatch.setattr(watch, "RETRY", 0.01)
    sender = start(watch.Sender("https://example.com", view, keys=keys))
    soon(lambda: sender.sent)
    site.hang_up()
    soon(lambda: len(site.lines) == 2 and not sender.problem)
    monkeypatch.setattr(watch, "PING", 0.02)        # nor does one count that says nothing any more
    soon(lambda: "ping" in site.got and len(site.lines) > 2)


@pytest.mark.parametrize("status, says", [(403, "another PC"), (404, "no tracker"), (429, "busy"), (503, "busy")])
def test_it_says_why_the_website_wont_have_it(status, says):
    exc = websocket.WebSocketBadStatusException("Handshake status %d %s", status)
    assert says in watch.reason(exc)


@pytest.mark.skipif("WATCH_SITE" not in os.environ, reason="needs the website running (docs/WATCH.md)")
def test_against_the_real_website(view, keys, start, tmp_path, monkeypatch):
    site = os.environ["WATCH_SITE"]
    url = f"{watch.re.sub('^http', 'ws', site.removesuffix('/watch'))}/api/live/"

    def heard(line):
        code, frame = line.recv_data_frame(True)
        return int.from_bytes(frame.data[:2], "big") if code == websocket.ABNF.OPCODE_CLOSE else frame.data

    view.engine.game.newest = 5.0, np.zeros((90, 160, 3), np.uint8)
    sender = start(watch.Sender(site, view, keys=keys))
    soon(lambda: sender.sent)
    time.sleep(0.5)
    assert not sender.watched
    page = websocket.create_connection(url + keys.code, timeout=8)
    assert b"now" in heard(page)
    got = [heard(page) for _ in range(3)]           # what it left behind, then the newest
    assert json.loads(gzip.decompress(got[0]))["state"] == "running" and got[2][:2] == b"\xff\xd8"
    with pytest.raises(websocket.WebSocketBadStatusException) as refused:   # somebody else's macro
        watch.connect(url + keys.code, "another secret")
    assert refused.value.status_code == 403
    page.send_binary(b"\xff not from a page")
    page.send("forget")
    page.send("ping")
    assert heard(page) == b"pong" and sender.watched
    page.close()
    soon(lambda: not sender.watched)
    page, old = websocket.create_connection(url + keys.code, timeout=8), keys.code
    sender.renew()
    while (last := heard(page)) != 4404:
        assert isinstance(last, bytes)
    guess = websocket.create_connection(url + old, timeout=8)
    assert heard(guess) == 4404
