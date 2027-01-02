# What's new

The top part goes on the releases page as it is (`packaging/notes.py`), so write it for players.

## 0.5.11

**Fixed**
- **Flights to Polar Bear shouldn't come down short any more.** About half of them missed his ledge, so his quests were handed in and picked up late. The glide to him is a little longer now. Tested offline, **not in Roblox yet**: if it still misses him, send a problem report.

## 0.5.10

**New**
- **Items while gathering.** Pick the items in your hotbar, like extracts, oil, enzymes, glue or a Super Smoothie, and the macro uses them while it gathers. It knows how long each one lasts. Switch on **Another when it's over** for an item and it uses the next one each time the buff runs out. Without it, an item is used once after you press Start. You can set the most a day for each, or keep them all for boosted fields. Under Extra jobs > Items while gathering, off until you switch it on. Tested offline, **not in Roblox yet**.

## 0.5.9

These fixes were tested offline, with a pretend game and our simulator, **not in Roblox yet**. Stay near for the first run, and report what goes wrong.

**Fixed**
- **It rejoins right away when Roblox closes.** In the middle of a trip it went on resetting and looking for the cannon for minutes first.
- **Walks home to hive 3 shouldn't miss it any more.** They ended a little off, and a missed walk home could cost your bag.
- **It comes back for a quest's bug when the game says it's there.** It reads the time on the bug's sign, and waits there if it's nearly back. After looking for the werewolf for nothing, it waits longer each time before it looks again.
- **The pinned quest is found more often,** also with big letters or the edge of the sky behind its title.
- **Quests of Brown Bear, Black Bear, Riley Bee and Honey Bee** no longer get stuck on a part the macro misread, and it notices when the second quest in a field is done. It asks the two bears for their next quest as soon as the hour between them is up.

**Better**
- **An easier first start.** Pressing F1 or skipping during the first questions no longer throws your answers away. It asks whether you have a parachute, picks a field that your bees can get into, and has a button to check your setup.
- **It tells you what's wrong.** When it can't read the game, finds no free hive or keeps missing fields, the small bar says so, and the window does after you stop. When walks don't fit your walk speed, it asks you to look it up instead of guessing one.
- **A damaged settings file no longer stops it.** Only the settings that are wrong go back to normal, and the window says which.
- **More Token Links with a blue hive.** In our simulator it took 83% of the links it saw in five blue fields, up from 73%. Tokens and honey stayed about the same there.

**Not fixed yet:** cannon flights that come down short, for example to Bucko Bee or Polar Bear. The log now notes more about them, so a problem report helps.

## 0.5.8

**New**
- **We have a Discord.** Press **Join our Discord** at the bottom left of the window, or under Help. New versions are announced there, and it's the place for your ideas and questions.

**Changed**
- **The live tracker looks like the download page.** Honey, sky and flower fields behind it, the game's picture in a large frame, your backpack and your honey an hour in big numbers, and the fields on your round as honeycomb. Planters and nectar now come before the hourly reports, so you see them without scrolling past a whole report. It's bright at night too: there's no dark version any more.
- On the PC the tracker's **Pause or go on** button now says which of the two it does.

## 0.5.7

**Fixed**
- **The live tracker and the window show how full your backpack is while you gather.** They only looked at it at the hive, so during a trip the percentage was missing or stood still. Now it's read every few seconds, and when something covers the bar for a moment the last number stays. The bar's color gives steps of 5%, so a nearly empty backpack shows 0%.

**Changed**
- The tracker's page puts the - into the passcode by itself while you type, and no longer offers an example.

## 0.5.6

**Fixed**
- **The window shrinks to the small bar again when you press Start.** With **Watch from any device** switched on under Settings > Live tracker, the big window stayed open over the game while the macro played (since 0.5.4). The tracker's page now also shows it at once when you start, pause or stop.
- Pressing Stop and Start right after each other no longer brings the big window back while it plays.
- **It moves on when a part of a quest is done.** Of a new quest the macro sometimes saw only the first part in the pinned box, when something bright began right behind the bars, like a neighbour's hive. When that part was done it stayed in the field, for example in Strawberry while the quest wanted Pumpkin. Now it sees every part, and never takes one it can't see for done right after getting a quest. And if a quest's pollen bar doesn't move while it gathers, it reads the quest again.
- **Less waiting between a quest's bugs.** With one of them back, or a quest to hand in, the macro no longer waits long for the balloon first. And when your bees beat one on the way, to a planter for example, it doesn't go looking for it right after.

