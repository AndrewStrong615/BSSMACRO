"""Quests of the bears and bees: read the log, do what it asks, hand it in.

As Natro Macro does it (GPL-3.0, nm_QuestRotate): the quest log says which quests
we have and which objectives are still open. Gathering then goes where the first
of them wants pollen, bug runs go for the bugs they want, and so on. A giver whose
quest is finished, or who has none with us, gets a visit. The settings are
Revolution Macro's: switch each giver on, with a priority.

If the log can't be read (it takes Windows' text reader), the givers are just
visited every ``visit_minutes``: that still hands in what got done on the way.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import numpy as np

from .. import constants, menus, questdata
from ..core import priority, questlog
from ..questdata import GIVERS, Objective, Quest
from .base import Task
from .stops import arrive, press_e, reachable, wait_for_prompt

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)

SCROLL_AT = (30, 221)       # where Natro puts the mouse to scroll the log
SCREENS = 25                # more than any log has
TALLEST = 350               # rows of the longest quest: a title and six bars
CLICK_MOST = 150            # rows the log moves per click of the wheel, at most (Natro; 100 live)
NOTHING_NEW = 30 * 60       # s until we ask a giver again who had no new quest
MISSED_AGAIN = 10 * 60
FEED_MOST = 100             # Natro always feeds a hundred
ALL_BUGS = ("ladybug", "rhino beetle")      # for "Defeat ... Mobs" (Natro)


def switched_on(game: "Game") -> list[str]:
    """The givers to do quests for, whose come first first."""
    q = game.cfg.quests
    return sorted((g for g in GIVERS if getattr(q, g)),
                  key=lambda g: -q.priority.get(g.replace("_", " "), 0))


def in_order(game: "Game", quests: dict[str, Quest] | None) -> list[Quest]:
    """As we do them: by giver, and an event's after all the usual ones."""
    givers = switched_on(game)
    return sorted((q for q in (quests or {}).values() if q.giver in givers),
                  key=lambda q: (q.extra, givers.index(q.giver)))


