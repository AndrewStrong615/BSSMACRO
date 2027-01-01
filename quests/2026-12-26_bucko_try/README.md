# Bucko Bee quest try (Dec 26 2026, Central time), test e0c07c1a

andrew's Pine Tree macro (installed app) was stopped at 18:58:58 via its live-view stop, and restarted at 19:08 by clicking its Start button.

`python -m bssmacro -v --preset buckoTest.yaml quests` ran 4 times. All 4 ended "Couldn't read any quest in the log." and saved no debug picture.

| Run | Time | App window |
|---|---|---|
| 1 | 19:00 | app window in front |
| 2 | 19:04 | app minimized |
| 3 | 19:04:49 | app minimized |
| 4 | 19:07:07 | app minimized |

Logs: quests_cmd_1900.log and quests_cmd_try2-4.log.

What the screen showed in run 4: `quest_log_1907_gNN.png` are full-height grabs about every 0.5 s, cropped to the left 900 px, with the title, feed and taskbar blacked out.
- The macro does open the quest log and scroll it:
  - g05–06: part-way down;
  - g07–11: at the top ("Quest Menu": Black Bear: Pepper Patrol, Science Bear's Beesmas Lights, Dapper Bear's Samovar, Robo Bear's Party Cake);
  - g12–15: down through Robo Bear, Riley Bee's Honeyday Candles and Onett's Yard Art on the Lid.
- Then it closes the log.
- Bucko Bee's quest (in the tracker: "Bucko Bee: Bombard, Defeat 10 Rhino Beetles 4/10") is not in any of these frames, so it sits further down.

Text reading works in this python (`bssmacro selfcheck`: Reading text: read "Make Honey"). The titles are on screen, yet the macro read none of them.
