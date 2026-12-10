"""Visual theme: a gruvbox-dark palette applied to ttk + tk widgets.

Using the ``clam`` ttk theme is what allows full colour control on every
platform; the platform-native ttk themes ignore most colour options.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

# Palette
BG = "#1b1b1b"
BG_ALT = "#141414"
SIDEBAR = "#131313"
PANEL = "#252525"
PANEL_ALT = "#2e2e2e"
PANEL_HOVER = "#363636"
BORDER = "#3c3836"
BORDER_SOFT = "#2f2f2f"
FG = "#ebdbb2"
FG_SOFT = "#d5c4a1"
MUTED = "#a89984"
DIM = "#7c6f64"
ACCENT = "#fabd2f"
ACCENT_SOFT = "#d79921"
AQUA = "#83a598"
GREEN = "#b8bb26"
RED = "#fb4934"
ORANGE = "#fe8019"
PURPLE = "#d3869b"
BLUE = "#83a598"

FONT_FAMILY = "Segoe UI"
MONO_FAMILY = "Consolas"

THEME = {
    "bg": BG,
    "bg_alt": BG_ALT,
    "sidebar": SIDEBAR,
    "panel": PANEL,
    "panel_alt": PANEL_ALT,
    "panel_hover": PANEL_HOVER,
    "border": BORDER,
    "border_soft": BORDER_SOFT,
    "fg": FG,
    "fg_soft": FG_SOFT,
    "muted": MUTED,
    "dim": DIM,
    "accent": ACCENT,
    "accent_soft": ACCENT_SOFT,
    "aqua": AQUA,
    "green": GREEN,
    "red": RED,
    "orange": ORANGE,
    "purple": PURPLE,
    "blue": BLUE,
}

#: Status colours used by badges, toasts and status dots.
KIND_COLORS = {
    "ok": GREEN,
    "success": GREEN,
    "warn": ORANGE,
    "warning": ORANGE,
    "error": RED,
    "danger": RED,
    "info": AQUA,
    "accent": ACCENT,
    "muted": MUTED,
}


def fonts(root: tk.Misc) -> dict[str, tkfont.Font]:
    """Create (once) and return the app's named fonts."""
    cache = getattr(root, "_ocstudio_fonts", None)
    if cache:
        return cache
    available = set(tkfont.families(root))
    family = FONT_FAMILY if FONT_FAMILY in available else "TkDefaultFont"
    mono = MONO_FAMILY if MONO_FAMILY in available else "TkFixedFont"
    created = {
        "body": tkfont.Font(root=root, family=family, size=10),
        "body_bold": tkfont.Font(root=root, family=family, size=10, weight="bold"),
        "small": tkfont.Font(root=root, family=family, size=9),
        "tiny": tkfont.Font(root=root, family=family, size=8),
        "h1": tkfont.Font(root=root, family=family, size=21, weight="bold"),
        "h2": tkfont.Font(root=root, family=family, size=14, weight="bold"),
        "h3": tkfont.Font(root=root, family=family, size=11, weight="bold"),
        "mono": tkfont.Font(root=root, family=mono, size=10),
        "mono_small": tkfont.Font(root=root, family=mono, size=9),
        "mono_bold": tkfont.Font(root=root, family=mono, size=10, weight="bold"),
    }
    setattr(root, "_ocstudio_fonts", created)
    return created


