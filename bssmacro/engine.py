"""The macro engine: owns the worker thread and the start/pause/stop flow."""

from __future__ import annotations

import logging
import threading
import time
import weakref
from typing import Callable

from . import experimental
from .checkup import bars
from .config import Config
from .core.control import Control, StopRequested
from .core.input import create_input
from .core.routes import RouteBook
from .core.screen import Screen
from .game import Game, GameGone
from .album import Album
from .history import History, Recorder
from .history import shared as shared_history
from .scheduler import Scheduler
from .state import State
from .tasks.base import Task
from .team import MAIN, Team
from .webhook import Webhook

log = logging.getLogger(__name__)

# Engines that may hold keys down, for the crash hook (weakly: old ones go).
_LIVE_ENGINES: weakref.WeakSet[Engine] = weakref.WeakSet()


class Engine:
    MAX_ERRORS_IN_A_ROW = 5

    def __init__(self, cfg: Config, dry_run: bool = False,
                 game_factory: Callable[[Config, Control], Game] | None = None):
        self.cfg = cfg
        self.dry_run = dry_run
        self.control = Control()
        self._factory = game_factory or self._make_game
        self.game: Game | None = None
        self.thread: threading.Thread | None = None
        self.on_status: Callable[[str], None] | None = None
        self.on_task_done: Callable[[Task], None] | None = None     # after each finished task
        self.bot = None
        self.dashboard = None
        self.sender = None          # to the web page that can be opened from anywhere
        self.team: Team | None = None   # the player's other accounts
        self.recorder: Recorder | None = None
        self.history: History | None = None
        if game_factory is None:      # tests pass a factory and want no servers
            self._attach_bot()

    def _attach_bot(self) -> None:
        if self.dry_run:
            return
        self.attach_discord()
        self.attach_team()
        self.history = shared_history()
        self.attach_pages()

    def attach_discord(self) -> None:
        """Hook up the Discord bot, if set up, so it can drive this engine; also after its
        settings change."""
        try:
            from .discord_bot import DiscordBot

            self.bot = DiscordBot.for_settings(self.cfg.discord)
            if self.bot is not None:
                self.bot.engine = self
        except Exception as exc:
            log.warning("Discord bot not started: %s", exc)

    def attach_team(self) -> None:
        """Connect to the player's other accounts; also after the settings for that change."""
        try:
            self.team = Team.for_settings(self.cfg)
        except Exception as exc:
            log.warning("Not connected to your other accounts: %s", exc)

    def attach_pages(self) -> None:
        """Hook up the web pages that show what the macro does; also after their settings
        change."""
        try:
            from .dashboard import Dashboard
            from .watch import Sender, View

            view = View(self, self.history)
            self.dashboard = Dashboard.for_settings(self.cfg.dashboard)
            if self.dashboard is not None:
                self.dashboard.engine, self.dashboard.view = self, view
            self.sender = Sender.for_settings(self.cfg.dashboard, view)
        except Exception as exc:
            log.warning("Live view not started: %s", exc)

    def _make_game(self, cfg: Config, control: Control) -> Game:
        inp = create_input(cfg.character.key_delay, dry_run=self.dry_run)
        screen = Screen(cfg.capture.window_title, cfg.capture.backend)
        return Game(cfg=cfg, inp=inp, screen=screen, control=control,
                    state=State(), routes=RouteBook(), album=Album(),
                    webhook=Webhook.for_settings(cfg.discord))

    # ----------------------------------------------------------- control
    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self) -> None:
        if self.running:
            if self.control.paused:
                self.control.resume()
            return
        problems = self.cfg.validate()
        if problems:
            raise ValueError("Fix these settings first:\n- " + "\n- ".join(problems))
        self.control.reset()
        if missing := self.cfg.out_of_reach():
            log.warning("Left out, since you've set %d bees: %s.", self.cfg.character.hive_bees,
                        "; ".join(missing))
        if new := experimental.switched_on(self.cfg):
            log.info("On, but not tried in Roblox yet: %s.", ", ".join(new))
        me = self.cfg.character
        log.info("Starting: walk speed %g, hive %d, by %s.", me.walkspeed,
                 self.cfg.reconnect.hive_slot, me.move_method)
        self.game = self._factory(self.cfg, self.control)
        if self.team is not None:
            self.game.team = self.team
            self.team.begin(self.game, lambda: self.running)
        self.control.on_pause = self._on_pause
        self._hook_thread_crashes()
        self.thread = threading.Thread(target=self._run, name="bssmacro", daemon=True)
        if self.history is not None:
            self.recorder = Recorder(self, self.history)
            self.recorder.start()
        self.thread.start()
        self._tell_page()

    def _tell_page(self) -> None:
        if self.sender is not None:
            self.sender.wake()

    def pause(self) -> None:
        if self.running:
            self.control.toggle_pause()

    def stop(self, wait: float = 5.0) -> None:
        self.control.stop()
        if self.thread:
            self.thread.join(wait)
        if self.game:
            self.game.inp.release_all()

    def _on_pause(self, paused: bool) -> None:
        if self.game:
            # Live bug: a walk paused mid-leg didn't move after resuming
            # because its keys had been released. Press them again.
            if paused:
                self.game.inp.suspend()
            else:
                self.game.inp.restore()
        log.info("Paused" if paused else "Resumed")
        self._emit("Paused" if paused else "Resumed")
        self._tell_page()

    def _emit(self, text: str) -> None:
        if self.on_status:
            try:
                self.on_status(text)
            except Exception:
                pass

    # --------------------------------------------------------------- run
    def _try(self, do: Callable[[], object]) -> None:
        """Something that must not end the macro if it goes wrong, like a reset while the
        game's window is minimized."""
        try:
            do()
        except StopRequested:
            raise
        except GameGone as gone:        # the next task is rejoining
            log.warning("%s.", gone)
            self.game.inp.release_all()
        except Exception:
            log.exception("That went wrong; going on")
            self.game.inp.release_all()
            self.game.control.sleep(5.0)

    def _hook_thread_crashes(self) -> None:
        """Let go of every key when any thread of the macro dies of an error.

        Live (Dec 22) a helper thread died of a full disk while the walk home
        held keys down, and the character walked into a wall for minutes.
        """
        _LIVE_ENGINES.add(self)
        if getattr(threading.excepthook, "_bssmacro", False):
            return
        before = threading.excepthook

        def release_on_crash(args) -> None:
            for engine in list(_LIVE_ENGINES):
                game = engine.game
                if game is not None:
                    try:
                        game.inp.release_all()
                    except Exception:  # noqa: BLE001, S110
                        pass
            before(args)

        release_on_crash._bssmacro = True  # type: ignore[attr-defined]
        threading.excepthook = release_on_crash

    def _see_the_bars(self, game: Game, tries: int = 4) -> None:
        """Say so when nothing at the top of the game can be read: on another PC that's
        its display scale, HDR or a tiny window, and the macro would only get stuck."""
        for left in reversed(range(tries)):
            try:
                found = bars(game.grab(), self.cfg.capture.backpack_offset)
            except Exception as exc:  # noqa: BLE001 - only a warning is lost
                log.warning("Couldn't look at the game's bars: %s", exc)
                return
            if found.ok:
                return
            if left:                        # still loading, or something hangs over it
                game.control.sleep(1.0)
        game.trouble("Can't read the game", f"{found.says} {found.fix}")

    def _run(self) -> None:
        game = self.game
        assert game is not None
        sched = Scheduler(game)
        game.can_rejoin = self.cfg.reconnect.enabled
        errors = 0
        last_report = time.time()
        game.notify("Macro started", game.stats.summary(), "good", kind="report")
        try:
            told = False
            while not game.focus_roblox():
                if not told:
                    game.notify("Waiting for Roblox", "Open Bee Swarm Simulator and click "
                                "on its window.", "warn")
                told = True
                game.stats.current_task = "Waiting for Roblox"
                self._emit("Waiting for Roblox window")
                game.control.sleep(5.0)
            game.control.sleep(0.5)
            self._see_the_bars(game)
            # Server Hop leaves this server at once, and Robo Bear you play yourself.
            if not self.cfg.server_hop.enabled and game.team.role("robo bear") != MAIN:
                self._try(game.ensure_hive)     # claims a free hive if the player has none
            while True:
                game.control.check()
                try:
                    task = sched.step()
                    if task is not None:
                        self._emit(game.stats.current_task)
                        if self.on_task_done:
                            self.on_task_done(task)
                    errors = 0
                except StopRequested:
                    raise
                except GameGone as gone:
                    log.warning("%s. We were at: %s.", gone, game.stats.current_task)
                    game.inp.release_all()
                except Exception as exc:
                    # One that was set aside doesn't come back, so that's no row.
                    errors = 0 if getattr(exc, "set_aside", False) else errors + 1
                    doing = game.stats.current_task
                    log.exception("Something went wrong during: %s", doing)
                    game.notify("Something went wrong",
                                f"{doing}\n{type(exc).__name__}: {exc}", "bad", screenshot=True)
                    if errors >= self.MAX_ERRORS_IN_A_ROW:
                        log.error("Stopping: %d errors in a row. The first lines of each are "
                                  "above.", errors)
                        game.notify("Macro stopped",
                                    f"{errors} errors in a row.", "bad",
                                    ping="too many errors")
                        break
                    game.inp.release_all()
                    self._try(game.reset_character)
                if self.cfg.discord.hourly_report and time.time() - last_report >= 3600:
                    last_report = time.time()
                    game.notify("Hourly report", game.stats.report(clear=True), "info",
                                screenshot=True, kind="report")
        except StopRequested:
            log.info("Stopped by user")
        except Exception as exc:        # else the window would only say that it stopped
            log.exception("The macro can't go on")
            game.notify("Macro stopped", f"{type(exc).__name__}: {exc}", "bad",
                        ping="too many errors")
        finally:
            game.inp.release_all()
            if self.recorder is not None:
                self.recorder.stop()
            # Saving or reporting can fail too (a full disk, no network): the
            # keys are already up, and the rest mustn't hide the first error.
            for last in (game.state.save,
                         lambda: game.notify("Macro stopped", game.stats.summary(), "warn",
                                             kind="report"),
                         lambda: self._emit("Stopped")):
                try:
                    last()
                except Exception:
                    log.exception("While stopping")
            self._tell_page()
