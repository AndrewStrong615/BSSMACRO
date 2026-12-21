"""A small window to box tokens in the saved gather screenshots.

Run ``python -m bssmacro label``. Each frame opens with the boxes the
current detector suggests (dashed); fix them and move on:

* drag            draw a box with the selected token type
* click a box     select it; 1-9 / the list changes its type
* Delete or right-click   remove a box
* Enter, Space or Right   save and go to the next frame
* Left            save and go back
* N               jump to the next frame that isn't labelled yet

A frame with no tokens is worth saving too (just press Enter): it teaches
the model what isn't a token.
"""

from __future__ import annotations

import io
import logging
from pathlib import Path

import numpy as np

from . import CLASSES, FRAME_DIR, LABEL_DIR
from . import dataset as ds

log = logging.getLogger(__name__)

COLORS = ["#2f6fff", "#ff3b3b", "#b040ff", "#8a8a8a", "#ff9f1c", "#6b4226", "#ff6ec7",
          "#ff8fab", "#00b8a9", "#5bc0eb", "#222222", "#f2c200", "#7cc142", "#ffffff"]


HELP = """Drag: draw a box
Click a box, then 1-9 or the list: change its type
Delete / right-click: remove a box
Enter, Space, Right: save, next
Left: save, back
N: next unlabelled frame

Dashed boxes are guesses: fix them. Save frames with no tokens too."""


class LabelSession:
    """Which frame is open and its boxes; no window, so tests can drive it."""

    def __init__(self, frame_dir: Path = FRAME_DIR, label_dir: Path = LABEL_DIR, detector=None,
                 loader=None):
        self.frame_dir, self.label_dir = Path(frame_dir), Path(label_dir)
        self.files = ds.frames(self.frame_dir)
        self.detector = detector
        self.loader = loader or _load_rgb
        self.index = -1
        self.image: np.ndarray | None = None
        self.boxes: list[ds.Box] = []
        self.suggested: set[int] = set()   # indexes into boxes that came from the detector

    @property
    def size(self) -> tuple[int, int]:
        h, w = self.image.shape[:2]
        return w, h

    def done(self) -> int:
        return sum(ds.label_path(f, self.label_dir).exists() for f in self.files)

    def open(self, index: int) -> bool:
        if not self.files:
            return False
        self.index = max(0, min(index, len(self.files) - 1))
        self.image = self.loader(self.files[self.index])
        saved = ds.read_labels(self.files[self.index], self.size, self.label_dir)
        if saved is not None:
            self.boxes, self.suggested = saved, set()
        elif self.detector is not None:
            try:
                self.boxes = ds.suggest(self.image, self.detector)
            except Exception as exc:   # a broken model shouldn't stop labelling
                log.warning("Suggestions failed: %s", exc)
                self.boxes = []
            self.suggested = set(range(len(self.boxes)))
        else:
            self.boxes, self.suggested = [], set()
        return True

    def first_unlabelled(self, start: int = 0) -> int:
        for i in range(start, len(self.files)):
            if not ds.label_path(self.files[i], self.label_dir).exists():
                return i
        return max(0, min(start, len(self.files) - 1))

    def save(self) -> None:
        if self.image is not None:
            ds.write_labels(self.files[self.index], self.boxes, self.size, self.label_dir)

    def add(self, cls: int, x0: float, y0: float, x1: float, y1: float) -> None:
        self.boxes.append(ds.Box(cls, min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))

    def hit(self, x: float, y: float) -> int | None:
        """The smallest box under a point."""
        inside = [i for i, b in enumerate(self.boxes) if b.x0 <= x <= b.x1 and b.y0 <= y <= b.y1]
        return min(inside, key=lambda i: (self.boxes[i].x1 - self.boxes[i].x0)) if inside else None

    def remove(self, i: int) -> None:
        del self.boxes[i]
        self.suggested = {j if j < i else j - 1 for j in self.suggested if j != i}

    def set_class(self, i: int, cls: int) -> None:
        self.boxes[i].cls = cls
        self.suggested.discard(i)


def _load_rgb(path: Path) -> np.ndarray:
    from PIL import Image
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"))


def default_detector(model_path: str = ""):
    """The best detector to suggest boxes: a trained model if any, else coins."""
    from ..core.tokens import CoinTokenDetector, OnnxTokenDetector
    from . import MODEL_PATH
    for path in (model_path, str(MODEL_PATH)):
        if path and Path(path).exists():
            try:
                return OnnxTokenDetector(path, conf_threshold=0.25)
            except Exception as exc:
                log.warning("Could not load %s for suggestions: %s", path, exc)
    try:
        return CoinTokenDetector()
    except RuntimeError:
        return None


