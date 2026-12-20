import io
import json
import zipfile

import pytest

from bssmacro import updater


def make_zip(files: dict[str, str], top="BSSMACRO-abc123") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{top}/", "")
        for name, text in files.items():
            zf.writestr(f"{top}/{name}", text)
    return buf.getvalue()


def fake_github(sha: str, files: dict[str, str], message="New stuff"):
    calls = []

    def fetch(url):
        calls.append(url)
        if "api.github.com" in url:
            return json.dumps({"sha": sha, "commit": {"message": message + "\n\nbody"}}).encode()
        assert sha in url
        return make_zip(files)
    fetch.calls = calls
    return fetch


V1 = {"bssmacro/core.py": "v1", "bssmacro/old.py": "old", "README.md": "readme v1",
      "data/presets/default.yaml": "walkspeed: 28", "data/routes/.keep": "",
      "start.bat": "@echo off"}
V2 = {"bssmacro/core.py": "v2", "bssmacro/new.py": "new", "README.md": "readme v2",
      "data/presets/default.yaml": "walkspeed: 28", "start.bat": "@echo off",
      "data/state.json": "{}"}


def test_first_install_then_update_keeps_user_files(tmp_path):
    updater.update(fake_github("aaa", V1), root=tmp_path)
    assert (tmp_path / "bssmacro/core.py").read_text() == "v1"
    assert updater.read_install(tmp_path)["commit"] == "aaa"

    # The user changes settings, records a route and has timers.
    (tmp_path / "data/presets/default.yaml").write_text("walkspeed: 33.5")
    (tmp_path / "data/routes").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data/routes/hive_to_rose.yaml").write_text("mine")
    (tmp_path / "data/state.json").write_text('{"timers": {"x": 1}}')
    (tmp_path / "notes.txt").write_text("user file")

    info = updater.update(fake_github("bbb", V2), root=tmp_path)
    assert info.available and info.message == "New stuff"
    assert (tmp_path / "bssmacro/core.py").read_text() == "v2"
    assert (tmp_path / "bssmacro/new.py").exists()
    assert not (tmp_path / "bssmacro/old.py").exists()          # dropped upstream
    assert (tmp_path / "data/presets/default.yaml").read_text() == "walkspeed: 33.5"
    assert (tmp_path / "data/routes/hive_to_rose.yaml").read_text() == "mine"
    assert (tmp_path / "data/state.json").read_text() == '{"timers": {"x": 1}}'
    assert (tmp_path / "notes.txt").read_text() == "user file"   # never installed by us
    assert updater.read_install(tmp_path)["commit"] == "bbb"


def test_up_to_date_downloads_nothing(tmp_path):
    updater.update(fake_github("aaa", V1), root=tmp_path)
    fetch = fake_github("aaa", V1)
    info = updater.update(fetch, root=tmp_path)
    assert not info.available
    assert len(fetch.calls) == 1            # only the version check


def test_unchanged_files_are_not_rewritten(tmp_path):
    updater.update(fake_github("aaa", V1), root=tmp_path)
    bat = tmp_path / "start.bat"
    before = bat.stat().st_mtime_ns
    updater.update(fake_github("bbb", V2), root=tmp_path)
    assert bat.stat().st_mtime_ns == before


@pytest.mark.parametrize("bad", ["../evil.py", "bssmacro/../../evil.py"])
def test_unsafe_paths_are_rejected(tmp_path, bad):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"BSSMACRO-x/{bad}", "boom")
    with pytest.raises(ValueError):
        updater.apply_zip(buf.getvalue(), "x", tmp_path)
    assert not (tmp_path.parent / "evil.py").exists()


def test_requirements_stamp(tmp_path):
    (tmp_path / "requirements.txt").write_text("numpy\n")
    assert updater.requirements_changed(tmp_path)
    updater.mark_requirements_installed(tmp_path)
    assert not updater.requirements_changed(tmp_path)
    (tmp_path / "requirements.txt").write_text("numpy\nmss\n")
    assert updater.requirements_changed(tmp_path)


def test_update_command_survives_offline(monkeypatch, capsys):
    from bssmacro.__main__ import main

    def boom(*a, **k):
        raise OSError("no network")
    monkeypatch.setattr(updater, "check", boom)
    assert main(["update"]) == 0
    assert "Could not check for updates" in capsys.readouterr().out


def test_summary_line_uses_pr_title():
    msg = "Merge pull request #1 from x/y\n\nBuild in routes to every field"
    assert updater.summary_line(msg) == "Build in routes to every field"
    assert updater.summary_line("Fix bug\n\nDetails") == "Fix bug"
