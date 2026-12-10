"""Reusable widgets.  Plain ``tk`` for containers (cheap), ``ttk`` for controls."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Iterable, Sequence

from . import theme as T


# --------------------------------------------------------------------------- #
# Layout helpers
# --------------------------------------------------------------------------- #
class Card(tk.Frame):
    """A bordered panel with a title row and a body you can pack into."""

    def __init__(
        self,
        parent: tk.Misc,
        title: str = "",
        *,
        subtitle: str = "",
        padding: int = 16,
        accent: str | None = None,
    ) -> None:
        super().__init__(
            parent,
            bg=T.PANEL,
            highlightthickness=1,
            highlightbackground=T.BORDER,
            highlightcolor=T.BORDER,
        )
        self._pad = padding
        self.header = tk.Frame(self, bg=T.PANEL)
        self.header.pack(fill="x", padx=padding, pady=(padding, 0 if subtitle else 10))

        self.title_var = tk.StringVar(value=title)
        self.subtitle_var = tk.StringVar(value=subtitle)
        self.title_label = tk.Label(
            self.header,
            textvariable=self.title_var,
            bg=T.PANEL,
            fg=T.FG,
            font=T.fonts(self)["h3"],
            anchor="w",
        )
        self.title_label.pack(side="left")

        if subtitle:
            self.subtitle_label = tk.Label(
                self.header,
                textvariable=self.subtitle_var,
                bg=T.PANEL,
                fg=T.MUTED,
                font=T.fonts(self)["small"],
                anchor="w",
            )
            self.subtitle_label.pack(side="left", padx=(10, 0))

        self.actions = tk.Frame(self.header, bg=T.PANEL)
        self.actions.pack(side="right")
        self.actions._ocstudio_transient = True  # utility container, not audited

        if accent:
            bar = tk.Frame(self, bg=accent, height=2)
            bar.pack(fill="x", padx=padding, pady=(8, 0))

        self.body = tk.Frame(self, bg=T.PANEL)
        self.body.pack(fill="both", expand=True, padx=padding, pady=(10, padding))

    def set_title(self, text: str) -> None:
        self.title_var.set(text)


class ScrollFrame(tk.Frame):
    """A vertically scrollable container.

    The mouse wheel is bound only while the pointer is inside, so nested
    scroll areas don't steal wheel events from each other.
    """

    def __init__(self, parent: tk.Misc, *, bg: str = T.BG) -> None:
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, borderwidth=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.inner = tk.Frame(self.canvas, bg=bg)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

    def _on_inner_configure(self, _event: tk.Event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _bind_wheel(self, _event: tk.Event) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)
        self.canvas.bind_all("<Button-4>", self._on_wheel)
        self.canvas.bind_all("<Button-5>", self._on_wheel)

    def _unbind_wheel(self, _event: tk.Event) -> None:
        self.canvas.unbind_all("<MouseWheel>")
        self.canvas.unbind_all("<Button-4>")
        self.canvas.unbind_all("<Button-5>")

    def _on_wheel(self, event: tk.Event) -> None:
        if getattr(event, "num", None) == 4:
            delta = -1
        elif getattr(event, "num", None) == 5:
            delta = 1
        else:
            delta = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(delta, "units")

    def scroll_to_top(self) -> None:
        self.canvas.yview_moveto(0.0)


class Divider(tk.Frame):
    def __init__(self, parent: tk.Misc, *, color: str = T.BORDER_SOFT, pad: int = 0) -> None:
        super().__init__(parent, bg=color, height=1)
        if pad:
            self.pack_configure(pady=pad)


def section_label(parent: tk.Misc, text: str, *, bg: str = T.BG) -> tk.Label:
    return tk.Label(
        parent,
        text=text.upper(),
        bg=bg,
        fg=T.DIM,
        font=T.fonts(parent)["tiny"],
        anchor="w",
    )


# --------------------------------------------------------------------------- #
# Data display
# --------------------------------------------------------------------------- #
class StatTile(tk.Frame):
    """A KPI block: label, big value, optional caption."""

    def __init__(
        self,
        parent: tk.Misc,
        label: str,
        value: str = "—",
        caption: str = "",
        *,
        color: str = T.ACCENT,
    ) -> None:
        super().__init__(parent, bg=T.PANEL)
        self._color = color
        self.bar = tk.Frame(self, bg=color, height=3)
        self.bar.pack(fill="x")
        body = tk.Frame(self, bg=T.PANEL)
        body.pack(fill="both", expand=True, padx=14, pady=(10, 12))

        self.label = tk.Label(
            body, text=label.upper(), bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"], anchor="w"
        )
        self.label.pack(fill="x")
        self.value_var = tk.StringVar(value=value)
        self.value_label = tk.Label(
            body,
            textvariable=self.value_var,
            bg=T.PANEL,
            fg=T.FG,
            font=T.fonts(self)["h1"],
            anchor="w",
        )
        self.value_label.pack(fill="x", pady=(2, 0))
        self.caption_var = tk.StringVar(value=caption)
        self.caption = tk.Label(
            body,
            textvariable=self.caption_var,
            bg=T.PANEL,
            fg=T.MUTED,
            font=T.fonts(self)["small"],
            anchor="w",
        )
        self.caption.pack(fill="x")

    def set(self, value: str, caption: str | None = None, color: str | None = None) -> None:
        self.value_var.set(value)
        if caption is not None:
            self.caption_var.set(caption)
        if color is not None:
            self._color = color
            self.bar.configure(bg=color)


class Badge(tk.Label):
    """A small pill label, e.g. ``FULL`` / ``connected``."""

    def __init__(self, parent: tk.Misc, text: str = "", *, kind: str = "muted", bg: str | None = None) -> None:
        color = T.KIND_COLORS.get(kind, T.MUTED)
        super().__init__(
            parent,
            text=text,
            bg=bg or T.PANEL_ALT,
            fg=color,
            font=T.fonts(parent)["tiny"],
            padx=8,
            pady=2,
        )

    def set(self, text: str, kind: str = "muted") -> None:
        self.configure(text=text, fg=T.KIND_COLORS.get(kind, T.MUTED))


class Dot(tk.Canvas):
    """A coloured status dot."""

    def __init__(self, parent: tk.Misc, color: str = T.MUTED, size: int = 10, bg: str = T.PANEL) -> None:
        super().__init__(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
        self._size = size
        self._dot = self.create_oval(1, 1, size - 1, size - 1, fill=color, outline="")

    def set_color(self, color: str) -> None:
        self.itemconfigure(self._dot, fill=color)


class SearchBar(tk.Frame):
    """Entry with placeholder text and a debounced clear button."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        placeholder: str = "Search…",
        on_change: Callable[[str], None] | None = None,
        width: int = 34,
        bg: str = T.PANEL,
    ) -> None:
        super().__init__(parent, bg=bg)
        self._placeholder = placeholder
        self._on_change = on_change
        self._showing_placeholder = False
        self.var = tk.StringVar()
        self.entry = ttk.Entry(self, textvariable=self.var, width=width)
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<KeyRelease>", self._changed)
        self.entry.bind("<FocusIn>", self._on_focus)
        self.entry.bind("<Escape>", lambda _e: self.clear())
        self._show_placeholder()

    def _show_placeholder(self) -> None:
        if not self.var.get():
            self._showing_placeholder = True
            self.entry.configure(foreground=T.DIM)
            self.var.set(self._placeholder)

    def _on_focus(self, _event: tk.Event | None = None) -> None:
        """Drop the placeholder the moment the field is focused or edited."""
        if self._showing_placeholder:
            self._showing_placeholder = False
            self.entry.configure(foreground=T.FG)
            self.var.set("")

    def _changed(self, _event: tk.Event | None = None) -> None:
        if self._showing_placeholder:
            # Edited without a focus event (e.g. paste): strip the placeholder
            # instead of silently appending to it.
            self._showing_placeholder = False
            self.entry.configure(foreground=T.FG)
            current = self.var.get()
            if current == self._placeholder:
                self.var.set("")
                return
            if self._placeholder in current:
                self.var.set(current.replace(self._placeholder, "", 1))
        if self._on_change:
            self._on_change(self.value)

    def clear(self) -> None:
        self._showing_placeholder = False
        self.var.set("")
        self.entry.configure(foreground=T.FG)
        if self._on_change:
            self._on_change("")

    @property
    def value(self) -> str:
        if self._showing_placeholder:
            return ""
        return self.var.get().strip()

    def bind_submit(self, callback: Callable[[], None]) -> None:
        self.entry.bind("<Return>", lambda _e: callback())