def run(model_path: str = "") -> int:
    import tkinter as tk

    from PIL import Image

    session = LabelSession(detector=default_detector(model_path))
    if not session.files:
        print(f"No screenshots in {FRAME_DIR}. Turn on Training > Record frames and gather "
              "for a while first.")
        return 1

    root = tk.Tk()
    root.title("Label tokens")
    current = tk.IntVar(value=0)
    canvas = tk.Canvas(root, bg="#222", highlightthickness=0, cursor="crosshair")
    canvas.pack(side="left", fill="both", expand=True)
    side = tk.Frame(root, padx=10, pady=10)
    side.pack(side="right", fill="y")
    status = tk.Label(side, justify="left", anchor="w", wraplength=220)
    status.pack(fill="x", pady=(0, 8))
    for i, name in enumerate(CLASSES):
        key = f"{i + 1}. " if i < 9 else "    "
        tk.Radiobutton(side, text=key + name, variable=current, value=i, anchor="w",
                       fg=COLORS[i] if i not in (10, 13) else "#000",
                       command=lambda: recolor()).pack(fill="x")
    tk.Label(side, text=HELP, justify="left", fg="#555",
             wraplength=230).pack(fill="x", pady=(12, 0))

    view = {"scale": 1.0, "photo": None, "sel": None, "drag": None}

    def recolor():
        if view["sel"] is not None:
            session.set_class(view["sel"], current.get())
            draw()

    def draw():
        canvas.delete("all")
        if session.image is None:
            return
        cw, ch = max(canvas.winfo_width(), 200), max(canvas.winfo_height(), 200)
        w, h = session.size
        s = min(cw / w, ch / h)
        view["scale"] = s
        img = Image.fromarray(session.image).resize((max(1, int(w * s)), max(1, int(h * s))))
        buf = io.BytesIO()
        img.save(buf, format="PPM")            # Tk reads PPM itself, no ImageTk needed
        view["photo"] = tk.PhotoImage(data=buf.getvalue(), format="PPM")
        canvas.create_image(0, 0, image=view["photo"], anchor="nw")
        for i, b in enumerate(session.boxes):
            color = COLORS[b.cls] if 0 <= b.cls < len(COLORS) else "#fff"
            width = 3 if i == view["sel"] else 2
            dash = (4, 3) if i in session.suggested else None
            canvas.create_rectangle(b.x0 * s, b.y0 * s, b.x1 * s, b.y1 * s,
                                    outline=color, width=width, dash=dash)
            canvas.create_text(b.x0 * s + 2, b.y0 * s - 2, text=b.name, anchor="sw",
                               fill=color, font=("Segoe UI", 9, "bold"))
        f = session.files[session.index]
        status.config(text=f"{session.index + 1} / {len(session.files)}   "
                           f"({session.done()} labelled)\n{f.name}")

    def go(i):
        session.save()
        view["sel"] = None
        session.open(i)
        draw()

    def to_image(e):
        return e.x / view["scale"], e.y / view["scale"]

    def press(e):
        x, y = to_image(e)
        view["drag"] = (x, y, None)
        view["sel"] = session.hit(x, y)
        draw()

    def motion(e):
        if not view["drag"]:
            return
        x0, y0, rect = view["drag"]
        s = view["scale"]
        if rect is None:
            rect = canvas.create_rectangle(0, 0, 0, 0, outline=COLORS[current.get()], width=2)
        canvas.coords(rect, x0 * s, y0 * s, e.x, e.y)
        view["drag"] = (x0, y0, rect)

    def release(e):
        if not view["drag"]:
            return
        x0, y0, rect = view["drag"]
        view["drag"] = None
        x1, y1 = to_image(e)
        if rect is not None and abs(x1 - x0) >= 4 and abs(y1 - y0) >= 4:
            session.add(current.get(), x0, y0, x1, y1)
            view["sel"] = len(session.boxes) - 1
        draw()

    def delete(_e=None):
        if view["sel"] is not None:
            session.remove(view["sel"])
            view["sel"] = None
            draw()

    def right_click(e):
        i = session.hit(*to_image(e))
        if i is not None:
            session.remove(i)
            view["sel"] = None
            draw()

    def number(e):
        if e.char.isdigit() and e.char != "0":
            current.set(int(e.char) - 1)
            recolor()

    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<B1-Motion>", motion)
    canvas.bind("<ButtonRelease-1>", release)
    canvas.bind("<Button-3>", right_click)
    canvas.bind("<Configure>", lambda _e: draw())
    for key in ("<Return>", "<space>", "<Right>"):
        root.bind(key, lambda _e: go(session.index + 1) if session.index < len(session.files) - 1
                  else (session.save(), draw()))
    root.bind("<Left>", lambda _e: go(session.index - 1))
    root.bind("<Delete>", delete)
    root.bind("<BackSpace>", delete)
    root.bind("<Key-n>", lambda _e: go(session.first_unlabelled(session.index + 1)))
    root.bind("<Key>", number, add="+")
    root.protocol("WM_DELETE_WINDOW", lambda: (session.save(), root.destroy()))

    root.geometry("1500x860")
    session.open(session.first_unlabelled())
    root.after(50, draw)
    root.mainloop()
    return 0
