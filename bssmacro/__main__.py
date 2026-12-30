"""Command line entry point: ``python -m bssmacro <command>``."""

from __future__ import annotations

import argparse
import faulthandler
import logging
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import __version__, installed, opening, presets
from .config import APP, DATA_DIR, TEMPLATE_DIR, Config


def setup_logging(verbose: bool) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / "macro.log"
    if APP:         # nobody tidies up after the installed program
        file = RotatingFileHandler(path, maxBytes=10_000_000, backupCount=1, encoding="utf-8")
    else:
        file = logging.FileHandler(path, encoding="utf-8")
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S",
        # The installed program has no console to write to.
        handlers=[logging.StreamHandler(), file] if sys.stderr else [file])
    note_crashes()


_crashes = None         # stays open: Python writes in it when it can do nothing else any more


def note_crashes() -> None:
    """Have what ends the program, or a part of it, in the log. The installed one has no
    console to say it in."""
    global _crashes

    def noted(kind, exc, trace) -> None:
        if not issubclass(kind, KeyboardInterrupt):
            logging.getLogger(__name__).critical("Something broke", exc_info=(kind, exc, trace))
        if sys.stderr:
            sys.__excepthook__(kind, exc, trace)

    sys.excepthook = noted
    threading.excepthook = lambda args: args.exc_type is SystemExit or noted(
        args.exc_type, args.exc_value, args.exc_traceback)
    if APP:
        try:
            _crashes = (DATA_DIR / "crash.log").open("a", encoding="utf-8")
            # Not all threads. It also writes at errors that harm nobody, like the one Windows
            # gives when a screen reader looks at our window, and reading what another thread
            # is at while that one runs on ends the program.
            faulthandler.enable(_crashes, all_threads=False)
        except OSError:
            pass


def cmd_run(args) -> int:
    from .engine import Engine
    from .hotkeys import start_hotkeys

    cfg = Config.load(args.preset)
    engine = Engine(cfg, dry_run=args.dry_run)
    hk = cfg.hotkeys

    def safe_start():
        try:
            engine.start()
        except ValueError as exc:
            print(exc)

    start_hotkeys(hk.start, hk.pause, hk.stop, safe_start, engine.pause, engine.stop)
    print(f"Honeywise Macro {__version__}. {hk.start.upper()} start, "
          f"{hk.pause.upper()} pause, {hk.stop.upper()} stop. Ctrl+C quits.")
    if args.now:
        safe_start()
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        engine.stop()
    return 0


def cmd_gui(args) -> int:
    if APP and not installed.first_copy():
        return 0
    try:
        from .gui.app import run_gui
    except ImportError as exc:      # PySide6, the window's own package, didn't install
        print(f"The window can't open ({exc}). Check your internet connection, then run:\n"
              f"  {sys.executable} -m pip install -r requirements.txt\n"
              "The macro also runs without it: python -m bssmacro run")
        if sys.stdin and sys.stdin.isatty():
            input("Press Enter to close.")
        return 1
    opening.mark("window's code")
    run_gui(Path(args.preset))
    return 0


def cmd_record(args) -> int:
    from .core.routes import RouteRecorder

    cfg = Config.load(args.preset)
    print("Click into Roblox. Recording starts in 3 seconds...")
    time.sleep(3)
    rec = RouteRecorder(args.name, cfg.character.walkspeed, cfg.reconnect.hive_slot,
                        stop_key=args.stop_key)
    route = rec.run()
    path = route.save()
    print(f"Saved {len(rec.events)} key events to {path}")
    return 0


def cmd_routes(args) -> int:
    from .core.routes import RouteBook

    cfg = Config.load(args.preset)
    book = RouteBook()
    print(f"Built-in routes: {len(book.builtin_names())}")
    print("Your own routes (override built-in):", ", ".join(book.own_names()) or "(none)")
    missing = [n for n in required_routes(cfg)
               if not (book.has(n) or book.has(f"{n}_cannon"))]
    if missing:
        print("\nYour preset needs these routes, which have no built-in version. "
              "Record each with `python -m bssmacro record \"<name>\"`:")
        for name in missing:
            print("  -", name)
    else:
        print("\nEvery route your preset needs is available.")
    return 0


