# How a fix gets into the macro

There is one PC to test on and a round of all 17 fields takes about 90 minutes, so the PC only
gets fixes that already pass offline, and andrew's version only gets what has passed on the PC.

```
live round -> scoreboard -> worst problem -> replay test -> fix -> short live round -> test
   ^                                                                                    |
   +---------------------------- all 17 fields overnight <------------------------------+
                                        | clean
                                        v
                                main (andrew's version)
```

## The two versions

| Branch | Who runs it | What goes in |
|---|---|---|
| `main` | andrew. His copy installs the newest `main` every time it opens. | Only `test`, after a clean round of all 17 fields on that very code |
| `test` | The PC's test folder | Every fix that passes the tests and its short live round |

Keep the test folder apart from the one andrew opens. Only andrew can decide to skip the clean round.

## 1. Scoreboard

`python -m bssmacro scoreboard <log or round folder>` gives every field a pass or fail on five checks:

| Check | Fails when |
|---|---|
| Arrives | it doesn't land in the field, or never reaches the cannon. Only a round looks where it landed; a real trip trusts Natro's path |
| Stays in | it steps off the edge, falls, dies, or leaves within 20 seconds with a "full" bag |
| Tokens | it picks up fewer than 30 a minute. Shown as "slow"; doesn't fail the field for now |
| Never stuck | it gets stuck, stands still over 5 s a minute, or hits 4 obstacles within 15 s |
| Gets home | the walk home misses the hive and the bag is lost. Stump goes home by reset (andrew, Dec 24), which always counts as home |

Dying to the Coconut Crab doesn't count (andrew: nobody should macro Coconut while it's there). A
dash means the check never got its turn, which isn't a pass. The log's count of tokens *seen* takes
one token for several, so tokens a minute stands in for "takes what it sees". Newer logs also count
separate tokens; the board shows the share of them taken, and gets a pass mark for it after the first
live round that has it. The board also only knows what the log says, and the log has been wrong about where we were
(stump, round 11), so look at the pictures too before believing a surprising pass. 30 is about three quarters of a usual trip on Dec 22. The limits are at the top of
`bssmacro/proving/scoreboard.py`.

## 2. Worst first

Under the table is the list of problems, worst first: getting there, staying in and getting home, then
getting stuck, and tokens last (andrew: more honey comes later). Within each step, what costs more and
happens more often leads. Take the first
one that nobody is on, and fix one cause per pull request, so the next round shows what each fix did.

## 3. Replay before live

`tests/live/cases.yaml` lists the live failures. After a round:

1. Push the round's folder to `rounds/<name>/` on the `claude/live-frames` branch. The repository is
   public, so first paint out the chat and every player's name: on the hives' signs, on the floor in
   front of them and in the trade button. Push only the pictures a test will play.
2. `python -m bssmacro cases --add data/rounds/<name>` puts its failures on the list as `open`.
3. Write a test that fails the same way and mark it `@pytest.mark.live_case("<id>")`.
   `tests/live/film.py` plays the saved pictures through the real gatherer. While a case is open its
   test is expected to fail, so the suite stays green.
4. Fix it and set `state: fixed` in the same pull request. From then on the test must pass.

`python -m bssmacro cases cactus` runs the replays of a field and says what each case still needs. A
fix goes to the PC once its case says `ok`. Get the pictures with
`git fetch --filter=blob:none origin +claude/live-frames:refs/remotes/origin/claude/live-frames`.

### Without a live failure

`python -m bssmacro simulate` walks the real gatherer over all 17 fields as traced from live pictures
(ledges, walls, plants in front of the camera, haste, night) and ranks them by how often the field is
lost. `simulate cactus --trips 12 --seed 100` tries one field; the same seed gives the same trip.
Use it to compare two versions, before the PC gets the better one. Its fields are only as good as the
pictures they were traced from (`bssmacro/training/lands.py`): when a live round loses a field in a way
the simulator can't, correct the field there first.

