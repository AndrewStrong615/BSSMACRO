# How top players move while boosting (red, white, blue hives)

Raw boost footage from six YouTube videos: two blue, two red and two white hive players. No guides. From
each video I took two 2–2.5 minute stretches of field gathering, at 2 frames a second (3,520 frames in all).
I looked through the frames myself and ran a rough camera tracker over every pair of frames.

- Video list: [list.json](list.json)
- Sample frames: [frames/](frames/) (10 per hive colour, 640 px wide)
- Tracker numbers: [camera_metrics.json](camera_metrics.json), made with
  [tools/pro_footage/camera_motion.py](../../tools/pro_footage/camera_motion.py)

The videos and the full frame sets are only on the PC, in `data/pro_footage/<colour>/`. They are not
committed.

## How to read the numbers

Bee Swarm has no minimap and the camera follows the player, so the player's exact path can't be measured from
video. Instead the tracker matches still scenery (field tiles, peppers, the spider cave, trees) between frames
taken 0.5 s apart. It fits a rotation plus a shift and ignores the HUD.

- **Camera turning %**: how often the view rotated more than 3° in half a second.
- **Yaw °/min**: total camera rotation per minute (360 is one full turn).
- **Yaw flips/min**: how often the turning changed direction (left to right, or right to left).
- **Shift**: how far the scenery slid in 0.5 s, in pixels at 640 px wide. This covers walking and also camera
  swings at a shallow angle.
- **Screen-still %**: share of half-second steps with almost no rotation or shift. It is an upper bound on
  standing still: the player may still be stepping a little.

These numbers are rough. Boost footage is covered in particles, bubbles and damage numbers, so only 17–54% of
frame pairs gave a reliable fit (the "good" column below). Use them to compare videos, not as exact measures.
What I saw in the frames counts for more.

| Video | Hive | Field | good fits | camera turning | yaw °/min | yaw flips/min | median shift | screen-still |
|---|---|---|---|---|---|---|---|---|
| RextaV2V2 FK6eZkd6WYk | blue | Pine Tree | 54% | 30% | 317 | 22 | 30 px | 20% |
| Term yTY9H81R1Bw | blue | Pine Tree | 43% | 40% | 393 | 24 | 31 px | 15% |
| name name IfqwsSpkXos | red | Pepper | 17% | 20% | 300 | 11 | 9 px | 37% |
| smashy 5dw7ujTnx9o | red | Pepper | 19% | 29% | 316 | 19 | 9 px | 30% |
| Smarti66 1H_0MscpQnw | white | Spider | 52% | 33% | 462 | 18 | 31 px | 16% |
| WhiteHiveKing DMCxnuHVR3o | white | Spider | 35% | 38% | 514 | 33 | 37 px | 15% |

## Per video

### Blue: RextaV2V2, "Level 20 Satisfying Blue Hive Boosting" (FK6eZkd6WYk), Pine Tree Forest

- **Where they stand:** The view keeps the pine trees and the pumpkin patch at the field's edge in shot almost
  the whole time. The player works mostly one half of the field, near the trees on the pumpkin side. They don't
  cross the whole field. Some frames are blocked by pine branches, so they walk right up to the trees.
- **How they move:** Short walks of a few studs between clusters of bubbles and tokens. There are no long
  straight lanes. Screen-still only about 20% of the time.
- **Camera:** Tilted down about 45°, zoomed out far enough that the field fills the screen. It swings often
  (about 30% of half-seconds; about 22 direction changes a minute). It keeps a heading for a few seconds, then
  sweeps.
- **Bag:** Often full ("Pollen container full" repeats in red). They keep gathering anyway, because the honey
  comes from Balloon, Gold Bubble, Blue Pulse, Micro-Converter and Falling Coconut. They walk to the hive about
  every 7 minutes (once at about 7:20).
- **Tokens and effects seen:** Big blue and gold bubbles everywhere, Windy-bee tornadoes, Token Link, Coconut
  Haste Surge, Jelly Beans used over and over, a Balloon floating over the player.

### Blue: Term, "190T Blue Hive Boost – Level 20" (yTY9H81R1Bw), Pine Tree Forest at night

- **Where they stand:** Same field, at night and very dark. Zoomed out more than Rexta. The inventory panel is
  open on the left half the time: they use items (Jelly Beans, Cloud Vial, Night Bell, Box-O-Frogs) while
  standing in the field.