def make_tree(
    parent: tk.Misc,
    columns: Sequence[tuple[str, str, int, str]],
    *,
    height: int = 12,
    selectmode: str = "browse",
) -> tuple[ttk.Treeview, ttk.Scrollbar]:
    """Create a configured Treeview with scrollbars (packed into *parent*).

    A horizontal scrollbar appears only when the columns cannot fit, so narrow
    windows never hide data without a way to reach it.
    """
    frame = tk.Frame(parent, bg=T.PANEL)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)

    keys = [c[0] for c in columns]
    tree = ttk.Treeview(
        frame, columns=keys, show="headings", height=height, selectmode=selectmode
    )
    required = 0
    for key, heading, width, anchor in columns:
        tree.heading(key, text=heading, anchor=anchor)
        tree.column(key, width=width, minwidth=40, anchor=anchor, stretch=(key == keys[-1]))
        required += width

    vscroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    hscroll = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=vscroll.set, xscrollcommand=hscroll.set)

    tree.grid(row=0, column=0, sticky="nsew")
    vscroll.grid(row=0, column=1, sticky="ns")
    hscroll.grid(row=1, column=0, columnspan=2, sticky="ew")
    hscroll.grid_remove()

    def _sync_hscroll(_event: tk.Event | None = None) -> None:
        try:
            available = tree.winfo_width()
        except tk.TclError:
            return
        if available <= 1:  # not laid out yet
            return
        overflow = required > available
        try:
            if overflow and not hscroll.winfo_ismapped():
                hscroll.grid()
            elif not overflow and hscroll.winfo_ismapped():
                hscroll.grid_remove()
                tree.xview_moveto(0)
        except tk.TclError:
            return

    def _sync_soon(_event: tk.Event | None = None) -> None:
        _sync_hscroll()
        try:
            # Layout settles over a few frames; re-check afterwards so the bar
            # never sticks around after a resize.
            tree.after(180, _sync_hscroll)
            tree.after(420, _sync_hscroll)
        except tk.TclError:
            pass

    tree.bind("<Configure>", _sync_soon)
    tree.bind("<Map>", _sync_soon)

    tree.tag_configure("ok", foreground=T.GREEN)
    tree.tag_configure("warn", foreground=T.ORANGE)
    tree.tag_configure("error", foreground=T.RED)
    tree.tag_configure("muted", foreground=T.MUTED)
    tree.tag_configure("accent", foreground=T.ACCENT)
    return tree, vscroll


