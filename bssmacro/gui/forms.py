"""Settings forms generated from the dataclasses in ``config.py``.

Every new setting shows up automatically, under "Other" until ``GROUPS`` says
where it belongs. Its description is the comment next to it in ``config.py``;
``LABELS``, ``HELP`` and ``CHOICES`` make some nicer.
"""

from __future__ import annotations

import dataclasses
import inspect
import re
from collections.abc import Callable
from functools import cache
from typing import Any, get_args, get_origin, get_type_hints

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget

from .. import constants, experimental
from ..config import (
    AI_STYLES,
    BUG_FIELDS,
    HOP_ROLES,
    HOTBAR_WHEN,
    RELAY_MODES,
    ROBO_ORDERS,
    STICKER_STACK,
    TEAM_ROLES,
)
from ..fielditems import ITEMS, lasts
from ..words import nice
from . import scenery
from . import theme as T
from . import widgets as W

# Options offered for a setting, by "Class.name" or just "name".
CHOICES: dict[str, list[str]] = {
    "FieldSlot.name": sorted(constants.FIELDS),
    "FieldSlot.style": ["", *AI_STYLES],
    "sprinkler": list(constants.SPRINKLER_COUNTS),
    "AIGatherSettings.style": list(AI_STYLES),
    "return_method": ["walk", "reset"],
    "move_method": ["cannon", "walk"],
    "amulet_popup": ["keep_old", "leave"],
    "mondo": ["off", "buff", "kill"],
    "HotbarSlot.when": list(HOTBAR_WHEN),
    "BlenderSlot.item": ["none", *sorted(constants.BLENDER_ITEMS)],
    "FieldItem.item": ["none", *sorted(ITEMS)],
    "ShrineSlot.item": ["none", *sorted(constants.SHRINE_ITEMS)],
    "sticker_printer": ["off", *constants.PRINTER_EGGS],
    "sticker_stack": list(STICKER_STACK),
    "beesmas_time": ["auto", "on", "off"],
    "backend": ["auto", "mss", "pil"],
    "VicHopSettings.role": list(HOP_ROLES),
    "MondoHopSettings.role": list(HOP_ROLES),
    "TadSyncSettings.role": list(TEAM_ROLES),
    "RoboBearSettings.role": list(TEAM_ROLES),
    "RoboBearSettings.order": list(ROBO_ORDERS),
    "RelaySettings.mode": list(RELAY_MODES),
    **{f"RoboBearSettings.{c}_field": sorted(constants.FIELDS)
       for c in ("any", "white", "red", "blue")},
}
# The same for settings that take any number of them.
MANY: dict[str, list[str]] = {
    "VicHopSettings.fields": ["pepper", "mountain top", "rose", "cactus", "spider", "clover"],
    "memory_first": [*sorted(constants.MEMORY_ITEMS), constants.MEMORY_OTHER],
    "memory_skip": sorted(constants.MEMORY_ITEMS),
    **{f"memory_{board}": sorted(names) for board, names in constants.MEMORY_PRIZES.items()},
    "tune_styles": list(AI_STYLES),
    "bug_skip": list(BUG_FIELDS),
    "boost_fields": sorted(constants.FIELDS),
    "glitter_fields": sorted(constants.FIELDS),
}