- **How they move:** Lots of short repositioning (screen-still only about 15%) and the most camera turning of
  the six (40%).
- **Bag:** Fills to about 20–40% between trips. In the overview they leave for the hive or a shop about every
  2–4 minutes (at about 3:20, 5:10 and 8:00 in the first 10 minutes). So this run spends more time travelling
  than the others.

### Red: name name, "12.1qd Festive Bean Honeyday Red Hive Boost" (IfqwsSpkXos), Pepper Patch

- **Where they stand:** The whole 40-minute boost is in Pepper Patch. The pollen bar sits at 0 for minutes at
  a time, because everything converts at once (Conversion Link, Star Saw, Flame Fuel, Red Pulse, Target
  Practice). So they never go to the hive.
- **Camera:** Very steep, nearly top-down, and zoomed out so the whole field and its pepper props are in view.
  The view rotates a lot: the giant peppers move from one side of the screen to the other within a few seconds.
- **How they move:** Few long walks. The scenery shift is small (about 9 px every 0.5 s against about 30 px for
  blue and white). They stay in the middle of the field and the cloud of flame and marks, turning the camera
  rather than walking. Fits were poor here (17%), so the numbers are shaky.
- **Tokens and effects seen in the log:** Target Practice (Precise marks), Festive Mark, Token Link, Falling
  Coconut, Coconut Haste Surge, Stinger, Jelly Beans, Flame Fuel, Red/Pink/Scarlet Bloom Petal.

### Red: smashy, "970T Honeyday Pepper Patch Red Hive Boost" (5dw7ujTnx9o), Pepper Patch

- **Where they stand:** Same pattern as name name: Pepper Patch the whole time, bag at or near 0, and the camera
  high and steep with the whole field in view.
- **How they move:** Small moves around the centre. Low scenery shift (9 px every 0.5 s), screen-still about
  30%, camera turning about 29%. Over 3-second time-lapse frames the field's outline stays in roughly the same
  place on screen and only rotates. So the player stays near the middle and doesn't roam to the edges.

### White: Smarti66, "WR 14.6QD White Hive Boost" (1H_0MscpQnw), Spider Field

- **Where they stand:** The whole boost is in Spider Field. In the 3-second time-lapse the view shows, in turn,
  the spider cave wall, the webs, the field sign, the strawberry field beside it and the tree on the other side.
  So they cover the whole field and go right to its edges.
- **How they move:** Moves a lot (screen-still 16%, 31 px shift every 0.5 s). The camera turns 462° a minute,
  more than a full turn every minute.
- **Bag:** Fills and empties every few seconds (red, then 0). Conversion is instant, so there are no hive trips.
- **Tokens and effects seen:** Target Practice, Star Saw, Conversion Link, Token Link, Falling Coconut,
  Coconut Haste Surge, Stinger, Jelly Beans in every colour, Festive Mark.

### White: WhiteHiveKing, "WORLD RECORD 4.47QD White Hive Boost, No Beesmas/Combo" (DMCxnuHVR3o), Spider Field

- **Where they stand:** Like Smarti66, but the most restless of the six: 38% camera turning, 514° a minute and
  33 direction flips a minute. The shift is the largest (37 px every 0.5 s).
- **How they move:** Frames often look right into the cave wall, or out over the field edge at the sunflower
  and strawberry sides. They run to the field's corners and back. The bag stays at 0 to a few %, with no hive
  trips.
- **Tokens and effects seen in the log:** Target Practice, Spider Field honey, Conversion Link, Star Saw, Token
  Link, Falling Coconut, Coin Scatter, Festive Mark, and a Jelly Bean almost every second.

## What good boosting movement looks like, by hive colour

**Common to all six:**

1. **One field for the whole boost.** Red and white never leave. Their honey comes from instant conversion, so
   the bag hardly fills. Blue lets the bag fill and keeps gathering, with occasional hive trips.
2. **The camera never stays still.** It turns about 300–500° a minute, in short sweeps of 10–15°/s, and changes
   direction 10–30 times a minute. Players are looking for things to grab: marks, coconut shadows, bubbles,
   tokens. Our macro mostly holds one heading.
