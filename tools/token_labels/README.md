# Hand labels for the token model

YOLO boxes (class numbers are `bssmacro.training.CLASSES`) for full-window gather
screenshots. The pictures are on the data-only branch `claude/live-frames` in
`frames/spread/` and `frames/overview/`, under the same names.

`held_out.txt` lists the frames that are only for scoring, from here and from that
branch's `labels/real/`. Never train on them.

To train: copy the pictures into `data/training/frames/`, these labels and the ones in
`labels/real/` into `data/training/labels/`, `held_out.txt` into `data/training/`, the
branch's `icons/` into `data/training/icons/`, then run
`python -m bssmacro train-tokens --crops --no-use`.

What counts as a token: floating coins, including ones inside a countdown ring (the box
takes in the ring), and the orange four-arc precise mark ring on the ground. Signs on
sticks, hotbar icons and the buff disc over the player are not tokens. Coins with no
class of their own are "other".
