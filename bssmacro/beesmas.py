"""Whether it's Beesmas, so its stops are only visited while they stand there.

Natro Macro keeps a file on GitHub that says "1" during the event, and asks it at
every start (nm_EnableBeesmas). So do we, a few times a day, on a thread of our own:
the question comes up in the middle of gathering, which can't wait for the network.
"""

from __future__ import annotations

import logging
import queue
import threading
import urllib.request
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .game import Game

log = logging.getLogger(__name__)

URL = "https://raw.githubusercontent.com/NatroTeam/.github/main/data/beesmas.txt"
ASK_AGAIN = 6 * 60 * 60
RETRY = 10 * 60             # after no answer
ASKED, ANSWER = "beesmas asked", "beesmas"      # in the saved state

_answers: queue.SimpleQueue[bool | None] = queue.SimpleQueue()    # None: couldn't ask
_asking = threading.Event()


def wanted(game: "Game", stop: str) -> bool:
    """Whether this Beesmas stop is switched on, and there to be visited."""
    return game.cfg.collect.beesmas.get(stop, False) and is_on(game)


def is_on(game: "Game") -> bool:
    when = game.cfg.collect.beesmas_time
    if when != "auto":
        return when == "on"
    state = game.state
    _take_answer(state)
    if not _asking.is_set() and state.ready(ASKED, ASK_AGAIN):
        _asking.set()
        _ask_aside()
    return bool(state.data.get(ANSWER, False))      # what it said last, until it answers


def _take_answer(state) -> None:
    """Only the macro's own thread writes the state, so the answer waits for it here."""
    try:
        on = _answers.get_nowait()
    except queue.Empty:
        return
    _asking.clear()
    if on is None:
        state.mark(ASKED, state.clock() - ASK_AGAIN + RETRY)
        return
    if state.data.get(ANSWER) != on:
        log.info("Natro Macro says Beesmas is %s.", "on" if on else "over")
    state.data[ANSWER] = on
    state.mark(ASKED)


def _ask_aside() -> None:
    threading.Thread(target=_ask, name="beesmas", daemon=True).start()


def _fetch() -> str:
    with urllib.request.urlopen(URL, timeout=20) as resp:
        return resp.read(100).decode("utf-8", "replace").strip()


def _ask() -> None:
    on = None
    try:
        told = _fetch()
        if told not in ("", "0", "1"):
            raise ValueError(f"unexpected answer {told!r}")
        on = told == "1"
    except (OSError, ValueError) as exc:
        log.warning("Couldn't ask whether it's Beesmas (%s). If it is, set \"Visit the "
                    "Beesmas stops\" to on under Extra jobs, Beesmas.", exc)
    finally:
        _answers.put(on)