3. **Zoomed far out with a steep tilt**, so the whole field is on screen. Red goes nearly top-down.
4. **No fixed pattern.** I saw no repeating lanes, circles or zigzags. I couldn't find a regular loop period:
   heading changes don't repeat on any cycle. Movement is short hops of a few studs toward what's worth having.
   The player stands still for roughly 15–35% of the time.
5. **Items used all the time while gathering**, above all a Jelly Bean every few seconds, and also Cloud Vial,
   Night Bell and Box-O-Frogs.

**Blue:** Stays in one area of Pine Tree near the trees and pumpkin edge, and walks through the big bubble
clusters (bubbles are popped by walking through them). Moderate roaming, and bag-full doesn't matter much.

**Red:** Stays put in the middle of Pepper Patch, with the camera nearly top-down and rotating. Moves the least.
Their honey comes from staying in the flame and mark cloud (Flame Fuel, Target Practice, Star Saw), not from
covering ground.

**White:** Roams the most. Covers the whole field to its edges and turns the camera the most. White's
Target Practice, Star Saw and Conversion Link all reward running to marks and stars across the field.

## How far our macro is from this, and what to change

I compared against the macro as it stands in the working copy (`bssmacro/tasks/gather.py`, `core/patterns.py`,
the `AIGatherSettings` defaults in `config.py`).

| What we do | What the pros do | Suggestion |
|---|---|---|
| Fixed lanes (`snake`, full width, the default AI `base_pattern`) | No lanes; short hops between token clusters | Add an AI base mode called "hop": go to the best token or bubble cluster within about 6–10 studs, and with nothing there, take a short random step (2–5 studs) biased toward the centre. Keep `snake` for normal gathering, not boosts. |
| Camera fixed (`turn_camera` once per field; `camera_tilt` 2 steps) | Constant yaw sweeps, 300–500°/min, zoomed out and steep | While AI gathering, sweep the camera 45° every 3–6 s, alternating left and right, and scan for tokens after each turn. Zoom out fully and tilt steeper (red near top-down). Note that our walking is camera-relative, so the offset needs turning with the camera, or Natro-style 45° steps that we already track. |
| `max_detours_per_minute = 4`, `max_detour = 14` studs | Effectively 20–40 small moves a minute, each a few studs | Raise detours per minute a lot (about 20) and lower the reach (about 8 studs). Short, frequent grabs, not rare long ones. Long ones also caused our drift problems. |
| `recenter_seconds = 45` | Red stays central; white roams to the edges; blue keeps to one side | Make recentring depend on hive colour: red about 15 s, staying within about 30% of the half-width; blue about 45 s; white off or 90 s, with field bounds the only limit. |
| Token priority (boost 100, precise mark 98, honey 40, treat 35) | Logs are dominated by Target Practice (Precise), Token Link, Falling Coconut, Star Saw, Festive Mark, and bubbles for blue | Add or raise: Target Practice/Precise mark (red and white about 100), falling-coconut shadow (about 90, all colours), Token Link (about 85), bubbles (blue about 80, popped by walking through them), flames (red about 70). Honey and treat tokens are fine low. |
| Gather until the bag is full, then go home | Red and white never go home during boosts; blue goes home every 2–7 min, or stays with a full bag if balloons/bubbles keep paying | A boost mode with a long trip timer: don't end the trip on a full bag while a boost buff is active (Field Boost, Haste, Coconut Haste Surge or Balloon). End it on a timer or on Balloon Blessing. |
| No item use while gathering | A Jelly Bean every few seconds, plus Cloud Vial and Night Bell | Already partly there (`HotbarSlot.every_seconds`, minimum 600 s by default): allow 3–10 s intervals for a "boost items" slot. |

**Order I'd do them in:** (1) camera sweeps plus a zoomed-out steep camera, which is cheap and widens what the
token scan sees; (2) short frequent detours with lower reach; (3) hive-specific recentring; (4) token
priorities for marks, coconuts and bubbles. Items (5) and the boost trip mode (6) need buff detection we may
not have yet.

**What the AI can learn from this footage:** the per-video numbers in the table work as targets for a live run.
Run the same tracker (`tools/pro_footage/camera_motion.py`) on a screen recording of our macro boosting. If our
screen-still % is much higher than 15–35%, or our yaw is close to 0°/min, it isn't boosting like these players.
