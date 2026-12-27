"""A pretend game window for the tests that click through one."""

from bssmacro.core import pictures

from .conftest import blank_frame

W, H = 1280, 720


class Window:
    """A pretend game window: ``paint`` draws it, ``clicked`` hears the clicks."""

    def __init__(self, make_game, cfg=None):
        self.seen = 0
        self.game = make_game(cfg, frame_fn=self.frame)
        self.game.stats.counters.clear()

    def handle(self):
        """Pass on what was clicked, dragged and scrolled since the last look."""
        at = down = None
        events = self.game.inp.events
        for i, e in enumerate(events):
            if e[0] == "move":
                at = e[1:]
            self.now = i
            if i < self.seen:
                down = at if e == ("mouse", True) else down
                continue
            if e == ("mouse", True):
                down = at
            elif e == ("mouse", False) and down:
                if abs(down[0] - at[0]) + abs(down[1] - at[1]) > 5:
                    self.dragged(down, at)
                else:
                    self.clicked(*at)
                down = None
            elif e[0] == "scroll":
                self.scrolled(e[1])
            elif e[0] == "key" and e[2]:
                self.pressed(e[1])
        self.seen = len(events)

    def frame(self):
        self.handle()
        frame = blank_frame(W, H)
        self.paint(frame)
        return frame

    def paint(self, frame): ...
    def clicked(self, x, y): ...
    def dragged(self, start, end): ...
    def scrolled(self, clicks): ...
    def pressed(self, key): ...


class Stop(Window):
    """A place with an E to press, which is gone once it's used."""

    def __init__(self, make_game, cfg=None, ready=True, note=None):
        self.ready, self.note, self.uses = ready, note, 0
        super().__init__(make_game, cfg)

    def paint(self, frame):
        if self.ready:
            pictures.draw(frame, "e_button", W // 2 - 176, 69)
        elif self.note:
            pictures.draw(frame, f"pass{self.note}", W // 2 - 60, 80)

    def pressed(self, key):
        if key == "e" and self.ready:
            self.uses += 1
            self.ready = False
            self.used()

    def used(self): ...
