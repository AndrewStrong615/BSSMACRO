# Quest log scrolling: andrew's own logs (Dec 26 2026, Central time)

- `app_macro_log_quest_lines.txt`: from the new app's log (`<LOCALAPPDATA>\BSSMacro\macro.log`, last written 18:04 Dec 26). It holds the first 3 lines, then every "Reading the quest log" up to the next action. 4 reads: 17:51:59, 17:53:48, 18:02:00, 18:04:01.
  - The app logs at INFO level only, so it has no DEBUG lines and no "Running <...Task>" lines. Each read shows only "Reading the quest log" and then the next action (bucko bee or Pine Tree), with no detail of how far it scrolled or what it read.
  - The log has no version line. The app's update check failed: "HTTP Error 404: Not Found".
- andrew's older copy (`OneDrive\Documents\BSSMACRO-latest\data\macro.log`, last written 12:38 Dec 26) has no "Reading the quest log" lines at all.
- `data/debug/quest_log.png` exists in neither folder. The app's debug folder holds only `missed_stop.png` (18:02, a missed stop at the bucko bee). It is not pushed.

Home-folder paths and the Windows user name are replaced with placeholders.

## Added: full log from 17:45, and the missed-stop picture

- `app_macro_log_from_1745.txt`: every line of the app log from 17:45 to its end (121 lines), including both Bucko Bee misses and "no conversation started".
- `missed_stop_1802.jpg`: the app's `debug\missed_stop.png` (written 18:02:58, the second Bucko Bee miss). It is 2560×1529, so the Roblox client area was 2560×1529 (full width, title bar and taskbar not included). His name tag and the bottom-right message feed are blacked out; no other player names or chat were visible.
  - Where he stands: in the Blue Flower field, facing the Blue HQ, where Bucko Bee is. He is about mid-field in front of the HQ door and a little to its right, roughly 10+ studs short of the door. No E prompt is on screen.
