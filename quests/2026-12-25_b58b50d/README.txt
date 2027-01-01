Quest log, left 330 px of the 2560x1529 window, full height, PNG, original size. Test b58b50d.
menus.open_menu(game,"questlog"), mouse at window (30,220), scroll up 50, then 1 click down every 0.5 s.
q00 = top. The panel moves 100 px per click (q00->q01->q02->q03->q04 each 100, q04->q05 30) and is at the bottom from q05 on.
The "two pictures in a row the same" stop never fired, because the buff counters at the top keep changing, so it ran all 70 clicks; q06..q70 show the same panel (q70 kept as the end).
One look: 09:09:48 to 09:11:16 for 71 pictures, about 88 s with the 70-click cap (open + scroll to bottom took ~5 s of that).
ocr_q00.txt: core/ocr.read_text(q00, scale=3), 47 lines, 9.9 s.
No player names or chat.
