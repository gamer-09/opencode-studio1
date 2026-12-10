"""Debug screen: every CLI call, async job and failure in one readable place.

The page is intentionally plain: a table of events, a filter bar, and the full
output for the selected event.  It is fed by :mod:`ocstudio.debug`, which the
rest of the app writes to as it works.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .. import debug, paths, theme as T
from ..widgets import Badge, Card, MonoText, SearchBar, make_tree

PAD = 26
LEVELS = ["All", *debug.LEVELS]
SOURCES = ["All", "cli", "spawn", "async", "app", "ui", "config"]


class DebugView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app
        self._job: str | None = None
        self._last_seq = 0
        self._rows: dict[str, debug.Entry] = {}
        self._entries: list[debug.Entry] = []
        self._polling = True

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        card = Card(self, "Event log", subtitle="commands, timings and errors")
        card.grid(row=0, column=0, sticky="nsew", padx=PAD, pady=(10, PAD))

        ttk.Button(card.actions, text="Clear", style="Ghost.TButton",
                   command=self._clear).pack(side="right", padx=(0, 8))
        ttk.Button(card.actions, text="Copy all", style="Ghost.TButton",
                   command=self._copy_all).pack(side="right")
        self.count_badge = Badge(card.actions, "—", kind="muted", bg=T.PANEL)
        self.count_badge.pack(side="right", padx=(0, 10))

        toolbar = tk.Frame(card.body, bg=T.PANEL)
        toolbar.pack(fill="x", pady=(0, 10))

        self.search = SearchBar(
            toolbar, placeholder="Filter events…",
            on_change=lambda _v: self._rebuild(force=True), width=30
        )
        self.search.pack(side="left")

        tk.Label(toolbar, text="Level", bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["small"]).pack(side="left", padx=(12, 6))
        self.level_var = tk.StringVar(value="All")
        level = ttk.Combobox(toolbar, textvariable=self.level_var, state="readonly",
                             width=9, values=LEVELS)
        level.pack(side="left")
        level.bind("<<ComboboxSelected>>", lambda _e: self._rebuild(force=True))

        tk.Label(toolbar, text="Source", bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["small"]).pack(side="left", padx=(12, 6))
        self.source_var = tk.StringVar(value="All")
        source = ttk.Combobox(toolbar, textvariable=self.source_var, state="readonly",
                              width=9, values=SOURCES)
        source.pack(side="left")
        source.bind("<<ComboboxSelected>>", lambda _e: self._rebuild(force=True))

        self.pause_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(toolbar, text="Pause", variable=self.pause_var,
                        command=self._toggle_pause).pack(side="left", padx=(14, 0))

        self.flags_var = tk.BooleanVar(value=debug.opencode_flags_enabled())
        ttk.Checkbutton(
            toolbar,
            text="Verbose OpenCode",
            variable=self.flags_var,
            command=self._toggle_flags,
        ).pack(side="left", padx=(10, 0))

        # Track current filter values so we can force a rebuild when they change.
        self._last_level = None
        self._last_source = None
        self._last_query = None

        self.tree, _ = make_tree(
            card.body,
            [
                ("time", "TIME", 80, "w"),
                ("level", "LEVEL", 70, "w"),
                ("source", "SOURCE", 80, "w"),
                ("message", "WHAT HAPPENED", 560, "w"),
                ("took", "TOOK", 70, "e"),
            ],
            height=9,
        )
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_detail())

        detail_bar = tk.Frame(card.body, bg=T.PANEL)
        detail_bar.pack(fill="x", pady=(12, 4))
        self.detail_title = tk.Label(
            detail_bar, text="Select an event to see the full command output",
            bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"], anchor="w",
        )
        self.detail_title.pack(side="left", fill="x", expand=True)
        ttk.Button(detail_bar, text="Open log file", style="Link.TButton",
                   command=self._open_log).pack(side="right")

        self.detail = MonoText(card.body, height=5, wrap="word", readonly=True)
        self.detail.pack(fill="both", expand=True)

        self.info = tk.Label(
            card.body,
            text=f"Log file: {paths.pretty_path(debug.studio_log_path())}",
            bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"], anchor="w",
        )
        self.info.pack(fill="x", pady=(8, 0))

        self.bind("<Destroy>", self._on_destroy)

    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        self.flags_var.set(debug.opencode_flags_enabled())
        self._rebuild(force=True)
        self._schedule()

    def on_boot(self) -> None:
        self._rebuild(force=True)

    # ------------------------------------------------------------------ #
    def _schedule(self) -> None:
        self._cancel()
        if not self._polling:
            return
        try:
            self._job = self.after(900, self._tick)
        except tk.TclError:
            self._job = None

    def _tick(self) -> None:
        self._job = None
        if not self.winfo_exists():
            return
        if self.winfo_ismapped() and not self.pause_var.get():
            self._rebuild()
        self._schedule()

    def _toggle_pause(self) -> None:
        self._polling = not self.pause_var.get()
        if self._polling:
            self._rebuild(force=True)
            self._schedule()

    def _cancel(self) -> None:
        if self._job:
            try:
                self.after_cancel(self._job)
            except (tk.TclError, ValueError):
                pass
            self._job = None

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self:
            self._cancel()

    # ------------------------------------------------------------------ #
    def _filtered(self) -> list[debug.Entry]:
        level = self.level_var.get()
        source = self.source_var.get()
        query = self.search.value.lower()
        result: list[debug.Entry] = []
        for entry in self._entries:
            if level != "All" and entry.level != level:
                continue
            if source != "All" and entry.source != source:
                continue
            if query and query not in (
                f"{entry.message} {entry.source} {entry.level} {entry.detail}"
            ).lower():
                continue
            result.append(entry)
        return result

    def _rebuild(self, *, force: bool = False) -> None:
        entries = debug.entries()
        latest = entries[-1].seq if entries else 0

        # A filter change must always refresh the table, even when no new
        # events have arrived since the last rebuild.
        level = self.level_var.get()
        source = self.source_var.get()
        query = self.search.value.lower()
        filters_changed = (
            level != self._last_level
            or source != self._last_source
            or query != self._last_query
        )
        self._last_level = level
        self._last_source = source
        self._last_query = query

        if not force and not filters_changed and latest == self._last_seq:
            return
        self._entries = entries
        self._last_seq = latest

        rows = self._filtered()[-900:]
        tree = self.tree
        tree.delete(*tree.get_children())
        self._rows.clear()
        for entry in rows:
            iid = str(entry.seq)
            tag = {
                "ERROR": "error",
                "WARN": "warn",
                "DEBUG": "muted",
                "TRACE": "muted",
            }.get(entry.level, "")
            tree.insert(
                "",
                "end",
                iid=iid,
                values=(entry.clock, entry.level, entry.source, entry.message, entry.millis),
                tags=(tag,) if tag else (),
            )
            self._rows[iid] = entry
        if rows:
            try:
                tree.yview_moveto(1.0)
            except tk.TclError:
                pass

        counts = debug.counts()
        errors = counts.get("ERROR", 0)
        warns = counts.get("WARN", 0)
        self.count_badge.set(
            f"{len(rows)} shown · {errors} err · {warns} warn",
            "error" if errors else "warn" if warns else "muted",
        )
        env = dict(debug.describe_environment())
        self.info.configure(
            text=f"Verbose {env.get('verbose')} · OpenCode debug output {env.get('openCode flags')} · "
            f"log: {paths.pretty_path(debug.studio_log_path())}"
        )

    # ------------------------------------------------------------------ #
    def _selected(self) -> debug.Entry | None:
        selection = self.tree.selection()
        return self._rows.get(selection[0]) if selection else None

    def _show_detail(self) -> None:
        entry = self._selected()
        if entry is None:
            return
        self.detail_title.configure(
            text=f"{entry.clock}  {entry.level}  {entry.source}"
            + (f"  ·  {entry.millis}" if entry.millis else ""),
            fg=T.MUTED,
        )
        self.detail.set_text(entry.detail or entry.message)

    def _clear(self) -> None:
        debug.clear()
        self._last_seq = 0
        self._rebuild(force=True)
        self.detail.set_text("")
        self.detail_title.configure(text="Select an event to see the full command output", fg=T.DIM)
        self.app.toast("Debug log cleared", "info")

    def _copy_all(self) -> None:
        rows = self._filtered()
        text = "\n".join(
            f"{e.clock} {e.level:<5} {e.source:<6} {e.message}" for e in rows
        )
        try:
            self.app.clipboard_clear()
            self.app.clipboard_append(text)
            self.app.toast(f"Copied {len(rows)} events", "ok")
        except tk.TclError:
            pass

    def _toggle_flags(self) -> None:
        debug.set_opencode_flags(self.flags_var.get())
        self.app.ocli.clear_cache()
        debug.info(
            "app",
            f"OpenCode debug output {'enabled' if self.flags_var.get() else 'disabled'}",
        )
        self.info.configure(
            text=f"Verbose {dict(debug.describe_environment()).get('verbose')} · OpenCode debug output "
            f"{'on' if self.flags_var.get() else 'off'} · log: "
            f"{paths.pretty_path(debug.studio_log_path())}"
        )
        self.app.toast(
            "OpenCode debug flags on — refresh a view to see the extra output"
            if self.flags_var.get()
            else "OpenCode debug flags off",
            "info",
        )

    def _open_log(self) -> None:
        self.app._open_dir(debug.studio_log_path().parent)
