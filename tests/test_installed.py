"""The installed program: its first files, and updating to the newest release."""

import errno
import hashlib
import io
import json
import urllib.error

import pytest

from bssmacro import installed, selfcheck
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


def download(data: bytes, sha256: str, told=None):
    class Response(io.BytesIO):
        headers = {"Content-Length": str(len(data))}

    info = UpdateInfo(True, "1", "0", setup="https://x/setup.exe", sha256=sha256)
    return installed.download(info, (told if told is not None else []).append,
                              lambda request, timeout: Response(data))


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
