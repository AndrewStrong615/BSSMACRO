"""The installed program: its first files, and updating to the newest release."""

import errno
import hashlib
import importlib.util
import io
import json
import urllib.error
from pathlib import Path

import pytest

from bssmacro import __version__, installed, selfcheck
from bssmacro.updater import UpdateInfo, in_words


def release(tag, name=installed.SETUP, digest="sha256:abc"):
    asset = {"name": name, "browser_download_url": "https://x/setup.exe", "digest": digest}
    return lambda url: json.dumps({"tag_name": tag, "assets": [asset]}).encode()


@pytest.mark.parametrize("tag, newer", [("v0.4.0", True), ("v0.10.0", True), ("v1.0", True),
                                        ("v0.3.0", False), ("v0.2.9", False)])
def test_offers_only_a_newer_release(tag, newer):
    info = installed.check(release(tag), current="0.3.0")
    assert info.available is newer
    if newer:
        assert (info.setup, info.sha256) == ("https://x/setup.exe", "abc")


def test_a_release_without_the_setup_is_no_update():
    assert not installed.check(release("v9.0", name="source.zip"), current="0.3.0").available


def fails(code):
    def fetch(url):
        raise urllib.error.HTTPError(url, code, "no", {}, None)
    return fetch


def test_nothing_published_yet_is_no_update_and_no_error():
    assert not installed.check(fails(404), current="0.3.0").available
    with pytest.raises(urllib.error.HTTPError):
        installed.check(fails(500), current="0.3.0")


@pytest.mark.parametrize("exc, says", [
    (urllib.error.URLError("[Errno 11001] getaddrinfo failed"), "Check your internet"),
    (TimeoutError("timed out"), "Check your internet"),
    (urllib.error.HTTPError("https://x", 403, "rate limit exceeded", {}, None), "in an hour"),
    (urllib.error.HTTPError("https://x", 502, "Bad Gateway", {}, None), "(502)"),
    (PermissionError(13, "Access is denied"), "virus scanner"),
    (OSError(errno.ENOSPC, "No space left"), "disk is full"),
    (OSError("The download was damaged. Please try again."), "was damaged")])
def test_what_went_wrong_with_an_update_is_said_in_words(exc, says):
    assert says in in_words(exc) and "Errno" not in in_words(exc)


class GitHub:
    """Sends ``data``. Each connection follows its plan: how many bytes come before it breaks
    off, and how many seconds each piece of 1000 takes. The last plan is kept."""

    def __init__(self, data, *plans, ranges=True):
        self.data, self.plans, self.ranges = data, list(plans) or [(None, 0)], ranges
        self.now, self.asked = 0.0, []

    def __call__(self, request, timeout):
        at = request.get_header("Range")
        self.asked.append(at)
        begin = int(at[6:-1]) if at and self.ranges else 0
        until, self.pace = self.plans.pop(0) if len(self.plans) > 1 else self.plans[0]
        self.status = 206 if begin else 200
        self.headers = {"Content-Length": str(len(self.data) - begin)}
        self.body = io.BytesIO(self.data[begin:][:until])
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def read1(self, _n):
        self.now += self.pace
        return self.body.read(1000)


def fetch(github, sha256=None, told=None):
    info = UpdateInfo(True, "1", "0", setup="https://x/setup.exe",
                      sha256=hashlib.sha256(github.data).hexdigest() if sha256 is None else sha256)
    return installed.download(info, (told if told is not None else []).append, github,
                              lambda: github.now)


def download(data: bytes, sha256: str, told=None):
    return fetch(GitHub(data), sha256, told)


DATA = bytes(range(256)) * 400      # 102,400 bytes


def test_a_download_that_crawls_goes_on_over_a_new_connection():
    github = GitHub(DATA, (None, 1), (None, 0))
    assert fetch(github).read_bytes() == DATA
    assert github.asked == [None, "bytes=8000-"]        # after 8 seconds, from where it was


def test_a_download_that_breaks_off_goes_on_from_there():
    github = GitHub(DATA, (5000, 0), (3000, 0), (None, 0))
    assert fetch(github).read_bytes() == DATA
    assert github.asked == [None, "bytes=5000-", "bytes=8000-"]