LABELS = {
    "MaterialSettings.stops": "Visit the free dispensers for it",
    "MaterialSettings.fights": "Fight what drops it",
    "RelaySettings.mode": "How to connect",
    "RelaySettings.name": "This account's name",
    "RelaySettings.code": "Code",
    "RelaySettings.address": "The hosting account's address",
    "RelaySettings.site": "Your website",
    "VicHopSettings.role": "This account is",
    "MondoHopSettings.role": "This account is",
    "TadSyncSettings.role": "This account is",
    "RoboBearSettings.role": "This account is",
    "TadSyncSettings.enabled": "Use Tad Sync",
    "RoboBearSettings.enabled": "Use Robo Bear helpers",
    "RoboBearSettings.order": "Which fields first",
    "any_field": "For any pollen, or goo",
    "white_field": "For white pollen",
    "red_field": "For red pollen",
    "blue_field": "For blue pollen",
    "glitter_before": "Use it before the end by",
    "glitter_extend": "Extend boosts with Glitter",
    "glitter_fields": "Only in these fields",
    "glitter_stay": "Stay in the field for it",
    "helper_1": "Move helper 1 on",
    "helper_2": "Move helper 2 on",
    "helper_3": "Move helper 3 on",
    "helpers_per_field": "Helpers in one field at most",
    "hop_meanwhile": "Hop servers meanwhile",
    "reset_to_field": "Change fields by a reset",
    "threshold": "On to the next field at",
    "auto_tune": "Learn the best style per field",
    "amulet_popup": "Amulet popups",
    "ant_challenge": "Ant Challenge",
    "backend": "How to read the screen",
    "backpack_offset": "Where the pollen meter is",
    "beesmas": "Which stops",
    "beesmas_interrupt": "Leave a field for these",
    "beesmas_time": "Visit the Beesmas stops",
    "boss_baby_love": "Wait for Baby Love first",
    "bot_allowed_users": "Others who may control it",
    "bot_channel_id": "Channel ID",
    "bot_token": "Bot token",
    "boost_minutes": "Stay in the boosted field for",
    "bug_kill_seconds": "Longest fight per field",
    "bug_skip": "Leave these alone",
    "bug_wait_minutes": "Go later than they're back by",
    "boost_fields": "Only in these boosted fields",
    "check_seconds": "Look for a disconnect every",
    "chick_minutes": "Leave the Commando Chick after",
    "circle_detours": "Go for anything round",
    "coin_detours": "Honey and treat tokens",
    "color_priorities": "Fit the order to your hive",
    "convert_balloon": "Empty the balloon too",
    "convert_timeout": "Give up making honey after",
    "dice_limit": "Field Dice a day at most",
    "dice_slot": "Field Dice, in hotbar slot",
    "disable_gathering": "Don't gather at all",
    "do_quests": "Do what quests ask",
    "dodge_crab": "Keep away from the Coconut Crab",
    "DashboardSettings.enabled": "Show it on this PC",
    "ReconnectSettings.enabled": "Rejoin by itself",
    "VicHopSettings.enabled": "Hunt the Vicious Bee",
    "FieldBoostSettings.enabled": "Keep my field boosted",
    "FieldItemSettings.enabled": "Use items while I gather",
    "FieldItemSettings.items": "Your items",
    "only_boosted": "Only while the field is boosted",
    "MondoHopSettings.enabled": "Hop servers for Mondo Chick",
    "ServerHopSettings.enabled": "Hop from server to server",
    "join_empty": "Join the emptiest servers",
    "loot_seconds": "Collect his loot for",
    "max_hops": "Pause after this many servers",
    "stop_at_night": "Only pause at night",
    "every_minutes": "Go again after",
    "explore": "Try something new",
    "fallback_public": "Fall back to a public server",
    "extras": "Other stops",
    "feed_bees": "Blueberries and strawberries",
    "field_guard_seconds": "Step back when no pollen comes in for",
    "full_bag_detour": "With a full bag, tokens within",
    "gather_boosted_field": "Gather in the boosted field",
    "gather_interrupt": "Leave a field for quest bugs",
    "gather_minutes": "Leave after",
    "haste_compensation": "Allow for haste",
    "hive_bees": "Bees in your hive",
    "honeystorm_seconds": "Collect after a Honeystorm for",
    "hop_length": "Length of a step",
    "hop_max_per_minute": "Tokens a minute at most",
    "hop_reach": "Reach for tokens within",
    "hop_timeout_seconds": "Wait for a server for",
    "hourly_report": "A report every hour",
    "key_delay": "Hold keys for",
    "lan": "Let phones on your Wi-Fi watch",
    "log_trips": "Keep a record of every trip",
    "balloon_wait": "Wait for the balloon at most",
    "max_backpack": "Go home with a bag of",
    "max_frames": "Keep at most",
    "max_minutes": "Go home at least every",
    "max_servers": "Servers to try in one go",
    "memory_first": "Prizes to take first",
    "memory_skip": "Prizes you never want",
    "memory_normal": "Normal: only go for",
    "memory_mega": "Mega: only go for",
    "memory_extreme": "Extreme: only go for",
    "memory_winter": "Winter: only go for",
    "min_backpack": "But only with a bag of at least",
    "min_minutes": "Never sooner than",
    "min_priority": "Ignore tokens below",
    "min_trials": "Trips before judging a style",
    "model_path": "Your own token model",
    "mondo": "Mondo Chick",
    "mondo_window_minutes": "Go for Mondo up to",
    "mondo_buff_seconds": "Hit Mondo for the buff for",
    "mondo_interrupt": "Leave a field for Mondo",
    "monster_respawn_percent": "Monster respawn time bonus",
    "move_method": "Travel by",
    "one_time": "One-time quests of others",
    "overview": "Look straight down",
    "overview_pitch": "How far to look down",
    "ping_user_id": "Your Discord user ID",
    "pings": "Ping me for",
    "precise": "The Precise Bee's rings",
    "priority": "Which quests go first",
    "private_server_link": "Private server link",
    "problems_channel_id": "Channel for problems",
    "read_minutes": "Read the quest log every",
    "recenter_seconds": "Back to the middle every",
    "record_every": "One every",
    "record_frames": "Save pictures while gathering",
    "record_scale": "Size of the pictures",
    "remote": "Watch from any device",
    "reports_channel_id": "Channel for reports",
    "remote_picture": "Show the game's picture too",
    "reset_turn_offset": "Extra turns after a reset",
    "reset_wait": "Wait for a respawn",
    "rotate_fields": "Next field after every trip",
    "scheduled_restart_hours": "Rejoin every",
    "send_screenshots": "Send pictures along",
    "site": "Your own tracker website",
    "snail_minutes": "Leave the Stump Snail after",
    "sprinkler_slot": "Sprinkler's hotbar slot",
    "sprinkler_spacing": "Sprinkler spacing",
    "sticker_printer": "Sticker printer egg",
    "stagger_boosts": "One boost at a time",
    "stuck_timeout": "Leave when the bag stops filling for",
    "studs_per_pixel": "Studs per pixel",
    "style": "Style",
    "token_priority": "Which tokens go first",
    "tune_styles": "Styles to compare",
    "use_ant_passes": "Ant passes",
    "buy_ant_passes": "Tickets, to buy ant passes",
    "glitter_limit": "Glitter a day at most",
    "glitter_slot": "Glitter, in hotbar slot",
    "gumdrop_slot": "Gumdrops, in hotbar slot",
    "reboost_minutes": "Add the next boost after",
    "stop_after_hours": "Stop boosting after",
    "use_booster": "Use the free field booster first",
    "use_dipper": "Hold left click while gathering",
    "visit_minutes": "Without the log, visit every",
    "walkspeed": "Walk speed",
    "webhook_url": "Webhook URL",
    "window_title": "Title of the game's window",
}
# Where the comment in config.py says too little, or is written for programmers.
HELP = {
    "MaterialSettings.stops": "Blueberries, strawberries, treats, coconuts and royal jelly have one. "
                              "The extracts use the one for their berries.",
    "MaterialSettings.fights": "The Spider, King Beetle and Tunnel Bear, whenever they're back. It takes "
                               "time away from the field.",
    "mode": "One account hosts, the others join it. With accounts on different networks, meet at "
            "a website of your own.",
    "code": "The same on all your accounts. Keep it to yourself: whoever has it can join.",
    "address": "To join it. The page of the hosting account shows it.",
    "hop_meanwhile": "As the main account. Off does everything else until a searcher finds a bee.",
    "glitter_before": "Seconds before the boost is over.",
    "glitter_extend": "As the main account, in a field that a field booster picked. The hotbar slot "
                      "and the most a day are on the page Auto Field Boost.",
    "glitter_fields": "",
    "glitter_stay": "Doesn't go home in the last minute before.",
    "helper_1": "To the field picked as its next, under Helper accounts.",
    "helper_2": "",
    "helper_3": "",
    "helpers_per_field": "",
    "order": "Hard fields are those that need more bees. By hand, you send them yourself.",
    "any_field": "Only while no quest asks for a field or color.",
    "white_field": "",
    "red_field": "",
    "blue_field": "",
    "reset_to_field": "As a helper. Faster, but the pollen in its bag is lost.",
    "threshold": "How far the quest is by then.",
    "amulet_popup": "Keep the one you have, or leave the popup for you.",
    "auto_tune": "Compares the AI's styles on your fields, by the honey they make.",
    "backend": "Auto is right unless the macro can't see the game.",
    "backpack_offset": "Pixels right of the middle, and down.",
    "beesmas_time": "Auto goes only while the event is on.",
    "balloons": "On a blue hive, gather near the balloons in the field.",
    "blooms": "Pop the blooms in the field and catch their petals.",
    "bot_token": "To control the macro from Discord. Leave empty for no bot.",
    "boss_baby_love": "Up to 30 s before the King Beetle and Tunnel Bear, for more loot.",
    "bug_kill_seconds": "It ends sooner once the health bars are gone.",
    "bot_allowed_users": "Their Discord user IDs, with commas. Empty is only you.",
    "bot_channel_id": "The channel it listens in. Without a webhook, messages come here too.",
    "check_seconds": "",
    "convert_timeout": "",
    "do_quests": "Gather, beat bugs and use field boosters for them. Off only visits the givers.",
    "full_bag_detour": "When it's nearly full, tokens further away are left.",
    "gather_boosted_field": "Reads which field the booster picked, and goes there.",
    "join_empty": "Those have often just started, so it's rarely night there.",
    "loot_seconds": "15 to 60.",
    "max_hops": "If it wasn't night on any of them. 0 keeps going.",
    "stop_at_night": "Off pauses on every server it joins.",
    "max_servers": "Then it goes back to everything else.",
    "min_priority": "By the numbers below.",
    "memory_skip": "",
    "mondo": "At the top of every hour. Kill stays until it's dead or leaves. Buff only hits it "
             "for a while, for a share in the buff.",
    "mondo_buff_seconds": "When it's set to buff.",
    "mondo_interrupt": "Off waits for the trip to end, and may come too late.",
    "bug_skip": "",
    "bug_wait_minutes": "0 goes as soon as they're back.",
    "boost_fields": "None picked goes to whichever field got the boost.",
    "stagger_boosts": "Saves the next booster until the boost before it is over.",
    "fallback_public": "After five tries in a row that the private one didn't let us in.",
    "min_trials": "",
    "read_minutes": "",
    "record_every": "",
    "record_frames": "To label tokens in, for training.",
    "tune_styles": "",
    "visit_minutes": "For when the quest log can't be read.",
    "chick_minutes": "0 stays until it's dead.",
    "circle_detours": "Without a token model this mistakes trees for tokens.",
    "coin_detours": "Found by their color.",
    "color_priorities": "Raises the tokens top players of your color go for.",
    "convert_balloon": "Waits at the hive until the balloon is empty.",
    "dodge_crab": "Didn't help in the two trips it was tried.",
    "enabled": "",
    "explore": "Share of trips that try a style that isn't the best yet, 0 to 1.",
    "extras": "",
    "field_guard_seconds": "Walks back the way it came. 0 turns this off.",
    "dice_limit": "0 has no limit.",
    "dice_slot": "Not Smooth or Loaded Dice. 0 uses none.",
    "glitter_limit": "0 has no limit.",
    "glitter_slot": "0 uses none.",
    "only_boosted": "By dice, Glitter or a field booster. An item is then used once in each boost, or again "
                    "whenever it's over.",
    "reboost_minutes": "8 to 15. A boost lasts 15 minutes, and stacks if the next comes in time.",
    "stop_after_hours": "Counted from when you press Start. 0 keeps going.",
    "use_booster": "Whenever it's ready. If it picks another field, dice or glitter follow.",
    "gumdrop_slot": "One every 5 seconds while a quest asks for goo. 0 uses none.",
    "haste_compensation": "Reads your haste and walks shorter for it.",
    "hive_bees": "Some places only open up with enough bees.",
    "hive_slot": "1 to 6, counted from the ramp.",
    "key_delay": "",
    "lan": "Shows the address to open on them above.",
    "lobs": "Catch tokens that abilities throw through the air.",
    "log_trips": "In data/training/trips.jsonl.",
    "max_backpack": "In every field. A field can have a lower limit of its own.",
    "max_minutes": "0 leaves the time out of it.",
    "min_backpack": "For going home by the time above.",
    "model_path": "An ONNX file. Empty uses the built-in one.",
    "monster_respawn_percent": "Yours in the game, so bugs and bosses are visited that much sooner.",
    "move_method": "For fields that can be reached both ways.",
    "one_time": "The Mother Bear's, Science Bear's and so on. You hand them in yourself. For "
                "the Black Bear's, pick him above.",
    "overview": "Most of the field is in view, so there's no need to look around.",
    "overview_pitch": "Presses of Page Up. 10 is straight down.",
    "ping_user_id": "Who to ping, and who may control it.",
    "problems_channel_id": "Its ID, if you want them apart. The bot posts there.",
    "reports_channel_id": "Its ID, if you want them apart. The bot posts there.",
    "pings": "",
    "port": "The page is at http://localhost: and this number.",
    "RelaySettings.site": "Its address. The steps are on our GitHub page.",
    "RelaySettings.port": "Where the other accounts reach the hosting one.",
    "precise": "All three for a stack of Precision, up to ten, then only for a Precise Mark.",
    "priority": "Higher goes first.",
    "private_server_link": "Empty joins a public server.",
    "record_scale": "1 is full size, 0.5 half.",
    "remote": "Sends what the page shows to our website, for whoever has your passcode.",
    "remote_picture": "Everything in the game's window, chat too. Only sent while somebody looks.",
    "reset_turn_offset": "In steps of 45 degrees. 4 if paths run backwards.",
    "rotate_fields": "Off stays with the first field.",
    "scheduled_restart_hours": "0 never does.",
    "site": "Empty uses ours. The steps are on our GitHub page.",
    "snail_minutes": "It keeps its damage for the next visit. 0 stays until it's dead.",
    "sprinkler_spacing": "Between two of them, if yours is one of which you place several.",
    "studs_per_pixel": "Measured by the calibrate command of the source code.",
    "style": "Smart goes for the best token in reach, or the flowers left alone longest. Hop makes "
             "short hops between tokens, like top players.",
    "token_priority": "Higher goes first.",
    "buy_ant_passes": "When a quest asks for ants and you have no pass left.",
    "feed_bees": "Fed to your bees when a quest asks for it.",
    "use_ant_passes": "For the Ant Challenge, when a quest asks for ants.",
    "use_dipper": "",
    "walkspeed": "Without haste or other buffs. If this is wrong, the macro walks past things. "
                 "It can change when you change your bees.",
    "webhook_url": "From your channel's settings in Discord, under Integrations.",
}
UNITS = {
    "threshold": "%", "glitter_before": "s",
    "gather_minutes": "min", "boost_minutes": "min", "mondo_window_minutes": "min past",
    "loot_seconds": "s", "bug_kill_seconds": "s", "record_every": "s", "balloon_wait": "s",
    "convert_timeout": "s",
    "stuck_timeout": "s", "reset_wait": "s", "key_delay": "s", "look_every": "s",
    "max_backpack": "%", "min_backpack": "%", "monster_respawn_percent": "%",
    "scheduled_restart_hours": "h", "stop_after_hours": "h", "walkspeed": "studs/s", "hop_reach": "studs",
    "hop_length": "studs", "full_bag_detour": "studs", "sprinkler_spacing": "studs",
    "max_frames": "pictures",
}