def apply(root: tk.Tk) -> ttk.Style:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:  # pragma: no cover - unusual build
        pass

    f = fonts(root)

    root.configure(bg=BG)
    root.option_add("*Font", f["body"])
    root.option_add("*selectBackground", ACCENT_SOFT)
    root.option_add("*selectForeground", BG)
    root.option_add("*TCombobox*Listbox.background", PANEL_ALT)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT_SOFT)
    root.option_add("*TCombobox*Listbox.selectForeground", BG)
    root.option_add("*TCombobox*Listbox.font", f["body"])

    style.configure(".", background=BG, foreground=FG, font=f["body"], borderwidth=0)
    style.configure("TFrame", background=BG)
    style.configure("Panel.TFrame", background=PANEL)
    style.configure("Sidebar.TFrame", background=SIDEBAR)
    style.configure("TLabel", background=BG, foreground=FG, font=f["body"])
    style.configure("Panel.TLabel", background=PANEL, foreground=FG)
    style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=f["small"])
    style.configure("PanelMuted.TLabel", background=PANEL, foreground=MUTED, font=f["small"])
    style.configure("Heading.TLabel", background=BG, foreground=FG, font=f["h2"])
    style.configure("SubHeading.TLabel", background=PANEL, foreground=FG_SOFT, font=f["h3"])
    style.configure("Value.TLabel", background=PANEL, foreground=FG, font=f["h1"])

    # Buttons -------------------------------------------------------------- #
    style.configure(
        "TButton",
        background=PANEL_ALT,
        foreground=FG,
        borderwidth=0,
        focuscolor=BG,
        padding=(12, 6),
        font=f["body"],
    )
    style.map(
        "TButton",
        background=[("pressed", BORDER), ("active", PANEL_HOVER), ("disabled", PANEL)],
        foreground=[("disabled", DIM)],
    )
    style.configure(
        "Accent.TButton",
        background=ACCENT_SOFT,
        foreground="#1b1b1b",
        font=f["body_bold"],
        padding=(14, 7),
    )
    style.map(
        "Accent.TButton",
        background=[("pressed", ACCENT), ("active", ACCENT), ("disabled", PANEL_ALT)],
        foreground=[("disabled", DIM)],
    )
    style.configure(
        "Ghost.TButton", background=PANEL, foreground=MUTED, padding=(10, 5)
    )
    style.map(
        "Ghost.TButton",
        background=[("active", PANEL_HOVER), ("pressed", BORDER)],
        foreground=[("active", FG)],
    )
    style.configure("Danger.TButton", background=PANEL_ALT, foreground=RED, padding=(10, 6))
    style.map("Danger.TButton", background=[("active", "#4a2222")], foreground=[("active", RED)])
    style.configure("Link.TButton", background=BG, foreground=AQUA, padding=(4, 2))
    style.map("Link.TButton", background=[("active", BG)], foreground=[("active", ACCENT)])

    # Inputs --------------------------------------------------------------- #
    style.configure(
        "TEntry",
        fieldbackground=PANEL_ALT,
        foreground=FG,
        insertcolor=FG,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
        borderwidth=1,
        padding=(8, 5),
    )
    style.map(
        "TEntry",
        fieldbackground=[("disabled", PANEL), ("readonly", PANEL)],
        bordercolor=[("focus", ACCENT_SOFT)],
    )
    style.configure(
        "TCombobox",
        fieldbackground=PANEL_ALT,
        background=PANEL_ALT,
        foreground=FG,
        arrowcolor=MUTED,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
        padding=(8, 5),
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", PANEL_ALT), ("disabled", PANEL)],
        foreground=[("disabled", DIM)],
        bordercolor=[("focus", ACCENT_SOFT)],
        arrowcolor=[("active", FG)],
    )
    style.configure(
        "TCheckbutton",
        background=PANEL,
        foreground=FG_SOFT,
        focuscolor=PANEL,
        indicatorcolor=PANEL_ALT,
        padding=(2, 3),
    )
    style.map(
        "TCheckbutton",
        background=[("active", PANEL)],
        indicatorcolor=[("selected", ACCENT_SOFT), ("active", BORDER)],
        foreground=[("active", FG)],
    )
    style.configure("TSeparator", background=BORDER_SOFT)

    # Treeview ------------------------------------------------------------- #
    style.configure(
        "Treeview",
        background=PANEL,
        fieldbackground=PANEL,
        foreground=FG_SOFT,
        borderwidth=0,
        rowheight=27,
        font=f["body"],
    )
    style.map(
        "Treeview",
        background=[("selected", ACCENT_SOFT)],
        foreground=[("selected", "#1b1b1b")],
    )
    style.configure(
        "Treeview.Heading",
        background=PANEL_ALT,
        foreground=MUTED,
        relief="flat",
        borderwidth=0,
        font=f["small"],
        padding=(6, 6),
    )
    style.map(
        "Treeview.Heading",
        background=[("active", PANEL_HOVER)],
        foreground=[("active", FG)],
    )

    # Scrollbars ----------------------------------------------------------- #
    for orient, name in (("vertical", "Vertical.TScrollbar"), ("horizontal", "Horizontal.TScrollbar")):
        style.configure(
            name,
            background=PANEL_ALT,
            troughcolor=BG,
            bordercolor=BG,
            arrowcolor=MUTED,
            darkcolor=PANEL_ALT,
            lightcolor=PANEL_ALT,
            gripcount=0,
            arrowsize=12,
        )
        style.map(name, background=[("active", BORDER)], arrowcolor=[("active", FG)])

    # Notebook (used for the settings tabs) -------------------------------- #
    style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 4, 0, 0))
    style.configure(
        "TNotebook.Tab",
        background=PANEL,
        foreground=MUTED,
        padding=(16, 8),
        borderwidth=0,
        font=f["small"],
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", PANEL_ALT), ("active", PANEL_HOVER)],
        foreground=[("selected", ACCENT), ("active", FG)],
    )

    style.configure("TLabelframe", background=PANEL, foreground=MUTED, borderwidth=1, bordercolor=BORDER)
    style.configure("TLabelframe.Label", background=PANEL, foreground=MUTED, font=f["small"])

    style.configure(
        "TProgressbar", background=ACCENT_SOFT, troughcolor=PANEL_ALT, borderwidth=0, thickness=4
    )

    return style


def style_text(widget: tk.Text, *, mono: bool = True, wrap: str = "none") -> None:
    """Apply the editor look to a ``tk.Text``."""
    root = widget.winfo_toplevel()
    f = fonts(root)
    widget.configure(
        background=PANEL,
        foreground=FG_SOFT,
        insertbackground=ACCENT,
        selectbackground=ACCENT_SOFT,
        selectforeground="#1b1b1b",
        inactiveselectbackground=BORDER,
        font=f["mono"] if mono else f["body"],
        relief="flat",
        borderwidth=0,
        highlightthickness=0,
        wrap=wrap,
        undo=True,
        padx=14,
        pady=12,
        tabs=("3c",),
    )