## 0.5.5

**New**
- **Field pictures from your own game.** The window shows your own character and bees in each field: while it gathers, the macro keeps the best pictures and shows them by turns. Only good ones, 6 of a field and 25 MB in all at most. They stay on your PC. Until it has gathered in a field you see the pictures it comes with, and under Settings you can switch it off.

**Fixed**
- **Quest bugs are no longer given up on after one try.** If the macro didn't see the spider of a Polar Bear quest, or the cannon missed its field, it took it for beaten and stayed away for half an hour. Now it looks twice, and tries again after 5 minutes until it's beaten. The same goes for ladybugs, rhino beetles, mantises, scorpions and the werewolf, and for every giver's quests.
- **A missed walk to a quest giver is tried again right away.** At Polar Bear the macro often ended at a red box, took that for a cooldown and left with his quest complete. After a miss it went back to gathering for minutes, or for half an hour if another quest wanted that field. Now it resets and walks again at once, then every few minutes, also out of another quest's field. If a finished quest is still in your log after the visit, it goes back to hand it in. It tells you if it can't get there.
- **A complete quest is handed in right away.** The macro could go on gathering for up to half an hour, because another quest wanted the same field, or because it hadn't noticed that the last part was done. Now it checks the pinned quests in every field and leaves to hand a complete one in.
- **No more jumping in the middle of a field.** Where something had just stopped it, the macro took the spot for the field's edge and jumped. It still jumps at the real edge, when it has to get back up.
- The macro says so when a quest needs a bug that you've left out or can't get to yet.

## 0.5.4

**New**
- **The live tracker on any device**, also when you're not at home. Under Settings > Live tracker, press **Turn it on**: scan the QR code with your phone, or type the passcode in at honeywise.andrew-strong.workers.dev/watch. Whoever has the passcode can look, but not change anything, and **New passcode** throws everyone out. It's off until you turn it on.
- **Farm a material.** Under Extra jobs you pick one of 15 materials, like blueberries, strawberries, sunflower seeds or glue. The macro then gathers in a field that drops it, picks up those tokens before most others, and collects from the free dispensers that have it. If you like, it also fights the bugs and bosses that drop it. It never spends your items. Tested offline, but not tried in Roblox yet, so stay near for its first run.

## 0.5.3

**New**
- **Movement patterns.** At the top of a field you pick AI gathering or one of twelve patterns, and set its length, width, position, distance, rotation and flip. You can add your own Lua script too: it can only walk, wait, jump and write to the log. AI gathering is still the default, and in our simulator it caught far more tokens.
- **Red and mixed hives** have settings of their own, for which tokens it goes for and which fields and nectars it starts with.
- **Memory Match prizes.** Pick which prizes to go for on each board, which to take first and which you never want.
- **Helper accounts.** Several accounts, each on a PC of its own, can work together: search for the Vicious Bee and Mondo Chick, gather in the main account's boosted field (Tad Sync) or for Robo Bear's quests.

These four are tested offline, but not tried in Roblox yet. They do nothing until you set them up. Stay near for their first run.

**Better**
- **A simpler window.** The search finds every setting, also with a typo. Text and buttons are bigger, Extra jobs are in groups, and the new Help page has the setup check, problem reports, updates and the log.
- Updates go on over a new connection when the download crawls or breaks off, and the window shows how far it is.

**Fixed**
- **Private server links of the new kind** (`roblox.com/share?code=…`) work. Before, the macro joined a public server without a word. A link it can't use is now said when you press Start.
- After a disconnect in a field it rejoins at once, instead of first trying to walk for up to 22 seconds.
- No more keys that stay down, or get stuck, when you pause or resume in the middle of a walk.
- Switching the live tracker off, or changing its port, really does so. Other websites in your browser can't press its Stop button any more.
- "Waiting for Roblox" comes to Discord once, instead of every 5 seconds.
