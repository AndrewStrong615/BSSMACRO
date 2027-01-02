"""Play a live round and keep the evidence.

``python -m bssmacro round cactus stump`` plays three short trips to each of
those fields; ``round --all`` plays all 17 (overnight: ``--all --laps 3``).
``round --travel stump`` only goes there and back, to try a travel fix quickly.
``python -m bssmacro stops "wealth clock"`` uses stops that aren't fields.
In a round only gathering runs, so nothing else can spoil or lengthen the test, and it
stops by itself. Each round gets a folder in ``data/rounds``:

* ``round.json``: the commit, fields and settings it ran with, and the score;
* ``macro.log``: the whole log;
* ``failures/<time>-<field>-<check>/``: the pictures of the 45 seconds before
  each failure and the log up to it, to build a replay from.
"""

from __future__ import annotations

import contextlib
import json
import logging
import shutil
import subprocess
import threading
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from .. import constants
from ..config import DATA_DIR, ROOT, Config, FieldSlot
from ..core.vision import cv2
from ..engine import Engine
from ..questdata import GIVERS
from ..state import State
from .scoreboard import Failure, Scoreboard, Scorer

log = logging.getLogger(__name__)

ROUND_DIR = DATA_DIR / "rounds"
LOG_FORMAT = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")


TRAVEL_MINUTES = 0.1        # in the field, when only the way there and back is on trial
SHORT_MINUTES = 0.5         # up to here the bag is nearly empty: don't wait for the balloon


def version(root: Path = ROOT) -> tuple[str, bool]:
    """(commit, whether files were changed since) of the code that is running."""
    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(root), *args], check=True, timeout=30,
                              capture_output=True, text=True).stdout.strip()
    try:
        return git("rev-parse", "HEAD"), bool(git("status", "--porcelain", "--untracked-files=no"))
    except (OSError, subprocess.SubprocessError):
        from ..updater import read_install
        return read_install(root).get("commit", ""), False


def round_config(cfg: Config, fields: list[str], minutes: float) -> Config:
    """andrew's preset with only these fields and nothing but gathering on."""
    cfg = Config.from_dict(cfg.to_dict())
    own = {s.name: s for s in cfg.gather.fields}
    cfg.gather.fields = [own.get(name) or FieldSlot(name=name) for name in fields]
    for slot in cfg.gather.fields:
        slot.gather_minutes = minutes
        slot.return_method = "walk"         # the walk home is part of the test
    cfg.gather.rotate_fields, cfg.gather.disable_gathering = True, False
    cfg.material.first = "none"
    c = cfg.collect
    for group in (c.dispensers, c.bug_runs, c.bosses, c.field_boosters, c.extras, c.memory_match, c.beesmas):
        for name in group:
            group[name] = False
    c.blender, c.wind_shrine, c.ant_challenge = [], [], False
    c.mondo = c.sticker_printer = c.sticker_stack = "off"
    cfg.planters.enabled = cfg.vichop.enabled = cfg.field_boost.enabled = False
    cfg.boost_items.enabled = False
    cfg.mondo_hop.enabled = cfg.server_hop.enabled = False
    for name in (*GIVERS, "one_time", "do_quests"):
        setattr(cfg.quests, name, False)
    cfg.training.auto_tune = False
    if minutes <= SHORT_MINUTES:
        cfg.convert.convert_balloon = False
    return cfg


