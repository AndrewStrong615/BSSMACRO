"""Colours and fonts for the settings window ("light honeycomb")."""

from __future__ import annotations

import sys
import tkinter as tk
from tkinter import font as tkfont

BG = "#FAF7F0"          # window background
NAV = "#F2EDE2"         # sidebar
CARD = "#FFFFFF"
CARD2 = "#F4EFE5"       # inset rows, segmented control track
BORDER = "#E3DCCD"
BTN_BORDER = "#D9D1C0"
TEXT = "#1F1C17"
NAV_TEXT = "#3B372F"
MUTED = "#6B655A"
ACCENT = "#9A6210"      # gold text (dark enough to read on cream)
HONEY = "#F5B83D"       # gold fills: bars, the Start button
HONEY_HOVER = "#F0AA1F"
ON_HONEY = "#1A1408"
ACTIVE_BG = "#F7E7C2"   # selected nav item / chip
HOVER_BG = "#EAE3D4"
GOOD = "#2E7D4A"
WARN = "#B26A00"
TRACK = "#E9E3D6"
LOG_BG = "#F7F3EA"
LOG_TEXT = "#4A453C"
STOP_BG = "#FDECEA"
STOP_BORDER = "#E8B4AC"
STOP_TEXT = "#B3261E"
FIELD_FILL = "#DDEBD3"
FIELD_EDGE = "#A9C59A"
PATH = "#C98A12"
SPRINKLER = "#0F9FC4"

FIELD_COLORS = {"white": "#C9C2B2", "red": "#E0705F", "blue": "#4F8FD9"}


class Fonts:
    """Named fonts, made once a Tk root exists."""

    def __init__(self, root: tk.Misc):
        families = set(tkfont.families(root))
        if sys.platform == "win32":
            body, head = "Segoe UI", "Segoe UI Semibold"
            mono = "Consolas"
        elif sys.platform == "darwin":
            body = head = "Helvetica Neue"
            mono = "Menlo"
        else:
            body = head = next((f for f in ("Inter", "Cantarell", "DejaVu Sans")
                                if f in families), "TkDefaultFont")
            mono = "DejaVu Sans Mono" if "DejaVu Sans Mono" in families else "TkFixedFont"
        if head not in families:
            head = body
        self.body = tkfont.Font(root, family=body, size=10)
        self.small = tkfont.Font(root, family=body, size=9)
        self.bold = tkfont.Font(root, family=head, size=10, weight="bold")
        self.label = tkfont.Font(root, family=head, size=8, weight="bold")
        self.h1 = tkfont.Font(root, family=head, size=18, weight="bold")
        self.h2 = tkfont.Font(root, family=head, size=13, weight="bold")
        self.big = tkfont.Font(root, family=head, size=17, weight="bold")
        self.stat = tkfont.Font(root, family=head, size=16, weight="bold")
        self.brand = tkfont.Font(root, family=head, size=12, weight="bold")
        self.mono = tkfont.Font(root, family=mono, size=9)


F: Fonts  # set by init()


def init(root: tk.Misc) -> Fonts:
    """Create the fonts and style the ttk widgets we still use."""
    global F
    from tkinter import ttk

    F = Fonts(root)
    root.configure(bg=BG)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TCombobox", fieldbackground=CARD, background=CARD, foreground=TEXT,
                    bordercolor=BTN_BORDER, lightcolor=CARD, darkcolor=CARD,
                    arrowcolor=MUTED, padding=4)
    style.map("TCombobox", fieldbackground=[("readonly", CARD)],
              bordercolor=[("focus", HONEY)])
    root.option_add("*TCombobox*Listbox.background", CARD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACTIVE_BG)
    root.option_add("*TCombobox*Listbox.selectForeground", TEXT)
    root.option_add("*TCombobox*Listbox.font", F.body)
    style.configure("Honey.Horizontal.TScale", background=HONEY, troughcolor=TRACK,
                    bordercolor=BTN_BORDER, lightcolor=HONEY, darkcolor=HONEY,
                    sliderthickness=16, gripcount=0)
    style.configure("Vertical.TScrollbar", background=NAV, troughcolor=BG,
                    bordercolor=BG, arrowcolor=MUTED, lightcolor=NAV, darkcolor=NAV)
    return F