# ------------------------------------------------------------ reading the log
class LogReader:
    """Reads the quest log. Reading words takes seconds, but titles don't change,
    so each is read once."""

    def __init__(self) -> None:
        self._titles: list[tuple[np.ndarray, str]] = []

    def read(self, game: "Game", givers: list[str]) -> dict[str, Quest] | None:
        """Our quests, or None if the log couldn't be read: by giver the one they
        always have, and any others by "giver: name"."""
        if not menus.open_menu(game, "questlog"):
            return None
        try:
            return self._leaf_through(game, set(givers))
        finally:
            menus.close_menus(game)

    def _leaf_through(self, game: "Game", givers: set[str]) -> dict[str, Quest] | None:
        quests: dict[tuple[str, str], Quest] = {}
        read_any, before = None, None
        step = max(1, (game.screen.rect.height - questlog.TOP - questlog.UNDER
                       - TALLEST) // CLICK_MOST)
        frame = self._scroll(game, 50)
        if not questlog.shows(frame):
            log.warning("The quest log is open, but doesn't look as it should.")
            game._save_debug_frame(frame, "quest_log")
            return None
        for _ in range(SCREENS):
            shown = questlog.entries(frame)
            texts = self._read_titles(game, frame, shown)
            # At the end the log stays where it is. (Pictures of it are never the
            # same twice: finished bars change colour, and the gaps are see-through.)
            place = [(e.top, len(e.bars), text) for e, text in zip(shown, texts)]
            end = place == before
            for i, (entry, text) in enumerate(zip(shown, texts)):
                read_any = read_any or bool(text)
                title = questdata.read_title(text)
                if title is None or title[0] not in givers or title in quests:
                    continue
                quest = self._quest(game, frame, entry, *title, whole=end or i + 1 < len(shown))
                if quest:
                    quest.extra = questdata.of_an_event(text)
                    quests[title] = quest
                elif i + 1 < len(shown) or end:
                    # Live, Dec 25: an update changed the log. Don't take it for no quest.
                    log.warning("No bars under '%s' in the quest log.", title[1])
                    game._save_debug_frame(frame, "quest_log")
                    return None
            if end:
                break
            before = place
            frame = self._scroll(game, -step)
        if not read_any:
            log.warning("Couldn't read any quest in the log.")
            return None
        return self._by_giver(quests.values())

    @staticmethod
    def _by_giver(found) -> dict[str, Quest]:
        """If a giver has more than one, the usual one is the one we know by name."""
        usual, extras = {}, {}
        for quest in sorted(found, key=lambda q: questdata.from_name(q.giver, q.name) is None):
            quest.extra = quest.extra or quest.giver in usual
            if quest.extra:
                extras[f"{quest.giver}: {quest.name}"] = quest
            else:
                usual[quest.giver] = quest
        return usual | extras

    @staticmethod
    def _scroll(game: "Game", clicks: int) -> np.ndarray:
        r = game.screen.rect
        game.inp.move_mouse(r.left + SCROLL_AT[0], r.top + SCROLL_AT[1])
        game.control.sleep(0.05)
        for _ in range(abs(clicks)):
            game.inp.scroll(1 if clicks > 0 else -1)
            game.control.sleep(0.05)
        game.park_mouse()
        game.control.sleep(0.5)
        return game.grab()

    def _known(self, crop: np.ndarray) -> str | None:
        return next((text for seen, text in self._titles if seen.shape == crop.shape
                     and np.abs(seen.astype(np.int16) - crop).max() <= 10), None)

    def _read_titles(self, game: "Game", frame: np.ndarray, shown) -> list[str]:
        crops = [questlog.words(frame, entry) for entry in shown]
        new = [crop for crop in crops if self._known(crop) is None]
        for crop, text in zip(new, self._read_together(game, new)):
            if text:
                self._titles.append((crop.copy(), text))
        del self._titles[:-80]
        return [self._known(crop) or "" for crop in crops]

    @staticmethod
    def _read_together(game: "Game", crops: list[np.ndarray]) -> list[str]:
        """The words of each. One read costs as much for all as for one, so they
        go in one picture; one by one if that doesn't give a line for each."""
        if len(crops) > 1:
            wide = max(crop.shape[1] for crop in crops)
            gap = np.full((14, wide, 3), questlog.TITLE, np.uint8)
            stack = [gap]
            for crop in crops:
                line = np.full((crop.shape[0], wide, 3), questlog.TITLE, np.uint8)
                line[:, :crop.shape[1]] = crop[..., :3]
                stack += [line, gap]
            lines = [x.strip() for x in game.read_text(np.vstack(stack)).splitlines() if x.strip()]
            if len(lines) == len(crops):
                return lines
        return [" ".join(game.read_text(crop).split()) for crop in crops]

    @staticmethod
    def _quest(game: "Game", frame: np.ndarray, entry: questlog.Entry, giver: str, name: str,
               whole: bool) -> Quest | None:
        """The quest, or None if it isn't all in view yet, or shows no bars."""
        asks = questdata.from_name(giver, name)
        if asks is None or len(asks) != len(entry.bars):
            if not whole or not entry.bars:
                return None
            log.info("Reading what '%s' asks.", name)
            asks = [Objective("unknown") if bar.done else questdata.from_words(
                game.read_text(questlog.words(frame, bar))) for bar in entry.bars]
        for ask, bar in zip(asks, entry.bars):
            ask.done = bar.done
            if ask.do == "feed" and not bar.done:
                ask.count = questdata.amount(game.read_text(questlog.words(frame, bar)), FEED_MOST)
            if ask.do == "kill" and not bar.done:
                ask.so_far = questdata.so_far(game.read_text(questlog.words(frame, bar)))
        return Quest(giver, name, asks)


# ---------------------------------------------------------- what to do for them
def timers_wanted(game: "Game", quests: list[Quest]) -> set[str]:
    """The timers (see State) of the stops and bugs these quests need."""
    want = set()
    for quest in quests:
        for ask in quest.left("kill"):
            want |= {f"mob:{mob}" for mob in (ALL_BUGS if ask.what == "all" else [ask.what])}
        want |= {f"booster:{ask.what} field booster" for ask in quest.left("boost")}
        if quest.left("ants") and game.cfg.quests.use_ant_passes:
            want.add("quest ants")
        if game.cfg.quests.feed_bees:
            want |= {f"feed:{ask.what}" for ask in quest.left("feed")}
    return want


def field_wanted(game: "Game", quests: list[Quest]) -> str | None:
    """Where the first quest that needs pollen wants it: a field if it names one,
    since that pollen has a colour too, or a field of its colour. Petals come after
    all of that: blooms are few, so a quest for them would hold up the others."""
    bees = game.cfg.character.hive_bees
    own = [s.name for s in game.cfg.gather.fields]
    for quest, do in [(q, "collect") for q in quests] + [(q, "petals") for q in quests]:
        asked = [ask.what for ask in quest.left(do)]
        fields = [what for what in asked if what in constants.FIELDS]
        for colour in (what for what in asked if what in questdata.COLOURS):
            mine = [f for f in own if constants.FIELDS.get(f, {}).get("color") == colour]
            fields.append(mine[0] if mine else questdata.colour_field(colour, bees))
        for name in fields:
            if constants.FIELDS[name]["zone"] <= bees and reachable(game, f"hive_to_{name}"):
                return name
    return None


class QuestLogTask(Task):
    """Reads the log every few minutes, and after anything done for a quest."""

    name = "read quests"
    priority = 34
    KEY = "quest log"

    def __init__(self) -> None:
        self.reader = LogReader()
        self.read = False       # since we started

    def enabled(self, game: "Game") -> bool:
        on = game.cfg.quests.do_quests and bool(switched_on(game))
        if not on:
            game.quests, game.quest_field, game.quest_timers = None, None, set()
        return on

    def due(self, game: "Game") -> bool:
        read = game.state.last(self.KEY)
        return (not self.read or game.state.ready(self.KEY, game.cfg.quests.read_minutes * 60)
                or any(game.state.last(timer) > read for timer in game.quest_timers)
                or any(game.state.last(f"quest:{g}") > read for g in switched_on(game)))

    def run(self, game: "Game") -> None:
        game.status("Reading the quest log")
        givers, before = switched_on(game), game.quests or {}
        last_read = game.state.last(self.KEY)
        game.quests = self.reader.read(game, givers)
        game.state.mark(self.KEY)
        self.read = True
        if game.quests is None:
            log.warning("Visiting the quest givers every %d min instead.",
                        game.cfg.quests.visit_minutes)
        have = in_order(game, game.quests)
        for quest in have:
            log.info("%s: %s. Still to do: %s.", quest.giver.replace("_", " ").title(),
                     quest.name, ", ".join(str(o) for o in quest.objectives if not o.done)
                     or "nothing, hand it in")
            old = None if quest.extra else before.get(quest.giver)
            if old and old.finished and not quest.finished \
                    and game.state.last(f"quest:{quest.giver}") > last_read:
                game.stats.add("quests finished")
        game.quest_timers = timers_wanted(game, have)
        field = field_wanted(game, have)
        if field != game.quest_field:
            log.info("Quests need pollen from %s: gathering there.", field) if field \
                else log.info("No quest needs a certain field now; back to your own.")
        game.quest_field = field


class QuestTask(Task):
    """Goes to a quest giver, hands in a finished quest and takes the next one."""

    priority = 35

    def __init__(self, giver: str):
        self.giver = giver
        self.name = f"quest: {giver.replace('_', ' ')}"
        self.visited = False        # and no new quest since

    @property
    def route(self) -> str:
        return f"quest_{self.giver}"

    @property
    def key(self) -> str:
        return f"quest:{self.giver}"

    def enabled(self, game: "Game") -> bool:
        return bool(getattr(game.cfg.quests, self.giver, False)) and \
            reachable(game, self.route)

    def due(self, game: "Game") -> bool:
        if game.quests is None:
            return game.state.ready(self.key, game.cfg.quests.visit_minutes * 60)
        quest = game.quests.get(self.giver)
        extra = any(q.extra and q.giver == self.giver and q.finished for q in game.quests.values())
        if quest and not quest.finished and not extra:
            self.visited = False
            return False
        wait = questdata.NEXT_QUEST.get(self.giver, 0)
        if self.visited:
            wait = max(wait, NOTHING_NEW)
        return game.state.ready(self.key, wait)

    def run(self, game: "Game") -> None:
        who = self.giver.replace("_", " ")
        self.visited = True
        found = arrive(game, self.route, who)
        game.state.mark(self.key)
        if found == "missed":
            if game.quests is not None:
                wait = max(NOTHING_NEW, questdata.NEXT_QUEST.get(self.giver, 0))
                game.state.mark(self.key, game.state.clock() - wait + MISSED_AGAIN)
            return
        talks = 0
        # Twice, as Natro does: to hand in a finished quest, and for the next one.
        for _ in range(2):
            if not wait_for_prompt(game):
                break
            game.status(f"Talking to {who}")
            with priority.above_normal():
                press_e(game, 2.0)
                clicks = menus.talk(game)
            if clicks:
                talks += 1
                log.info("Talked to %s: %d clicks.", who, clicks)
            else:
                log.warning("Pressed E at %s, but no conversation started.", who)
        game.stats.add(f"quest visits {self.giver}" + ("" if talks else " (failed)"))
        menus.close_windows(game)
        game.reset_character()


class FeedTask(Task):
    """Feeds the bees the fruit a quest asks for, out of our own bag."""

    priority = 36
    AGAIN = 2 * 60 * 60         # there was none, or it didn't work

    def __init__(self, fruit: str):
        self.fruit = fruit
        self.name = f"feed {fruit}"

    @property
    def key(self) -> str:
        return f"feed:{self.fruit}"

    def enabled(self, game: "Game") -> bool:
        return self.key in game.quest_timers

    def due(self, game: "Game") -> bool:
        return game.state.ready(self.key, self.AGAIN)

    def run(self, game: "Game") -> None:
        counts = [ask.count for quest in (game.quests or {}).values()
                  for ask in quest.left("feed") if ask.what == self.fruit]
        many = sum(count or FEED_MOST for count in counts)
        game.reset_character()          # in front of our hive
        game.status(f"Feeding the bees {many} {self.fruit}")
        fed = many > 0 and menus.feed(game, self.fruit.capitalize(), many)
        menus.close_windows(game)
        game.state.mark(self.key)
        game.stats.add(self.name + ("" if fed else " (failed)"))
