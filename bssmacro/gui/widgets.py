"""Small flat widgets for the settings window, built on plain tkinter so the
window looks the same on every platform and needs no extra packages."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from tkinter import ttk

from . import theme as T

BUTTON_KINDS = {
    #            bg        hover          fg           border
    "primary": (T.HONEY, T.HONEY_HOVER, T.ON_HONEY, T.HONEY),
    "secondary": (T.CARD, T.HOVER_BG, T.TEXT, T.BTN_BORDER),
    "danger": (T.STOP_BG, "#FAD9D4", T.STOP_TEXT, T.STOP_BORDER),
    "ghost": (None, T.HOVER_BG, T.ACCENT, None),
}


class Button(tk.Label):
    """A flat button (a Label, so colours work on macOS too). Keyboard:
    Tab to it, then Space or Return."""

    def __init__(self, parent, text: str, command: Callable[[], None] | None = None,
                 kind: str = "secondary", font=None, padx: int = 14, pady: int = 7,
                 bg: str | None = None):
        base, hover, fg, border = BUTTON_KINDS[kind]
        self._base = base or bg or parent.cget("bg")
        self._hover = hover
        super().__init__(parent, text=text, bg=self._base, fg=fg, padx=padx, pady=pady,
                         font=font or T.F.bold, cursor="hand2", takefocus=1,
                         highlightthickness=1,
                         highlightbackground=border or self._base,
                         highlightcolor=T.HONEY)
        self.command = command
        self.bind("<Button-1>", self._click)
        self.bind("<Return>", self._click)
        self.bind("<space>", self._click)
        self.bind("<Enter>", lambda e: self.configure(bg=self._hover))
        self.bind("<Leave>", lambda e: self.configure(bg=self._base))

    def _click(self, _event=None):
        if self.command:
            self.command()
        return "break"


class Card(tk.Frame):
    """White panel with a thin border."""

    def __init__(self, parent, padding: int = 16, bg: str = T.CARD, **kw):
        super().__init__(parent, bg=bg, highlightthickness=1,
                         highlightbackground=T.BORDER, padx=padding, pady=padding, **kw)


def label(parent, text: str = "", font=None, fg: str = T.TEXT, **kw) -> tk.Label:
    return tk.Label(parent, text=text, font=font or T.F.body, fg=fg,
                    bg=kw.pop("bg", parent.cget("bg")), anchor="w", justify="left", **kw)


def caps(parent, text: str, **kw) -> tk.Label:
    """Small uppercase section label."""
    return label(parent, text.upper(), font=T.F.label, fg=T.MUTED, **kw)


class Toggle(tk.Canvas):
    """On/off switch bound to a BooleanVar."""

    W, H = 38, 22

    def __init__(self, parent, variable: tk.BooleanVar,
                 command: Callable[[], None] | None = None):
        bg = parent.cget("bg")
        super().__init__(parent, width=self.W, height=self.H, bg=bg, highlightthickness=0,
                         cursor="hand2", takefocus=1)
        self.var = variable
        self.command = command
        self.bind("<Button-1>", self._flip)
        self.bind("<space>", self._flip)
        self.bind("<FocusIn>", lambda e: self._draw())
        self.bind("<FocusOut>", lambda e: self._draw())
        variable.trace_add("write", lambda *a: self._draw())
        self._draw()

    def _flip(self, _event=None):
        self.var.set(not self.var.get())
        if self.command:
            self.command()
        return "break"

    def _draw(self):
        self.delete("all")
        on = bool(self.var.get())
        w, h, r = self.W, self.H, self.H / 2
        fill = T.HONEY if on else "#D3CCBD"
        for x in (0, w - h):
            self.create_oval(x, 0, x + h - 1, h - 1, fill=fill, outline=fill)
        self.create_rectangle(r, 0, w - r, h - 1, fill=fill, outline=fill)
        kx = w - h + 3 if on else 3
        self.create_oval(kx, 3, kx + h - 7, h - 4, fill="#FFFFFF", outline="#FFFFFF")
        if self.focus_get() is self:
            self.create_rectangle(0, 0, w - 1, h - 1, outline=T.ACCENT, dash=(2, 2))


class Segmented(tk.Frame):
    """A row of mutually exclusive options bound to a StringVar."""

    def __init__(self, parent, variable: tk.StringVar, options: Sequence[tuple[str, str]],
                 command: Callable[[], None] | None = None):
        super().__init__(parent, bg=T.CARD2, padx=3, pady=3)
        self.var = variable
        self.command = command
        self.items: dict[str, tk.Label] = {}
        for value, text in options:
            item = tk.Label(self, text=text, font=T.F.bold, padx=12, pady=5, cursor="hand2",
                            takefocus=1, highlightthickness=0)
            item.pack(side="left", fill="y")
            item.bind("<Button-1>", lambda e, v=value: self._pick(v))
            item.bind("<space>", lambda e, v=value: self._pick(v))
            self.items[value] = item
        variable.trace_add("write", lambda *a: self._draw())
        self._draw()

    def _pick(self, value: str):
        self.var.set(value)
        if self.command:
            self.command()
        return "break"

    def _draw(self):
        cur = str(self.var.get())
        for value, item in self.items.items():
            on = value == cur
            item.configure(bg=T.ACTIVE_BG if on else T.CARD2,
                           fg=T.ACCENT if on else T.MUTED)


class Chips(tk.Frame):
    """Wrapping grid of choice chips (pattern picker)."""

    def __init__(self, parent, variable: tk.StringVar, options: Sequence[tuple[str, str]],
                 columns: int = 4, command: Callable[[], None] | None = None):
        super().__init__(parent, bg=parent.cget("bg"))
        self.var = variable
        self.command = command
        self.items: dict[str, tk.Label] = {}
        for i, (value, text) in enumerate(options):
            item = tk.Label(self, text=text, font=T.F.bold, padx=10, pady=5, cursor="hand2",
                            takefocus=1, highlightthickness=1)
            item.grid(row=i // columns, column=i % columns, sticky="ew", padx=(0, 6), pady=(0, 6))
            item.bind("<Button-1>", lambda e, v=value: self._pick(v))
            item.bind("<space>", lambda e, v=value: self._pick(v))
            self.items[value] = item
        for c in range(columns):
            self.columnconfigure(c, weight=1, uniform="chip")
        variable.trace_add("write", lambda *a: self._draw())
        self._draw()

    def _pick(self, value: str):
        self.var.set(value)
        if self.command:
            self.command()
        return "break"

    def _draw(self):
        cur = str(self.var.get())
        for value, item in self.items.items():
            on = value == cur
            item.configure(bg=T.ACTIVE_BG if on else T.CARD, fg=T.ACCENT if on else T.NAV_TEXT,
                           highlightbackground=T.HONEY if on else T.BTN_BORDER)


class Slider(tk.Frame):
    """Label, current value and a slider, bound to a DoubleVar."""

    def __init__(self, parent, text: str, variable: tk.Variable, frm: float, to: float,
                 step: float = 1.0, fmt: Callable[[float], str] = lambda v: f"{v:g}",
                 command: Callable[[], None] | None = None):
        super().__init__(parent, bg=parent.cget("bg"))
        self.var, self.step, self.fmt, self.command = variable, step, fmt, command
        top = tk.Frame(self, bg=self.cget("bg"))
        top.pack(fill="x")
        label(top, text).pack(side="left")
        self.value = label(top, "", font=T.F.bold)
        self.value.pack(side="right")
        self.scale = ttk.Scale(self, from_=frm, to=to, orient="horizontal",
                               style="Honey.Horizontal.TScale", command=self._moved)
        self.scale.set(float(variable.get()))
        self.scale.pack(fill="x", pady=(4, 0))
        self._show()

    def _moved(self, raw):
        v = round(float(raw) / self.step) * self.step
        v = round(v, 4)
        if isinstance(self.var, tk.IntVar):
            v = int(round(v))
        if v != self.var.get():
            self.var.set(v)
            if self.command:
                self.command()
        self._show()

    def _show(self):
        self.value.configure(text=self.fmt(float(self.var.get())))


def entry(parent, variable: tk.StringVar, width: int = 12, secret: bool = False) -> tk.Entry:
    return tk.Entry(parent, textvariable=variable, width=width, font=T.F.body,
                    bg=T.CARD, fg=T.TEXT, insertbackground=T.TEXT, relief="flat",
                    highlightthickness=1, highlightbackground=T.BTN_BORDER,
                    highlightcolor=T.HONEY, show="*" if secret else "")


def combo(parent, variable: tk.StringVar, values: Sequence[str], width: int = 18) -> ttk.Combobox:
    return ttk.Combobox(parent, textvariable=variable, values=list(values), width=width,
                        state="readonly", font=T.F.body)


class Bar(tk.Canvas):
    """Horizontal progress bar (backpack fill)."""

    def __init__(self, parent, height: int = 10, fill: str = T.HONEY):
        super().__init__(parent, height=height, bg=parent.cget("bg"), highlightthickness=0)
        self.fill, self.frac = fill, 0.0
        self.bind("<Configure>", lambda e: self._draw())

    def set(self, frac: float | None):
        self.frac = max(0.0, min(1.0, frac or 0.0))
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), int(self.cget("height"))
        r = h / 2
        self._pill(0, w, h, r, T.TRACK)
        if self.frac > 0:
            self._pill(0, max(h, w * self.frac), h, r, self.fill)

    def _pill(self, x0, x1, h, r, color):
        self.create_oval(x0, 0, x0 + h, h, fill=color, outline=color)
        self.create_oval(x1 - h, 0, x1, h, fill=color, outline=color)
        self.create_rectangle(x0 + r, 0, x1 - r, h, fill=color, outline=color)


class Dot(tk.Canvas):
    """A small coloured status dot."""

    def __init__(self, parent, color: str = T.MUTED, size: int = 9):
        super().__init__(parent, width=size, height=size, bg=parent.cget("bg"),
                         highlightthickness=0)
        self.size = size
        self.set(color)

    def set(self, color: str):
        self.delete("all")
        self.create_oval(0, 0, self.size - 1, self.size - 1, fill=color, outline=color)


class ScrollPage(tk.Frame):
    """A vertically scrolling area; put content in ``.body``."""

    def __init__(self, parent, bg: str = T.BG, padx: int = 28, pady: int = 22):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0)
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=bg, padx=padx, pady=pady)
        self._win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(
            self._win, width=e.width))
        self.bind("<Enter>", lambda e: self.bind_all("<MouseWheel>", self._wheel))
        self.bind("<Leave>", lambda e: self.unbind_all("<MouseWheel>"))
        # Linux sends buttons 4/5 instead of MouseWheel.
        self.bind_all("<Button-4>", lambda e: self._wheel_linux(e, -1), add="+")
        self.bind_all("<Button-5>", lambda e: self._wheel_linux(e, 1), add="+")

    def _wheel(self, event):
        if self.body.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(int(-event.delta / 120) or (-1 if event.delta > 0 else 1),
                                     "units")

    def _wheel_linux(self, event, direction: int):
        if self.winfo_ismapped() and self.body.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(direction, "units")
