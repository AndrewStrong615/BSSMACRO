"""Posts a published version in our Discord's #updates (.github/workflows/announce.yml).

    DISCORD_UPDATES_WEBHOOK=... python packaging/announce.py release.json

``release.json`` is the release as GitHub's API gives it. The webhook's address is a password:
it's a secret of the repository, and never printed here.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

DOWNLOAD = "https://honeywise.andrew-strong.workers.dev"
LONGEST = 3500      # Discord takes 4096 in this part
HOOK = re.compile(r"https://(?:\w+\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\d+/[\w-]+")


def message(release: dict) -> dict:
    """What's new, without how to install it, and never a ping."""
    page = release["html_url"]
    news = release["body"].replace("\r\n", "\n").split("**To install:**")[0].strip()
    if len(news) > LONGEST:
        news = news[:LONGEST].rpartition("\n")[0].rstrip() + f"\n\n[Read the rest]({page})"
    get = f"Open the macro and it offers you this update. New here? [Download it]({DOWNLOAD})."
    return {"username": "Honeywise Macro", "allowed_mentions": {"parse": []}, "embeds": [{
        "title": f"🍯 {release['name'] or release['tag_name']} is out"[:256], "url": page, "color": 0xF5B82E,
        "thumbnail": {"url": f"{DOWNLOAD}/icon.png"},
        "description": f"{news}\n\n{get}"}]}


def post(hook: str, payload: dict) -> None:
    request = urllib.request.Request(
        f"{hook}?wait=true", json.dumps(payload).encode(),
        {"Content-Type": "application/json", "User-Agent": "HoneywiseMacro"})
    try:
        urllib.request.urlopen(request, timeout=30).close()
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"Discord said no: {exc.code} {exc.read(500).decode(errors='replace')}") from None


if __name__ == "__main__":
    hook = os.environ.get("DISCORD_UPDATES_WEBHOOK", "").strip()
    if not hook:
        print("::warning::Nothing was posted: the repository has no secret DISCORD_UPDATES_WEBHOOK yet.")
    elif not HOOK.fullmatch(hook):
        raise SystemExit("The secret DISCORD_UPDATES_WEBHOOK isn't the address of a Discord webhook.")
    else:
        post(hook, message(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))))
        print("Posted.")
