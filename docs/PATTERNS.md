# Gathering patterns and how to write one

In a field, Honeywise Macro's AI picks every step itself and goes for tokens. That's the default, and
usually the better choice. A **fixed pattern** walks the same way over and over instead, as older macros
do. You pick one per field: Fields > your field > **Pattern**.

* It keeps to the pattern and doesn't turn aside for tokens.
* The macro still watches where it is. It stays off the edge, goes round what's in the way, and walks
  home as usual, so the pattern doesn't drift.
* When a quest needs the field, the AI gathers there until the quest is done with it.

Twelve patterns come with it. Eleven are Natro Macro's: Auryn, CornerXSnake, Diamonds, e_lol, Fork,
Lines, Slimline, Snake, Squares, SuperCat and XSnake. Stationary stands still.

Patterns were tested in our simulator, but not in Roblox yet.

## Settings

They work as on Revolution Macro's field card. Every field has its own.

| Setting | What it does |
|---|---|
| Length, Width | How big it moves, in the pattern's own measure. For the ones that come with it, Length 1 is medium and 2 is twice that, and Width is how many lanes or rounds |
| Rounds | How often it goes round, if the pattern asks for that |
| Position | The middle, a side or a corner of the field |
| Distance | How many studs it stays off that side or corner |
| Rotation | Turns the pattern, 45° at a time |
| Flip | Left for right, front for back, or both |

An empty box means the pattern's own number. The picture shows how it lies in the field. **The sprinkler
goes in the middle of the pattern**, so Position moves it too. Which sprinkler you have, and how far apart
several stand, is set once under Your hive.

The three dots next to the pattern:

* **Copy** and **Paste** take a field's pattern, time, bag limit and way home to another field.
* **Reset to default** puts the pattern back as it came.
* **Add a pattern**, **Open the pattern folder** and **How to write a pattern** are for scripts.

At the end of its slider, **Leave after** says **No limit**. Then only a full bag, or a bag that stops
filling, ends the trip.

Revolution Macro also has these, and they're left out because the macro has no use for them: lining up
with a wall and drift compensation (it sees where it is and corrects itself), and tilt, zoom and shift lock
(it needs its own view of the field).

## Adding one

Press the three dots next to the pattern, **Add a pattern**, and pick a `.lua` file. The macro first checks that it works. You can also put files in
the `patterns` folder yourself (**Open the pattern folder**); an edited file counts from the next trip on, without
a restart. If a pattern stops working, the AI gathers instead and the log says which line is wrong.

Patterns written for Revolution Macro use the same calls, so most should run as they are.

**Is it safe to use a stranger's script?** A script here can only walk, wait, jump and write a line in the
log. It can't open files, reach the internet, press other keys or use your items, and it can't walk out of
the field.

## Writing one

A pattern is a text file in Lua. It runs from top to bottom, and then again, until the trip ends.

```lua
SetName("My lanes")
SetLength(24)                       -- studs. A flower is 4 studs
SetWidth(3)                         -- how many lanes

for lane = 1, Pattern.Width do
    Walk(Forward, Pattern.Length)
    Walk(Right, 4)
    Walk(Backward, Pattern.Length)
    Walk(Right, 4)
end
Walk(Left, Pattern.Width * 8)       -- back to where it began
```

Directions are as you see them on screen when the macro gets to the field. The picture
in the window shows how it lies there. Each time round, the whole pattern is put back in its place: the
middle of the field, or the side or corner you picked.

| Call | What it does |
|---|---|
| `Walk(Forward, 12)` | Walks 12 studs. Also `Backward`, `Left`, `Right` |
| `Walk({Forward, Left}, 12)` | Walks 12 studs diagonally |
| `WalkAsync(Left, 12)` | Starts walking and goes on with the next line. With a `Walk` it makes a diagonal |
| `Sleep(500)` | Waits half a second |
| `SleepStuds(12)` | Waits as long as walking 12 studs takes |
| `SetYaw(2)` | Turns which way is forward: 0 is away from the hives, 2 to the right of that, 4 towards them, 6 to the left |
| `Jump()` | Jumps and walks on 4 studs. Also `Jump(Left)`, and `Jump({Direction = {Left}, Delay = 300, Distance = 4, WalkBefore = 0})` |
| `KeyDown(Key.Forward)`, `KeyUp(…)`, `KeyPress(…)` | For walking, `Key.Space` and `Key.RotLeft` / `Key.RotRight` |
| `Status("Lap done")` | Writes a line in the log |
| `Exit()` | Ends this time round |

At the top, `SetName`, `SetLength`, `SetWidth`, `SetDistance`, `SetRepetitions` and `SetPosition("bottom-right")`
say how the pattern starts out. What you set for the field in the window goes first. Read them back as
`Pattern.Length`, `Pattern.Width`, `Pattern.Distance` and `Pattern.Repetitions`. `Pattern.Iteration` counts
the times round, from 1.

**Different from Revolution**

* Items on the hotbar and zoom are left out. Use the hotbar page for items.
* The camera doesn't really turn or tilt, because the macro needs its view of the field. `SetYaw` only
  changes the directions.
* `SetSeconds`, `SetBackpackPercent`, `SetWalkReturn`, `SetDriftComp`, `SetZoom`, `SetPitch` and `SetShiftLock` do
  nothing. The field's own settings count.
* `WalkAlign` and `SleepAlign` work as `Walk` and `Sleep`: there's no need to line up with a wall.
* Of Lua there's no `goto`, `...`, `a:b()`, `os`, `io` or `require`. `math`, `string.format`, `table.insert`, `pairs` and
  `ipairs` are there.

Try a pattern in the simulator, from the source code, with
`python -m bssmacro simulate "pine tree" --pattern "my lanes"`.
