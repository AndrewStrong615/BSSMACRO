"""Is this PC set up so that the macro can read the game? Looks only: no key is pressed.

Everything was tried on one PC first, and what differs on others is mostly the same few
things: Windows' display scale, a small window, HDR, another language. Each is said in
words, with what to do about it, before Start and under Help > Check my setup.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .config import Config

if TYPE_CHECKING:
    import numpy as np

    from .core.screen import Screen

log = logging.getLogger(__name__)

# The game's bars and lists overlap in a smaller window. A maximized one on a laptop
# of 1366 by 768 has 1366 by about 690.
LEAST = 1280, 650
WHOLE = 0.99                            # of the window has to be on the screen
SLOW_LOOK = 0.5                         # s for the token finder to look at a picture
DISPLAY_SETTINGS = "ms-settings:display"
BARS_HELP = ("In Windows, switch HDR off. In Roblox, set the text size to the smallest, and make "
             "sure Bee Swarm Simulator is in English and nothing covers the top of its window.")
NOT_IN_IT = "Join Bee Swarm Simulator first, and wait until you can walk around. Already in it? "


@dataclass
class Check:
    name: str
    ok: bool
    says: str                           # what was found
    fix: str = ""                       # what to do about it
    link: str = ""                      # where Windows has the setting


def window(screen: "Screen") -> list[Check]:
    """What can be told without a picture. Only the first one if the game isn't open."""
    if not screen.locate():
        return [Check("Bee Swarm Simulator", False, "It isn't open.",
                      "Open Roblox, join Bee Swarm Simulator, then try again.")]
    r, percent = screen.rect, screen.scale()
    size = f"{r.width} by {r.height}"
    return [
        Check("Bee Swarm Simulator", True, "It's open."),
        Check("Display scale", percent == 100, f"Windows shows everything at {percent}%.",
              "" if percent == 100 else "The macro can only read the game at 100%. Set Scale to 100% in "
              "Windows' display settings, then open Roblox again.", DISPLAY_SETTINGS),
        Check("Window size", r.width >= LEAST[0] and r.height >= LEAST[1], f"The game's window is {size}.",
              "" if r.width >= LEAST[0] and r.height >= LEAST[1] else
              f"It has to be {LEAST[0]} by {LEAST[1]} or larger. Maximize it, or press F11 in the "
              "game for the full screen."),
        *([Check("Window place", False, "Part of the game's window is off the screen.",
                 "The macro can't see that part. Maximize the window.")] if screen.on_screen() < WHOLE else []),
    ]


def settings(cfg: Config) -> Check:
    """What the macro goes by, to read over, or what's wrong with it."""
    problems = cfg.validate()
    me = cfg.character
    return Check("Your settings", not problems, f"Walk speed {me.walkspeed:g}, {me.hive_bees} bees, "
                 f"{cfg.ai.hive_color} hive.", " ".join(problems))


def bars(frame: "np.ndarray", offset: tuple[int, int] = (62, 6)) -> Check:
    """Whether what's always at the top of the game can be read."""
    from .core import honey, vision

    total = honey.honey_total(frame)
    bag = vision.backpack_percent(frame, offset)
    if total is None and bag is None:
        return Check("The game's bars", False, "It can't read your honey or your backpack.",
                     NOT_IN_IT + BARS_HELP)
    if bag is None:
        return Check("The game's bars", False, "It can't read how full your backpack is.", BARS_HELP)
    # Something can hang over the number for a moment, and the macro does without it.
    return Check("The game's bars", True, f"Backpack {bag}%, honey "
                 + (f"{total:,}." if total is not None else "not readable right now."))


def tokens() -> Check:
    """Whether tokens are found, and how quickly."""
    import numpy as np

    from .core.tokens import OnnxTokenDetector, create_detector

    finder = create_detector("", "blue")
    if not isinstance(finder, OnnxTokenDetector):
        return Check("Finding tokens", False, "The token finder doesn't work on this PC.",
                     "Install Honeywise Macro again. If that doesn't help, save a problem report.")
    picture = np.zeros((1009, 1689, 3), np.uint8)
    finder.detect(picture)              # the first one takes longer
    start = time.monotonic()
    finder.detect(picture)
    took = time.monotonic() - start
    card = finder.session is not None and finder.session.get_providers()[0] != "CPUExecutionProvider"
    says = f"{took:.2f} seconds a look, on the {'graphics card' if card else 'processor'}."
    return Check("Finding tokens", took <= SLOW_LOOK, says, "" if took <= SLOW_LOOK else
                 "That's slow, so it will miss tokens. Close other programs, and set Roblox's graphics "
                 "quality low.")


def reading() -> Check:
    from .core import ocr
    from .selfcheck import text_picture

    if not ocr.available():
        return Check("Reading words", True, "Only on Windows.")
    if ocr.read_text(text_picture(), timeout=30):
        return Check("Reading words", True, "It can read the game's words.")
    return Check("Reading words", False, "Windows couldn't read words for it, which quests and some "
                 "stops need.", "In Windows' language settings, add English (United States) and keep "
                 "“Optical character recognition” ticked.", "ms-settings:regionlanguage")


def look_over(cfg: Config, screen: "Screen | None" = None, wait: float = 0.7) -> list[Check]:
    """Everything, with the game in front for a moment."""
    from .core.screen import Screen

    screen = screen or Screen(cfg.capture.window_title, cfg.capture.backend)
    checks = window(screen)
    if checks[0].ok:
        try:
            if screen.activate():
                time.sleep(wait)
                screen.locate()         # one that was minimized has its size only now
                checks = window(screen) + [bars(screen.grab(), cfg.capture.backpack_offset)]
            else:
                checks.append(Check("The game's bars", False, "Windows didn't bring the game to the front.",
                                    "Click on the game's window once, then try again."))
        except Exception as exc:  # noqa: BLE001 - say so, and go on
            log.warning("Couldn't take a picture of the game: %s", exc)
            checks.append(Check("The game's bars", False, "It couldn't take a picture of the game.", BARS_HELP))
    for name, part in (("Your settings", lambda: settings(cfg)), ("Finding tokens", tokens),
                       ("Reading words", reading)):
        try:
            checks.append(part())
        except Exception as exc:  # noqa: BLE001
            log.warning("%s: %s", name, exc)
            checks.append(Check(name, False, "That didn't work on this PC.", "Save a problem report."))
    for c in checks:
        log.info("Setup: %s: %s%s", c.name, c.says, "" if c.ok else f" {c.fix}")
    return checks


def before_start(cfg: Config, screen: "Screen | None" = None, wait: float = 0.5) -> list[Check]:
    """What is wrong that can be told at once, when Start is pressed. The game comes to the
    front, as it does for playing."""
    from .core.screen import Screen

    screen = screen or Screen(cfg.capture.window_title, cfg.capture.backend)
    checks = window(screen)
    if checks[0].ok and (screen.minimized or all(c.ok for c in checks)) and screen.activate():
        time.sleep(wait)
        checks = window(screen)         # one that was minimized has its size only now
        if all(c.ok for c in checks):
            for left in (2, 1, 0):      # something can hang over them for a moment
                checks = [bars(screen.grab(), cfg.capture.backpack_offset)]
                if checks[0].ok or not left:
                    break
                time.sleep(wait)
    return [c for c in checks if not c.ok]
