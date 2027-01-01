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
import re
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np

from .. import constants, materials, menus, questdata
from ..core import pinned, priority, questlog
from ..questdata import GIVERS, OTHERS, Objective, Quest, switched_off
from .base import Task
from .stops import arrive, press_e, reachable, wait_for_prompt

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)

SCROLL_AT = (30, 221)       # where Natro puts the mouse to scroll the log
SCROLL_ALSO_AT = (200, 300)
SCREENS = 60                # more than any log has
READ_ALL = 30 * 60          # s between two times that we read all of the log, if less will do
STUCK = 3                   # tries to scroll on before we call it the end of the log
TALLEST = 350               # rows of the longest quest: a title and six bars
CLICK_MOST = 150            # rows the log moves per click of the wheel, at most (Natro; 100 live)
NOTHING_NEW = 30 * 60       # s until we ask a giver again who had no new quest
MISSED_AGAIN, MISSED_OFTEN = 3 * 60, 10 * 60     # s until we try one again we couldn't talk to
MISSED = (0, MISSED_AGAIN, MISSED_AGAIN)        # ... after the first visits in a row, then "often"
NO_NEXT = (0, MISSED_AGAIN, MISSED_AGAIN)       # s until we go back for the quest after one handed in
TALKS, TALKS_MOST = 2, 4    # with a giver on a visit: as Natro does, and until the next quest is ours
FEED_MOST = 100             # at a time; Natro always feeds a hundred
ALL_BUGS = ("ladybug", "rhino beetle")      # for "Defeat ... Mobs" (Natro)
GUMDROP, GUMDROP_EVERY = "quest gumdrop", 5     # its timer, and s between two
GATHERED = "quest gather"   # the timer of the last trip to a field that added to a quest


def switched_on(game: "Game") -> list[str]:
    """The givers to do quests for, whose come first first."""
    q = game.cfg.quests
    return sorted((g for g in GIVERS if getattr(q, g)),
                  key=lambda g: -q.priority.get(g.replace("_", " "), 0))


def followed(game: "Game") -> list[str]:
    """Whose quests we do: with one-time quests on, also those we can't go to."""
    return switched_on(game) + [OTHERS] * game.cfg.quests.one_time


def in_order(game: "Game", quests: dict[str, Quest] | None) -> list[Quest]:
    """As we do them: by giver, and an event's after all the usual ones."""
    givers = followed(game)
    return sorted((q for q in (quests or {}).values() if q.giver in givers),
                  key=lambda q: (q.extra, givers.index(q.giver)))


def _same(quest: Quest, title: tuple[str, str] | None) -> bool:
    """Whether this title is the quest's. The Brown Bear makes his up, so a letter read wrong
    can't be mended by a list; but he has only one at a time."""
    return title is not None and quest.giver == title[0] and (
        quest.name == title[1] or quest.giver == "brown_bear" and not quest.extra)


def got(giver: str) -> str:
    """The timer of when we got a giver's quest: his next one comes an hour after that, if
    he's one of questdata.NEXT_QUEST."""
    return f"got:{giver}"


def hour_is_up(game: "Game", giver: str, quest: Quest | None) -> bool:
    """Whether the giver would have a new quest for us. The Black Bear's hour is only for
    his quests that come back."""
    return bool(quest and quest.one_time) \
        or game.state.ready(got(giver), questdata.NEXT_QUEST.get(giver, 0))


def takes_it_now(game: "Game", quest: Quest) -> bool:
    """Whether it's done, and going to its giver now is of use. The Black and the Brown Bear's
    can be done for most of an hour before that: until then nothing makes way for them."""
    return quest.finished and quest.giver != OTHERS \
        and (quest.extra or hour_is_up(game, quest.giver, quest)) \
        and game.state.clock() >= game.quest_later.get(quest.giver, 0.0)


# ------------------------------------------------------------ reading the log
LOOKS = 3           # at the pinned box until the log is opened instead
LOOK_MOST = 20.0    # s to look for a quest in the log from the field (live, Dec 26: 88)
LOG_AGAIN, LOG_SELDOM = 120.0, 600.0        # s until the log is opened again for a pinned quest
FULL, NEARLY = 0.995, 0.99      # of a pinned bar: a part that is done leaves the box
FULL_AGAIN = 60.0   # s until a full one is read again that wasn't done by its words