def required_routes(cfg: Config) -> list[str]:
    from . import constants

    names: list[str] = []
    for slot in cfg.gather.fields:
        names.append(f"hive_to_{slot.name}")
        if constants.goes_home_by(slot.name, slot.return_method) == "walk":
            names.append(f"{slot.name}_to_hive")
    names += [f"dispenser_{d}" for d, on in cfg.collect.dispensers.items() if on]
    names += [f"booster_{b}" for b, on in cfg.collect.field_boosters.items() if on]
    names += [f"memory_{m}" for m, on in cfg.collect.memory_match.items() if on]
    names += [f"collect_{e}" for e, on in cfg.collect.extras.items() if on]
    from .tasks.bosses import BOSSES
    from .tasks.bugs import SPOTS, MondoHopTask
    names += [f"hive_to_{spot.field}" for spot in SPOTS
              if any(cfg.collect.bug_runs.get(mob) for mob in spot.mobs)]
    names += [boss.route for boss in BOSSES if cfg.collect.bosses.get(boss.boss)]
    if cfg.planters.enabled:
        pl = cfg.planters
        names += [f"planter_{t.field}" for c in pl.cycles for t in c.tracks] \
            if pl.mode == "manual" else [f"planter_{f}" for f, on in pl.allowed_fields.items() if on]
    from .questdata import GIVERS

    names += [f"quest_{g}" for g in GIVERS if getattr(cfg.quests, g)]
    if cfg.mondo_hop.enabled:
        names.append(MondoHopTask.ROUTE)
    if cfg.vichop.enabled:
        names += [f"hive_to_{f}" for f in cfg.vichop.fields]
    return list(dict.fromkeys(names))


def cmd_calibrate(args) -> int:
    from PIL import Image

    from .core import vision
    from .core.screen import Screen

    cfg = Config.load(args.preset)
    screen = Screen(cfg.capture.window_title, cfg.capture.backend)
    if not screen.locate():
        print("Roblox window not found. Open the game first.")
        return 1
    screen.activate()
    time.sleep(0.5)
    frame = screen.grab()
    if args.template:
        name, *box = args.template
        x0, y0, x1, y1 = (float(v) for v in box)
        h, w = frame.shape[:2]
        crop = frame[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
        TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
        out = TEMPLATE_DIR / f"{name}.png"
        Image.fromarray(crop).save(out)
        print(f"Saved template {out} ({crop.shape[1]}x{crop.shape[0]})")
        return 0
    out = DATA_DIR / "calibration.png"
    Image.fromarray(frame).save(out)
    print(f"Window: {screen.rect}")
    print(f"Screenshot saved to {out}")
    pct = vision.backpack_percent(frame, cfg.capture.backpack_offset)
    print("Backpack: " + (f"{pct}%" if pct is not None else
                          "meter not found (check capture.backpack_offset)"))
    print(f"Brightness: {vision.brightness(frame):.2f} "
          f"(night below 0.33: {vision.is_night(frame)})")
    print(f"Disconnected dialog: {vision.is_disconnected(frame)}")
    return 0


def cmd_check(args) -> int:
    cfg = Config.load(args.preset)
    problems = cfg.validate()
    if problems:
        print("Problems:\n- " + "\n- ".join(problems))
        return 1
    print("Preset looks good.")
    return 0


def cmd_update(args) -> int:
    from . import updater

    try:
        if args.check_only:
            info = updater.check()
            print("Update available: " + info.message if info.available
                  else "Honeywise Macro is up to date.")
            return 0
        info = updater.update(force=args.force)
        print(f"Updated to {info.latest[:7]}: {info.message}" if info.available or args.force
              else "Honeywise Macro is up to date.")
    except Exception as exc:  # offline or GitHub down: keep the current version
        print(f"Could not check for updates ({exc}). Starting the current version.")
    return 0


def cmd_launch(args) -> int:
    """Update if needed, install new requirements, then open the window in a
    fresh process so the new code is what runs."""
    import subprocess

    from . import updater

    try:
        info = updater.update()
        if info.available:
            print(f"Updated to {info.latest[:7]}: {info.message}")
    except Exception as exc:
        print(f"Could not check for updates ({exc}). Starting the current version.")
    if updater.requirements_changed():
        print("Installing new requirements...")
        result = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r",
                                 str(updater.ROOT / "requirements.txt")], check=False)
        if result.returncode == 0:
            updater.mark_requirements_installed()
    return subprocess.call([sys.executable, "-m", "bssmacro", "--preset", args.preset, "gui"])


def cmd_label(args) -> int:
    from .training import labeler

    cfg = Config.load(args.preset)
    return labeler.run(cfg.ai.model_path)


