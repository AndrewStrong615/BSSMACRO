Vic hop try 2, 88505f5c, max_servers 30, Dec 25 10:27-10:42 CT (stopped by me at ~10:42 because andrew wanted to play).
macro.log: full run output, scrubbed (server ids, home paths). Two Tracebacks:
 1) 10:35:30 bosses.py look -> mobs.is_mobs matchTemplate assertion (image bigger than the bar_hp template) during the cactus "fight".
 2) 10:41:59 rounds.offer -> cv2.imencode on an empty grab; the window was minimized (mss region -32000), right after a re-hop.
IMPORTANT: neither bar_without_chat picture shows the Vicious Bee.
 bar_cactus_104056.png (from bar_without_chat_cactus.png): the bar is "Werewolf (Lvl 7) HP: 250" over a Werewolf. So "Vicious Bee: killed" at 10:41:29 was a Werewolf.
 bar_rose_103444.png (from bar_without_chat_rose.png): bars "Scorpion (Lvl 5) HP: 170" and "Scorpion (Lvl 6) HP: 200" over Scorpions. Our name tag blacked out.
 (At 10:40:56 the left Inventory/item panel was also open in the full picture.)
chat_*.png: the chat window, open, upper right, window box (2076,60)-(2556,430), "Here" tab. Only system lines, no player text:
 "Roblox summarizes messages..." (Roblox icon), "Say hi to everyone playing now!" (wave), [checkmark "Black Bear: Just Blue" is ready to turn in!],
 [Server Version: 626], [sad face You died! Your bees must recover at the hive.] x several, [+1 Snowflake], [sprout A Moon Sprout has appeared... sprout],
 [+5,041 Honey (from Mountain Top Field)], [+1 Treat (from Cub Buddy)]. No Vicious Bee line on either server.
