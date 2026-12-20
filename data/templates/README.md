# Templates

Small screenshots the macro looks for. Capture each one from your own game
window so it matches your resolution and graphics settings:

    python -m bssmacro calibrate --template NAME X0 Y0 X1 Y1

X0..Y1 are fractions of the window (0 to 1). Run `python -m bssmacro calibrate`
first to save `data/calibration.png` and work out the box.

| Name           | What to capture                                   | Used for              |
|----------------|---------------------------------------------------|-----------------------|
| `hive`         | Your hive's honeycomb, seen from the hive pad     | Facing away from the hive after a reset |
| `disconnected` | The title of Roblox's "Disconnected" dialog       | Faster disconnect check |
| `sprinkler`    | Your sprinkler seen from the gather camera        | Drift correction      |
| `vicious`      | The Vicious Bee (or its health bar)               | Vic Hop               |

Every template is optional. Without one the macro falls back to simpler
checks.