def cmd_train_tokens(args) -> int:
    from .training import train as trainer

    try:
        if args.crops:
            out = trainer.train_crops(epochs=args.epochs, base=args.base, device=args.device,
                                      count=args.count, batch=args.batch or 16,
                                      workers=4 if args.workers is None else args.workers)
        else:
            out = trainer.train(epochs=args.epochs, imgsz=args.imgsz, base=args.base,
                                device=args.device, force=args.force, synthetic=args.synthetic,
                                workers=args.workers, batch=args.batch,
                                val_fraction=args.val)
    except (RuntimeError, ValueError) as exc:
        print(exc)
        return 1
    if args.use:
        cfg = Config.load(args.preset)
        cfg.ai.model_path = str(out)
        cfg.save(args.preset)
        print(f"AI gather now uses {out} (ai.model_path in {args.preset}).")
    else:
        print(f"Model saved to {out}. Set AI gather > Model path to use it.")
    return 0


def cmd_synth_tokens(args) -> int:
    from . import training
    from .training import synth

    folders = [Path(p) for p in args.backgrounds] or [
        training.FRAME_DIR, training.TRAIN_DIR.parent / "dataset" / "raw"]
    backgrounds = synth.find_backgrounds(*folders)
    print(f"{len(backgrounds)} background screenshots from {', '.join(map(str, folders))}")
    try:
        n = synth.generate(backgrounds, args.count, seed=args.seed,
                           real_labels=training.LABEL_DIR)
    except RuntimeError as exc:
        print(exc)
        return 1
    print(f"Wrote {n} synthetic frames to {synth.SYNTH_FRAMES}. "
          "Train with: python -m bssmacro train-tokens --synthetic")
    return 0


def cmd_replay(args) -> int:
    """Score AI gather offline: the token finder on labelled frames, the
    walking and choosing on a pretend field."""
    from . import training
    from .core.tokens import create_detector
    from .training import replay, sim

    cfg = Config.load(args.preset)
    frame_dir = Path(args.frames) if args.frames else training.FRAME_DIR
    label_dir = Path(args.labels) if args.labels else training.LABEL_DIR
    detector = create_detector(args.model or cfg.ai.model_path, cfg.ai.hive_color)
    print(f"Token finder on real screenshots ({type(detector).__name__}):")
    print(replay.score_folder(detector, cfg.ai, frame_dir, label_dir).report())
    if args.trips > 0:
        print(f"\nPretend field, {args.trips} trips of {args.minutes:g} min per field "
              "(for comparing versions, not a forecast of the real game):")
        print(sim.report(sim.run_fields(args.fields or None, cfg, minutes=args.minutes,
                                        trips=args.trips, workers=args.workers)))
    return 0


def cmd_simulate(args) -> int:
    """Walk the real gatherer on the traced fields, without Roblox."""
    from .training import lands, sim

    unknown = [f for f in args.fields if f not in lands.LANDS]
    if unknown:
        print(f"No such field: {', '.join(unknown)}. There are: {', '.join(lands.LANDS)}")
        return 2
    cfg = Config.load(args.preset)
    if args.pattern:
        from .config import FieldSlot, PatternCard
        from .core import scripts
        try:
            scripts.load(args.pattern).play(PatternCard())
        except scripts.ScriptError as exc:
            print(f"The pattern {args.pattern} doesn't work. {exc}")
            return 2
        cfg.gather.fields[:] = [FieldSlot(walk=PatternCard(name=args.pattern))]
    print(sim.ranking(sim.run_fields(args.fields or None, cfg,
                                     getattr(sim.World, args.world)(), args.minutes, args.trips, args.seed,
                                     args.workers)))
    return 0


def cmd_round(args) -> int:
    """Play a live round that stops by itself, and score it."""
    from . import constants
    from .proving import rounds

    fields = list(constants.FIELDS) if args.all else args.fields
    laps = args.laps or (1 if args.all else 3)
    try:
        minutes = rounds.TRAVEL_MINUTES if args.travel else args.minutes
        board = rounds.play(Config.load(args.preset), fields, laps, minutes, args.hours)
    except ValueError as exc:
        print(exc)
        return 2
    print("\n" + board.report())
    return 0 if all(r.passed for r in board.rows) else 1


