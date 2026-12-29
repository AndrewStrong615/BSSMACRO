"""Cut Natro Macro's button and item pictures out of its AutoHotkey files.

Natro Macro (https://github.com/NatroTeam/NatroMacro, GPL-3.0) knows the
game's buttons, menus and items by small pictures, kept as base64 in
``nm_image_assets/*/bitmaps.ahk``. This writes the ones Honeywise Macro looks for to
PNG files, unchanged, with names that say where they belong:

    yes, dialog, e_button, ...      as Natro calls them
    bag_Gumdrops                    a row of the bag (nm_InventorySearch)
    blender_Glue, shrine_Glue       the item in the blender's and wind shrine's window
    MMTreat1, MMTitle, Chances1     memory match
    digit_0 ... digit_), sticker*   sticker stack
    news_king, news_died, ...       words of the game's messages, bottom right
    vicious_found2, vicious_dead2   signs in what the chat says of the Vicious Bee
    buff_Blessing, buff_0 ... buff_9    tiles and counts of the buff bar (StatMonitor's)
    boost_pinetree, ...             a field's boost in the buff bar, just begun

Usage:  python tools/port_natro_pictures.py <natro macro dir> bssmacro/core/pictures
"""

from __future__ import annotations

import base64
import re
import shutil
import sys
from pathlib import Path

# Natro only reads the last two chances left: "1" is in "10" too.
UNUSED = re.compile(r"Chances[3-8]")
GENERAL = {"e_button", "dialog", "yes", "no", "itemmenu", "questlog", "beemenu",
           "badgelist", "settingsmenu", "shopmenu", "hiveballoon"}
BLENDER = {"EndCraftG", "EndCraftR", "CancelCraft", "CloseGUI", "NoItems"}
FILES = ("3Planters.PNG", "planteralready.PNG", "standing.png")
RENAMED = {"BLove.PNG": "baby_love", "king.png": "news_king", "crab.png": "news_crab",
           "tunnelbeardead.PNG": "news_tunnel", "ChickDead.png": "news_chick",
           "ChickFled.png": "news_fled", "mondo3.png": "news_mondo",
           "mondobuff.png": "mondo_buff", "died.png": "news_died"}
BUFFS = {"pBMBlessing", "pBMBlessingx100"}
LINE = re.compile(r'(bitmaps|buff_characters|Shrine)((?:\["?[^"\]]+"?\])+)\s*:=.*?FromBase64\("([^"]+)"\)')


def name_of(folder: str, table: str, keys: list[str]) -> str | None:
    """What we call a picture, or None for one we have no use for."""
    key = keys[-1]
    if folder == "statmonitor":
        return f"buff_{key}" if table == "buff_characters" else \
            f"buff_{key[3:]}" if key in BUFFS else None
    if table == "Shrine":
        return f"shrine_{key}"
    if folder == "general":
        if key in GENERAL | BLENDER:
            return key
        if key == "FieldWaxB":      # the picture is the field dice; Natro named it wrong
            return "blender_FieldDice"
        return f"blender_{key[:-1]}" if re.fullmatch(r"[A-Z]\w+B", key) else None
    if folder == "inventory":
        return key if key == "item" else f"bag_{key}" \
            if key in ("Gumdrops", "Blueberry", "Strawberry", "Glitter") or "Planter" in key else None
    if folder == "kill":
        return f"vicious_{keys[1]}{key}" if keys[0] == "viciousbee" else None
    if folder == "boost":       # 1 and 3 show it at any time, which nothing asks for
        return f"boost_{key[:-1]}" if key.endswith("0") else None
    if UNUSED.fullmatch(key):
        return None
    if keys[0] == "stickerstackdigits":
        return "digit_close" if key == ")" else f"digit_{key}"
    return key


def main(natro: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    count = 0
    for folder, file in (("general", "bitmaps"), ("gui", "blendershrine_bitmaps"),
                         ("collect", "bitmaps"), ("inventory", "bitmaps"),
                         ("memorymatch", "bitmaps"), ("stickerstack", "bitmaps"),
                         ("stickerprinter", "bitmaps"), ("kill", "bitmaps"),
                         ("statmonitor", "bitmaps"), ("boost", "bitmaps")):
        text = (natro / "nm_image_assets" / folder / f"{file}.ahk").read_text("utf-8-sig")
        for table, keys, data in LINE.findall(text):
            parts = re.findall(r'\["?([^"\]]+)"?\]', keys)
            name = name_of("general" if folder == "gui" else folder, table, parts)
            if name:
                (out / f"{name}.png").write_bytes(base64.b64decode(data))
                count += 1
    for file in FILES:
        shutil.copyfile(natro / "nm_image_assets" / file, out / f"{Path(file).stem}.png")
        count += 1
    for file, name in RENAMED.items():
        shutil.copyfile(natro / "nm_image_assets" / file, out / f"{name}.png")
        count += 1
    print(f"{count} pictures in {out}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]))