class Film:
    """The last 45 seconds of what the macro saw, three small pictures a second:
    with fewer, a replay can't follow where we are (Dec 22).

    It keeps pictures the macro takes anyway: grabbing its own would slow the
    walk, and once used up all of Windows' handles (round 8, Dec 22).
    """

    EVERY = 0.33
    KEEP = 135

    def __init__(self, clock=time.time):
        self.clock = clock
        self.shots: deque[tuple[float, bytes]] = deque(maxlen=self.KEEP)
        self.leg: list[tuple[float, bytes]] = []
        self._last = float("-inf")

    def new_leg(self) -> None:
        """A walk home begins. Looking for the hive can take minutes, and what
        went wrong is at the start, so that part is kept as well."""
        self.leg = []

    def watch(self, screen) -> None:
        """Keep a copy of what ``screen.grab()`` returns from now on."""
        grab = screen.grab

        def grab_and_keep(*args, **kwargs):
            frame = grab(*args, **kwargs)
            if not args and not kwargs:
                self.offer(frame)
            return frame
        screen.grab = grab_and_keep

    def offer(self, frame) -> None:
        now = self.clock()
        if cv2 is None or now - self._last < self.EVERY or not frame.size:
            return                  # no size: the window is minimized (live, Dec 25)
        self._last = now
        h, w = frame.shape[:2]
        if w >= 1600:           # half the size, as the gatherer itself looks at it
            frame = cv2.resize(frame, (w // 2, h // 2), interpolation=cv2.INTER_AREA)
        ok, jpg = cv2.imencode(".jpg", frame[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 92])
        if ok:
            shot = now, jpg.tobytes()
            self.shots.append(shot)
            if len(self.leg) < self.KEEP:
                self.leg.append(shot)

    def save(self, folder: Path, with_leg: bool = False) -> int:
        shots = sorted({*self.shots, *(self.leg if with_leg else ())})
        folder.mkdir(parents=True, exist_ok=True)
        for when, jpg in shots:
            name = datetime.fromtimestamp(when).strftime("%H%M%S_") + f"{int(when * 1000) % 1000:03d}"
            (folder / f"{name}.jpg").write_bytes(jpg)
        return len(shots)


class Recorder(logging.Handler):
    """Writes the round's log, scores it as it runs, and saves each failure."""

    LINES = 400             # of the log, saved with a failure

    def __init__(self, folder: Path, film: Film):
        super().__init__(logging.DEBUG)
        self.setFormatter(LOG_FORMAT)
        self.folder, self.film = folder, film
        self.scorer = Scorer()
        self.recent: deque[str] = deque(maxlen=self.LINES)
        self.savers: list[threading.Thread] = []
        folder.mkdir(parents=True, exist_ok=True)
        self.file = (folder / "macro.log").open("w", encoding="utf-8")

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
            self.file.write(line + "\n")
            self.recent.append(line)
            if "_to_hive" in line and "Travelling: " in line:
                self.film.new_leg()
            for failure in self.scorer.feed(line.split("\n", 1)[0]):
                # The walk goes on meanwhile, with keys held: don't make it wait.
                saver = threading.Thread(target=self._save, args=(failure, list(self.recent)))
                saver.start()
                self.savers.append(saver)
        except Exception:  # noqa: BLE001 - logging must never stop the macro
            self.handleError(record)

    def _save(self, failure: Failure, lines: list[str]) -> None:
        name = f"{failure.at.replace(':', '')}-{failure.field.replace(' ', '_')}-{failure.check}"
        folder = self.folder / "failures" / name
        try:
            self.film.save(folder, with_leg=failure.check == "home")
            (folder / "log.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
            (folder / "failure.json").write_text(json.dumps(vars(failure), indent=2), encoding="utf-8")
        except OSError as exc:
            # Live (Dec 22) a full disk raised here, in a thread of its own,
            # while the walk home went on: never let a save take anything down.
            log.warning("Couldn't save the %s failure at %s: %s", failure.field, failure.at, exc)

    def close(self) -> None:
        for saver in self.savers:
            saver.join(10)
        self.file.close()
        super().close()


@contextlib.contextmanager
def recording(folder: Path, film: Film):
    """Send the macro's log, down to the debug lines, to a :class:`Recorder`."""
    recorder, logger, root = Recorder(folder, film), logging.getLogger("bssmacro"), logging.root
    before, others = logger.level, [(h, h.level) for h in root.handlers]
    for handler, level in others:       # the window doesn't need the debug lines
        handler.setLevel(max(level, root.level))
    logger.addHandler(recorder)
    logger.setLevel(logging.DEBUG)
    try:
        yield recorder
    finally:
        logger.removeHandler(recorder)
        logger.setLevel(before)
        for handler, level in others:
            handler.setLevel(level)
        recorder.close()


MIN_FREE_GB = 3.0           # stop a round below this much free disk
DISK_CHECK_SECONDS = 15.0


def disk_full(folder: Path, min_free_gb: float = MIN_FREE_GB) -> bool:
    """True when the disk holding ``folder`` has less than ``min_free_gb`` free.

    Live (Dec 22) a round filled the disk: the log and the failure pictures
    stopped being written and the walk home went on blind.
    """
    try:
        return shutil.disk_usage(folder).free < min_free_gb * 1024**3
    except OSError:
        return False


def play(cfg: Config, fields: list[str], laps: int = 3, minutes: float = 3.0,
         hours: float = 10.0, folder: Path | None = None, engine_factory=Engine) -> Scoreboard:
    """Play the round, live, and score it. Blocks until it is over."""
    unknown = [f for f in fields if f not in constants.FIELDS]
    if unknown or not fields:
        raise ValueError(f"No such field: {', '.join(unknown) or '(none given)'}")
    commit, changed = version()
    started = datetime.now()
    folder = folder or ROUND_DIR / f"{started:%Y%m%d-%H%M}-{commit[:7] or 'unknown'}"
    film, left = Film(), [laps * len(fields)]
    with recording(folder, film) as recorder:
        log.info("Round on %s%s: %s, %d laps of %g minutes", commit[:7] or "an unknown version",
                 " with changes" if changed else "", ", ".join(fields), laps, minutes)
        engine = engine_factory(round_config(cfg, fields, minutes))

        def done(task) -> None:
            if getattr(task, "name", "") == "gather":
                left[0] -= 1
                if left[0] <= 0:
                    engine.control.stop()

        engine.on_task_done = done
        engine.start()
        engine.game.check_arrival = True    # only to score it: a real trip trusts Natro's path
        film.watch(engine.game.screen)
        deadline = time.monotonic() + hours * 3600
        try:
            while engine.thread.is_alive() and time.monotonic() < deadline:
                if disk_full(folder):
                    log.error("The disk is nearly full (under %g GB free): stopping the round.",
                              MIN_FREE_GB)
                    engine.control.stop()
                    engine.thread.join(60)
                    break
                engine.thread.join(min(DISK_CHECK_SECONDS, max(0.0, deadline - time.monotonic())))
        finally:
            engine.stop()           # out of time, or Ctrl+C
        board = Scoreboard(recorder.scorer.visits, fields)
    (folder / "round.json").write_text(json.dumps({
        "commit": commit, "changed": changed, "started": f"{started:%Y-%m-%d %H:%M}",
        "fields": fields, "laps": laps, "minutes": minutes, "finished": left[0] <= 0,
        **board.to_dict()}, indent=2), encoding="utf-8")
    return board


# ------------------------------------------------------ stops that aren't fields
class StopFilm(Film):
    """Also keeps whole pictures, in full size, of what pressing E brought up and
    of each stage of a boss fight: small ones are no use for finding a button in."""

    AFTER_E = (0.0, 0.7, 1.5, 3.0, 6.0)     # seconds

    def __init__(self, clock=time.time):
        super().__init__(clock)
        self.shots = deque(maxlen=400)      # over two minutes: a memory match takes long
        self.whole: list[tuple[float, Future[bytes]]] = []
        self._wanted: list[float] = []
        # One takes about half a second to pack, too long to wait for in a fight.
        self._packer = ThreadPoolExecutor(1, "stop film")

    @staticmethod
    def _pack(frame) -> bytes:
        return cv2.imencode(".png", frame[:, :, ::-1], [cv2.IMWRITE_PNG_COMPRESSION, 1])[1].tobytes()

    def _note(self) -> None:
        if len(self.whole) < 40:
            self._wanted = [self.clock() + wait for wait in self.AFTER_E]

    def listen(self, game) -> None:
        press, status = game.inp.press, game.status

        def press_and_note(key, *args, **kwargs):
            if key == "e":
                self._note()
            return press(key, *args, **kwargs)

        def status_and_note(text):
            if text.startswith(("Searching", "Fighting", "Looting")):
                self._note()
            return status(text)
        game.inp.press, game.status = press_and_note, status_and_note

    def offer(self, frame) -> None:
        super().offer(frame)
        now = self.clock()
        if cv2 is None or not frame.size or not self._wanted or now < self._wanted[0]:
            return
        self._wanted = [when for when in self._wanted if when > now]
        self.whole.append((now, self._packer.submit(self._pack, frame)))

    def finish(self, folder: Path) -> None:
        """Save this stop's pictures and begin the next one's."""
        self.save(folder)
        for i, (_, png) in enumerate(self.whole):
            (folder / f"full_{i:02d}.png").write_bytes(png.result())
        self.shots.clear()
        self.whole, self._wanted = [], []


def stops_config(cfg: Config, names: list[str]) -> tuple[Config, dict[str, str]]:
    """andrew's preset with only these stops on, and the timer each one has."""
    cfg = round_config(cfg, [], SHORT_MINUTES)
    cfg.gather.disable_gathering = True
    cfg.collect.beesmas_time = "on"     # asked for by name: go, whatever the date
    timers = {}
    for name in names:
        giver, board = name.replace(" ", "_"), name.removesuffix(" memory match")
        for group, item, kind in ((cfg.collect.dispensers, name, "dispenser"),
                                  (cfg.collect.field_boosters, name, "booster"),
                                  (cfg.collect.extras, name, "collect"),
                                  (cfg.collect.bosses, name, "mob"),
                                  (cfg.collect.bug_runs, name, "mob"),
                                  (cfg.collect.beesmas, name,
                                   "memory" if board == "winter" else "collect"),
                                  (cfg.collect.memory_match, board, "memory")):
            if item in group and (group is not cfg.collect.memory_match or board != name):
                group[item] = True
                timers[name] = f"{kind}:{board if kind == 'memory' else item}"
        if giver in GIVERS:
            setattr(cfg.quests, giver, True)
            timers[name] = f"quest:{giver}"
        if name == "mondo chick":       # he only comes at the top of the hour
            cfg.collect.mondo, timers[name] = "kill", "mob:mondo chick"
        if name == "mondo hop":
            cfg.mondo_hop.enabled, timers[name] = True, "mondo hop"
        if name == "vic hop":
            cfg.vichop.enabled, timers[name] = True, "vic hop"
        if name not in timers:
            raise ValueError(f"No such stop: {name}. The blender, wind shrine and sticker "
                             "machines use up items and can't be tried this way.")
    return cfg, timers


MACHINES = ("blender", "wind shrine", "sticker printer", "sticker stack")


def play_stops(cfg: Config, names: list[str], minutes: float = 30.0, folder: Path | None = None,
               engine_factory=Engine, state: State | None = None, look: bool = False) -> dict[str, str]:
    """Go to each of these stops once and use it, whatever its timer says.

    What came of each: "used", "failed" (there, but it didn't work), "missed",
    "nothing to do" (on cooldown, say), or "not tried".

    With ``look``, only open the window of these machines, take pictures and
    close it ("looked"): that costs nothing.
    """
    if not names:
        raise ValueError("Which stops?")
    if look and set(names) - set(MACHINES):
        raise ValueError(f"Only these can be looked at: {', '.join(MACHINES)}.")
    cfg, timers = stops_config(cfg, [] if look else names)
    commit, _ = version()
    folder = folder or ROUND_DIR / f"{datetime.now():%Y%m%d-%H%M}-{commit[:7] or 'unknown'}-stops"
    state = state or State()
    for timer in timers.values():
        state.clear(timer)
    film, results = StopFilm(), dict.fromkeys(names, "not tried")
    with recording(folder, film):
        log.info("Stops on %s: %s", commit[:7] or "an unknown version", ", ".join(names))
        engine = engine_factory(cfg)
        before: dict[str, int] = {}

        def done(task) -> None:
            what = task.name.removeprefix("quest: ")
            now = dict(engine.game.stats.counters)
            new = [k for k, n in now.items() if n > before.get(k, 0)]
            before.clear()
            before.update(now)
            # A bug run goes for several of them at once.
            tried = [name for name in getattr(task, "went_for", [what])
                     if results.get(name) == "not tried"]
            if not tried:
                return
            for name in tried:
                results[name] = (
                    "used" if f"killed {name}" in new else
                    "missed" if "missed stops" in new else
                    "failed" if any(k.endswith("(failed)") for k in new) else
                    "looked" if f"looked at {name}" in new else
                    "used" if any(name.replace(" ", "_") in k.replace(" ", "_")
                                  or k == f"memory {name.removesuffix(' memory match')}"
                                  for k in new) else "nothing to do")
                log.info("Stop %s: %s", name, results[name])
            film.finish(folder / what.replace(" ", "_"))
            if "not tried" not in results.values():
                engine.control.stop()

        engine.on_task_done = done
        engine.start()
        engine.game.debug_dir = folder
        if look:
            engine.game.only_look.update(names)
        film.watch(engine.game.screen)
        film.listen(engine.game)
        try:
            engine.thread.join(minutes * 60)
        finally:
            engine.stop()           # out of time, or Ctrl+C
        left = [name for name, came in results.items() if came == "not tried"]
        if left:                    # stopped in the middle of one: what was on screen
            film.finish(folder / "unfinished")
    (folder / "stops.json").write_text(json.dumps({"commit": commit, "stops": results}, indent=2),
                                       encoding="utf-8")
    return results