# Settings that aren't in the generic forms: they live elsewhere in the window ...
HIDDEN = {"CaptureSettings.always_on_top", "CaptureSettings.theme", "GatherSettings.fields",
          "CaptureSettings.own_pictures",
          "AIGatherSettings.hive_color", "MaterialSettings.first", "MaterialSettings.field",
          # ... or nothing in the macro reads them.
          "GatherSettings.fast_pine_return", "AIGatherSettings.max_fps",
          "AIGatherSettings.eco_mode", "AIGatherSettings.show_overlay",
          "ReconnectSettings.claim_method",
          "CharacterSettings.has_parachute", "CharacterSettings.has_glider",
          "CharacterSettings.shift_lock", "CaptureSettings.debug_screenshots"}

HINTS = {"webhook_url": "https://discord.com/api/webhooks/…", "model_path": "Built in",
         "private_server_link": "https://www.roblox.com/share…"}

ADVANCED = "More options"
# Groups that start folded away: few people need them, and a page is easier without.
TEAM = "More than one account"
FOLDED = {ADVANCED, TEAM, "Fields for each color", "Token order", "Hop style", "Control it from Discord",
          "Pictures for the token model"}
# The settings of a class in groups: (title, a line under it, names), and the page
# that has them (see app.PAGES) where a class is spread over more than one.
GROUPS: dict[str, list[tuple]] = {
    "MaterialSettings": [("", "", ["stops", "fights"])],
    "GatherSettings": [
        ("", "", ["rotate_fields"], "gather"),
        ("Your sprinkler", "", ["sprinkler", "sprinkler_slot", "sprinkler_spacing"], "hive"),
        (ADVANCED, "", ["use_dipper", "stuck_timeout", "field_guard_seconds",
                        "disable_gathering"], "gather")],
    "AIGatherSettings": [
        ("", "", ["style"]),
        ("What it goes for", "", ["coin_detours", "precise", "blooms", "lobs", "balloons"]),
        ("Token order", "Which tokens go first",
         ["color_priorities", "min_priority", "full_bag_detour", "token_priority"]),
        ("Hop style", "Only used when the style is Hop",
         ["hop_reach", "hop_length", "hop_max_per_minute", "look_every", "look_steps"]),
        (ADVANCED, "", ["overview", "overview_pitch", "dodge_crab", "model_path",
                        "circle_detours", "recenter_seconds", "camera_tilt",
                        "studs_per_pixel"])],
    "TrainingSettings": [
        ("", "", ["auto_tune"]),
        (ADVANCED, "", ["log_trips", "tune_styles", "min_trials", "explore"]),
        ("Pictures for the token model", "",
         ["record_frames", "record_every", "record_scale", "max_frames"])],
    "ConvertSettings": [
        ("", "", ["max_backpack", "convert_balloon"]),
        (ADVANCED, "", ["balloon_wait", "convert_timeout", "max_minutes", "min_backpack",
                        "min_minutes"])],
    "CollectSettings": [
        ("Dispensers", "Collected whenever they're ready again.", ["dispensers"], "stops"),
        ("Other stops", "", ["extras", "ant_challenge"], "stops"),
        (ADVANCED, "", ["honeystorm_seconds"], "stops"),
        ("Bugs", "", ["bug_runs"], "bugs"),
        ("Bosses", "They cost nothing but time.", ["bosses", "mondo"], "bugs"),
        (ADVANCED, "", ["collect_loot", "bug_kill_seconds", "monster_respawn_percent",
                        "bug_wait_minutes", "mondo_buff_seconds", "mondo_interrupt",
                        "boss_baby_love", "snail_minutes", "chick_minutes",
                        "mondo_window_minutes", "bug_skip"], "bugs"),
        ("", "", ["field_boosters", "gather_boosted_field", "boost_minutes",
                 "stagger_boosts", "boost_fields"], "boosters"),
        ("", "Costs honey: 25K for normal, 500K for mega, 25M for extreme.",
         ["memory_match"], "memory"),
        ("Which prizes to go for", "With none picked for a board, it goes for any prize there. "
         "Picking prizes wasn't tried in Roblox yet. The winter board is switched on under Beesmas.",
         ["memory_normal", "memory_mega", "memory_extreme", "memory_winter"], "memory"),
        ("On every board", "Prizes to take first go before other pairs it knows. Anything else "
         "is what it can't name, like Star Treats.", ["memory_first", "memory_skip"], "memory"),
        ("", "These use up your own items, so they do nothing until you fill them in.",
         ["blender", "wind_shrine", "sticker_printer", "sticker_stack"], "machines"),
        ("", "", ["beesmas_time", "beesmas", "beesmas_interrupt"], "beesmas")],
    "QuestSettings": [
        ("Whose quests to do", "", ["polar_bear", "black_bear", "brown_bear", "bucko_bee",
                                    "riley_bee", "honey_bee", "one_time"]),
        ("What it may use up", "Nothing, unless you switch it on.",
         ["use_ant_passes", "buy_ant_passes", "feed_bees", "gumdrop_slot"]),
        (ADVANCED, "", ["do_quests", "gather_interrupt", "read_minutes", "visit_minutes",
                        "priority"])],
    "FieldBoostSettings": [
        ("", "Boosts the first field on your list, over and over. Best with other jobs off, so "
         "no boost is wasted.", ["enabled"]),
        ("What it may use up", "Nothing, until you fill in a slot. About 17 dice go into one "
         "boost, as each picks a field at random.",
         ["dice_slot", "dice_limit", "glitter_slot", "glitter_limit"]),
        ("", "", ["use_booster"]),
        (ADVANCED, "", ["reboost_minutes", "stop_after_hours"])],
    "FieldItemSettings": [
        ("", "In every field. The macro knows how long each item lasts.", ["enabled", "only_boosted"]),
        ("What it may use up", "Nothing, until you add an item and the hotbar slot it's in. Each is "
         "used once after you press Start, or again whenever it's over if you switch that on. What another "
         "item would replace waits for it, like an extract while a Super Smoothie lasts.", ["items"])],
    "MondoHopSettings": [
        ("", "In the first 14 minutes of every hour. It leaves your server, and goes back to "
         "your private one after, if you have one.", ["enabled"]),
        (TEAM, "Searchers begin the fights, the main account joins them for the loot", ["role"]),
        (ADVANCED, "", ["loot_seconds", "hop_timeout_seconds"])],
    "ServerHopSettings": [
        ("", "Pauses the macro once it's there, for you to play. Resume to hop on. Nothing else "
         "runs while this is on.", ["enabled", "stop_at_night", "join_empty"]),
        (ADVANCED, "", ["max_hops", "hop_timeout_seconds"])],
    "VicHopSettings": [
        ("", "The first hunt downloads Fuzzy Macro's bee detector, 11 MB.",
         ["enabled", "fields"]),
        (TEAM, "Searchers find the bee, the main account kills it", ["role", "hop_meanwhile"]),
        (ADVANCED, "", ["every_minutes", "max_servers", "hop_timeout_seconds"])],
    "RelaySettings": [
        ("", "", ["mode", "name", "code", "address", "site"]),
        (ADVANCED, "", ["port"])],
    "TadSyncSettings": [
        ("", "Once the main account gets a field boosted, its helpers gather there too, on the "
         "same server.", ["enabled", "role", "reset_to_field"]),
        ("Glitter", "Uses your Glitter, so it's off until you switch it on.",
         ["glitter_extend", "glitter_before", "glitter_stay", "glitter_fields"])],
    "RoboBearSettings": [
        ("", "You play the challenge yourself on the main account, with its quests pinned. The "
         "macro only looks at them there, and never presses a key.",
         ["enabled", "role", "order", "threshold", "helpers_per_field", "reset_to_field"]),
        ("Fields for each color", "For quests that don't name a field",
         ["any_field", "white_field", "red_field", "blue_field"])],
    "ReconnectSettings": [
        ("", "", ["enabled", "private_server_link", "fallback_public"]),
        (ADVANCED, "", ["scheduled_restart_hours", "check_seconds", "hive_slot"])],
    "DiscordSettings": [
        ("", "", ["webhook_url", "hourly_report", "send_screenshots", "ping_user_id", "pings"]),
        ("Control it from Discord", "Needs a bot of your own. The steps are on our GitHub page",
         ["bot_token", "bot_channel_id", "reports_channel_id", "problems_channel_id",
          "bot_allowed_users"])],
    "DashboardSettings": [
        ("", "", ["enabled", "lan", "remote", "remote_picture"]),
        (ADVANCED, "", ["port", "site"])],
    "HotkeySettings": [("", "Click one to change it, then restart Honeywise Macro.",
                        ["start", "pause", "stop"]),
                       (TEAM, "Send a helper account to its next field",
                        ["helper_1", "helper_2", "helper_3"])],
    "CharacterSettings": [
        ("You", "", ["walkspeed", "hive_bees"], "hive"),
        ("", "", ["move_method", "haste_compensation", "amulet_popup"], "travel"),
        (ADVANCED, "", ["reset_wait", "reset_turn_offset", "camera_pitch", "key_delay"],
         "travel")],
    "CaptureSettings": [("", "", ["window_title", "backend", "backpack_offset"])],
}
SPARE = {"CollectSettings": "stops", "GatherSettings": "gather", "CharacterSettings": "travel"}
# ^ of a class on more pages, the one where a setting shows up that no group names
TILES = {"QuestSettings": {"polar_bear", "black_bear", "brown_bear", "bucko_bee", "riley_bee",
                           "honey_bee"}}       # switches to show as tiles


