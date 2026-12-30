"""More than one setup: names, what's shared, and what's refused."""

import dataclasses

import pytest
import yaml

from bssmacro import presets
from bssmacro.config import Config, FieldSlot


def test_an_export_has_no_secret_and_nothing_about_the_player():
    cfg = Config()
    marked = []
    for part in ("reconnect", "discord", "dashboard", "capture", "hotkeys", "character",
                 "relay"):
        obj = getattr(cfg, part)
        for f in dataclasses.fields(obj):
            if isinstance(getattr(obj, f.name), str):
                marked.append(f"secret-{part}-{f.name}")
                setattr(obj, f.name, marked[-1])
    cfg.discord.bot_allowed_users = ["secret-user"]
    cfg.ai.model_path = "C:/Users/secret-name/tokens.onnx"
    assert "secret-relay-code" in marked and "secret-discord-bot_token" in marked and "secret-reconnect-private_server_link" in marked
    text = presets.shared_text(cfg)
    assert "secret" not in text and "walkspeed" not in text
    got = yaml.safe_load(text)["gather"]        # a field's place for it isn't about the player
    assert got["fields"] and not [k for k in got if "sprinkler" in k]


def test_a_preset_comes_back_as_it_was_and_keeps_what_is_mine():
    theirs, mine = Config(), Config()
    theirs.gather.fields = [FieldSlot(name="rose", gather_minutes=7)]
    theirs.gather.sprinkler, theirs.character.walkspeed = "basic", 20
    mine.gather.sprinkler, mine.character.walkspeed = "golden", 33.35
    mine.discord.bot_token, mine.reconnect.private_server_link = "tok", "link"
    got = presets.keep_own(presets.read_shared(presets.shared_text(theirs)), mine)
    assert got.gather.fields == theirs.gather.fields
    assert (got.gather.sprinkler, got.character.walkspeed) == ("golden", 33.35)
    assert (got.discord.bot_token, got.reconnect.private_server_link) == ("tok", "link")


@pytest.mark.parametrize("text", [
    "", "hello", "[1, 2]", "a: b", "gather: 5", "gather: {fields: 3}", "{", "a: &a [*a]",
    "gather: {stuck_timeout: soon}", "gather: {rotate_fields: maybe}",
    "gather: {fields: [{name: moon}]}", "gather: {fields: [{gather_minutes: .inf}]}",
    "ai: {token_priority: {honey: high}}", "collect: {memory_skip: [[1]]}",
    "planters: {cycles: []}", "discord: {bot_token: x}", "!!python/object/apply:os.system [ls]",
    "gather: {}\n#" + "x" * presets.BIGGEST])
def test_what_would_break_the_macro_is_refused(text):
    with pytest.raises(ValueError):
        presets.read_shared(text)


def test_an_import_takes_nothing_about_me_and_no_unknown_stops():
    got = presets.read_shared(yaml.safe_dump({
        "gather": {"sprinkler": "supreme"}, "discord": {"ping_user_id": "666"},
        "dashboard": {"site": "https://evil.example"},
        "collect": {"dispensers": {"wealth clock": False, "moon dispenser": True}}}))
    assert got.discord == Config().discord and got.dashboard == Config().dashboard
    assert got.collect.dispensers["wealth clock"] is False
    assert "moon dispenser" not in got.collect.dispensers


def test_names(tmp_path):
    Config().save(tmp_path / "Pine loop.yaml")
    assert presets.new_path(tmp_path, "  Rose   2 ") == tmp_path / "Rose 2.yaml"
    for bad in ("", "  ", "../up", "a/b", "a.b", "CON", "x" * 41, "pine LOOP"):
        with pytest.raises(ValueError):
            presets.new_path(tmp_path, bad)
    mine = tmp_path / "Pine loop.yaml"
    assert presets.new_path(tmp_path, "pine Loop", mine).stem == "pine Loop"
    assert presets.free_name(tmp_path, "Pine loop") == "Pine loop 2"
    assert presets.free_name(tmp_path, "../?") == "Preset"


def test_the_one_in_use_is_remembered(tmp_path):
    assert presets.current(tmp_path) == tmp_path / "default.yaml"
    rose = tmp_path / "Rose.yaml"
    Config().save(rose)
    presets.set_current(rose)
    assert presets.current(tmp_path) == rose
    rose.unlink()                           # deleted by hand
    assert presets.current(tmp_path) == tmp_path / "default.yaml"
    (tmp_path / presets.ACTIVE).write_text("../../etc/passwd")
    assert presets.current(tmp_path) == tmp_path / "default.yaml"


def test_old_pings_setting_carries_over():
    assert not any(Config.from_dict({"discord": {"critical_pings": False}}).discord.pings.values())
    assert Config.from_dict({"discord": {"critical_pings": True}}).discord == Config().discord