To judge how it picks tokens rather than whether it stays in, add `--world filmed` (as much that only
passes for a token as on our films) or `--world blue` (that, with a blue hive's balloons). The usual
world shows it a much cleaner field than the game does. Trips differ a lot: compare 20 or more each way.

## 4. Short live rounds, all 17 overnight

On the PC, in the test folder, on a commit (not on edited files):

```
python -m bssmacro round cactus stump            # 3 trips each, about 5 minutes a trip
python -m bssmacro round --travel cactus stump   # only there and back, a few seconds in the field
python -m bssmacro round --all                   # all 17 once, about 90 minutes
python -m bssmacro round --all --laps 3          # overnight
```

Only gathering runs, and it stops by itself. `data/rounds/<date>-<commit>/` then has the log, the
score, and for every failure the pictures and the log of the 45 seconds before it. A fix is good when its
fields pass every trip of a short round; then merge it into `test`.

Stops that aren't fields (dispensers, boosters, bears, memory match) have a test of their own:

```
python -m bssmacro stops "wealth clock" "blue field booster" "black bear"
```

It uses each once, whatever its timer says, and tells for each: used, failed, missed, or nothing to do.
Bosses go the same way (`"king beetle"`, `"tunnel bear"`, `"stump snail"`, `"commando chick"`,
`"coconut crab"`); one that isn't there counts as nothing to do.
So do bugs (`"ladybug"`, `"spider"`, ...) and `"mondo chick"` or `"mondo hop"`; start those just before the full hour.
The folder it writes has pictures of each stop, `full_*.png` in full size from the moment E was pressed
or a stage of a fight began.
`stops --look blender "wind shrine" "sticker printer" "sticker stack"` opens those machines, leafs
through what they offer for pictures, and closes them without using anything.
Without `--look` it really spends what a stop costs (a gumdrop for glue, honey for a memory match).

What was never tried in Roblox is listed in `bssmacro/experimental.py`, and the window calls it
experimental. Take a feature off that list once it has worked live, and put a new one on it.

After an update of the game, first try `python -m bssmacro screens`: it opens the bag and the quest log
for a moment and says what can still be read, with pictures in `data/debug`. It walks nowhere and uses
nothing. `screens picture.png ...` reads saved pictures of the whole window instead.

## 5. Into andrew's version

After a round of all 17 fields where each one passes (slow tokens don't hold it back for now):

```
python -m bssmacro release data/rounds/<name>
```

It scores the log again and checks that nothing that plays a part has changed since the round. If all
is well it writes `proof/`: commit that to `test` and open a pull request from `test` to `main`, with
`proof/SCOREBOARD.md` in its description. The `release` check on that pull request looks at the proof
again. Merge it with a merge commit, so that `test` and `main` keep the same history.

## 6. Into the download

People who installed Honeywise Macro with the setup get **releases**, not every change on `main`:

1. Raise `__version__` in `bssmacro/__init__.py`, write what's new for players in `CHANGES.md`
   (it goes on the releases page), and get both into `main` like any other change.
2. The `package` workflow builds the setup, tries it on Windows and puts it in a **draft** release.
   Until that is published, every merge into `main` renews the draft.
3. Publish the draft on the releases page, when andrew says so. From then on it's the download on
   the website, and every installed copy asks "Do you want to update?" each time it opens, until
   it's updated. (`packaging/try_update.ps1` tries that for real, from an older version to this one.)

Publishing also posts the version in our Discord's #updates (the `announce` workflow, with
`packaging/announce.py`). It needs the repository secret `DISCORD_UPDATES_WEBHOOK`: the address of a
webhook for that channel. The invite is in `docs/_redirects`, behind `/discord` on our website, and
the app and the page both use that: a new invite only has to be changed there.

`packaging/` has the recipe, `docs/index.html` is the website (GitHub Pages, from `main`, `/docs`).
Its planter planner works with the macro's own numbers: after changing planters, run
`python packaging/page_data.py` (tests/test_page.py says when). The pictures of the game in it, the
window and the Live view page come from `tools/game_pictures.py`.