class LogReader:
    """Reads the quest log. Reading words takes seconds, but titles don't change,
    so each is read once."""

    def __init__(self) -> None:
        self._titles: list[tuple[np.ndarray, str]] = []
        # What a bar asks where only its words say, and of how many bugs:
        # by (giver, quest, which bar). That doesn't change either.
        self._asks: dict[tuple[str, str, int], Objective] = {}
        self._bugs: dict[tuple[str, str, int], int] = {}
        self._at = SCROLL_AT
        # Of pinned quests: those that once showed a bar for each part, so that what
        # doesn't show is done; and which parts the bars were at the last reading.
        self._whole: set[tuple[str, str]] = set()
        self._bars: dict[tuple[str, str], tuple[list[int], int, list[int]]] = {}
        # What showed at the last look where some parts were missing; and whose quests
        # were ever pinned, and what was wrong with the box at the last look.
        self._partly: dict[tuple[str, str], list[int]] = {}
        self._pinned: set[str] = set()
        # What quests really ask, where their bars said something else than our list, or
        # where only those say it; and what didn't fit at the last look.
        self._told: dict[tuple[str, str], list[Objective]] = {}
        self._odd: dict[tuple[str, str], list[tuple]] = {}
        # Quests whose last bar is full, but that aren't done by its words, and when those
        # were read; and givers we thought had none, but the box shows one.
        self._full: dict[tuple[str, str], float] = {}
        self.came: set[str] = set()
        # Whom we just talked to, and the quest of theirs that wasn't done yet, if any.
        self.talked: dict[str, str] = {}
        # When we last saw how many bugs they had, and how many: by (giver, quest, bug).
        self.tally: tuple[float, dict[tuple[str, str, str], int]] = (0.0, {})
        self.doubt, self._looked = "", False
        self._wont_pin = 0
        # When the log may be opened again for a pinned quest, and how long after that.
        self._log_from, self._log_gap = float("-inf"), LOG_AGAIN

    def forget(self, giver: str) -> None:
        """Their next quest may have the same name and ask something else."""
        for known in (self._asks, self._bugs, self._told, self._odd):
            for key in [key for key in known if key[0] == giver]:
                del known[key]
        self._full = {title: at for title, at in self._full.items() if title[0] != giver}
        self._whole = {title for title in self._whole if title[0] != giver}
        self._bars = {title: bars for title, bars in self._bars.items() if title[0] != giver}
        self._partly = {title: seen for title, seen in self._partly.items() if title[0] != giver}

    # -------------------------------------------------- pinned to the window's edge
    def pinned(self, game: "Game", givers: list[str], without: list[str] = ()) -> dict[str, Quest] | None:
        """The usual quests of these givers, without opening the log. None unless all of
        them are pinned and there's no doubt about what they ask. ``without``: givers who
        had none; theirs come along if the box shows one after all."""
        found: dict[str, Quest] = {}
        self.came = set()

        def once(pins: list[pinned.Pin], frame: np.ndarray) -> bool:
            for nth, pin in enumerate(pins):
                title, words = self._read_pin(game, frame, pin)
                if title is None or title[0] in found or title[0] not in [*givers, *without]:
                    continue
                self._pinned.add(title[0])
                if title[0] in without:
                    self.came.add(title[0])
                asks = self._asked(*title) or [questdata.from_words(text) for text in words]
                quest = Quest(*title, asks)
                if self._by_pin(game, quest, pins, nth, words):
                    found[quest.giver] = quest
            return found.keys() >= {*givers, *self.came}

        return found if self._look_again(game, givers, once) else None

    def _asked(self, giver: str, name: str) -> list[Objective] | None:
        """What a quest asks: by its own words, if they said so before, or by its name."""
        told = self._told.get((giver, name))
        return [replace(ask) for ask in told] if told else questdata.from_name(giver, name)

    def _look_again(self, game: "Game", givers: list[str], once) -> bool:
        """Look at the pinned box, and again if it left a doubt: what's behind it
        moves. Only if one of them was ever pinned, or at the first time."""
        first, self._looked = not self._looked, True
        for attempt in range(LOOKS):
            if attempt:
                game.control.sleep(0.6)
            self.doubt = "it isn't pinned"
            if once(pinned.find(frame := game.grab()), frame):
                return True
            if not first and not self._pinned & set(givers):
                break
        if self._pinned & set(givers):
            game._save_debug_frame(frame, "pinned_quest")
        return False

    def was_pinned(self, giver: str) -> bool:
        """Whether the box ever showed this giver's quests. The game then pins all their
        next ones too (andrew, Dec 26)."""
        return giver in self._pinned

    def knows(self, quest: Quest) -> bool:
        """Whether we know which part each bar of its pinned box is."""
        return (quest.giver, quest.name) in self._bars

    def glance(self, game: "Game", quests: list[Quest]) -> bool | None:
        """Bring these quests up to date by how full their pinned bars are. Takes no
        reading, so it can be done while walking. False if a bar came, went or is full, or
        something bright is right behind them; None if we don't know the box of the first
        yet."""
        title = quests[0].giver, quests[0].name
        if title not in self._bars:
            return None
        counts, nth, order = self._bars[title]
        # As many bars as before may be others: live, Dec 31, only the first of a new quest's
        # two had been seen, and when that part was done the other one passed for it.
        if any(i not in order for i, ask in enumerate(quests[0].objectives) if not ask.done):
            return False
        pins = pinned.find(game.grab())
        if [len(pin.bars) for pin in pins] != counts or pins[nth].more:
            return False
        if len(order) == 1 and pins[nth].bars[0].part >= FULL:
            return False            # nearly done, or with all of it: its words tell
        self._fill(quests[0], order, pins[nth].bars)
        for quest in quests[1:]:
            title = quest.giver, quest.name
            counts, nth, order = self._bars.get(title, ([], 0, []))
            if quest.finished or [len(pin.bars) for pin in pins] != counts:
                continue
            # The last bar stays when a quest is done, so no bar is gone: with two quests in
            # one field nobody would notice until the first is done too.
            if len(order) == 1 and pins[nth].bars[0].part >= FULL:
                if game.control.now() - self._full.get(title, float("-inf")) >= FULL_AGAIN:
                    return False
                continue
            self._fill(quest, order, pins[nth].bars)
        return True

    def _fill(self, quest: Quest, order: list[int], bars: list[pinned.Bar]) -> None:
        title = quest.giver, quest.name
        for i, bar in zip(order, bars):
            ask = quest.objectives[i]
            ask.part = min(bar.part, NEARLY)        # a part that's done isn't there
            if ask.do in ("kill", "petals") and self._bugs.get((*title, i)):
                ask.so_far = f"{round(bar.part * self._bugs[*title, i])}/{self._bugs[*title, i]}"

    def recount(self, game: "Game", quests: list[Quest]) -> bool:
        """How far the pinned quests are right now, where the box shows it. Whether it
        shows the first of them."""
        return self._look_at_pins(game, quests)

    def _look_at_pins(self, game: "Game", quests: list[Quest]) -> bool:
        def once(pins: list[pinned.Pin], frame: np.ndarray) -> bool:
            found = False
            for nth, pin in enumerate(pins):
                title, words = self._read_pin(game, frame, pin)
                for quest in quests:
                    if _same(quest, title):
                        self._pinned.add(quest.giver)
                        if self._by_pin(game, quest, pins, nth, words):
                            found = found or quest is quests[0]
            return found

        return bool(quests) and self._look_again(game, [quests[0].giver], once)

    def _read_pin(self, game: "Game", frame: np.ndarray, pin: pinned.Pin):
        """((giver, name) or None, the words of its bars)."""
        def lines(image: np.ndarray) -> list[str]:
            return [" ".join(line.split()) for line in game.read_text(image).splitlines()
                    if line.strip()]
        first, *rest = lines(pinned.words(frame, pin)) or [""]
        if len(rest) != sum(bar.lines for bar in pin.bars):
            first, *rest = (" ".join(lines(piece)) for piece in pinned.pieces(frame, pin))
            words = rest
        else:
            following = iter(rest)
            words = [" ".join(next(following) for _ in range(bar.lines)) for bar in pin.bars]
        if questdata.of_an_event(first):
            return None, []
        title = questdata.read_title(first)
        if title is None:
            self.doubt = f"its title reads '{first}'"
        return title, words

    def _by_pin(self, game: "Game", quest: Quest, pins: list[pinned.Pin], nth: int,
                words: list[str]) -> bool:
        """Set how far the quest is, or False if the box leaves a doubt: a part that
        isn't there is done, if the box has shown them all before, or shows the same
        ones at a second look."""
        title, asks = (quest.giver, quest.name), quest.objectives
        if len(words) == 1 and questdata.says_complete(words[0]):
            for ask in asks:
                ask.done, ask.part, ask.count = True, 1.0, None
            self._bars.pop(title, None)
            return True
        # A full bar takes the place of the last part when all is done (andrew, Dec 26:
        # "the pinned quest says its done but it isnt stopping"). If its words weren't
        # understood, the log tells.
        if len(words) == 1 and pins[nth].bars[0].part >= FULL:
            self._full[title] = game.control.now()
        self.doubt = f"it says '{' / '.join(words)}'" + (" and more" if pins[nth].more else "")
        if pins[nth].more:
            return False
        going = [questdata.still_going(text, bar.part) for text, bar in zip(words, pins[nth].bars)]
        if going == [None] and pins[nth].bars[0].part >= FULL:
            return False
        parts = [bar.part if part is None else part for part, bar in zip(going, pins[nth].bars)]
        order: list[int | None] = []
        odd: list[int] = []         # bars that ask something we didn't know of
        for text in words:
            said = questdata.from_words(text)
            same = [i for i, ask in enumerate(asks) if i not in order
                    and (ask.do, ask.what) == (said.do, said.what)]
            if said.do == "petals" and said.what in questdata.COLOURS:
                # "Catch 380 Blue Bloom Petals" in any field: we know the first by one.
                same = [0] if asks and asks[0].do == "petals" and 0 not in order else []
            if said.do != "unknown" and not same:
                odd.append(len(order))
            order.append(same[0] if said.do != "unknown" and same else None)
        if odd and not self._words_win(quest, words, order, odd):
            return False
        # "Collect 740 Blue Boost Tokens" says nothing to us, but its quest's name did.
        left = [i for i, ask in enumerate(asks) if i not in order and not ask.done]
        if None in order:
            if len(left) != order.count(None):      # then maybe those it said nothing of before
                left = [i for i in left if asks[i].do == "unknown"]
            if len(left) != order.count(None):
                return False
            order = [left.pop(0) if i is None else i for i in order]
        if len(order) == len(asks):
            self._whole.add(title)
        # Of a quest we just got nothing is done: a part that isn't there wasn't seen.
        new = self.talked.get(quest.giver, quest.name) != quest.name
        if not new and title not in self._whole and any(
                not ask.done for i, ask in enumerate(asks) if i not in order) \
                and self._partly.get(title) != order:
            self._partly[title] = order
            return False
        counts = {i: questdata.amount(text, bar.part) for i, text, bar
                  in zip(order, words, pins[nth].bars) if asks[i].do == "feed"}
        if None in counts.values():
            return False
        for i, ask in enumerate(asks):
            ask.done = i not in order and not new
            ask.count = counts.get(i)
        for i, text, part in zip(order, words, parts):
            asks[i].part = min(part, NEARLY)
            said = questdata.from_words(text)
            if said.do != "unknown" and said.what == asks[i].what:
                asks[i].tokens = said.tokens        # the name alone may be a guess
            # Of petals too: Bucko's 380 were 630 two days later (live, Dec 28), so percentages
            # of two quests don't compare.
            if asks[i].do in ("kill", "petals") and (so_far := questdata.so_far(text)):
                asks[i].so_far = so_far
                self._bugs[*title, i] = int(so_far.split("/")[1])
        self._bars[title] = [len(pin.bars) for pin in pins], nth, order
        if title in self._told or questdata.from_name(*title) is None:
            # The next time some of it is done, and the box doesn't show that any more.
            self._told[title] = [replace(ask, done=False, part=0.0, count=None, so_far="") for ask in asks]
        return True

    def _words_win(self, quest: Quest, words: list[str], order: list[int | None],
                   odd: list[int]) -> bool:
        """Have the quest ask what its bars say where we had it otherwise, and note in
        ``order`` which part each of those is. Only if they say so at two looks in a row.

        Our list is Natro's, and the game has moved on: Bucko Bee's petals were of another
        field (live, Dec 26), Riley Bee's Rampage may want tokens instead of bugs. Then the
        box never did, and the log only says how far the wrong thing is. Of quests we only
        know by their words, a part that was hidden at first shows later."""
        title, asks = (quest.giver, quest.name), quest.objectives
        said = [questdata.from_words(text) for text in words]
        now = [(ask.do, ask.what, ask.tokens) for ask in said]
        if self._odd.get(title) != now:
            self._odd[title] = now
            return False
        sure = [ask for ask in now if ask[0] not in ("unknown", "ants")]
        if len(set(sure)) < len(sure):
            return False                        # nobody asks the same twice: words read wrong
        if any(said[nth].do == "collect" and said[nth].what in (*questdata.COLOURS, "any")
               and re.search(r"(?i)pollen\W*[a-z]{2}", words[nth]) for nth in odd):
            return False                        # there's more to it, like a field
        others = [i for i in range(len(asks)) if i not in order]
        if len(words) == len(asks) and questdata.from_name(*title):
            # All of them show, in the order of our list.
            for nth, i in zip([n for n, known in enumerate(order) if known is None], others):
                if nth in odd:
                    order[nth] = i
                    vars(asks[i]).update(vars(said[nth]))
        elif quest.name in questdata.QUESTS.get(quest.giver, {}):
            return False                        # which one is it?
        else:
            for nth in odd:
                order[nth] = len(asks)
                asks.append(said[nth])
        log.info("'%s' asks: %s.", quest.name, ", ".join(str(ask) for ask in asks))
        self._told[title] = [replace(ask) for ask in asks]
        return True

    def _pin(self, game: "Game", frame: np.ndarray, entry: questlog.Entry, name: str) -> None:
        """Have the game show this quest at the edge of the window from now on (andrew,
        Dec 26). Its button in the log is only clicked if it surely isn't pinned."""
        at = questlog.unpinned(frame, entry)
        if at is None or self._wont_pin >= 3:
            return
        menus.click(game, *at)
        game.park_mouse()
        game.control.sleep(0.3)
        if questlog.unpinned(game.grab(), entry):
            self._wont_pin += 1
            log.info("Couldn't pin '%s'.", name)
        else:
            self._wont_pin = 0
            log.info("Pinned '%s'.", name)

    # -------------------------------------------------- the log itself
    def read(self, game: "Game", givers: list[str]) -> dict[str, Quest] | None:
        """Our quests, or None if the log couldn't be read: by giver the one they
        always have, and any others by "giver: name"."""
        log.info("Opening the quest log to read all of it.")
        if not menus.open_menu(game, "questlog"):
            return None
        try:
            return self._leaf_through(game, set(givers))
        finally:
            menus.close_menus(game)

    def find(self, game: "Game", givers: list[str]) -> dict[str, Quest] | None:
        """The usual quests of these givers, from where the log opens, which is where it
        was left. None if one isn't there; then read all of it."""
        found: dict[str, Quest] = {}
        log.info("Opening the quest log, since the pinned box won't do: %s.", self.doubt)
        if not menus.open_menu(game, "questlog"):
            return None
        try:
            frame = game.grab()
            if not questlog.shows(frame):
                return None
            for way in (-1, 1):
                for _ in range(SCREENS):
                    shown = questlog.entries(frame)
                    for i, (entry, text) in enumerate(
                            zip(shown, self._read_titles(game, frame, shown))):
                        title = questdata.read_title(text)
                        if title is None or title[0] not in givers or title[0] in found \
                                or questdata.of_an_event(text):
                            continue
                        quest = self._quest(game, frame, entry, *title, whole=i + 1 < len(shown))
                        if quest:
                            found[quest.giver] = quest
                            self._pin(game, frame, entry, quest.name)
                    if len(found) == len(givers):
                        return found
                    before, frame = frame, self._scroll(game, way * self._step(game))
                    if questlog.same_place(before, frame):
                        break
            return None
        finally:
            menus.close_menus(game)

    def look(self, game: "Game", quests: list[Quest]) -> bool:
        """Bring what these quests still ask up to date, from the pinned box if it's
        there. Else in the log, much quicker than reading it all: it opens where it was
        left, so the first of them mostly shows at once. False if that one wasn't found;
        the others are brought along if they show."""
        if self._look_at_pins(game, quests):
            self._log_gap = LOG_AGAIN
            return True
        if not self.may_open(game, quests):
            log.debug("The pinned box won't do: %s. The log stays shut.", self.doubt)
            return False
        if quests[0].giver in self._pinned:
            self._log_from = game.control.now() + self._log_gap
            self._log_gap = min(2 * self._log_gap, LOG_SELDOM)
        log.info("Opening the quest log, since the pinned box won't do: %s.", self.doubt)
        if not menus.open_menu(game, "questlog"):
            return False
        try:
            frame = game.grab()
            if not questlog.shows(frame):
                return False
            until = game.control.now() + LOOK_MOST
            for way in (1, -1):         # up first, since reading it leaves it at its end
                for _ in range(SCREENS):
                    if self._update(game, frame, quests):
                        return True
                    if game.control.now() >= until:
                        log.warning("Leaving the quest log: the quest doesn't show in it.")
                        game._save_debug_frame(frame, "quest_log")
                        return False
                    before, frame = frame, self._scroll(game, way * self._step(game))
                    if questlog.same_place(before, frame):
                        break
            return False
        finally:
            menus.close_menus(game)

    def may_open(self, game: "Game", quests: list[Quest]) -> bool:
        """Whether it's time to open the log for a quest whose pinned box won't do.
        Live, Dec 26, a box that couldn't be read had it opened every ten seconds, for as
        long as we stood in the field (andrew: "it's like spamming the button")."""
        return quests[0].giver not in self._pinned or game.control.now() >= self._log_from

    def _update(self, game: "Game", frame: np.ndarray, quests: list[Quest]) -> bool:
        shown = questlog.entries(frame)
        found = False
        for nth, (entry, text) in enumerate(zip(shown, self._read_titles(game, frame, shown))):
            title = questdata.read_title(text, others=True)
            for quest in quests:
                if not _same(quest, title) or not quest.extra and questdata.of_an_event(text):
                    continue
                if len(entry.bars) != len(quest.objectives):
                    # The box didn't show all of it, and only its words tell what it asks.
                    whole = self._quest(game, frame, entry, *title, whole=nth + 1 < len(shown))
                    if whole is None or questdata.from_name(*title):
                        continue
                    quest.objectives[:] = whole.objectives
                for i, (ask, bar) in enumerate(zip(quest.objectives, entry.bars)):
                    if not (ask.done and bar.done):
                        ask.done, ask.part = self._how_far(game, frame, bar)
                    if ask.do == "kill" and not bar.done:
                        ask.so_far = self._so_far(game, frame, bar, (*title, i))
                found = found or quest is quests[0]
                if not quest.extra:
                    self._pin(game, frame, entry, quest.name)
        return found

    @staticmethod
    def _step(game: "Game") -> int:
        """Clicks of the wheel that leave the longest quest in view."""
        return max(1, (game.screen.rect.height - questlog.TOP - questlog.UNDER
                       - TALLEST) // CLICK_MOST)

    def _leaf_through(self, game: "Game", givers: set[str]) -> dict[str, Quest] | None:
        quests: dict[tuple[str, str], Quest] = {}
        cut: dict[tuple[str, str], tuple] = {}      # seen, but never with all of its bars
        titles: dict[str, None] = {}        # in their order
        step = self._step(game)
        frame = self._to_top(game)
        if not questlog.shows(frame):
            log.warning("The quest log is open, but doesn't look as it should.")
            game._save_debug_frame(frame, "quest_log")
            return None
        for _ in range(SCREENS):
            following = self._scroll_on(game, frame, step)
            shown = questlog.entries(frame)
            texts = self._read_titles(game, frame, shown)
            titles.update(dict.fromkeys(filter(None, texts)))
            for i, (entry, text) in enumerate(zip(shown, texts)):
                title = questdata.read_title(text, others=True)
                if title is None or title[0] not in givers or title in quests:
                    continue
                whole = following is None or i + 1 < len(shown)
                quest = self._quest(game, frame, entry, *title, whole=whole)
                if quest:
                    quest.extra = title[0] == OTHERS or questdata.of_an_event(text)
                    quests[title] = quest
                elif title not in cut or len(entry.bars) > len(cut[title][1].bars):
                    cut[title] = frame, entry, text
            if following is None:
                break
            frame = following
        else:
            log.warning("Didn't get to the end of the quest log.")
        if not titles:
            log.warning("Couldn't read any quest in the log.")
            game._save_debug_frame(frame, "quest_log")
            return None
        cut = {title: seen for title, seen in cut.items() if title not in quests}
        for title, (picture, entry, text) in cut.items():
            # We have it, so its giver needs no visit, but we can't tell all it asks.
            log.warning("Couldn't see all of '%s' in the quest log.", title[1])
            game._save_debug_frame(picture, "quest_log")
            quest = self._quest(game, picture, entry, *title, whole=True) or Quest(*title, [])
            quest.extra = title[0] == OTHERS or questdata.of_an_event(text)
            quest.objectives.append(Objective("unknown"))
            quests[title] = quest
        if cut and not any(seen[1].bars for seen in cut.values()) and len(cut) == len(quests):
            # Live, Dec 25: an update changed the log. Don't take it for no quest.
            return None
        # andrew's log of Dec 26 said nothing at all when Bucko Bee's quest was missed.
        log.info("Quests in the log: %s.", "; ".join(titles))
        return self._by_giver(quests.values())

    def _scroll_on(self, game: "Game", frame: np.ndarray, step: int) -> np.ndarray | None:
        """The log further down, or None at its end. A slow game can take a moment to
        scroll, or miss it altogether, so it's only the end if it stays where it is
        after a few tries, from another place and with more patience. Those go by one
        click: the first may still come through, and nothing must be skipped."""
        for nth in range(STUCK):
            now = self._scroll(game, -1 if nth else -step, settle=0.5 * (nth + 1))
            if not questlog.same_place(frame, now):
                return now
            self._elsewhere()
        return None

    def _to_top(self, game: "Game") -> np.ndarray:
        frame = self._scroll(game, 50)
        self._elsewhere()
        now = self._scroll(game, 5)
        if questlog.same_place(frame, now):
            self._elsewhere()           # it was at the top, so the first place does
            return now
        return self._scroll(game, 50)

    def _elsewhere(self) -> None:
        self._at = SCROLL_ALSO_AT if self._at == SCROLL_AT else SCROLL_AT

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

    def _scroll(self, game: "Game", clicks: int, settle: float = 0.5) -> np.ndarray:
        r = game.screen.rect
        game.inp.move_mouse(r.left + self._at[0], r.top + self._at[1])
        game.control.sleep(0.05)
        for _ in range(abs(clicks)):
            game.inp.scroll(1 if clicks > 0 else -1)
            game.control.sleep(0.05)
        game.park_mouse()
        game.control.sleep(settle)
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
    def _how_far(game: "Game", frame: np.ndarray, bar: questlog.Bar) -> tuple[bool, float]:
        """Whether a bar is done, and how full it is. One that's nearly full looks done."""
        part = questdata.still_going(game.read_text(questlog.words(frame, bar)), 1.0) \
            if bar.done else None
        return (bar.done, bar.part) if part is None else (False, part)

    def _so_far(self, game: "Game", frame: np.ndarray, bar: questlog.Bar, key: tuple) -> str:
        """"3/10" bugs, by how full the bar is: of how many is read only once."""
        if key not in self._bugs:
            of = questdata.so_far(game.read_text(questlog.words(frame, bar)))
            self._bugs[key] = int(of.split("/")[1]) if of else 0
        many = self._bugs[key]
        return f"{round(bar.part * many)}/{many}" if many else ""

    def _what(self, game: "Game", frame: np.ndarray, bar: questlog.Bar, key: tuple) -> Objective:
        """What a bar asks, by its words."""
        if bar.done:
            return Objective("unknown")
        if key not in self._asks:
            text = game.read_text(questlog.words(frame, bar))
            if not text:
                return Objective("unknown")
            self._asks[key] = questdata.from_words(text)
        return replace(self._asks[key])

    def _quest(self, game: "Game", frame: np.ndarray, entry: questlog.Entry, giver: str, name: str,
               whole: bool) -> Quest | None:
        """The quest, or None if it isn't all in view yet, or shows no bars."""
        asks = questdata.from_name(giver, name)
        told = self._told.get((giver, name), [])
        if asks and len(told) == len(asks):     # else not in the order of the log
            asks = [replace(ask) for ask in told]
        if asks is None or len(asks) != len(entry.bars):
            if not whole or not entry.bars:
                return None
            if (giver, name) not in {key[:2] for key in self._asks}:
                log.info("Reading what '%s' asks.", name)
            asks = [self._what(game, frame, bar, (giver, name, i))
                    for i, bar in enumerate(entry.bars)]
        for i, (ask, bar) in enumerate(zip(asks, entry.bars)):
            ask.done, ask.part = self._how_far(game, frame, bar)
            if ask.do == "feed" and not bar.done:
                ask.count = questdata.amount(game.read_text(questlog.words(frame, bar)), bar.part)
                if ask.count is None:
                    log.warning("Couldn't read how many %s '%s' still asks for, so it feeds none "
                                "for now.", ask.what, name)
            if ask.do == "kill" and not bar.done:
                ask.so_far = self._so_far(game, frame, bar, (giver, name, i))
        quest = Quest(giver, name, asks)
        if giver == OTHERS and quest.finished:
            quest.hand_in = next(filter(None, (
                questdata.hand_in(game.read_text(questlog.words(frame, bar)))
                for bar in reversed(entry.bars))), "")
        return quest


# ---------------------------------------------------------- what to do for them
def _bugs(what: str) -> tuple[str, ...]:
    return ALL_BUGS if what == "all" else (what,)


def timers_wanted(game: "Game", quests: list[Quest]) -> set[str]:
    """The timers (see State) of the stops and bugs these quests need. Bugs that live
    where we'll gather for them, and are soon back, come after that: the bees beat them
    meanwhile, so there are fewer left to go for."""
    from .bugs import SOON_BACK, SPOTS
    want = set()
    going = {ask.what for quest in quests for ask in quest.left("collect")
             if ask.what in constants.FIELDS and _can_go(game, ask.what)}
    met = {mob for spot in SPOTS if spot.field in going for mob in spot.mobs
           if constants.MOB_COOLDOWNS[mob] <= SOON_BACK}
    for quest in quests:
        for ask in quest.left("kill"):
            want |= {f"mob:{mob}" for mob in _bugs(ask.what)
                     if mob not in met}
        want |= {f"booster:{ask.what} field booster" for ask in quest.left("boost")}
        if quest.left("ants") and game.cfg.quests.use_ant_passes:
            want.add("quest ants")
        if game.cfg.quests.feed_bees:
            want |= {f"feed:{ask.what}" for ask in quest.left("feed")}
    return want


def held_up(game: "Game") -> str:
    """What the first quest that nothing we do now adds to waits for: "fruit for the
    bees for Bucko Bee's Picnic". Its giver has no other until then."""
    from .bugs import can_fight
    for quest in in_order(game, game.quests):
        # A field to fight it in may be left out, or shut for so few bees.
        shut = [ask.what for ask in quest.left("kill")
                if not any(can_fight(game, mob) for mob in _bugs(ask.what))]
        needs = [switched_off(game.cfg, quest)] \
            + [f"a way to fight the {what if what != 'all' else 'bugs'}" for what in shut] \
            + ["an ant pass"] * bool(game.no_ant_pass and game.cfg.quests.use_ant_passes
                                     and quest.left("ants")) \
            + [f"{ask.what} to be fed, which didn't work" for ask in quest.left("feed")
               if game.cfg.quests.feed_bees and ask.what in game.unfed] \
            + ["something the macro can't do"] * bool(quest.left("unknown"))
        needs = [need for need in needs if need]
        if needs and not quest.extra and not any(
                quest.left(do) for do in ("collect", "petals", "boost")) \
                and len(shut) == len(quest.left("kill")):
            return f"{' and '.join(needs)} for {quest.giver.replace('_', ' ').title()}'s " \
                   f"{quest.name.title()}"
    return ""


def _can_go(game: "Game", field: str) -> bool:
    return constants.is_open(field, game.cfg.character.hive_bees) \
        and reachable(game, f"hive_to_{field}")


def field_wanted(game: "Game", quests: list[Quest]) -> str | None:
    """Where the first quest that needs pollen wants it: a field if it names one,
    since that pollen has a colour too, or a field of its colour, best one that
    another quest names. Petals come after
    all of that: blooms are few, so a quest for them would hold up the others.
    While we farm a material, only a field that drops it: some quests come back
    without end, and it would never get its turn."""
    bees = game.cfg.character.hive_bees
    named = [ask.what for quest in quests for ask in quest.left("collect")]
    own = [s.name for s in game.cfg.gather.fields]
    farm = materials.where(game.cfg, lambda field: _can_go(game, field)) and materials.open_fields(game.cfg)
    for quest, do in [(q, "collect") for q in quests] + [(q, "petals") for q in quests]:
        asked = [ask.what for ask in quest.left(do)]
        fields = [what for what in asked if what in constants.FIELDS]
        for colour in (what for what in asked if what in questdata.COLOURS):
            fields += [f for f in [*named, *own, *farm] if constants.FIELDS.get(f, {}).get("color") == colour]
            fields.append(questdata.colour_field(colour, bees))
        for name in fields:
            if _can_go(game, name) and (not farm or name in farm):
                return name
    return None


def use_gumdrops(game: "Game", field: str) -> None:
    """In a field, while a quest wants goo from there: a gumdrop every 5 s, as
    Revolution. They come out of our own bag, so only with a slot set for them."""
    slot = game.cfg.quests.gumdrop_slot
    if not slot or not game.state.ready(GUMDROP, GUMDROP_EVERY) or not any(
            ask.goo for quest in in_order(game, game.quests) for ask in quest.left_in(field)):
        return
    game.inp.press(str(slot))
    game.state.mark(GUMDROP)
    game.stats.add("gumdrops used")


def plan(game: "Game") -> None:
    """What to do next for the quests, by what we know of them."""
    have = in_order(game, game.quests)
    game.quest_timers = timers_wanted(game, have)
    game.quest_tokens = frozenset(
        ask.tokens for quest in have for ask in quest.left("collect") + quest.left("petals")
        if ask.tokens)
    field = field_wanted(game, have)
    if field != game.quest_field:
        log.info("Quests need pollen from %s: gathering there.", field) if field \
            else log.info("No quest needs a certain field now; back to your own.")
    game.quest_field = field
    waits = held_up(game)
    if waits and waits != game.quest_waits:
        log.warning("Waiting for %s. Gathering in your own field until then.", waits)
    game.quest_waits = waits


def waits_for_us(game: "Game") -> bool:
    """Whether a finished quest or a quest's bug waits for us to get away from the hive."""
    from .bugs import BugRunTask
    return any(takes_it_now(game, quest) for quest in in_order(game, game.quests)) \
        or any(f"mob:{mob}" in game.quest_timers for mob in BugRunTask()._due(game))


def beaten_on_the_way(game: "Game") -> None:
    """Bugs a quest counted since the last look though no bug run beat them: our bees did, in
    our field or on the way to a planter. Live, Dec 31: twice we went for one that had only
    just died. It counts from that last look, as it can't be back sooner. Only bugs with one
    field: of the others we don't know which one it was."""
    from .bugs import SPOTS
    if game.quest_log is None:
        return
    since, had = game.quest_log.tally
    has = {(quest.giver, quest.name, ask.what): int(ask.so_far.split("/")[0])
           for quest in in_order(game, game.quests) for ask in quest.left("kill") if ask.so_far}
    game.quest_log.tally = game.state.clock(), had | has
    for key, count in has.items():
        mob, fields = key[2], [spot.field for spot in SPOTS if key[2] in spot.mobs]
        if count > had.get(key, count) and len(fields) == 1 and game.state.last(f"mob:{mob}") < since:
            for timer in f"mob:{mob}", f"mob:{mob} in {fields[0]}":
                game.state.mark(timer, since)


def bugs_left(game: "Game") -> None:
    """Between two fields of a bug run: see in the log which bugs we still need."""
    have = [quest for quest in in_order(game, game.quests) if quest.left("kill")]
    if have and game.quest_log is not None and game.quest_log.look(game, have):
        plan(game)


class QuestWatch:
    """How a quest's part in the field we're in comes along, to leave once it's done.

    Natro looks in the log on every round of its pattern. We look after a while, see
    how fast the bar fills, and look again when it should be full.
    Live, Dec 25: Polar Bear's parts took seconds, but we stayed 2 to 5 minutes, and
    went back for more, since the log was only read every five.
    The bees also kill the bugs that come to us here. Live, Dec 26: with only a mantis
    left to wait for, in its own field, the log wasn't looked at until the bag was full.
    """

    FIRST, LEAST, MOST = 20.0, 15.0, 120.0      # s to the first look, and between two
    GLANCES = 5.0                               # s between two while it's pinned
    HIDDEN = 2                                  # glances that fail until we stand still for it
    MISSES = 3                                  # looks that find nothing until we give up
    STILL = 20.0                                # s that a pollen bar may stand still until we read it
    IDLE = 30.0                                 # s between two looks at quests that want nothing here
    DRY, DRIPS = 120.0, 0.02                    # few tokens come: less than this of the quest in so long

    def __init__(self, game: "Game", field: str):
        self.game, self.field = game, field
        self.seen = game.control.now()
        self.wait, self.misses, self.hidden = self.FIRST, 0, 0
        self.helps = bool(self._quests())
        self.parts: list[tuple[float, str, float]] = []     # when we looked, for what, how far it was
        self.idle = self.IDLE
        self.still, self.moved = self.STILL, (self.seen, -1.0)      # and when it last moved, to what
        self.next = self.seen + (self.GLANCES if self._in_the_box() else self.wait) \
            if self.helps and game.quest_log else self.seen + self.idle if self._elsewhere() \
            else float("inf")

    def _in_the_box(self) -> bool:
        """Whether a glance at the pinned box will do. Live, Dec 26: after a reading we
        waited up to two minutes for the next, while a part that is done is gone from
        there at once (andrew)."""
        quests, reader = self._quests(), self.game.quest_log
        return bool(quests and reader and reader.knows(quests[0]))

    def _quests(self) -> list[Quest]:
        """Those that this field adds to, whose come first first."""
        return [q for q in in_order(self.game, self.game.quests) if self._asks(q)]

    def _elsewhere(self) -> list[Quest]:
        """Pinned ones that still want something, but nothing this field has."""
        reader = self.game.quest_log
        return [q for q in in_order(self.game, self.game.quests)
                if reader and not q.extra and not q.finished and reader.knows(q)]

    def _asks(self, quest: Quest) -> list[questdata.Objective]:
        from .bugs import SPOTS
        here = {mob for spot in SPOTS if spot.field == self.field for mob in spot.mobs}
        return quest.left_in(self.field) + [
            ask for ask in quest.left("kill") if ask.what in here or ask.what == "all" and here]

    def gathers(self) -> bool:
        """Whether gathering here still adds to a quest, other than its bugs."""
        return any(ask.do != "kill" for quest in self._quests() for ask in self._asks(quest))

    def only_tokens(self) -> bool:
        """Whether all that's left to do here is picking things up, not pollen."""
        asks = [ask for quest in self._quests() for ask in self._asks(quest)]
        return bool(asks) and all(ask.tokens for ask in asks)

    def _progress(self) -> tuple[questdata.Objective, list[tuple[float, float]]] | None:
        """The tokens a quest counts here, and how far they were at each look so far."""
        asks = [ask for q in self._quests()[:1] for ask in self._asks(q)]
        if not asks or not asks[0].tokens:
            return None
        return asks[0], [(at, part) for at, tokens, part in self.parts if tokens == asks[0].tokens]

    def seconds_left(self) -> float:
        """How long the tokens a quest counts will still take, at this trip's speed."""
        _, parts = self._progress() or (None, [])
        if len(parts) < 2 or parts[-1][1] <= parts[0][1]:
            return float("inf")
        (began, first), (at, part) = parts[0], parts[-1]
        return max(0.0, (1 - part) * (at - began) / (part - first) - (self.game.control.now() - at))

    def dried_up(self) -> bool:
        """Whether hardly any of the tokens a quest counts come any more, a third or less
        of what came before on this trip. Not for petals: those come from the blooms."""
        now, (ask, parts) = self.game.control.now(), self._progress() or (None, [])
        if ask is None or ask.do == "petals":
            return False
        before = [(at, part) for at, part in parts if now - at >= self.DRY]
        if len(before) < 2:
            return False
        (began, first), (at, was) = before[0], before[-1]
        lately = ask.part - was
        return lately < self.DRIPS \
            and (was - first) / (at - began) >= 3 * max(lately, self.DRIPS / 4) / (now - at)

    def due(self) -> bool:
        return self.game.control.now() >= self.next

    def _stuck(self, ask: questdata.Objective) -> bool:
        """Whether a bar for pollen stands still while we gather: then it may well be another
        part's, and only its words tell. andrew, Dec 31: "the macro still doesnt see the
        quests when it finishes"; the box had shown one bar of two, and then the other."""
        now, (at, part) = self.game.control.now(), self.moved
        if ask.do != "collect" or ask.tokens or abs(ask.part - part) > 0.002:
            self.still, self.moved = self.STILL, (now, ask.part)
            return False
        if now - at < self.still:
            return False
        self.still, self.moved = min(self.MOST, 2 * self.still), (now, part)
        return True

    def _look_elsewhere(self, walking: bool) -> bool | None:
        """As :meth:`look`, for quests that want nothing here: their last bug can fall to
        our bees, or a part be done without our noticing. andrew, Dec 31: "there's like a
        Polar Bear quest complete and it just continues to gather in pine". Only at the
        pinned box: the log isn't worth standing still for here."""
        g, quests = self.game, self._elsewhere()
        now = g.control.now()
        self.next = now + self.idle if quests else float("inf")
        if not quests:
            return False
        if walking:
            if g.quest_log.glance(g, quests):
                beaten_on_the_way(g)
                self.hidden, self.idle = 0, self.IDLE
                return False
            self.hidden += 1
            if self.hidden <= self.HIDDEN:
                self.next = now + 1.0
                return False
            self.hidden = 0
            return None
        self.idle = self.IDLE if g.quest_log.recount(g, quests) else min(self.MOST, 2 * self.idle)
        self.next = g.control.now() + self.idle
        beaten_on_the_way(g)
        plan(g)
        return any(takes_it_now(g, quest) for quest in quests) or g.quest_field not in (None, self.field)

    def look(self, walking: bool = False) -> bool | None:
        """Look in the log, standing still. True if there's nothing left to do here.
        ``walking``: only at the pinned box, and None if that won't do."""
        g, quests = self.game, self._quests()
        if not quests:
            return self._look_elsewhere(walking)
        # Those that want nothing here can get done here too: by their bugs, or what we had wrong.
        quests += [q for q in self._elsewhere() if not any(q is other for other in quests)]
        asks = self._asks(quests[0])
        before, then = [ask.part for ask in asks], self.seen
        if walking:
            seen = g.quest_log.glance(g, quests)
            if seen is False and self.hidden < self.HIDDEN:
                self.hidden, self.next = self.hidden + 1, g.control.now() + 1.0
                return False
            self.hidden = 0
            if not seen:
                return None
            self.seen = g.control.now()
            self.parts.append((self.seen, asks[0].tokens, asks[0].part))
            log.debug("%s: %s.", quests[0].name.capitalize(),
                      ", ".join(f"{ask.what} {ask.part:.0%} {ask.so_far}".rstrip() for ask in asks))
            self.next = self.seen + self.GLANCES
            return None if self._stuck(asks[0]) else False
        swinging = g.cfg.gather.use_dipper
        if swinging:
            g.inp.mouse_up()
        self.seen = g.control.now()
        shut = not g.quest_log.may_open(g, quests)
        try:
            found = g.quest_log.look(g, quests)
        finally:
            if swinging:
                g.park_mouse()
                g.inp.mouse_down()
        if not found and shut:          # gathering goes on; the box may do later
            self.wait = min(self.MOST, max(self.LEAST, 2 * self.wait))
            self.next = self.seen + self.wait
            return False
        if not found:
            self.misses += 1
            self.wait = min(self.MOST, 2 * self.wait)
            self.next = float("inf") if self.misses >= self.MISSES else self.seen + self.wait
            log.info("Didn't find %s in the quest log.", quests[0].name)
            return False
        self.parts.append((self.seen, asks[0].tokens, asks[0].part))
        log.info("%s after %.0f s: %s.", quests[0].name.capitalize(), self.seen - then,
                 ", ".join(f"{ask.what} {ask.part:.0%} {ask.so_far}".rstrip() for ask in asks))
        plan(g)
        if g.quest_field not in (None, self.field):
            return True
        own = any(slot.name == self.field for slot in g.cfg.gather.fields) \
            or materials.farms_in(g.cfg, self.field)
        if g.quest_field is None and (
                not own or any(takes_it_now(g, q) for q in in_order(g, g.quests))):
            return True
        # When the first of them should be full, at the speed since the last look.
        left = [(1 - ask.part) * (self.seen - then) / (ask.part - was)
                for ask, was in zip(asks, before) if not ask.done and ask.part > was]
        self.wait = min(self.MOST, max(self.LEAST, min(left) + 1.0) if left else 2 * self.wait)
        self.next = self.seen + (self.GLANCES if self._in_the_box() else self.wait)
        return False


KEEP = 3        # reads that may fail before we go by visits to the givers


class QuestLogTask(Task):
    """Reads the log every few minutes, and after anything done for a quest."""

    name = "read quests"
    priority = 34
    KEY = "quest log"

    def __init__(self) -> None:
        self.reader = LogReader()
        self.read = False       # since we started
        self.unread = 0         # how often in a row it couldn't be read since
        self.all_read = float("-inf")       # when we last read the log from its top to its end
        self.began: float | None = None     # when we first knew our quests
        self.finished: Counter = Counter()  # quests handed in since then, by giver
        self.told: set[str] = set()         # one-time quests we said are done

    def enabled(self, game: "Game") -> bool:
        on = game.cfg.quests.do_quests and bool(followed(game))
        if not on:
            game.quests, game.quest_field, game.quest_timers = None, None, set()
            game.quest_tokens = frozenset()
        return on

    def due(self, game: "Game") -> bool:
        read = game.state.last(self.KEY)
        return (not self.read or game.state.ready(self.KEY, game.cfg.quests.read_minutes * 60)
                or game.state.last(GATHERED) > read
                or any(game.state.last(timer) > read for timer in game.quest_timers)
                or any(game.state.last(f"quest:{g}") > read for g in switched_on(game)))

    def run(self, game: "Game") -> None:
        game.status("Looking at the quests")
        givers, before = switched_on(game), game.quests or {}
        last_read = game.state.last(self.KEY)
        for giver in givers:
            if game.state.last(f"quest:{giver}") > last_read:
                self.reader.forget(giver)
                if giver in before:
                    self.reader.talked[giver] = "" if before[giver].finished else before[giver].name
        # Who had no quest when we read all of the log, and we weren't there since.
        without = [] if game.quests is None else [
            g for g in givers if g not in before and game.state.last(f"quest:{g}") <= last_read]
        found = self._quick(game, givers, without)
        if found is None:
            found, self.all_read = self.reader.read(game, followed(game)), game.control.now()
        self.reader.talked.clear()
        if found is None and game.quests and self.unread < KEEP:
            # Something may be in the way (live, Dec 26: a window we hadn't closed). It
            # still asks the same, but how many to feed we must have just read.
            self.unread += 1
            log.warning("Couldn't read the quest log; keeping to what it said before.")
            menus.close_windows(game)
            self.all_read = float("-inf")
            found = game.quests
            for quest in found.values():
                for ask in quest.left("feed"):
                    ask.count = None
        elif found is not None:
            self.unread = 0
        game.quests, game.quest_log = found, self.reader
        game.state.mark(self.KEY)
        self.read = True
        if game.quests is None:
            log.warning("Visiting the quest givers every %d min instead.",
                        game.cfg.quests.visit_minutes)
        for quest in in_order(game, game.quests):
            log.info("%s: %s. Still to do: %s.", quest.giver.replace("_", " ").title(),
                     quest.name, ", ".join(str(o) for o in quest.objectives if not o.done)
                     or "nothing, hand it in")
            if quest.giver == OTHERS and quest.finished and quest.name not in self.told:
                self.told.add(quest.name)
                game.notify("A one-time quest is done", f"{quest.name.title()}: hand it in yourself"
                            + (f", at {quest.hand_in}." if quest.hand_in else "."), "good")
            needs = switched_off(game.cfg, quest)
            if needs:
                log.warning("'%s' can't be finished without %s, and using those is switched off.",
                            quest.name, needs)
        if self.began is None and game.quests is not None:
            self.began = game.control.now()
        for giver in givers if game.quests is not None else ():
            old, new = before.get(giver), game.quests.get(giver)
            if game.state.last(f"quest:{giver}") <= last_read:
                continue
            if old and old.finished and not (new and new.finished):
                game.stats.add("quests finished")
                self._count(game, giver)
            if new and not new.finished:
                game.quest_later.pop(giver, None)
                if old is None or old.finished or old.name != new.name:
                    game.state.mark(got(giver), game.state.last(f"quest:{giver}"))
        beaten_on_the_way(game)
        plan(game)

    def _quick(self, game: "Game", givers: list[str], without: list[str]) -> dict[str, Quest] | None:
        """Only the givers' usual quests, unless an event's has something to do too.
        If they're pinned the log stays shut, also at the start (andrew, Dec 26: "it
        keeps using the actual quest tab rather than looking at the pinned quest").
        Live, Dec 26: reading all of the log took 30 to 60 s, for one quest of Bucko Bee.
        The Black and the Brown Bear can be ``without`` one for most of an hour, and that
        is no reason to read all of it after every trip for someone else's."""
        extras = {key: quest for key, quest in (game.quests or {}).items() if quest.extra}
        if any(ask.do != "unknown" and not ask.done
               for quest in extras.values() for ask in quest.objectives):
            return None
        if game.cfg.quests.one_time and (
                not givers or game.control.now() - self.all_read >= READ_ALL):
            return None                 # a new one only shows when all of the log is read
        givers = [giver for giver in givers if giver not in without]
        found = self.reader.pinned(game, givers, without)
        if set(without) - self.reader.came and game.control.now() - self.all_read >= READ_ALL:
            return None                 # andrew may have got one from them by hand
        if found is None:
            if game.quests is None or game.control.now() - self.all_read >= READ_ALL:
                return None
            found = self.reader.find(game, [*givers, *self.reader.came])
        return None if found is None else found | extras

    def _count(self, game: "Game", giver: str) -> None:
        """How many a day that makes, if it goes on like this."""
        self.finished[giver] += 1
        many, hours = self.finished[giver], (game.control.now() - (self.began or 0.0)) / 3600
        pace = f"{many} finished in {hours:.1f} hours"
        if hours >= 0.5:
            pace += f", {many / hours * 24:.0f} a day at this pace"
        game.quest_pace[giver] = pace
        log.info("%s: %s.", giver.replace("_", " ").title(), pace)


class QuestTask(Task):
    """Goes to a quest giver, hands in a finished quest and takes the next one."""

    priority = 35

    def __init__(self, giver: str):
        self.giver = giver
        self.name = f"quest: {giver.replace('_', ' ')}"
        self.visited = False        # and no new quest since
        self.failed = 0             # visits in a row without a word
        self.no_next: int | None = None     # visits since we handed one in and got no other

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
        if quest and not quest.finished:
            self.no_next = None
        if quest and not quest.finished and not extra:
            self.visited = False
            return False
        if not extra and not hour_is_up(game, self.giver, quest):
            return False
        if self.visited and not self.failed and self.no_next is not None \
                and self.no_next < len(NO_NEXT):
            # Live, Dec 29: Petals was handed in, but the next quest not taken, and we'd have
            # gathered for half an hour before asking for it. The log has to say so first.
            return game.state.last(QuestLogTask.KEY) > game.state.last(self.key) \
                and game.state.ready(self.key, NO_NEXT[self.no_next])
        wait = 0
        if self.visited:
            wait = NOTHING_NEW
            if (extra or quest) and not self.failed \
                    and game.state.last(QuestLogTask.KEY) > game.state.last(self.key):
                wait = MISSED_OFTEN     # it's still there, all done: handing it in didn't work
        return game.state.ready(self.key, wait)

    def interrupts(self, game: "Game") -> bool:
        """Out of a field of our own. Out of one that a quest wants only with a finished one
        to hand in, or if we were just there and it went wrong: a trip for another quest can
        take half an hour, and andrew saw it gather on in pine tree with Polar Bear's quest
        complete, and after missing him (Dec 31)."""
        quests = [q for q in (game.quests or {}).values() if q.giver == self.giver]
        went_wrong = 0 < self.failed <= len(MISSED) \
            or self.no_next is not None and self.no_next < len(NO_NEXT)
        return game.quests is not None and (
            game.quest_field is None or went_wrong or any(q.finished for q in quests))

    def _has_next(self, game: "Game") -> bool:
        """Whether the pinned box shows the quest we came for, or can't be asked."""
        reader = game.quest_log
        if not reader or not reader.was_pinned(self.giver):
            return True
        game.control.sleep(1.0)
        reader.forget(self.giver)
        quest = (reader.pinned(game, [self.giver]) or {}).get(self.giver)
        return bool(quest and not quest.finished)

    def _says_later(self, game: "Game", chat: np.ndarray | None) -> bool:
        """"I can give you 1 quest an hour! Check back with me later." (the wiki): then it's no
        use asking again right away. We only don't know of that hour if we didn't see him
        give us the last one."""
        return self.giver in questdata.NEXT_QUEST and chat is not None \
            and bool(re.search(r"\bhour\b", self._words(game, chat).lower()))

    @staticmethod
    def _words(game: "Game", chat: np.ndarray) -> str:
        h, w = chat.shape[:2]
        return " ".join(game.read_text(chat[h // 2:, w // 4:3 * w // 4]).split())

    @staticmethod
    def _note_words(game: "Game", chat: np.ndarray, nth: int) -> None:
        """What was said instead of giving a quest. Live, Dec 29, it went wrong at two
        visits, and neither log could tell why."""
        log.info("The talk before began with: '%s'", QuestTask._words(game, chat)[:300])
        game._save_debug_frame(chat, f"no_next_quest_{nth}")

    def _not_talked(self, game: "Game") -> None:
        """Try again: at once the first time, then soon, not only when a giver without a
        new quest is asked again."""
        self.failed += 1
        if game.quests is not None:
            again = MISSED[self.failed - 1] if self.failed <= len(MISSED) else MISSED_OFTEN
            game.state.mark(self.key, game.state.clock() - NOTHING_NEW + again)
            game.quest_later[self.giver] = game.state.clock() + again

    def run(self, game: "Game") -> None:
        who = self.giver.replace("_", " ")
        self.visited = True
        if self.no_next is not None:
            log.warning("%s gave no next quest the last time; asking again.", who.title())
        found = arrive(game, self.route, who, always_open=True)
        game.state.mark(self.key)
        if found == "missed":
            self._not_talked(game)
            if self.failed == 2:
                game.notify(f"Can't get to {who.title()}", "The walk there missed several times. It "
                            "keeps trying. Check that the walk speed in the settings is the one "
                            "you have in the game.", "warn")
            return
        talks, chat = 0, None
        # Twice, as Natro does: to hand in a finished quest, and for the next one. Live, Dec 29,
        # the second time he said no more than the first (6 clicks; a new quest takes 10), and
        # we left without one. So look whether it's there, and ask again if not.
        for nth in range(TALKS_MOST):
            if nth >= TALKS:
                if not talks or self._has_next(game) or self._says_later(game, chat):
                    break
                log.info("No next quest from %s in the pinned box yet; asking again.", who)
                self._note_words(game, chat, nth)
            if not wait_for_prompt(game):
                break
            game.status(f"Talking to {who}")
            with priority.above_normal():
                press_e(game, 2.0)
                chat = game.grab()
                clicks = menus.talk(game)
            if clicks:
                talks += 1
                log.info("Talked to %s: %d clicks.", who, clicks)
            else:
                log.warning("Pressed E at %s, but no conversation started.", who)
        game.stats.add(f"quest visits {self.giver}" + ("" if talks else " (failed)"))
        if talks:
            self.failed = 0
            game.quest_later[self.giver] = game.state.clock() + MISSED_OFTEN    # if it's still there
            quest = (game.quests or {}).get(self.giver)
            if self._says_later(game, chat):
                self.no_next = None
            elif self.no_next is not None:
                self.no_next += 1
            elif quest and quest.finished:
                self.no_next = 0
        else:
            self._not_talked(game)
        menus.close_windows(game)
        game.reset_character()


class FeedTask(Task):
    """Feeds the bees the fruit a quest asks for, out of our own bag: exactly as many
    as are still to go by the quest log (andrew, Dec 26), or none."""

    priority = 36
    AGAIN = 2 * 60 * 60         # they were fed, and the quest didn't count them
    RETRY = 15 * 60             # there was none, or it didn't work

    def __init__(self, fruit: str):
        self.fruit = fruit
        self.name = f"feed {fruit}"
        self.last: int | None = None        # how many were to go when we last fed them

    @property
    def key(self) -> str:
        return f"feed:{self.fruit}"

    def enabled(self, game: "Game") -> bool:
        return self.key in game.quest_timers

    def due(self, game: "Game") -> bool:
        left = self._left(game)
        if not left or game.state.last(self.key) > game.state.last(QuestLogTask.KEY):
            return False                # see in the log what the last ones did
        return game.state.ready(self.key, self.RETRY if self.last is None else self.AGAIN) \
            or self.last not in (None, left)

    def _left(self, game: "Game") -> int:
        """How many the quests we do still ask for, where the log said so."""
        return sum(ask.count or 0 for quest in in_order(game, game.quests)
                   for ask in quest.left("feed") if ask.what == self.fruit)

    def run(self, game: "Game") -> None:
        game.start_from_hive()          # in front of our hive
        if game.quest_log:
            game.quest_log.recount(game, in_order(game, game.quests))
        left = self._left(game)
        many = min(left, FEED_MOST)
        game.status(f"Feeding the bees {many} {self.fruit}")
        fed = many > 0 and menus.feed(game, self.fruit.capitalize(), many)
        menus.close_windows(game)
        game.state.mark(self.key)
        self.last = left if fed else None
        (game.unfed.discard if fed else game.unfed.add)(self.fruit)
        if fed:
            log.info("Fed the bees %d %s; %d were to go.", many, self.fruit, left)
        game.stats.add(self.name + ("" if fed else " (failed)"))
