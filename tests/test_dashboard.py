"""The live view web page."""

import json
import urllib.error
import urllib.request
from types import SimpleNamespace

import numpy as np
import pytest

from bssmacro.dashboard import WEB, Dashboard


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


class View:
    def __call__(self):
        return {"state": "running", "hours": []}

    def newest(self):
        return 1.0, np.full((90, 160, 3), 120, np.uint8)


def test_page_numbers_and_picture(dash):
    dash.view = View()
    code, ctype, body = get(dash, "/")
    assert code == 200 and b"Honeywise Macro" in body
    code, _, body = get(dash, "/api/local")
    assert json.loads(body) == {"state": "running", "hours": [], "local": True}
    code, ctype, body = get(dash, "/api/local/picture")
    assert code == 200 and ctype == "image/jpeg" and body[:2] == b"\xff\xd8"


def test_every_file_of_the_page_is_served_and_nothing_else(dash):
    files = [f for f in WEB.rglob("*") if f.is_file()]
    assert WEB / "game" / "pine_tree.jpg" in files
    for file in files:
        assert get(dash, f"/{file.relative_to(WEB).as_posix()}")[2] == file.read_bytes()
    for path in ("/../config.py", "/%2e%2e/config.py", "/x", "/game", "/game/../../config.py"):
        with pytest.raises(urllib.error.HTTPError) as err:
            get(dash, path)
        assert err.value.code == 404


def test_buttons_drive_the_engine(dash):
    get(dash, "/api/pause", "POST")
    assert dash.calls == ["pause"]


def test_lan_mode_needs_the_key(make_game):
    d = Dashboard(port=free_port(), lan=True)
    assert d.start()
    try:
        with pytest.raises(urllib.error.HTTPError) as err:
            get(d, "/api/local")
        assert err.value.code == 403
        code, _, _ = get(d, f"/api/local?key={d.key}")
        assert d.address() == f"http://localhost:{d.port}/?key={d.key}"
        assert d.address(phone=True).endswith(f":{d.port}/?key={d.key}")
        assert code == 200
    finally:
        d.close()


def test_off_when_disabled():
    assert Dashboard.for_settings(SimpleNamespace(enabled=False)) is None