def label_for(name: str, cls: type | None = None) -> str:
    return (cls and LABELS.get(f"{cls.__name__}.{name}")) or LABELS.get(name) or re.sub(r" (minutes|seconds|hours)$", "",
                                      name.replace("_", " ")).capitalize()


def unit_for(name: str) -> str:
    if name in UNITS:
        return UNITS[name]
    return next((u for end, u in (("_minutes", "min"), ("_seconds", "s")) if name.endswith(end)), "")


def option(value: str) -> str:
    """How a choice reads: "keep_old" as "Keep old"."""
    if value in ("mss", "pil"):
        return value.upper()
    if value in constants.FIELDS:
        return nice(value)
    return value.replace("_", " ").capitalize() if value.islower() else value or "Default"


@cache
def descriptions(cls: type) -> dict[str, str]:
    """``name: type = default  # comment`` -> {name: comment}."""
    try:
        src = inspect.getsource(cls)
    except (OSError, TypeError):
        return {}
    out = {}
    for m in re.finditer(r"^\s+(\w+):[^#\n]*#\s*(.+)$", src, re.MULTILINE):
        text = m.group(2).strip().removeprefix("hop: ")
        out[m.group(1)] = text[0].upper() + text[1:] + ("" if text[-1] in ".)?" else ".")
    return out


