# Credits

Honeywise Macro is free software under the GNU General Public License v3.0 (see
`LICENSE`).

The built-in routes in `bssmacro/builtin_routes/` are converted from the
walking paths of **Natro Macro** (https://github.com/NatroTeam/NatroMacro,
GPL-3.0), written by the Natro Team and its path contributors (including
zaappiix, noobyguy, dully176, rpertusio, Lorddrak, misc and SP, as credited
in the original files). `tools/port_natro_paths.py` does the conversion and
can be re-run on newer Natro paths.

The gathering patterns in `bssmacro/builtin_patterns/` are Natro Macro's too (GPL-3.0), written over
from its AutoHotkey files, except `stationary.lua`. The calls a pattern can make (`bssmacro/core/scripts.py`)
follow Revolution Macro's public docs; none of its code or patterns were used.

The pictures in `bssmacro/core/pictures/` (buttons, menus, items) are Natro
Macro's too, cut out by `tools/port_natro_pictures.py`, except `bar_hp.png`. `bssmacro/menus.py`,
`bssmacro/tasks/memory.py` and `bssmacro/tasks/machines.py` follow how Natro
plays the game's windows; its memory match player is by OfficerAC.

`bssmacro/planterdata.py` (which planter grows best where), `bssmacro/planting.py`
(what to plant next and when to harvest), `bssmacro/core/nectar.py` (reading the
nectar levels) and `bssmacro/tasks/planters.py` follow Natro's Planters+.

`bssmacro/core/buffbar.py` (which buffs are on) and its pictures `buff_*.png` come from
Natro's **StatMonitor**, by SP, and the hourly reports on the Live view page follow what
its report shows.

The pictures of the game in `bssmacro/web/game/` and `docs/game/` are cut out of the macro's own
shots of **Bee Swarm Simulator** by `tools/game_pictures.py`. The tokens' faces (`token_*.png`),
the nectars' symbols, the Wealth Clock and the candy, heat-treated, hydroponic, petal and ticket
planters and the Planter of Plenty come from the Bee Swarm Simulator Wiki. The game and its art are Onett's; they aren't under this
project's licence, and are shown only to say what a setting or a number is about.

The Live view page draws its QR code with **qrcode-generator**
(`bssmacro/web/qrcode.js`, MIT License, Copyright (c) 2009 Kazuhiko Arase), and the
window with **segno** (BSD License, Copyright (c) 2016 - 2025 Lars Heuer). "QR Code" is
a registered trademark of DENSO WAVE INCORPORATED.

That page's fonts, **Dela Gothic One** (Copyright 2020 The Dela Gothic Project Authors) and **Onest**
(Copyright 2021 The Onest Project Authors), are under the SIL Open Font License, see
`bssmacro/web/OFL.txt`.

The rest of Honeywise Macro (engine, vision, AI gather, tasks, GUI) is original
code. Revolution Macro's public docs were used only as a feature checklist.

The window uses **Qt** through PySide6 (LGPL-3.0), which isn't part of this repository but does
come with the Windows app, as separate files you may replace. The licences of everything in the app
are in its `_internal/licences` folder. Its fonts, in `bssmacro/gui/fonts/`, are Bricolage Grotesque, Geist and Geist Mono
(SIL Open Font License, see `OFL.txt` there), cut down and renamed. Its icons, in
`bssmacro/gui/icons.py`, are from **Lucide** (https://lucide.dev, ISC License):

```
Copyright (c) 2026 Lucide Icons and Contributors

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```

Some of them (check, chevrons, command, square, terminal, trash, x and others) come from
Feather, Copyright (c) 2013-present Cole Bemis, under the MIT License
(https://github.com/feathericons/feather/blob/main/LICENSE).

`bssmacro/models/tokens.onnx` finds tokens on screen. It was trained for this
project on labelled screenshots, starting from the YOLOv8n weights of
**Ultralytics** (https://github.com/ultralytics/ultralytics, AGPL-3.0).

`bssmacro/tasks/vicpaths.py` (the walk that looks for the Vicious Bee from below the
ground) is converted from **Fuzzy Macro** (https://github.com/Fuzzy-Team/Fuzzy-Macro),
and the pictures `shift_lock_on.png` and `shift_lock_off.png` are Fuzzy Macro's too.
Its detector, which `bssmacro/core/viciousbee.py` fetches from Fuzzy Macro's own page,
isn't part of Honeywise Macro. Fuzzy Macro's licence:

```
BSD 3-Clause License

Copyright (c) 2026, Fuzzy Team

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its
   contributors may be used to endorse or promote products derived from
   this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.


This project includes portions of code from Existance Macro, licensed under the BSD-4-Clause license.
Original work Existance Macro @ Exihs. Modifications © 2026 Fuzzy-Team.
```
