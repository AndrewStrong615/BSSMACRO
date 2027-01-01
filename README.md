# Honeywise Macro

![The Honeywise Macro window, ready to gather in the Pine Tree Forest](docs/window.png)

An original macro for **Bee Swarm Simulator** on Roblox, written from scratch
in Python. It covers the core of what macros like Revolution do: AI gathering
(it picks every step, goes for the tokens top boosters take, and stays off
walls and inside the field; or a fixed pattern, if you pick one), converting honey, dispensers,
field boosters, bug runs, bosses, planters, quests, farming one material, Vic Hop, reconnecting and
Discord reports. See [docs/RESEARCH.md](docs/RESEARCH.md) for the full
feature comparison.

Routes to every field, back to the hive, and to dispensers, boosters and
quest givers are built in (ported from Natro Macro's tested paths), so the
default preset runs without recording anything.

It only looks at the screen and presses keys. It never injects into Roblox,
reads memory or edits files, which is the kind of macro the game's developer
has said is allowed.

## Install

**Windows 10 or 11:** download
[Honeywise-Macro-Setup.exe](https://github.com/AndrewStrong615/HONEYWISE/releases/latest/download/Honeywise-Macro-Setup.exe)
and open it. It puts Honeywise Macro on your desktop, with nothing else to install. Windows may say it
"protected your PC", because the app is new: choose **More info**, then **Run anyway**.

It tells you when there is a new version and installs it if you say yes. Your settings, routes and
log are in `%LOCALAPPDATA%\Honeywise Macro`; updating or uninstalling leaves them alone.

**From the source code** (also on a Mac, which is hardly tested):

1. Install [Python 3.10+](https://www.python.org/downloads/) (tick "Add to PATH").
2. Download this repository.
3. Windows: double-click `start.bat`. macOS: double-click `start.command`
   (allow Accessibility and Screen Recording for Terminal when asked).

`start.bat` gets the newest `main` every time it opens, so also what isn't in a release yet. The
commands below, `python -m bssmacro ...`, are for this version. Its settings are in `data/`.

## First-time setup

1. **Game settings.** Run Roblox maximized or full screen (at least 1280x650), with
   Windows' display scale at 100%, HDR off, the game in English, Roblox's text size at its
   smallest and Shift Lock off. Start says so when one that it can see isn't right, or
   when it can't read the game at all.
2. **The first questions.** The first time it opens, the window asks for your
   hive's color, how many bees you have, your walk speed **without** haste or
   other buffs (28 is a common value; every route is timed from it, so it
   matters), your sprinkler, whether you have a parachute, and the fields to gather in. To change these later:
   **Your hive** and **Fields**. Everything else is optional: more to do is under
   **Extra jobs**, and the rest under **Settings**. The search at the top left finds all
   of it. Changes save themselves.
3. **Hive slot.** Found by itself. If it can't, it goes by Settings > Reconnect >
   More options: 1 to 6, counted from the ramp side (slot 1 is next to the
   ramp, the same numbering Natro uses).
4. **Calibrate.** With the game open, choose **Help > Check my setup**: it says what the
   macro can't read on this PC and what to do about it. `python -m bssmacro calibrate`
   shows more: it saves `data/calibration.png` and prints what it reads (backpack %,
   brightness, disconnect check). The backpack is read from the color of
   the pollen meter at the top of the screen (green when empty, red when
   full). If it says "meter not found", adjust `capture.backpack_offset`.
5. Press **F1** to start, **F2** to pause, **F3** to stop. While it
   runs, the window shrinks to a small bar in the bottom left corner, so you can
   see it without it covering what the macro reads. Both stay above
   the game, unless you switch that off in Settings.
6. **When it goes wrong** in a way that only you can put right, like a walk speed that
   doesn't fit, the small bar says so, and the window says what to do once it stops. For
   anything else, look for the same problem under
   [Issues](https://github.com/AndrewStrong615/HONEYWISE/issues), or tell us there. Help > Report a problem saves one zip on your desktop: the end of
   the log, the settings and what this PC is like, without names, links, Discord or pictures. Nothing
   is sent. What's taken out is in `bssmacro/report.py`.

### How routes work

Each trip starts with a reset (Esc, R, Enter). The macro then turns the
camera to face the hive, zooms out, walks to the ramp from your
hive slot, and follows the route. Routes are in tiles (one flower, 4 studs)
and timed from your walk speed.

Far fields (Pine Tree, Rose, Pumpkin, Cactus, Mountain Top and others) also
have Natro's cannon paths. With **Travel by** set to `Cannon` (Fields >
Getting around, the default) the macro walks from the ramp onto the red cannon, waits
for its "Fire Cannon" prompt, then fires and glides like Natro does. It needs
a parachute. If it can't reach the cannon it resets and tries again, up to ten
times, as Natro does, then leaves that trip. Set **Travel by** to `Walk` if
that keeps happening. Brown Bear is always reached by cannon, and the way home
from Pine Tree is always walked.

Misses are handled Natro's way too. A trip with no honey coming in for 30
seconds ends with a reset, and so does a walk home that doesn't find your hive.
A reset empties the pollen bag.

If every route runs backwards or sideways, the camera check after the reset
picked the wrong direction: set **Extra turns after a reset** (Fields > Getting around) to 4
to flip it, or 2 / -2 for a quarter turn.

If a single route misses on your setup, you can fix it two ways:

* Edit the numbers in `bssmacro/builtin_routes/<route>.yaml`, or
* Record your own: reset at your hive, run
  `python -m bssmacro record "hive_to_pine tree"`, click into Roblox, walk
  there by hand and press **F4**. Your recording in `data/routes/` replaces
  the built-in one.

`python -m bssmacro routes` lists what is built in and anything your preset
still needs. Optional templates in `data/templates/` make detection more
reliable (see the README there).

## Commands

| Command | What it does |
|---|---|
| `python -m bssmacro` | Settings window with Start/Pause/Stop and a live log |
| `python -m bssmacro run [--now] [--dry-run]` | Run without the window, using hotkeys |
| `python -m bssmacro record NAME` | Record a route by walking it |
| `python -m bssmacro routes` | List recorded routes and the ones still missing |
| `python -m bssmacro calibrate` | Screenshot and detector readout |
| `python -m bssmacro calibrate --template NAME x0 y0 x1 y1` | Save a template |
| `python -m bssmacro check` | Validate the preset |
| `python -m bssmacro init` | Write a preset with every default |
| `python -m bssmacro training` | What the macro has learned: screenshots, labels, honey speed per setup |
| `python -m bssmacro label` | Box tokens in recorded screenshots |
| `python -m bssmacro synth-tokens` | Make labelled frames from token icons pasted on screenshots |
| `python -m bssmacro train-tokens` | Train the token model from those boxes (needs `pip install ultralytics`) |
| `python -m bssmacro replay` | Score AI gather offline: token finder on labelled screenshots, walking on a pretend field |
| `python -m bssmacro round FIELD... / --all` | Play a live test round that stops by itself, and score it |
| `python -m bssmacro scoreboard LOG` | Pass or fail per field from a round's log, worst problem first |
| `python -m bssmacro cases [FIELD...]` | Replay the live failures on the list |
| `python -m bssmacro release ROUND` | Check whether the test version may become the main one |

How changes are tested: [docs/WORKFLOW.md](docs/WORKFLOW.md).

Use `--preset path.yaml` with any command to pick a preset (default: the one picked in the
window, or else `data/presets/default.yaml`).

## How it works

```
bssmacro/
  engine.py        worker thread, start/pause/stop, error recovery, hourly report
  scheduler.py     runs the most urgent due task; gathering fills the gaps
  game.py          shared actions: reset, travel, convert, sprinklers, rejoin
  tasks/           gather, convert, hotbar, dispensers, boosters, bug runs,
                   planters, quests, vic hop, reconnect
  core/
    input.py       scan-code keyboard/mouse (Windows) or pynput (macOS)
    screen.py      finds the Roblox window and captures it
    vision.py      backpack %, disconnect, night, template matching
    movement.py    walks in studs using your walk speed, camera control
    routes.py      route format, playback and recorder
    lua.py         closed-in reader for pattern scripts
    scripts.py     fixed gathering patterns: what a script can say
  builtin_patterns/  the gathering patterns that come with it, mostly Natro Macro's
  builtin_routes/  142 routes ported from Natro Macro (tile units)
    tokens.py      token detection and target picking for AI gather
  gui/             the window, built with Qt (PySide6); settings pages come from config.py
```

Every wait goes through one control object, so pause and stop take effect
within a fraction of a second. Cooldown timers are saved to
`data/state.json`, so restarting the macro does not re-collect a dispenser
that is still on cooldown.

**Gathering is by AI,** unless you give a field a fixed pattern ([docs/PATTERNS.md](docs/PATTERNS.md):
twelve come with it, and you can add your own in Lua, also those made for Revolution). In a field the
AI decides every step itself: `smart` (the default) goes for the best
token it can see, weighted for your hive colour, or else to the patch of
flowers it left longest; `hop` moves like pro boosters do in their videos.
Both look ahead and turn back before the field edge or a wall. Pick the
style under Fields > AI gathering, or per field under Fields > More options.

**Presets:** Settings > Presets keeps more than one setup. A preset has your fields, jobs and
how the macro gathers. Switch there or at the bottom of the sidebar, and copy, rename, import and
export them there (a file or the clipboard). Your walk speed, sprinkler, server link, Discord,
hotkeys and the like are the same in all of them, and an export never has them. Look at what an
imported one has switched on before you press Start: it can use your items.

**Discord bot (control from your phone):** besides the webhook, the macro answers slash commands:
`/status`, `/report` (the hourly one, right now), `/screenshot`, `/pause`, `/resume`, `/stop`,
`/start`, `/field` (one field, or auto for your own list), `/logs` and `/help`. To set it up:

1. In the [Discord developer portal](https://discord.com/developers/applications), create an
   application. On its Bot page, reset the token and copy it.
2. Under Installation > Guild Install, add the scopes `bot` and `applications.commands`, with the
   permissions View Channels, Send Messages, Read Message History, Embed Links and Attach Files. Open
   the install link and add the bot to a server of your own.
3. In Discord, switch on Developer Mode (Settings > Advanced). Then right-click the channel and
   yourself to copy their IDs.
4. In the macro, under Settings > Discord, fill in your user ID, the bot token and the channel ID.
   The log says "Connected to Discord" and the commands show up when you type `/`.

Only your user ID is obeyed, and others you list yourself, and only in that channel. Keep the token
private: anyone who has it can control the bot. Reports and problems can each go to a channel of
their own, and you pick what to be pinged for. The same commands also work as plain messages
(`!status`) if you switch on **Message Content Intent** on the Bot page.

**Live tracker:** a page in your browser with what the macro does now (field,
backpack, honey an hour, buffs, nectar, planters, a picture of the game) and a
report of every hour of the last two days: honey each minute, where the time
went, how long each buff was on, what got done and what went wrong.

* *On this PC:* press **Open** under Live tracker on the Home page, or go to
  http://localhost:8765 while the macro is open. It has Pause and Stop buttons.
* *On your phone, on the same Wi-Fi:* switch on **Let phones on your Wi-Fi watch**
  under Settings > Live tracker, and open the address it shows there.
* *On any device, also away from home:* press **Turn it on** under Settings > Live tracker >
  On any device. Scan the QR code, or open https://honeywise.andrew-strong.workers.dev/watch and
  type in the passcode. It can only look. What's sent and who sees it:
  [docs/WATCH.md](docs/WATCH.md).

**Helper accounts:** more than one Roblox account can work together, each with a macro of its own.
The macro plays one Roblox window, so every account needs its own PC, or its own Windows user
signed in through remote desktop. None of this was tried in Roblox yet.

1. On one account, go to Extra jobs > Helper accounts, give it a name and pick **Host**. That makes
   the code. If Windows asks whether it may use the network, allow private networks.
2. On the others, pick **Join** and fill in another name, the same code, and the address the
   hosting one shows. For accounts on different networks, pick **Website** on all of them:
   that takes a free website of your own ([docs/WATCH.md](docs/WATCH.md)).
3. Set what each one does: *main* or *searcher* under Vicious Bee and Mondo Hop, *main* or
   *helper* under Tad Sync (gather in the main account's boosted field) and Robo Bear helpers
   (gather for Robo Bear's quests while you play the challenge). To follow the main account onto
   a private server, helpers need the same server link under Reconnect.

Keep the code to yourself: whoever has it can join and send your helpers to other fields.

**Training (making honey faster):** Settings > Training teaches the macro from
its own runs, in two ways.

1. *Which setup makes honey fastest.* Every gather trip is written to
   `data/training/trips.jsonl`: field, AI style, tokens taken, and its
   honey speed, which is the share of a bag turned into honey per minute of
   the whole cycle (walking out, gathering, walking home, converting). Turn on
   **Auto tune** and the macro tries each AI style in **Tune styles** a
   couple of times per field, then
   mostly uses the fastest one while still trying the others now and then
   (**Explore**). Trips cut short, or gathered in a boosted field, don't
   count. `python -m bssmacro training` shows what it has learned.
2. *Seeing boost tokens.* Without a model the AI only sees honey and treat
   tokens (by colour). To teach it boost, focus, haste and precision tokens:
   turn on **Record frames** and gather with AI for a while (a screenshot
   every few seconds goes to `data/training/frames`), then run
   `python -m bssmacro label` and box the tokens (it suggests boxes; you fix
   them). With 40 or more labelled screenshots, run
   `python -m pip install ultralytics` once and then
   `python -m bssmacro train-tokens`. To skip most of the hand labelling,
   put token icons (PNG, from the wiki) in `data/training/icons/<class>/`,
   run `python -m bssmacro synth-tokens` to paste them onto your screenshots
   as spinning tokens, and train with `--synthetic`. It writes `data/models/tokens.onnx`
   and points AI gather at it. Label more and train again to improve it; the
   labeller then suggests boxes with the newer model.

3. *Moving like the pros.* AI gather's **Style** `hop` moves the way top
   red, white and blue boosters do in their boost videos
   (`data/pro_footage/report.md`): no lanes, short hops between tokens,
   a look round with the camera every few seconds (turning back before
   walking), some standing still, and a range set by **Hive color** (red
   holds the middle, blue works one area, white roams to the edges). The
   trip log names these trips `ai:hop`, so `python -m bssmacro training`
   shows whether hopping makes honey faster than the smart style.

Updates keep `data/training/` and `data/models/`.

**AI gather with your own model:** set `ai.model_path` to a YOLO-style ONNX
file and put class names (one per line, e.g. `blue boost`) in a `.txt` file
with the same name. Without a model, the honey and treat colour finder is used.

## License and credits

GPL-3.0. The built-in routes are converted from
[Natro Macro](https://github.com/NatroTeam/NatroMacro)'s paths with
`tools/port_natro_paths.py`. See [NOTICE.md](NOTICE.md).

## Development

```
pip install -r requirements-dev.txt
python -m pytest
```

Tests use a fake clock, fake input and synthetic screenshots, so they run
anywhere without Roblox.