def cmd_stops(args) -> int:
    """Go to stops that aren't fields and use them, live, once each."""
    from .proving import rounds

    try:
        results = rounds.play_stops(Config.load(args.preset), args.stops, args.minutes,
                                    look=args.look)
    except ValueError as exc:
        print(exc)
        return 2
    print("\n" + "\n".join(f"{name}: {came}" for name, came in results.items()))
    fine = ("used", "looked", "nothing to do")
    return 0 if all(came in fine for came in results.values()) else 1


def cmd_quests(args) -> int:
    """Open the quest log, say what it asks, and close it. Uses nothing."""
    from .core.control import Control
    from .engine import Engine
    from .questdata import GIVERS, OTHERS
    from .tasks import quests

    cfg = Config.load(args.preset)
    # With a factory it starts no live view or Discord bot.
    game = Engine(cfg, game_factory=lambda *_: None)._make_game(cfg, Control())
    if not game.focus_roblox():
        print("Roblox window not found. Open the game first.")
        return 1
    start = time.monotonic()
    found = quests.LogReader().read(game, [*GIVERS, OTHERS])
    if found is None:
        print(f"Couldn't read the quest log. If a picture was taken, it's in {game.debug_dir}.")
        return 1
    for quest in found.values():
        print(f"{quest.giver.replace('_', ' ').title()}: {quest.name}")
        for ask in quest.objectives:
            print(f"  [{'x' if ask.done else ' '}] {ask}")
    print("No quest from: " + (", ".join(g.replace("_", " ") for g in GIVERS if g not in found)
                               or "nobody"))
    # Of the givers that are switched on, in the order the macro does them.
    print(f"Next field: {quests.field_wanted(game, quests.in_order(game, found)) or 'your own'}. "
          f"Took {time.monotonic() - start:.0f} s.")
    return 0


def cmd_screens(args) -> int:
    """Say what the macro can read on the screen, or in pictures. Uses nothing."""
    from .core.control import Control
    from .engine import Engine
    from .proving import screens

    cfg = Config.load(args.preset)
    if args.pictures:
        looks = [(path, screens.read(screens.load(path), cfg.capture.backpack_offset))
                 for path in args.pictures]
    else:
        # With a factory it starts no live view or Discord bot.
        game = Engine(cfg, game_factory=lambda *_: None)._make_game(cfg, Control())
        if not game.focus_roblox():
            print("Roblox window not found. Open the game first.")
            return 1
        looks = [(f"The game now (pictures in {game.debug_dir})", screens.look(game))]
    for title, reads in looks:
        print(f"{title}\n{screens.report(reads)}")
    return 0 if all(r.ok for _, reads in looks for r in reads) else 1


def cmd_scoreboard(args) -> int:
    """Score a round from its log: pass or fail per field, worst first."""
    from .proving.scoreboard import score_log

    path = Path(args.log)
    path = path / "macro.log" if path.is_dir() else path
    with path.open(encoding="utf-8", errors="replace") as lines:
        board = score_log(lines, args.fields)
    print(board.markdown() if args.markdown else board.report())
    return 0


def cmd_cases(args) -> int:
    """Live failures: which have a test that replays them, which are fixed."""
    from .proving import cases

    known = cases.load()
    if args.add:
        for case in cases.add_round(Path(args.add), known):
            print(f"{case.id}: {case.cause}, seen {len(case.seen)} times")
        cases.save(known)
        return 0
    chosen = [c for c in known.values() if not args.fields or c.field in args.fields]
    needs = cases.run_tests(chosen) if chosen else {}
    print(cases.report(chosen, needs))
    return 1 if any(needs.values()) else 0


def cmd_release(args) -> int:
    """Whether a round allows this code into andrew's version."""
    from .proving import cases, release

    folder = release.PROOF if args.check else Path(args.round or "")
    if not (folder / "round.json").exists():
        print(f"No round in {folder}. Play one with: python -m bssmacro round --all")
        return 1
    why = release.problems(folder)
    if why:
        print("Not ready:\n" + "\n".join(why))
        return 1
    if not args.check:
        release.write_proof(folder)
        print("Wrote proof/. Commit it and open the pull request from test to main.")
    print("Ready: a clean round of all 17 fields on this very code.")
    still = [c.id for c in cases.load().values() if c.state == "open"]
    if still:
        print("The round didn't show these older failures, but no test proves them fixed: "
              + ", ".join(still))
    return 0


