# Credits

BSSMacro is free software under the GNU General Public License v3.0 (see
`LICENSE`).

The built-in routes in `bssmacro/builtin_routes/` are converted from the
walking paths of **Natro Macro** (https://github.com/NatroTeam/NatroMacro,
GPL-3.0), written by the Natro Team and its path contributors (including
zaappiix, noobyguy, dully176, rpertusio, Lorddrak, misc and SP, as credited
in the original files). `tools/port_natro_paths.py` does the conversion and
can be re-run on newer Natro paths.

The pictures in `bssmacro/core/pictures/` (buttons, menus, items) are Natro
Macro's too, cut out by `tools/port_natro_pictures.py`, except `bar_hp.png`. `bssmacro/menus.py`,
`bssmacro/tasks/memory.py` and `bssmacro/tasks/machines.py` follow how Natro
plays the game's windows; its memory match player is by OfficerAC.

`bssmacro/planterdata.py` (which planter grows best where), `bssmacro/planting.py`
(what to plant next and when to harvest), `bssmacro/core/nectar.py` (reading the
nectar levels) and `bssmacro/tasks/planters.py` follow Natro's Planters+.

The rest of BSSMacro (engine, vision, AI gather, tasks, GUI) is original
code. Revolution Macro's public docs were used only as a feature checklist.

`bssmacro/models/tokens.onnx` finds tokens on screen. It was trained for this
project on labelled screenshots, starting from the YOLOv8n weights of
**Ultralytics** (https://github.com/ultralytics/ultralytics, AGPL-3.0).