class MonoText(tk.Frame):
    """A styled text editor with an optional read-only mode and cursor strip."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        height: int = 18,
        wrap: str = "none",
        readonly: bool = False,
        show_cursor: bool = False,
        bg: str = T.PANEL,
    ) -> None:
        super().__init__(parent, bg=bg, highlightthickness=1, highlightbackground=T.BORDER)
        self._edit = tk.Frame(self, bg=bg)
        self._edit.columnconfigure(0, weight=1)
        self._edit.rowconfigure(0, weight=1)

        self.text = tk.Text(self._edit, height=height, width=40, wrap=wrap)
        T.style_text(self.text, mono=True, wrap=wrap)
        self.scroll = ttk.Scrollbar(self._edit, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=self.scroll.set)
        self.scroll.grid(row=0, column=1, sticky="ns")
        self.text.grid(row=0, column=0, sticky="nsew")

        self.hscroll: ttk.Scrollbar | None = None
        if wrap == "none":
            self.hscroll = ttk.Scrollbar(self._edit, orient="horizontal", command=self.text.xview)
            self.text.configure(xscrollcommand=self.hscroll.set)
            self.hscroll.grid(row=1, column=0, sticky="ew")
            self.hscroll.grid_remove()
            self.text.bind("<Configure>", lambda _e: self._sync_hscroll())
            self.text.bind("<KeyRelease>", lambda _e: self._sync_hscroll(), add="+")

        self.cursor_var: tk.StringVar | None = None
        if show_cursor:
            strip = tk.Frame(self, bg=T.PANEL_ALT)
            strip.pack(side="bottom", fill="x")
            self.cursor_var = tk.StringVar(value="Ln 1, Col 1")
            tk.Label(
                strip,
                textvariable=self.cursor_var,
                bg=T.PANEL_ALT,
                fg=T.MUTED,
                font=T.fonts(self)["tiny"],
                anchor="e",
                padx=8,
                pady=2,
            ).pack(side="right")
            self.text.bind("<KeyRelease>", self._update_cursor)
            self.text.bind("<ButtonRelease-1>", self._update_cursor)

        # Packed last so the cursor strip keeps its row even when the editor is
        # squeezed by a small window (the text area absorbs the shrink).
        self._edit.pack(fill="both", expand=True)

        if readonly:
            self.set_readonly(True)

    def _update_cursor(self, _event: tk.Event | None = None) -> None:
        if not self.cursor_var:
            return
        line, col = self.text.index("insert").split(".")
        self.cursor_var.set(f"Ln {line}, Col {int(col) + 1}")

    def set_readonly(self, readonly: bool) -> None:
        self.text.configure(state="disabled" if readonly else "normal", cursor="arrow" if readonly else "xterm")

    def _sync_hscroll(self) -> None:
        if self.hscroll is None:
            return
        try:
            _first, last = self.text.xview()
            if last < 0.999 and not self.hscroll.winfo_ismapped():
                self.hscroll.grid()
            elif last >= 0.999 and self.hscroll.winfo_ismapped():
                self.hscroll.grid_remove()
                self.text.xview_moveto(0)
        except tk.TclError:
            pass

    def set_text(self, value: str) -> None:
        ro = str(self.text.cget("state")) == "disabled"
        if ro:
            self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", value)
        self.text.xview_moveto(0)
        self.text.yview_moveto(0)
        if ro:
            self.text.configure(state="disabled")
        try:
            self.text.after_idle(self._sync_hscroll)
        except tk.TclError:
            pass

    def get_text(self) -> str:
        return self.text.get("1.0", "end-1c")


class Spinner(tk.Label):
    """A tiny ASCII spinner driven by ``after`` (no threads)."""

    FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
    FALLBACK = ("|", "/", "-", "\\")

    def __init__(self, parent: tk.Misc, *, bg: str = T.BG, fg: str = T.ACCENT) -> None:
        super().__init__(parent, text="", bg=bg, fg=fg, font=T.fonts(parent)["body_bold"], width=2)
        self._index = 0
        self._job: str | None = None
        self._frames = self.FRAMES
        self._running = False

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._tick()

    def _tick(self) -> None:
        if not self._running:
            return
        self.configure(text=self._frames[self._index % len(self._frames)])
        self._index += 1
        self._job = self.after(110, self._tick)

    def stop(self) -> None:
        self._running = False
        if self._job:
            try:
                self.after_cancel(self._job)
            except (tk.TclError, ValueError):
                pass
            self._job = None
        self.configure(text="")


def empty_state(parent: tk.Misc, title: str, hint: str = "", *, bg: str = T.PANEL) -> tk.Frame:
    frame = tk.Frame(parent, bg=bg)
    tk.Label(frame, text=title, bg=bg, fg=T.MUTED, font=T.fonts(parent)["body_bold"]).pack(pady=(28, 4))
    if hint:
        tk.Label(
            frame,
            text=hint,
            bg=bg,
            fg=T.DIM,
            font=T.fonts(parent)["small"],
            wraplength=460,
            justify="center",
        ).pack(pady=(0, 28))
    return frame


def kv_row(parent: tk.Misc, key: str, value: str, *, bg: str = T.PANEL, mono: bool = False) -> tk.Frame:
    row = tk.Frame(parent, bg=bg)
    tk.Label(row, text=key, bg=bg, fg=T.DIM, font=T.fonts(parent)["small"], anchor="w", width=18).pack(
        side="left"
    )
    tk.Label(
        row,
        text=value or "—",
        bg=bg,
        fg=T.FG_SOFT,
        font=T.fonts(parent)["mono_small" if mono else "body"],
        anchor="w",
        justify="left",
    ).pack(side="left", fill="x", expand=True)
    return row


def copy_to_clipboard(widget: tk.Misc, text: str) -> None:
    try:
        widget.clipboard_clear()
        widget.clipboard_append(text)
    except tk.TclError:  # pragma: no cover
        pass


def iter_grid(len_items: int, columns: int) -> Iterable[tuple[int, int]]:
    for index in range(len_items):
        yield divmod(index, columns)
