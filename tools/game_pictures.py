"""Cut the pictures of the game that the window, the Live view page and the website show.

    git worktree add ../frames claude/live-frames      # the macro's own shots of the game
    python tools/game_pictures.py ../frames

They come from andrew's own game, except the wiki's: the tokens' faces (``icons/``), six of the
planters, the nectars' symbols and the Wealth Clock (``pictures/wiki/``). The
cuts leave out the game's bars, the chat and other players' names: look at every new one
before it goes in. To change a picture, change its line here and run this again.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
GAME, SITE = ROOT / "bssmacro/web/game", ROOT / "docs/game"
FULL = (250, 165, 2419, 1385)           # a 2560x1529 shot without the bars around it
S, Q = "frames/spread/all17_", "frames/sequences/all17_"
SPIDER = (250, 165, 2200, 1262)         # and without the messages that were in that one's corner

# Each field: its shot, and what stands out in it for the small picture (x, y, side in the cut's
# own 1000 by 562).
FIELDS = {
    "sunflower": (S + "r2_124312_069", 560, 20, 240),
    "dandelion": (S + "r1_110958_162", 170, 60, 280),
    "mushroom": (S + "r1_111657_470", 0, 0, 330),
    "clover": ("frames/roam2/clover_edge_fall_211013_962", 480, 60, 260),
    "blue_flower": (S + "r2_125608_872", 390, 0, 260),
    "bamboo": (S + "r1_115937_290", 310, 40, 300),
    "spider": (S + "r2_130347_469", 244, 0, 289),
    "strawberry": (S + "r1_112218_555", 440, 20, 260),
    "pineapple": (S + "r2_131255_943", 560, 0, 330),
    "stump": (S + "r1_120429_099", 700, 0, 290),
    "cactus": ("frames/spread/hop_pine_123850_939", 30, 40, 310),
    "pumpkin": (S + "r1_113516_558", 530, 40, 270),
    "pine_tree": (Q + "r2_132942_941", 230, 0, 260),
    "rose": (S + "r2_133438_742", 180, 0, 260),
    "mountain_top": (S + "r2_133820_683", 330, 0, 260),
    "pepper": (S + "r2_134319_687", 30, 10, 280),
    "coconut": (S + "r1_114408_444", 600, 200, 330),
}
# Other places, and the cut out of each shot.
PLACES = {
    "hive": ("frames/roam8/mushroom_walk_home_fail_000133_917", (347, 84, 1733, 864)),
    "cannon": ("frames/roam11/dandelion2_walk_home_fail_044928_861", (380, 120, 2400, 1256)),
    "dispenser": ("frames/roam8/clover_walk_home_fail_000942_157", (0, 165, 2133, 1365)),
    "beetle": ("frames/roam3/stump_walk_home_fail_214308_718", (347, 160, 2427, 1330)),
    "snail": (Q + "r2_131602_407", (400, 160, 2430, 1302)),
}
# The fields the website shows large too, and where to look in the other places' cells (across, 0 to 1).
LARGE = ("coconut", "pine_tree")
CELLS = {"hive": .19, "cannon": .3, "beetle": .84, "snail": .64}
# Names over other players' bees and bears, painted out: the middle of each, in the same 1000 by 562.
NAMES = {
    "bamboo": (631, 266), "blue_flower": (356, 358), "cactus": (613, 205), "clover": (732, 162),
    "coconut": (385, 180), "mushroom": (167, 201), "pepper": (546, 186), "pineapple": (285, 206),
    "pumpkin": (406, 139), "rose": (312, 177), "spider": (554, 161), "strawberry": (85, 276),
    "sunflower": (473, 162), "tokens": (960, 381),
}
# Pictures only the website has: the shot, its cut and the size.
EXTRA = {
    "tokens": (S + "r2_130417_405", (250, 165, 2250, 1290), (2000, 1125)),
    "quests": ("quests/2026-12-26_bucko_try/quest_log_1907_g13", (0, 640, 900, 1290), (900, 650)),
    "memory": ("", (692, 84, 1028, 336), (480, 360)),
}
# What the Wind Shrine and the blender show, in their order, and which of it is used.
SHRINE = """ticket gumdrops coconut stinger micro_converter honeysuckle whirligig field_dice smooth_dice
loaded_dice jelly_beans red_extract blue_extract glitter glue oil enzymes tropical_drink magic_bean
cloud_vial night_bell ant_pass treat atomic_treat sunflower_seed strawberry pineapple blueberry
bitterberry""".split()
USED = set("""ticket coconut stinger field_dice jelly_beans glue treat strawberry blueberry pineapple ant_pass
gumdrops glitter sunflower_seed oil enzymes red_extract blue_extract bitterberry
tropical_drink cloud_vial""".split())
# The planters in the bag, and how far down each is. The bag writes how many there are over the right
# side, so that side is the left one turned over.
PLANTERS = {"paper": 498, "plastic": 678, "red_clay": 768, "blue_clay": 858, "tacky": 948, "pesticide": 1038}
# Those not in the bag, from the wiki (pictures/wiki/), and where the ones with something behind
# them are in their picture.
WIKI = {
    "planter_candy": ("candy_planter", None), "planter_heat-treated": ("heat_treated_planter", None),
    "planter_hydroponic": ("hydroponic_planter", None),
    "planter_planter_of_plenty": ("planter_of_plenty", None),
    "planter_petal": ("petal_planter", (120, 600, 880, 680)),
    "planter_ticket": ("ticket_planter", (24, 48, 156, 136)),
}
NECTARS = ("comforting", "invigorating", "motivating", "refreshing", "satisfying")
TOKENS = {
    "honey": "honey/Honey", "haste": "haste/Haste_Token.png", "focus": "focus/", "melody": "melody/",
    "baby_love": "baby love/", "bear_morph": "bear morph/", "blue_boost": "blue boost/",
    "red_boost": "red boost/", "white_boost": "other/White_Boost", "bomb": "bomb/Buzz_Bomb_",
    "token_link": "token link/", "inspire": "inspire/", "target_practice": "target practice/Target_Practice",
    "treat": "treat/disc_Treat.png", "balloon": "other/Inflate_Balloon", "pollen_mark": "other/Pollen_Mark",
    "honey_mark": "other/Honey_Mark", "mark_surge": "other/Mark_Surge", "flame": "other/Flame_Fuel",
}


def read(frames: Path, name: str) -> np.ndarray:
    for end in ("", ".jpg", ".png"):
        if (frames / (name + end)).is_file():
            return cv2.imread(str(frames / (name + end)))
    raise SystemExit(f"{name} isn't in {frames}")


def fit(pic: np.ndarray, w: int, h: int) -> np.ndarray:
    return cv2.resize(pic, (w, h), interpolation=cv2.INTER_AREA)


def unnamed(pic: np.ndarray, x: int, y: int) -> np.ndarray:
    """Without the name at x, y (it's about 60 by 14 of the cut's 1000 by 562)."""
    k = pic.shape[1] / 1000
    l, t, r, b = max(0, int((x - 32) * k)), int((y - 8) * k), int((x + 32) * k), int((y + 8) * k)
    mask = np.zeros(pic.shape[:2], np.uint8)
    mask[t:b, l:r] = 255
    return cv2.inpaint(pic, mask, 5, cv2.INPAINT_TELEA)


def cell(name: str, pic: np.ndarray, middle: float) -> None:
    """A picture for a cell of the website's honeycomb, which is higher than it's wide."""
    h, w = pic.shape[:2]
    side = round(h * 600 / 693)
    left = int(np.clip(middle * w - side / 2, 0, w - side))
    cv2.imwrite(str(SITE / f"{name}_c.webp"), fit(pic[:, left:left + side], 600, 693),
                [cv2.IMWRITE_WEBP_QUALITY, 74])


def jpg(path: Path, pic: np.ndarray, quality: int = 82) -> None:
    cv2.imwrite(str(path), pic, [cv2.IMWRITE_JPEG_QUALITY, quality, cv2.IMWRITE_JPEG_PROGRESSIVE, 1,
                                 cv2.IMWRITE_JPEG_OPTIMIZE, 1])


def loose(pic: np.ndarray, tol: int = 26, trim: bool = False) -> np.ndarray:
    """An item without the flat colour behind it, which touches the edge of the cut."""
    h, w = pic.shape[:2]
    mask = np.zeros((h + 2, w + 2), np.uint8)
    near = np.zeros((h, w), np.uint8)
    for flat in (pic[0], pic[h // 2, :3], pic[-1]):     # the frame round it, and what's behind it
        near |= (np.abs(pic.astype(int) - np.median(flat, axis=0)).max(axis=2) < tol).astype(np.uint8)
    for x, y in [(x, y) for x in range(w) for y in (0, h - 1)] + [(x, y) for y in range(h) for x in (0, w - 1)]:
        if near[y, x] == 1:
            cv2.floodFill(near, mask, (x, y), 2)
    solid = np.where(near == 2, 0, 255).astype(np.uint8)
    # Only the item itself: the biggest piece.
    n, parts, stats, _ = cv2.connectedComponentsWithStats(solid)
    solid[parts != 1 + stats[1:, 4].argmax()] = 0
    if trim:                # a light colour behind it shows in the edge
        solid = cv2.erode(solid, np.ones((3, 3), np.uint8))
    alpha = cv2.GaussianBlur(solid, (3, 3), 0)
    alpha[solid == 0] = np.minimum(alpha[solid == 0], 90)
    # The dark outline goes on under the soft edge, so none of the blue shows.
    pic = pic.copy()
    pic[solid == 0] = (30, 30, 30)
    ys, xs = np.nonzero(solid)
    return np.dstack([pic, alpha])[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def lifted(pic: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    """What's in the box, without what's behind it."""
    k = min(1, 500 / max(pic.shape[:2]))
    pic = cv2.resize(pic[..., :3], None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    mask = np.zeros(pic.shape[:2], np.uint8)
    cv2.grabCut(pic, mask, [int(v * k) for v in box], np.zeros((1, 65)), np.zeros((1, 65)), 8,
                cv2.GC_INIT_WITH_RECT)
    solid = np.where(mask % 2, 255, 0).astype(np.uint8)
    solid = cv2.erode(cv2.morphologyEx(solid, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)),
                      np.ones((2, 2), np.uint8))
    return trimmed(np.dstack([pic, solid]))


def trimmed(pic: np.ndarray) -> np.ndarray:
    """Without the empty border."""
    ys, xs = np.nonzero(pic[..., 3] > 20)
    return pic[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def square(pic: np.ndarray, side: int = 96) -> np.ndarray:
    h, w = pic.shape[:2]
    n = max(h, w)
    out = np.zeros((n, n, 4), np.uint8)
    out[(n - h) // 2:(n - h) // 2 + h, (n - w) // 2:(n - w) // 2 + w] = pic
    a = out[..., 3:].astype(np.float32) / 255
    small = cv2.resize(out[..., :3] * a, (side, side), interpolation=cv2.INTER_AREA)
    sa = cv2.resize(a, (side, side), interpolation=cv2.INTER_AREA)[..., None]
    return np.dstack([small / np.maximum(sa, 1e-3), sa * 255]).clip(0, 255).astype(np.uint8)


def png(name: str, pic: np.ndarray) -> None:
    cv2.imwrite(str(GAME / f"{name}.png"), square(pic), [cv2.IMWRITE_PNG_COMPRESSION, 9])


def main() -> None:
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("frames", type=Path, help="a checkout of claude/live-frames")
    frames = ask.parse_args().frames
    GAME.mkdir(exist_ok=True)
    SITE.mkdir(exist_ok=True)

    for name, (shot, x, y, side) in FIELDS.items():
        l, t, r, b = SPIDER if name == "spider" else FULL
        pic = read(frames, shot)[t:b, l:r]
        if name in NAMES:
            pic = unnamed(pic, *NAMES[name])
        jpg(GAME / f"{name}.jpg", fit(pic, 960, 540))
        k = pic.shape[1] / 1000
        small = pic[int(y * k):int((y + side) * k), int(x * k):int((x + side) * k)]
        jpg(GAME / f"{name}_s.jpg", fit(small, 112, 112))
        cell(name, pic, (x + side / 2) / 1000)
        if name in LARGE:
            cv2.imwrite(str(SITE / f"{name}.webp"), fit(pic, 1600, 900), [cv2.IMWRITE_WEBP_QUALITY, 74])
        jpg(SITE / f"{name}_s.jpg", fit(pic, 224, 126), 78)
    for name, (shot, (l, t, r, b)) in PLACES.items():
        pic = read(frames, shot)[t:b, l:r]
        jpg(GAME / f"{name}.jpg", fit(pic, 960, 540))
        side = pic.shape[0]
        small = pic[:, -side:] if name in ("beetle", "hive") else pic[:, :side]
        jpg(GAME / f"{name}_s.jpg", fit(small, 112, 112))
        size = (1920, 1080) if name == "cannon" else (1280, 720)
        cv2.imwrite(str(SITE / f"{name}.webp"), fit(pic, *size), [cv2.IMWRITE_WEBP_QUALITY, 76])
        if name in CELLS:
            cell(name, pic, CELLS[name])

    shrine = sorted(frames.glob("stops/*/*/look_wind_shrine_*.png"))[0].parent
    for i, name in enumerate(SHRINE, 1):
        if name in USED:
            page = cv2.imread(str(shrine / f"look_wind_shrine_{i:02}.png"))
            png(name, loose(page[275:364, 428:517]))
    blender = sorted(frames.glob("stops/*/*/look_blender_*.png"))[0].parent
    png("super_smoothie", loose(cv2.imread(str(blender / "look_blender_19.png"))[125:292, 78:218]))
    snow = read(frames, "ui/2026-12-25_update/bag_left_104056")[748:818, 6:41]
    png("snowflake", loose(np.hstack([snow, snow[:, ::-1]]), 30, trim=True))
    board = cv2.imread(str(sorted(frames.glob("stops/**/by_hand/mm9.jpg"))[0]))    # Memory Match
    jpg(GAME / "memory_s.jpg", fit(board[70:410, 690:1030], 112, 112))
    png("royal_jelly", loose(board[262:311, 958:1002], 40))
    for name, (shot, (l, t, r, b), size) in EXTRA.items():
        pic = (read(frames, shot) if shot else board)[t:b, l:r]
        if name in NAMES:
            pic = unnamed(pic, *NAMES[name])
        cv2.imwrite(str(SITE / f"{name}.webp"), fit(pic, *size), [cv2.IMWRITE_WEBP_QUALITY, 78])
    bag = read(frames, "planters/2026-12-24_step1_aa31a9f7/bag_frame06")
    for name, y in PLANTERS.items():
        half = bag[y:y + 74, 6:40]
        png(f"planter_{name}", loose(np.hstack([half, half[:, ::-1]]), 45, trim=True))
        shutil.copy(GAME / f"planter_{name}.png", SITE)
    wiki = frames / "pictures/wiki"
    for name, (file, box) in WIKI.items():
        pic = cv2.imread(str(wiki / f"{file}.png"), cv2.IMREAD_UNCHANGED)
        png(name, lifted(pic, box) if box else trimmed(pic))
        shutil.copy(GAME / f"{name}.png", SITE)
    for name in NECTARS:                # white symbols, coloured where they're shown
        for place in (GAME, SITE):
            shutil.copy(wiki / f"{name}_nectar.png", place / f"nectar_{name}.png")
    clock = cv2.imread(str(wiki / "wealth_clock.png"))
    jpg(GAME / "clock_s.jpg", fit(clock[14:174, 28:188], 112, 112))
    for name, path in TOKENS.items():
        found = sorted(frames.glob(f"icons/{path}*"))
        found = found or sorted((frames / "icons" / path).glob("*.png"))
        pic = cv2.imread(str(found[0]), cv2.IMREAD_UNCHANGED)
        if pic.shape[2] == 3:
            pic = np.dstack([pic, np.full(pic.shape[:2], 255, np.uint8)])
        png(f"token_{name}", pic)


if __name__ == "__main__":
    main()
