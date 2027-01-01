"""A published version is announced in Discord (packaging/announce.py)."""

import io
import json
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packaging"))
import announce  # noqa: E402
import notes  # noqa: E402

HOOK = "https://discord.com/api/webhooks/123456/abc-DEF_9"
PAGE = "https://github.com/AndrewStrong615/HONEYWISE/releases/tag/v1.2.3"


def release(body: str) -> dict:
    return {"name": "Honeywise Macro 1.2.3", "tag_name": "v1.2.3", "html_url": PAGE, "body": body}


def test_it_says_whats_new_and_pings_nobody():
    body = notes.notes("1.2.3", "## 1.2.3\n\n**Fixed**\n- It waves at @everyone.\n")
    said = announce.message(release(body.replace("\n", "\r\n")))
    embed = said["embeds"][0]
    assert embed["title"] == "🍯 Honeywise Macro 1.2.3 is out" and embed["url"] == PAGE
    assert embed["description"].startswith("**Fixed**\n- It waves at @everyone.\n\nOpen the macro")
    assert "protected your PC" not in embed["description"]
    assert said["allowed_mentions"] == {"parse": []}


def test_long_news_is_cut_between_lines():
    lines = [f"- {n} " + "word " * 30 for n in range(60)]
    text = announce.message(release("\n".join(lines)))["embeds"][0]["description"]
    assert len(text) <= 4096 and f"[Read the rest]({PAGE})" in text
    assert text.split("\n\n")[0].split("\n")[-1] in [line.strip() for line in lines]


def run(tmp_path, hook):
    path = tmp_path / "release.json"
    path.write_text(json.dumps(release("- New")), encoding="utf-8")
    return subprocess.run([sys.executable, ROOT / "packaging" / "announce.py", path], text=True,
                          capture_output=True, env={"DISCORD_UPDATES_WEBHOOK": hook}, timeout=60)


def test_without_the_secret_it_only_says_so(tmp_path):
    done = run(tmp_path, "")
    assert done.returncode == 0 and "::warning::" in done.stdout


def test_a_wrong_secret_is_never_shown(tmp_path):
    done = run(tmp_path, "https://example.com/hunter2")
    assert done.returncode == 1 and "hunter2" not in done.stdout + done.stderr


def test_it_posts_and_a_refusal_doesnt_show_the_address(monkeypatch):
    sent = []

    def refuse(request, timeout):
        sent.append(request)
        raise urllib.error.HTTPError(request.full_url, 404, "no", {}, io.BytesIO(b"Unknown Webhook"))

    monkeypatch.setattr(announce.urllib.request, "urlopen", refuse)
    with pytest.raises(SystemExit) as no:
        announce.post(HOOK, {"content": "hi"})
    assert "404 Unknown Webhook" in str(no.value) and "abc-DEF_9" not in str(no.value)
    assert sent[0].full_url == HOOK + "?wait=true" and json.loads(sent[0].data) == {"content": "hi"}
    assert announce.HOOK.fullmatch(HOOK)