def help_for(cls: type, name: str) -> str:
    return HELP.get(f"{cls.__name__}.{name}") or HELP.get(name, descriptions(cls).get(name, ""))


def _for(table: dict[str, list[str]], cls: type, name: str) -> list[str] | None:
    return table.get(f"{cls.__name__}.{name}") or (table.get(name) if name != "name" else None)


def groups_for(cls: type, page: str = "") -> list[tuple[str, str, list[str]]]:
    """The groups to show (on one page), with what no group names (a new setting) in one
    of its own."""
    names = [f.name for f in dataclasses.fields(cls) if f"{cls.__name__}.{f.name}" not in HIDDEN]
    every = GROUPS.get(cls.__name__, [])
    groups = [(t, note, [n for n in ns if n in names]) for t, note, ns, *on in every
              if not (page and on) or on[0] == page]
    left = [n for n in names if not any(n in g[2] for g in every)]
    if left and page in ("", SPARE.get(cls.__name__, page)):
        at = next((i for i, g in enumerate(groups) if g[0] in FOLDED), len(groups))
        groups.insert(at, ("Other" if groups else "", "", left))
    return [g for g in groups if g[2]]


def options_for(cls: type, name: str) -> tuple[str, ...]:
    """What there is to pick for a setting, as it reads in the window."""
    one, many = _for(CHOICES, cls, name), _for(MANY, cls, name)
    return tuple(option(o) for o in one or ()) + tuple(nice(o) for o in many or ())


