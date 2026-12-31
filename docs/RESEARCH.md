# What Revolution Macro does, and how Honeywise Macro covers it

Researched December 2026 (all of its docs read again on Dec 28) from Revolution's public website, docs and release
notes. No Revolution code was read or copied, and only its *feature list*
was used as a checklist. The built-in routes come from Natro Macro's
open-source (GPL-3.0) paths; everything else is original.

Sources:
[revolutionmacro.com/docs](https://revolutionmacro.com/docs/),
[game progression guide](https://revolutionmacro.com/docs/getting-started/game-progression/),
[gather settings](https://revolutionmacro.com/docs/gathering/gather-settings/),
[AI Gather setup](https://revolutionmacro.com/docs/gathering/set-up-ai-gather/),
[what Revolution does](https://revolutionmacro.com/docs/getting-started/what-revolution-does/),
[Pro tiers](https://revolutionmacro.com/pro),
[release notes](https://github.com/nosyliam/revolution-macro/releases),
[robloxmacros.com overview](https://robloxmacros.com/bee-swarm-simulator-macro/revolution-macro/),
[SourceForge listing](https://sourceforge.net/projects/revolution-macro/),
[Dot Esports on macro rules](https://dotesports.com/roblox/news/how-to-macro-in-bee-swarm-simulator).

## Is macroing allowed?

Yes, within limits. Onett (the developer) has said several times that
gathering and farming with a macro is fine; exploits that unlock items or
change the game get you banned. Revolution and Honeywise Macro both only read the
screen and send normal keyboard and mouse input.

## Revolution's features

| Area | What Revolution does |
|---|---|
| **AI Gather** | A neural network watches the screen and walks token to token instead of a fixed pattern. Token priority list (e.g. Blue Boost 100, Bear Morph 99). Blue, red and mixed hive models, Eco mode, Loot mode, Ultra mode (Pro, red), max model FPS, overlay. Needs 1366x768+ and a GPU helps. |
| **Fields and patterns** | Field rotation in a set order. Per-field pattern card: pattern, size, position, rotation, tilt, max backpack. Named community patterns (e.g. Kettle, CornerXSnake). Lua scripting for custom patterns. |
| **Gather settings** | Sprinkler type (None..Supreme) and spacing, use dipper (hold click), inactive-honey timeout, full-bag timeout, disable gathering, fast Pine Tree return through the cannon. |
| **Conversion** | Convert at max backpack % (80), after max minutes (30) if above min backpack %, min minutes, balloon blessing rules. |
| **Hotbar** | Per-slot timers to use items while gathering. |
| **Collect** | Wealth Clock, Glue, Honey and other dispensers; sticker stack; HQ boosters; wind shrine. |
| **Bug runs** | Kill field mobs on cooldown and collect loot with AI. Kill-all and min time between kills. |
| **Bosses** | Mondo Chick (AI battle) and Mondo Hop across servers. |
| **Field boosts** | Auto Field Boost keeps boosts going, aiming for 4x. |
| **Planters** | Planter Studio: manual or automatic schedules, per-planter field, auto loot, paper/ticket planters, loot schedules (Pro). |
| **Quests** | Polar Bear, Bucko, Riley and others, with gather interrupt; mainline quests (Pro). Memory Match. |
| **Vic Hop** | Hop night servers, find and kill Vicious Bees for Stingers, avoid full or recently visited servers. Vermono hop. |
| **Multi-account** | Relay links several accounts; RBC alt automation, Tad Sync, alts gather/TABS, RDP support, Auto Jelly tool. |
| **Reconnect** | Private server rejoin with public fallback, hive slot preference and claim method, fewer needless Roblox restarts. |
| **Status** | Console, Discord webhooks and a Discord bot (remote commands, planter commands), hourly reports, session stats; Pro adds live view, dashboard and graphs. |
| **Settings** | F1 start, F2 pause, F3 stop; themes; always-on-top; window capture vs legacy capture; drift detection; shift lock; presets. |
| **Platforms** | Windows 10/11 and macOS. Free, with Pro tiers at $5, $10 and $25 a month. |

## Honeywise Macro coverage (v0.2)

| Revolution feature | Honeywise Macro | Notes |
|---|---|---|
| Input-only, screen reading | Done | Scan-code `SendInput` on Windows, `pynput` on macOS. |
| Start/pause/stop on F1/F2/F3 | Done | Configurable. Pause releases held keys. |
| Field rotation | Done | Time and backpack limits per field, return by reset or walk. |
| Fixed patterns and Lua scripts | Built, simulator only | A choice per field; the AI stays the default. Natro's eleven patterns and standing still, with length, width, position, distance, rotation and flip on the field card, the sprinkler in the middle of the pattern, and copy and paste between fields. Runs scripts written for Revolution's pattern API, by its public docs, in a small Lua of our own that can only walk, wait, jump and log ([PATTERNS.md](PATTERNS.md)). The walk is the AI's, so it stays in the field and doesn't drift. Not here: hotbar keys, zoom, tilt, really turning the camera, and lining up with walls (it sees where it is). |
| Sprinklers, dipper | Done | Multi-sprinkler placement for silver/golden/diamond. |
| Convert rules | Done | Same rule shape: max %, max minutes + min %, min minutes, wait for the balloon until "Balloon Blessing" or no E prompt (Natro), at most 10 min. |
| Stuck detection | Done | Leaves if the backpack stops changing. |
| AI Gather | Done, simpler | Model-free circle detector out of the box; loads any YOLO-style ONNX token model you supply. Token priority, field bounds, periodic re-centering. No bundled trained model. |
| Blooms and lobs | Built, simulator only | Pops a bloom and catches its petals when no named token is worth more; follows tokens that fly (lobs) and meets them before they land. Blooms are read off our own live pictures; there's no picture of a lob yet. A lap round each popped bloom was tried live on Dec 27 and 28 and taken out: turned on and off every three minutes within one quest it made no difference. (That it was slower than before was a mistake: the quest asked for 380 petals at first and 630 on Dec 28, so percentages of two quests don't compare.) Without it, on Dec 28, Pine Tree gave 9 petals a minute, and about 1.9 for each of 143 popped blooms. Since Dec 29, while a quest wants petals, it knows nothing but blooms: it stands at one that counts until it pops, goes round it for its petals, then on to the next (andrew's rule). In the night before, a Petals quest took 1.6 to 2.7 hours, and most of Clover's blooms were green ones that don't count. |
| Field balloons | Built, simulator only | On a blue hive: finds the blue and gold balloons over the field by their green bars, and prefers tokens and flowers within 20 studs of them. Names Inflate Balloons tokens by their colours and goes for them early. |
| Red and mixed hives | Built, simulator only | Picking the color sets up the rest. Red: gathers 10 minutes to a 95% bag in Pepper (Revolution's red setup), or the best red field open to the hive (Rose, Strawberry, Mushroom); goes for the tokens the finder has no name for, such as Inferno and Red Pulse, before honey and treats; and keeps to the middle of the field while no token is about, as red boosters do. Mixed: red and blue boosts count the same, and it gathers near balloons once an Inflate Balloons token shows that its own bees make them. Natro has no nectar goals for a mixed hive and we found no guide to its fields, so those stay as they were. One token finder for all colors, trained on a white hive's pictures: Revolution has one for each. It can't see flames. In the simulator, whose red and mixed tokens are guesses, red took 75 tokens a minute in Pepper (70 before) and mixed 42 in Pine Tree (39 before). |
| Drift detection | Partial | Dead reckoning, plus sprinkler template matching if you capture a template. |
| Hotbar items by moment | Built, only "in a field" and "any time" tried live | Each has a timer and a moment, Revolution's five or any time: in a field, bag full (a Micro-Converter can save the trip home), making honey, going home, travelling. Used once as a way starts, never in the middle of a path. Not for Whirligigs, which would take it off its path. |
| Dispensers and other stops | Built, not yet tried in Roblox | Every stop presses E, checks that it took, and does what's there: nine dispensers and the honeystorm, robo pass, field boosters, Memory Match (normal, mega, extreme, winter), blender, wind shrine, sticker printer and stack, Ant Challenge, and the Beesmas stops. Those are only visited while Natro's page says it's Beesmas (or when set to on), the stockings also straight from the wealth clock. Not in Natro, so not here: Snowbears, Beesmas Lights, and the field minigames of 2026. Those that spend items or honey are off until you switch them on. |
| Memory Match prizes | Built, not yet tried in Roblox | As in Revolution: for each board the only prizes to go for (none picked means any), prizes you never want on any board, and prizes whose known pairs are taken before others. Revolution's own first ones are Star Treat, Festive Bean and Super Smoothie; there's no picture of the first two, so what the macro can't name is always wanted, and goes first by default. |
| Farm a material | Built, not yet tried in Roblox | Ours: we found no such setting in Natro's code or Revolution's docs. Pick one of 15 materials; it gathers in a field that drops it (the wiki's field pages), picks up its tokens right after rings and Token Links, visits the free dispensers for it, and fights what drops it if you say so. Comes before field boosts and quests, which only choose among its fields. Blueberries, strawberries and pineapples are known by the color inside the cyan rim that every item token has; anything else with that rim counts as "an item". Uses up no items. |
| Field boosters | Done; the list of fields and one boost at a time not tried live | Interrupts gathering when due, reads which field got boosted and gathers there, if you like only in fields you pick. Can save the next booster until the boost is over. |
| Auto Field Boost | Built, not yet tried in Roblox | Keeps the first field on the list boosted: the free booster when it's ready, else Field Dice and Glitter in turn, 12.5 minutes after the last boost, as Natro does. Off by default, with a limit a day for dice and for Glitter, and no more dice once five in a row boost nothing. Sees a boost by Natro's pictures of the buff bar. |
| Bug runs | Done; spider and ladybugs beaten live | Six kinds of bugs in the fields where Natro fights them, all that are due in one run. Leaves a field once the health bars are gone, then sweeps up the loot. A bug can be left alone in some of its fields, or visited later than it's back. |
| Bosses | Done; King Beetle, Tunnel Bear and Commando Chick beaten live. The Coconut Crab still wins | King Beetle, Tunnel Bear, Stump Snail, Commando Chick and Coconut Crab, each fought Natro's way with its own timer; off until you switch them on. The Stump Snail takes hours, since it keeps its damage. Health bars and "You died!" are read as they show on andrew's screen. |
| Planters | Done; one planter placed and harvested live | Set up as in Revolution: goals per nectar in priority order, allowed planters, fields and pairs, harvest times, or a schedule by hand on a timeline. What to plant follows Natro's Planters+, since Revolution's own method isn't public. The schedule is planned again from the levels on screen at each harvest. Planting in the field you gather in (more nectar, live) is Natro's option, off by default. A schedule by hand can also go by the PC's clock (Revolution's Clock mode, always a day long), and use Glitter on the planters you pick, as Natro does: right after planting, or on a trip of its own if the last Glitter was under 15.5 minutes ago. Those two aren't tried in Roblox yet. |
| Quests | Done; two Polar Bear quests done and handed in live | Polar, Black and Brown Bear, Bucko, Riley and Honey Bee, each switched on by itself, with a priority as in Revolution. Reads the quest log to its end every few minutes, gathers in the fields it asks for and leaves each as soon as its part is done, beats the bugs that are still missing after that and uses its field boosters, hands finished quests in and takes the next. What a quest asks comes from Natro's list by its name, or from its words. Ant passes (also bought with tickets, as Natro does), feeding fruit, and a gumdrop every 5 seconds for goo quests, as Revolution, are off until you switch them on. One-time quests (Revolution Pro's mainline quests), not tried in Roblox yet: the Black Bear's 75 are known by their titles (the wiki's list), done by the words of their bars and handed in. Those of everyone else, off by default, are done as far as their words are understood, but neither Natro nor Revolution's docs show a path to those givers, so you hand them in yourself. |
| Vic Hop | Hopping works live; looking from below not tried live | Joins public servers one after the other, only those with two free spots or more, and leaves again where it isn't night. By night it claims a hive and looks at five fields from below the ground in one walk, converted from Fuzzy Macro's, with Fuzzy Macro's detector (downloaded the first time it hunts); without shift lock or the detector it searches as Natro does. It tells the fight by the signs in the game's chat, and fights Natro's way. Searcher accounts can look for it on other servers and tell the main one, which joins and kills it (not tried between two PCs). |
| Reconnect | Done | Disconnect detection, private server link, a public server after five failed joins in a row, scheduled restarts, hive claim route. |
| Discord | Done; slash commands and the channels not tried with Discord itself | Messages with screenshots, an hourly report, and one whenever you ask (`/report`). Slash commands `/status`, `/screenshot`, `/pause`, `/resume`, `/stop`, `/start`, `/field` and `/logs`, only for your own account and in the bot's channel. Reports and problems can have a channel each, and pings are picked per kind. Not here: another person to ping per kind, and the items gained per trip. |
| GUI and presets | Done | Qt window generated from the settings. Presets can be switched, copied, renamed, imported and exported. As in Revolution, what's about the player (walk speed, sprinkler, server link; here also Discord, hotkeys and the like) stays the same in all of them and is never exported. |
| Routes | Done | 52 built-in walking routes ported from Natro Macro (GPL-3.0): hive to all 17 fields, all 17 fields back to the hive, 8 dispensers, 3 field boosters, 6 quest givers, and hive claiming. Cannon shortcuts and the Royal Jelly dispenser (cannon only) are not included. A route recorder handles anything else. |
| Mondo Chick | Done | Mondo Chick, Natro's way, beaten live (only hitting him for the buff isn't tried live): goes to Mountain Top in the first minutes of each hour, stays until his health bar is gone or he leaves, collects loot (interrupts gathering). |
| Mondo Hop | Built, not yet tried in Roblox | In the first 14 minutes of the hour: Mondo Chick on our own server, then on one public server after the other, claiming a hive on each, since the bees fight him. The fight and the loot's path are the plain Mondo Chick's (Natro); how long to loot (30 s) is Revolution's. Then back to the private server. Off by default. Searcher accounts tell the main one where they're fighting him, and leave the loot. |
| Server Hop | Built, not yet tried in Roblox | Joins public servers and pauses the macro where it's night, on every server, or after a number of them; resume to hop on. Off by default. Without Revolution's buttons for a single hop. |
| Helper accounts (Revolution's relay) | Built, not tried between two PCs or in Roblox | Up to 12 accounts, each on a PC or a Windows user of its own, share what they do: one hosts and the others join it over the same network, or all meet at a website of the player's own ([WATCH.md](WATCH.md)). They need the same 12-letter code. Without Revolution's search for hosts and its join approvals, since the code does that, and without a relay of ours in the cloud. |
| Tad Sync | Built, not yet tried in Roblox | Helpers gather in the main account's boosted field, on its server, or where it sends them. The main one can extend a boost with Glitter before it ends (70 s, as Revolution), in fields you pick; off by default. Following onto a private server needs the same link set on the helper. |
| Robo Bear helpers (Revolution's RBC Gather) | Built, a guess until seen live | You play the challenge on the main account with its quests pinned; the macro reads them there, never presses a key, and sends the helpers to the fields: hard or easy ones first, or by hand (list or hotkeys). We have no picture of Robo Bear's quests, so reading them is unproven; by hand doesn't need it. Left out: detecting only after a round, rejoining on a reset, a field to return to, and the best pattern (ours is always AI). |
| Night Memory Match, Auto Jelly | Not yet | |
| Live view, dashboards, themes | Done, not tried live | A page with what the macro does now and a report of every hour with graphs (honey each minute, time, buff uptime, nectar, planters, counts), after Natro's StatMonitor. On the PC itself, over Wi-Fi with a key, or from anywhere through a private link ([WATCH.md](WATCH.md)). Dark and light. |
