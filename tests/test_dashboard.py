"""The live view web page."""

import json
import urllib.error
import urllib.request
from types import SimpleNamespace

import numpy as np
import pytest

from bssmacro.dashboard import Dashboard


def free_port():
    import socket

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def dash(make_game):
    game = make_game(frame_fn=lambda: np.full((90, 160, 3), 120, np.uint8))
    game.stats.add("tokens: blue boost", 3)
    game.stats.add_field_time("pine tree", 600)
    calls = []
    eng = SimpleNamespace(game=game, running=True, control=SimpleNamespace(paused=False),
                          pause=lambda: calls.append("pause"),
                          stop=lambda: calls.append("stop"))
    d = Dashboard(port=free_port())
    assert d.start()
    d.engine = eng
    d.calls = calls
    yield d
    d.close()


def get(d, path, method="GET"):
    req = urllib.request.Request(f"http://127.0.0.1:{d.port}{path}", method=method,
                                 data=b"" if method == "POST" else None)
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, r.headers["Content-Type"], r.read()


def test_page_status_and_screen(dash):
    code, ctype, body = get(dash, "/")
    assert code == 200 and b"Honeywise Macro" in body
    code, _, body = get(dash, "/api/status")
    s = json.loads(body)
    assert s["state"] == "running"
    assert s["counters"]["tokens: blue boost"] == 3
    assert s["fields"]["pine tree"] == "10 min"
    code, ctype, body = get(dash, "/screen.jpg")
    assert code == 200 and ctype == "image/jpeg" and body[:2] == b"\xff\xd8"


def test_buttons_drive_the_engine(dash):
    get(dash, "/api/pause", "POST")
    assert dash.calls == ["pause"]


def test_lan_mode_needs_the_key(make_game):
    d = Dashboard(port=free_port(), lan=True)
    assert d.start()
    try:
        with pytest.raises(urllib.error.HTTPError) as err:
            get(d, "/api/status")
        assert err.value.code == 403
        code, _, _ = get(d, f"/api/status?key={d.key}")
        assert code == 200
    finally:
        d.close()


def test_off_when_disabled():
    assert Dashboard.for_settings(SimpleNamespace(enabled=False)) is None
