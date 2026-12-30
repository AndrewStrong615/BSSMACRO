"""A problem report says what went wrong and not who you are."""

import zipfile

import pytest

from bssmacro import report
from bssmacro.checkup import Check
from bssmacro.config import Config

SECRETS = ["https://discord.com/api/webhooks/123456789012345678/abcDEF-ghi", "MTIz.bot.token-xyz",
           "https://www.roblox.com/games/1537690962?privateServerLinkCode=9988776655",
           "987654321098765432", "alice.example"]


def private():
    cfg = Config()
    cfg.discord.webhook_url, cfg.discord.bot_token = SECRETS[:2]
    cfg.reconnect.private_server_link = SECRETS[2]
    cfg.discord.ping_user_id, cfg.dashboard.site = SECRETS[3:]
    cfg.character.walkspeed = 31.25
    return cfg


@pytest.mark.parametrize("line, kept", [
    (r"File \"C:\Users\Alice Example\AppData\Local\x.py\", line 3", r"AppData\Local\x.py"),
    (r"C:\\Users\\Alice\\Desktop", "Desktop"),
    ("/home/alice/macro/log", "macro/log"),
    ("Opening https://alice.example/#room=abc now", "now"),
    ("roblox://placeID=1537690962&linkCode=alice99 opened", "opened"),
    ("linkCode=alice99 and more", "and more"),
    ("token: alice-secret", "token"),
    ("mail alice@example.com about it", "about it"),
    ("the page is at 192.168.1.23 now alice"[:-6], "now"),
    ("Send Trade Request to Alice", "Trade Request to"),
    ("user 123456789012345678 said stop", "said stop")])
def test_who_you_are_is_taken_out(line, kept):
    text = report.clean(line, Config())
    assert "alice" not in text.lower() and report.GONE in text and kept in text
    assert "192.168" not in text and "123456789012345678" not in text


@pytest.mark.parametrize("line", [
    "12:03:11 INFO    Honey 431,355,864,236, bag 95%, 12.5 studs left, speed 33.35",
    "Our prompt showed 40.6 tiles from the ramp end. Hive 5.",
    "Window 1920 by 1009, version 0.4.5, (12.0, -33.5)"])
def test_what_the_macro_did_stays(line):
    assert report.clean(line, private()) == line


def test_your_other_accounts_stay_out_of_it():
    cfg = private()
    cfg.relay.mode, cfg.relay.name, cfg.relay.code = "website", "alice_main", "ABCD-EFGH-JKMN"
    cfg.relay.address, cfg.relay.site = "alice-pc:8766", "https://bees.alice.dev/"
    said = "\n".join([
        "12:03:11 INFO    alice alt 2 is connected.",
        "12:03:12 INFO    alice alt 2 isn't connected any more.",
        "12:03:13 INFO    Sending alice to go to Pine Tree.",
        "12:03:14 WARNING alice wants us in Pepper, which needs more bees.",
        "12:03:15 WARNING alice is on a private server. Set the same private server link here.",
        "12:03:16 WARNING Not connected to your other accounts: Can't reach bees.alice.dev. It keeps trying.",
        "12:03:17 WARNING Not connected to your other accounts: Can't reach alice-pc:8766. Is it open?",
        "12:03:18 WARNING Another account is called “alice_main” already.",
        "12:03:19 INFO    The code is ABCD-EFGH-JKMN"])
    text = report.clean(said, cfg)
    assert "alice" not in text and "ABCD" not in text and len(text.splitlines()) == 9
    assert "Sending [removed] to Pine Tree." in text and "wants us in Pepper" in text
    whole = report.settings(cfg)
    assert "alice" not in whole and "ABCD" not in whole


def test_the_whole_report(tmp_path):
    data, desk = tmp_path / "data", tmp_path / "Desktop"
    data.mkdir()
    (data / "macro.log.1").write_text("older\n")
    (data / "macro.log").write_text("newer " + " ".join(SECRETS) + "\n")
    (data / "crash.log").write_text(r"File C:\Users\Alice\x.py")
    path = report.save(desk, private(), "It stood still. I'm " + SECRETS[3],
                       [Check("Display scale", False, "Windows shows everything at 125%.")], data=data)
    with zipfile.ZipFile(path) as z:
        parts = {name: z.read(name).decode() for name in z.namelist()}
    assert set(parts) == {"what happened.txt", "this pc.txt", "settings.yaml", "log.txt", "crash.txt"}
    whole = "\n".join(parts.values())
    assert not [s for s in SECRETS if s in whole] and "Alice" not in whole
    assert parts["log.txt"].startswith("older\nnewer") and "It stood still." in whole
    assert "125%" in parts["this pc.txt"] and "31.25" in parts["settings.yaml"]


def test_a_long_log_is_cut_at_its_beginning(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "LOG_BYTES", 100)
    (tmp_path / "macro.log").write_text("".join(f"line {i}\n" for i in range(500)))
    log = report.the_log(tmp_path, Config())
    assert log.endswith("line 499\n") and log.startswith("line ") and len(log) <= 100


def test_there_is_a_report_without_a_log(tmp_path):
    assert report.save(tmp_path, Config(), data=tmp_path / "none").is_file()