def item_type(cls: type, name: str) -> type | None:
    """What a list of small dataclasses holds."""
    tp = get_type_hints(cls)[name]
    item = get_args(tp)[0] if get_origin(tp) is list else None
    return item if dataclasses.is_dataclass(item) else None


def _picked(chosen: list[str], name: str = "") -> str:
    any_prize = name.removeprefix("memory_") in constants.MEMORY_PRIZES
    return f"{len(chosen)} picked" if chosen else "Any prize" if any_prize else "None picked"


class Form:
    """Two-way binding between dataclass instances and widgets.

    Widgets hold the values until :meth:`commit` writes them back (which
    can raise ValueError for a bad number). ``on_change`` hears of every change."""

    def __init__(self, objs: list[Any], on_change: Callable[[], None], page: str = ""):
        self.on_change = on_change
        self.getters: list[Callable[[], None]] = []
        self.rows: dict[str, QWidget] = {}          # by the key in finding.py
        self.folds: dict[str, W.Fold] = {}
        self.widget = QWidget()
        self.box = W.column(self.widget)
        for obj in objs:
            for title, note, names in groups_for(type(obj), page):
                self._group(obj, title, note, names)

    # ------------------------------------------------------------ layout
    def _group(self, obj, title: str, note: str, names: list[str]) -> None:
        if title in FOLDED:
            # Says what's in there: "More options" alone hid too much (andrew, Dec 30).
            part = W.Fold(title, note or ", ".join(label_for(n, type(obj)) for n in names))
            box = part.box
            self.folds.update(dict.fromkeys(names, part))
        else:
            part = QWidget()
            box = W.column(part)
            if title:
                box.addWidget(W.label(title, "h2"))
                box.addSpacing(2 if note else 10)
            if note:
                box.addWidget(W.label(note, "muted", wrap=True))
                box.addSpacing(10)
        last = self.box.count() and self.box.itemAt(self.box.count() - 1).widget()
        if last:
            self.box.addSpacing(10 if isinstance(last, W.Fold) and isinstance(part, W.Fold) else 24)
        self.box.addWidget(part)
        hints = get_type_hints(type(obj))
        tiles = [n for n in names if n in TILES.get(type(obj).__name__, ())]
        if tiles:
            box.addWidget(self._tiles(
                {n: getattr(obj, n) for n in tiles},
                lambda n, on: setattr(obj, n, on), lambda n: label_for(n).title(), "{}",
                {n for n in tiles if experimental.is_new(type(obj), n)}))
        card = None
        for name in (n for n in names if n not in tiles):
            tp, value = hints[name], getattr(obj, name)
            origin = get_origin(tp)
            wide = None
            if origin is dict and value and all(isinstance(v, bool) for v in value.values()):
                wide = self._tiles(value, value.__setitem__, nice, name + ".{}",
                                   {k for k in value if experimental.is_new(type(obj), name, k)})
            elif origin is dict:
                wide = self._numbers(value, name)
            elif origin is list and dataclasses.is_dataclass(get_args(tp)[0]):
                wide = ListEditor(obj, name, get_args(tp)[0], self)
            elif _for(MANY, type(obj), name):
                wide = self._many(obj, name, tp, value)
            if wide is None:
                if card is None:
                    card = W.frame()
                    inside = W.column(card)
                    if box.count() and not (title and box.count() <= 4 and not tiles
                                            and self._only_heads(box)):
                        box.addSpacing(10)
                    box.addWidget(card)
                else:
                    inside.addLayout(W.row(None, W.line(), margins=(16, 0, 16, 0)))
                inside.addWidget(self._row(obj, name, tp, value))
                continue
            card = None
            if isinstance(wide, W.Chips) and len(wide.options) > 12:    # out of the way
                fold = W.Fold(label_for(name), _picked(wide.value(), name))
                wide.changed.connect(lambda v, fold=fold, name=name: fold.put(_picked(v, name)))
                fold.box.addWidget(wide)
                box.addSpacing(8)
                box.addWidget(fold)
                self.rows[name], self.folds[name] = fold, fold
                continue
            if len(names) > 1 or not title:
                if not self._only_heads(box):
                    box.addSpacing(16)
                if names.index(name) or not title or isinstance(wide, ListEditor):
                    box.addWidget(W.label(label_for(name), "strong"))
                    text = help_for(type(obj), name)
                    if text:
                        box.addWidget(W.label(text, "small", wrap=True))
                    box.addSpacing(8)
            self.rows[name] = wide
            box.addWidget(wide)

    @staticmethod
    def _only_heads(box) -> bool:
        return all(not box.itemAt(i).widget() or box.itemAt(i).widget().property("role")
                   for i in range(box.count()))

    def _row(self, obj, name: str, tp, value) -> QWidget:
        holder = QWidget()
        head = W.label(label_for(name, type(obj)), "strong")
        if experimental.is_new(type(obj), name):
            head = W.row(None, head, W.tag(experimental.TAG, experimental.NOTE), None, gap=8)
        text = W.column(None, head, gap=1)
        desc = help_for(type(obj), name)
        if desc:
            text.addWidget(W.label(desc, "small", wrap=True))
        control = self._control(obj, name, tp, value)
        control.setAccessibleName(label_for(name, type(obj)))
        line = W.row(holder, gap=24, margins=(16, 12, 16, 12))
        line.addLayout(text, 1)
        line.addWidget(control)
        self.rows[name] = holder
        return holder

    def _control(self, obj, name: str, tp, value) -> QWidget:
        origin = get_origin(tp)
        if tp is bool:
            w = W.Toggle(value)
            w.changed.connect(self.on_change)
            self.getters.append(lambda: setattr(obj, name, w.value()))
            return w
        if type(obj).__name__ == "HotkeySettings":
            w = W.KeyPicker(value, name.startswith("helper_"))
            w.changed.connect(self.on_change)
            self.getters.append(lambda: setattr(obj, name, w.value()))
            return w
        width, unit = 280, None
        if origin is list:
            text, conv = ", ".join(map(str, value)), (
                lambda s: [v.strip() for v in s.split(",") if v.strip()])
        elif origin is tuple:
            types = [type(v) for v in value]
            text, width = ", ".join(map(str, value)), 130

            def conv(s: str) -> tuple:
                parts = s.split(",")
                if len(parts) != len(types):
                    raise ValueError(s)
                return tuple(int(round(float(v))) if t is int else float(v)
                             for t, v in zip(types, parts))
        elif tp in (int, float):
            text, unit, conv = f"{value:g}" if tp is float else str(value), unit_for(name), W.to_number if tp is float else tp
            width = 96 + 8 * len(unit)
        else:
            text, conv = str(value), str
        options = _for(CHOICES, type(obj), name)
        if options:
            pairs = [(o, option(o)) for o in options]
            if type(obj).__name__ == "FieldItem":       # with how long each lasts
                pairs = [(o, f"{text}, {lasts(o)}" if o in ITEMS else text) for o, text in pairs]
                w = W.Select(value, pairs, 280, scenery.item)
            else:
                w = (W.Segmented if len(options) <= 4 else W.Select)(text, pairs)
            w.changed.connect(self.on_change)
        else:
            w = W.Entry(text, width, unit, secret="token" in name, hint=HINTS.get(name, ""))
            w.textEdited.connect(self.on_change)

        def get() -> None:
            try:
                setattr(obj, name, conv(w.value().strip()))
            except ValueError:
                if isinstance(w, W.Entry):
                    w.set_bad(True)
                raise ValueError(f"“{w.value()}” isn't a valid value for "
                                 f"{label_for(name).lower()}.") from None
            if isinstance(w, W.Entry):
                w.set_bad(False)
        self.getters.append(get)
        return w

    def _tiles(self, values: dict[str, bool], put: Callable[[str, bool], None],
               text: Callable[[str], str], key: str, new: set[str] = frozenset()) -> QWidget:
        pictured = all(k in ART for k in values)
        tiles = {k: W.Tile(text(k), v, ART[k] if pictured else "",
                           experimental.TAG if k in new else "", bool(new))
                 for k, v in values.items()}
        for k in new:
            tiles[k].setToolTip(experimental.NOTE)
        for k, t in tiles.items():
            t.changed.connect(self.on_change)
            self.rows[key.format(k)] = t
            self.getters.append(lambda k=k, t=t: put(k, t.value()))
        return W.TileGrid(tiles.values(), 230)

    def _many(self, obj, name: str, tp, value) -> QWidget:
        chosen = value if isinstance(value, list) else [
            v.strip() for v in value.split(",") if v.strip()]
        w = W.Chips(chosen, _for(MANY, type(obj), name), nice)
        w.changed.connect(self.on_change)
        self.getters.append(lambda: setattr(
            obj, name, w.value() if isinstance(value, list) else ", ".join(w.value())))
        return w

    def _numbers(self, values: dict[str, int], name: str) -> QWidget:
        cells = []
        for k, v in values.items():
            cell = W.frame("inset")
            cell.setFixedHeight(56)
            box = W.Entry(str(v), 72, "")
            box.setAccessibleName(k)
            box.textEdited.connect(self.on_change)
            W.row(cell, W.label(nice(k)), None, box, margins=(12, 0, 7, 0))
            cells.append(cell)
            self.rows[f"{name}.{k}"] = cell

            def get(k=k, box=box) -> None:
                try:
                    values[k] = int(box.text())
                    box.set_bad(False)
                except ValueError:
                    box.set_bad(True)
                    raise ValueError(f"“{box.text()}” isn't a whole number ({k}).") from None
            self.getters.append(get)
        grid = W.TileGrid(cells, 230)
        for c in cells:
            c.sizeHint = lambda: W.QSize(220, 56)
        return grid

    def commit(self) -> None:
        for get in list(self.getters):
            get()

    def reveal(self, key: str, scroll: W.Scroll) -> None:
        """Scroll to a setting and light it up for a moment."""
        w = self.rows.get(key) or self.rows.get(key.split(".")[0])
        if w is None:
            return
        fold = self.folds.get(key)
        if fold is not None:
            fold.open()
        light_up(w, scroll)