def cmd_training(args) -> int:
    from . import training
    from .training import dataset as ds
    from .training.triplog import TripLog
    from .training.tuner import StyleTuner, token_report

    cfg = Config.load(args.preset)
    frames, done = len(ds.frames()), len(ds.labelled())
    print(f"Screenshots: {frames} saved, {done} labelled ({training.FRAME_DIR})")
    boxes = {k: n for k, n in ds.counts().items() if n}
    if boxes:
        print("Labelled tokens: " + ", ".join(f"{k} {n}" for k, n in boxes.items()))
    print(f"Token model: {cfg.ai.model_path or 'none (honey and treats by colour only)'}")
    log_ = TripLog(training.TRIP_LOG)
    records = log_.read()
    print(f"\nGather trips logged: {len(records)}")
    print(token_report(records))
    print("\nHoney speed by setup (fair trips only):")
    print(StyleTuner(cfg.training, log_).report())
    return 0


def cmd_selfcheck(args) -> int:
    """Try every part the macro is made of, without Roblox. The installer's own test."""
    from . import selfcheck

    lines, fine = selfcheck.run()
    (DATA_DIR / "selfcheck.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if fine else 1


def cmd_init(args) -> int:
    path = Path(args.preset)
    if path.exists() and not args.force:
        print(f"{path} already exists (use --force to overwrite)")
        return 1
    Config().save(path)
    print(f"Wrote default settings to {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bssmacro",
                                     description="Bee Swarm Simulator macro")
    parser.add_argument("--preset", help="a preset file (the one picked in the window if left out)")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("gui", help="open the settings window (default)")
    run = sub.add_parser("run", help="run headless with hotkeys")
    run.add_argument("--dry-run", action="store_true",
                     help="log what would be pressed without pressing it")
    run.add_argument("--now", action="store_true", help="start immediately")
    rec = sub.add_parser("record", help="record a route by walking it")
    rec.add_argument("name")
    rec.add_argument("--stop-key", default="f4")
    sub.add_parser("routes", help="list recorded and missing routes")
    cal = sub.add_parser("calibrate", help="screenshot and detector readout")
    cal.add_argument("--template", nargs=5, metavar=("NAME", "X0", "Y0", "X1", "Y1"),
                     help="crop a template from the window (fractions 0..1)")
    sub.add_parser("check", help="validate the preset")
    sub.add_parser("launch", help="update, then open the window (used by start.bat)")
    upd = sub.add_parser("update", help="download and install the latest version")
    upd.add_argument("--check-only", action="store_true")
    upd.add_argument("--force", action="store_true", help="reinstall even if current")
    sub.add_parser("label", help="box tokens in recorded screenshots (token model training)")
    tr = sub.add_parser("train-tokens", help="train the token model from labelled screenshots")
    tr.add_argument("--epochs", type=int, default=80)
    tr.add_argument("--imgsz", type=int, default=960)
    tr.add_argument("--base", default="yolov8n.pt", help="starting weights")
    tr.add_argument("--device", default="", help="e.g. cpu or 0 (first GPU)")
    tr.add_argument("--force", action="store_true", help="train even with few labels")
    tr.add_argument("--workers", type=int, default=None,
                    help="image loader processes (fewer keeps the PC responsive)")
    tr.add_argument("--batch", type=int, default=None, help="images per step (default 16)")
    tr.add_argument("--val", type=float, default=0.15,
                    help="share of real frame groups kept for validation (default 0.15)")
    tr.add_argument("--no-use", dest="use", action="store_false",
                    help="don't point AI gather at the new model")
    tr.add_argument("--synthetic", action="store_true",
                    help="also train on frames made by synth-tokens")
    tr.add_argument("--crops", action="store_true",
                    help="train on full-detail crops of the labelled frames (best for small tokens)")
    tr.add_argument("--count", type=int, default=3000, help="with --crops: how many crops")
    syn = sub.add_parser("synth-tokens",
                         help="make labelled frames by pasting token icons on screenshots")
    syn.add_argument("backgrounds", nargs="*", help="folders of screenshots (default: recorded "
                     "frames and data/dataset/raw)")
    syn.add_argument("--count", type=int, default=3000)
    syn.add_argument("--seed", type=int, default=0)
    rep = sub.add_parser("replay", help="score AI gather offline, without Roblox")
    rep.add_argument("fields", nargs="*", help="pretend fields to walk (default: all)")
    rep.add_argument("--frames", default="", help="folder of labelled screenshots")
    rep.add_argument("--labels", default="", help="folder of their label files")
    rep.add_argument("--model", default="", help="token model to score (default: the preset's)")
    rep.add_argument("--trips", type=int, default=2, help="pretend trips per field (0 = none)")
    rep.add_argument("--minutes", type=float, default=2.0)
    rep.add_argument("--workers", type=int, default=2)
    smu = sub.add_parser("simulate", help="walk all 17 fields without Roblox, and rank them by how "
                                          "often the field is lost")
    smu.add_argument("fields", nargs="*", help="only these fields")
    smu.add_argument("--trips", type=int, default=4, help="trips per field")
    smu.add_argument("--minutes", type=float, default=2.0, help="minutes in the field per trip")
    smu.add_argument("--seed", type=int, default=0, help="another number gives other trips")
    smu.add_argument("--workers", type=int, default=2, help="trips at a time")
    smu.add_argument("--world", choices=("live", "filmed", "blue"), default="live",
                     help="filmed: with as much as our films have that isn't a token; blue: that, for a blue hive")
    smu.add_argument("--pattern", default="", help="walk this fixed pattern instead of the AI's own way: "
                                                   "a script's file name, without .lua")
    rnd = sub.add_parser("round", help="play a live test round, score it, and stop")
    rnd.add_argument("fields", nargs="*", help="only these fields")
    rnd.add_argument("--all", action="store_true", help="all 17 fields")
    rnd.add_argument("--laps", type=int, default=0,
                     help="trips to each field (default 3, or 1 with --all)")
    rnd.add_argument("--minutes", type=float, default=3.0, help="at most this long in a field")
    rnd.add_argument("--travel", action="store_true",
                     help="only the way there and back: a few seconds in the field")
    rnd.add_argument("--hours", type=float, default=10.0, help="stop after this long at the latest")
    stp = sub.add_parser("stops", help="go to dispensers, boosters, bears or boards and use them "
                                       "once each, live, to try them")
    stp.add_argument("stops", nargs="+", help="like \"wealth clock\" \"black bear\" "
                                              "\"normal memory match\"")
    stp.add_argument("--minutes", type=float, default=30.0, help="stop after this long at the latest")
    stp.add_argument("--look", action="store_true", help="for the blender, wind shrine, sticker "
                     "printer and sticker stack: open, take pictures and close, using nothing")
    sub.add_parser("quests", help="read the quest log, live, and say what your quests ask")
    scr = sub.add_parser("screens", help="after a game update: what of the screen can still be read")
    scr.add_argument("pictures", nargs="*", metavar="PICTURE",
                     help="pictures of the whole Roblox window, instead of the game")
    sco = sub.add_parser("scoreboard", help="pass or fail per field from a round's log")
    sco.add_argument("log", help="a log file, or a folder in data/rounds")
    sco.add_argument("fields", nargs="*", help="the fields the round was for (default: all 17)")
    sco.add_argument("--markdown", action="store_true", help="as a table for a pull request")
    cas = sub.add_parser("cases", help="replay the live failures on the list")
    cas.add_argument("fields", nargs="*", help="only these fields (default: all)")
    cas.add_argument("--add", metavar="ROUND", default="",
                     help="put the failures of this round's folder on the list")
    rel = sub.add_parser("release", help="check whether the test version may become the main one")
    rel.add_argument("round", nargs="?", help="folder of the clean 17-field round")
    rel.add_argument("--check", action="store_true", help="check the proof in proof/")
    sub.add_parser("selfcheck", help="try every part of the macro on this PC, without Roblox")
    sub.add_parser("training", help="what the macro has learned so far")
    init = sub.add_parser("init", help="write a preset with every default")
    init.add_argument("--force", action="store_true")

    args = parser.parse_args(argv)
    if APP:
        installed.bring_settings()
        installed.first_files()
        opening.mark("files")
    args.preset = args.preset or str(presets.current())
    setup_logging(args.verbose)
    handlers = {"run": cmd_run, "record": cmd_record, "routes": cmd_routes,
                "calibrate": cmd_calibrate, "check": cmd_check, "init": cmd_init,
                "update": cmd_update, "launch": cmd_launch,
                "label": cmd_label, "train-tokens": cmd_train_tokens, "training": cmd_training,
                "replay": cmd_replay, "round": cmd_round, "stops": cmd_stops, "simulate": cmd_simulate, "scoreboard": cmd_scoreboard,
                "quests": cmd_quests, "screens": cmd_screens,
                "cases": cmd_cases, "release": cmd_release,
                "selfcheck": cmd_selfcheck,
                "synth-tokens": cmd_synth_tokens, "gui": cmd_gui, None: cmd_gui}
    return handlers[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