def test_a_server_that_sends_it_all_again_is_no_problem():
    assert fetch(GitHub(DATA, (5000, 0), (None, 0), ranges=False)).read_bytes() == DATA


def test_slow_internet_gets_there_too():
    github = GitHub(DATA, (None, 1))
    assert fetch(github).read_bytes() == DATA
    assert len(github.asked) == installed.CONNECTIONS   # and then it stays with the last


def test_it_gives_up_when_the_connection_keeps_breaking_off_or_there_is_none():
    github = GitHub(DATA, (1000, 0))
    with pytest.raises(OSError):
        fetch(github)
    assert len(github.asked) == installed.CONNECTIONS

    asked = []

    def offline(request, timeout):
        asked.append(1)
        raise urllib.error.URLError("getaddrinfo failed")
    offline.data, offline.now = DATA, 0
    with pytest.raises(urllib.error.URLError):
        fetch(offline)
    assert len(asked) == 1


def test_downloads_the_setup_and_says_how_far_it_is():
    data, told = b"x" * 1_000_000, []
    path = download(data, hashlib.sha256(data).hexdigest(), told)
    assert path.read_bytes() == data and path.name == installed.SETUP
    assert told[-1] == 100 and told == sorted(set(told))


@pytest.mark.parametrize("sha256", ["", "0" * 64])
def test_a_file_we_cant_vouch_for_is_never_run(sha256):
    with pytest.raises(OSError):
        download(b"something else", sha256)


def test_first_files_leave_yours_alone_and_bring_no_settings(tmp_path):
    source, target = tmp_path / "data", tmp_path / "mine"
    (source / "presets").mkdir(parents=True)
    (source / "presets/default.yaml").write_text("theirs")
    (source / "templates").mkdir()
    (source / "templates/honey.png").write_text("picture")
    (target / "presets").mkdir(parents=True)
    (target / "presets/default.yaml").write_text("mine")
    installed.first_files(source, target)
    assert (target / "presets/default.yaml").read_text() == "mine"
    assert (target / "templates/honey.png").read_text() == "picture"
    installed.first_files(source, tmp_path / "new")     # or it wouldn't ask the first questions
    assert (tmp_path / "new/templates/honey.png").exists()
    assert not (tmp_path / "new/presets/default.yaml").exists()


def test_settings_from_under_the_old_name_come_along_once(tmp_path):
    old, new = tmp_path / "BSSMacro", tmp_path / "Honeywise Macro"
    installed.bring_settings(old, new)          # never had the old one
    assert not new.exists()
    (old / "presets").mkdir(parents=True)
    (old / "presets/default.yaml").write_text("mine")
    installed.bring_settings(old, new)
    assert (new / "presets/default.yaml").read_text() == "mine" and not old.exists()
    old.mkdir()
    installed.bring_settings(old, new)          # and never over newer ones
    assert old.exists() and (new / "presets/default.yaml").read_text() == "mine"


def test_selfcheck_names_the_part_that_fails():
    def broken():
        raise ImportError("no such thing")

    lines, fine = selfcheck.run([("One", lambda: "fine"), ("Two", broken)])
    assert not fine
    assert lines[1:] == ["ok    One: fine", "FAIL  Two: no such thing"]


@pytest.mark.parametrize("part", [selfcheck.settings, selfcheck.paths, selfcheck.pictures])
def test_the_macros_own_files_are_all_there(part):
    assert part()


def test_the_release_notes_are_for_this_version():
    root = Path(installed.__file__).parents[1]
    spec = importlib.util.spec_from_file_location("notes", root / "packaging" / "notes.py")
    notes = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(notes)
    text = notes.notes(__version__, (root / "CHANGES.md").read_text(encoding="utf-8"))
    assert installed.SETUP in text and "## " not in text
    two = "# New\n\n## 0.10.0\n\nten\n\n## 0.1.0\n\none\n"
    assert notes.notes("0.10.0", two).startswith("ten\n") and notes.notes("0.1.0", two).startswith("one\n")
    with pytest.raises(SystemExit):
        notes.notes("0.2.0", two)