def light_up(w: QWidget, scroll: W.Scroll | None) -> None:
    """Scroll to something and make it glow, once the page has found its place."""
    def do() -> None:
        try:
            if scroll is not None and scroll.widget().isAncestorOf(w):
                scroll.show_widget(w, 120)
            Flash(w)
        except RuntimeError:        # gone again by now
            pass
    QTimer.singleShot(60, do)


class Flash(QWidget):
    """A honey-coloured glow over a widget that fades away."""

    def __init__(self, over: QWidget):
        small = isinstance(over, W.QLabel)      # a line of text: a little room round it
        super().__init__(over.parentWidget() if small else over)
        self.setAttribute(W.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(over.geometry().adjusted(-8, -5, 8, 5) if small else over.rect())
        self.show()
        self.glow = W.Glide(self, 1, ms=1600)
        self.glow.finished.connect(self.deleteLater)
        self.glow.to(0)

    def paintEvent(self, _event) -> None:
        p = W._painter(self)
        p.setPen(W.QPen(T.color(T.C.honey, self.glow.at), 2))
        p.setBrush(T.color(T.C.honey, 0.16 * self.glow.at))
        p.drawRoundedRect(W.QRectF(self.rect()).adjusted(2, 2, -2, -2), 10, 10)


def add_words(item_type: type) -> str:
    """What the button says that adds one to a list."""
    return "Add a slot" if item_type.__name__ == "HotbarSlot" else "Add an item"


class ListEditor(QWidget):
    """Edits a list of small dataclasses (hotbar slots, blender items), one a line."""

    def __init__(self, owner, attr: str, item_type: type, form: Form):
        super().__init__()
        self.owner, self.attr, self.item_type, self.form = owner, attr, item_type, form
        self.getters: list[Callable[[], None]] = []
        self.lines = QWidget()
        self.box = W.column(self.lines, gap=8)
        add = W.Button(add_words(item_type), self.add, icon="plus", small=True)
        W.column(self, self.lines, W.row(None, add, None), gap=8)
        form.getters.append(self.commit)
        self.render_lines()

    def render_lines(self) -> None:
        W.clear(self.box)
        items = getattr(self.owner, self.attr)
        self.lines.setVisible(bool(items))
        # Each line is a form of its own, but shares our way of hearing of changes.
        self.getters = []
        for i, item in enumerate(items):
            card = W.frame()
            cells = W.row(card, gap=18, margins=(16, 10, 10, 12))
            hints = get_type_hints(self.item_type)
            before = len(self.form.getters)
            for f in dataclasses.fields(self.item_type):
                control = self.form._control(item, f.name, hints[f.name], getattr(item, f.name))
                name = SHORT.get(f.name, label_for(f.name))
                control.setAccessibleName(name)
                if isinstance(control, W.Entry) and f.name in ("slot", "amount", "repeat", "a_day"):
                    control.setFixedWidth(72)
                if isinstance(control, W.Entry) and f.name == "name":
                    control.setFixedWidth(170)
                    control.setPlaceholderText("What's in it")
                cells.addLayout(W.column(None, W.label(name, "small"), None, control, None, gap=3))
            self.getters += self.form.getters[before:]
            del self.form.getters[before:]
            cells.addStretch(1)
            cells.addWidget(W.Button("", lambda i=i: self.remove(i), "ghost", "trash-2",
                                     small=True, tip="Remove"))
            self.box.addWidget(card)

    def commit(self) -> None:
        for get in self.getters:
            get()

    def add(self) -> None:
        self.commit()
        getattr(self.owner, self.attr).append(self.item_type())
        self.render_lines()
        self.form.on_change()

    def remove(self, i: int) -> None:
        self.commit()
        del getattr(self.owner, self.attr)[i]
        self.render_lines()
        self.form.on_change()


# What to show beside a thing to switch on, in web/game. A set shows them when all of it has one.
ART = {"wealth clock": "clock_s", "glue dispenser": "glue", "honey dispenser": "token_honey",
       "treat dispenser": "treat", "blueberry dispenser": "blueberry",
       "strawberry dispenser": "strawberry", "coconut dispenser": "coconut",
       "royal jelly dispenser": "royal_jelly", "ant pass dispenser": "ant_pass",
       "blue field booster": "token_blue_boost", "red field booster": "token_red_boost",
       "mountain top booster": "mountain_top_s"}
SHORT = {"every_seconds": "Every", "when": "Use it", "name": "Name",
         "again": "Another when it's over", "a_day": "Most a day (0: no limit)",
         "repeat": "Times (0: keep going)", "enabled": "On", "item": "Item"}


class ListForm(Form):
    """A page that is only a list editor (the hotbar)."""

    def __init__(self, owner, attr: str, on_change: Callable[[], None]):
        self.on_change = on_change
        self.getters, self.rows, self.folds = [], {}, {}
        self.widget = ListEditor(owner, attr, get_args(get_type_hints(type(owner))[attr])[0], self)
