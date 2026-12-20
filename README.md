# BSSMacro

An original macro for **Bee Swarm Simulator** on Roblox, written from scratch
in Python. It covers the core of what macros like Revolution do: gathering
with patterns or token-chasing "AI gather", converting honey, dispensers,
field boosters, bug runs, planters, quest visits, Vic Hop, reconnecting and
Discord reports. See [docs/RESEARCH.md](docs/RESEARCH.md) for the full
feature comparison.

It only looks at the screen and presses keys. It never injects into Roblox,
reads memory or edits files, which is the kind of macro the game's developer
has said is allowed.

> **Status: v0.1, untested in the live game.** The logic is covered by unit
> tests, but timings and screen positions need tuning on a real PC. Expect to
> record your routes and run `calibrate` before the first long session.

## Install

1. Install [Python 3.10+](https://www.python.org/downloads/) (tick "Add to PATH").
2. Download this repository.
3. Windows: double-click `start.bat`. macOS: double-click `start.command`
   (allow Accessibility and Screen Recording for Terminal when asked).

Or by hand:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt     # macOS: .venv/bin/pip
.venv\Scripts\python -m bssmacro                  # opens the settings window
```

## First-time setup

1. **Game settings.** Run Roblox windowed or full screen at 1280x720 or
   larger, Shift Lock off unless you enable it in the preset.
2. **Calibrate.** With the game open, run `python -m bssmacro calibrate`. It
   saves `data/calibration.png` and prints what it reads (backpack %,
   brightness, disconnect check). If the backpack reading is off, adjust
   `capture.backpack_bar` (left, right, y as window fractions).
3. **Set your walk speed** under Character. Routes and patterns are timed
   from it, so it matters.
4. **Record routes.** Run `python -m bssmacro routes` to see which routes
   your preset needs. For each one: reset at your hive, then run
   `python -m bssmacro record "hive_to_pine tree"`, click into Roblox, walk
   to the middle of the field by hand, and press **F4**. The recording is
   replayed at your current walk speed. Examples of hand-written routes are
   in `data/routes/examples/`.
5. **Optional templates** in `data/templates/` improve detection. See the
   README there.
6. Press **F1** to start, **F2** to pause, **F3** to stop.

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

Use `--preset path.yaml` with any command to pick a preset (default
`data/presets/default.yaml`).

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
    patterns.py    gather patterns, clamped to each field
    routes.py      route format, playback and recorder
    tokens.py      token detection and target picking for AI gather
  gui/app.py       tkinter settings window generated from config.py
```

Every wait goes through one control object, so pause and stop take effect
within a fraction of a second. Cooldown timers are saved to
`data/state.json`, so restarting the macro does not re-collect a dispenser
that is still on cooldown.

**Adding a pattern:** add a function to `core/patterns.py` decorated with
`@pattern("name")` that returns waypoints in a -1..1 box. It appears in the
GUI automatically.

**AI gather with a real model:** set `ai.model_path` to a YOLO-style ONNX
file and put class names (one per line, e.g. `blue boost`) in a `.txt` file
with the same name. Without a model, a circle-and-color detector is used.

## Development

```
pip install -r requirements-dev.txt
python -m pytest
```

Tests use a fake clock, fake input and synthetic screenshots, so they run
anywhere without Roblox.
