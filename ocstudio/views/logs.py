"""Log viewer that turns OpenCode's log lines into readable rows.

The raw file is a stream of ``key=value`` lines that is frequently tens of
megabytes and held open by the server.  We read a bounded slice from the end,
parse each line into *time / level / role / message*, and show it as a table —
so the answer to "what is it doing?" is one glance, not one wall of text.

The original line is always available in the details pane, and secrets are
masked by default.
"""

from __future__ import annotations

import re
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk

from .. import parsers, paths, theme as T
from ..widgets import Badge, Card, MonoText, SearchBar, make_tree

PAD = 26
TAIL_BYTES = 500_000
MAX_LINES = 3000
MAX_ROWS = 1200
LEVEL_RE = re.compile(r"level=([A-Za-z]+)")
ROLE_RE = re.compile(r"role=([A-Za-z_-]+)")

REDACTIONS = [
    (re.compile(r"(cred_[A-Za-z0-9]{6,})"), "cred_…"),
    (re.compile(r"(sk-[A-Za-z0-9]{10,})"), "sk-…"),
    (re.compile(r"(ghp_[A-Za-z0-9]{10,})"), "ghp-…"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{8,}"), r"\1…"),
    (re.compile(r"(password=)[^\s\"]+"), r"\1…"),
    (re.compile(r"(\bapi[_-]?key=)[^\s\"]+", re.IGNORECASE), r"\1…"),
]

LEVEL_TAGS = {
    "ERROR": "error",
    "FATAL": "error",
    "WARN": "warn",
    "WARNING": "warn",
    "DEBUG": "muted",
    "TRACE": "muted",
}


def redact(text: str) -> str:
    for pattern, replacement in REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def tail(path: Path, max_bytes: int = TAIL_BYTES) -> tuple[list[str], int]:
    """Read the last *max_bytes* of a file.  Returns (lines, total_size)."""
    try:
        with open(path, "rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - max_bytes))
            data = handle.read()
    except OSError:
        return [], 0
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if size > max_bytes and lines:
        lines = lines[1:]  # first line is likely partial
    return lines[-MAX_LINES:], size


class LogsView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app
        self._job: str | None = None
        self._last_signature: tuple[int, int] = (0, 0)
        self._entries: list[dict] = []
        self._rows: dict[str, dict] = {}

        card = Card(self, "Server log", subtitle="parsed, newest last")
        card.pack(fill="both", expand=True, padx=PAD, pady=(10, PAD))

        ttk.Button(card.actions, text="Open folder", style="Ghost.TButton",
                   command=lambda: self.app._open_dir(paths.log_file().parent)).pack(side="right", padx=(0, 8))
        self.size_badge = Badge(card.actions, "—", kind="muted", bg=T.PANEL)
        self.size_badge.pack(side="right", padx=(0, 10))

        toolbar = tk.Frame(card.body, bg=T.PANEL)
        toolbar.pack(fill="x", pady=(0, 8))

        self.search = SearchBar(toolbar, placeholder="Search messages…",
                                on_change=lambda _v: self.refresh(force=True), width=26)
        self.search.pack(side="left")

        tk.Label(toolbar, text="Level", bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["small"]).pack(side="left", padx=(12, 6))
        self.level_var = tk.StringVar(value="All")
        level = ttk.Combobox(toolbar, textvariable=self.level_var, state="readonly", width=9,
                             values=["All", "ERROR", "WARN", "INFO", "DEBUG", "TRACE"])
        level.pack(side="left")
        level.bind("<<ComboboxSelected>>", lambda _e: self.refresh(force=True))

        tk.Label(toolbar, text="Role", bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["small"]).pack(side="left", padx=(12, 6))
        self.role_var = tk.StringVar(value="All")
        role = ttk.Combobox(toolbar, textvariable=self.role_var, state="readonly", width=8,
                            values=["All", "server", "cli"])
        role.pack(side="left")
        role.bind("<<ComboboxSelected>>", lambda _e: self.refresh(force=True))

        self.collapse_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(toolbar, text="Collapse repeats", variable=self.collapse_var,
                        command=lambda: self.refresh(force=True)).pack(side="left", padx=(12, 0))

        self.auto_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(toolbar, text="Auto-refresh", variable=self.auto_var,
                        command=self._toggle_auto).pack(side="left", padx=(8, 0))

        self.redact_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(toolbar, text="Hide secrets", variable=self.redact_var,
                        command=lambda: self.refresh(force=True)).pack(side="left", padx=(8, 0))

        status = tk.Frame(card.body, bg=T.PANEL)
        status.pack(fill="x", pady=(0, 4))
        self.summary = tk.Label(status, text="", bg=T.PANEL, fg=T.DIM,
                                font=T.fonts(self)["tiny"], anchor="w")
        self.summary.pack(side="left")
        self.meta = tk.Label(status, text="", bg=T.PANEL, fg=T.DIM,
                             font=T.fonts(self)["tiny"], anchor="e")
        self.meta.pack(side="right")

        self.tree, _ = make_tree(
            card.body,
            [
                ("time", "TIME", 90, "w"),
                ("level", "LEVEL", 80, "w"),
                ("role", "ROLE", 80, "w"),
                ("message", "MESSAGE", 600, "w"),
            ],
            height=7,
        )
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_detail())

        self.detail = MonoText(card.body, height=5, wrap="word", readonly=True)
        self.detail.pack(fill="both", expand=True, pady=(10, 0))

        self.bind("<Destroy>", self._on_destroy)

    # ------------------------------------------------------------------ #
    def refresh(self, *, force: bool = False) -> None:
        path = paths.log_file()
        lines, size = tail(path)
        try:
            mtime = int(path.stat().st_mtime)
        except OSError:
            mtime = 0
        signature = (size, mtime)
        if not force and signature == self._last_signature:
            return
        self._last_signature = signature

        level = self.level_var.get()
        role = self.role_var.get()
        query = self.search.value.lower()
        do_redact = self.redact_var.get()

        entries: list[dict] = []
        for line in lines:
            if level != "All":
                match = LEVEL_RE.search(line)
                if not match or match.group(1).upper() != level:
                    continue
            if role != "All":
                match = ROLE_RE.search(line)
                if not match or match.group(1) != role:
                    continue
            if query and query not in line.lower():
                continue
            entry = parsers.parse_log_line(line)
            if do_redact:
                entry["message"] = redact(entry["message"])
                entry["extra"] = {k: redact(v) for k, v in entry["extra"].items()}
                entry["raw"] = redact(entry["raw"])
            entries.append(entry)

        self._entries = entries
        rows = self._collapse(entries) if self.collapse_var.get() else entries
        self._render(rows, lines, size, mtime)
        if self.auto_var.get():
            self._schedule()

    def _collapse(self, entries: list[dict]) -> list[dict]:
        """Merge identical level/role/message rows, keeping a count and last time."""
        merged: dict[tuple[str, str, str], dict] = {}
        for entry in entries:
            key = (entry["level"], entry["role"], entry["message"])
            if key in merged:
                merged[key]["count"] += 1
                merged[key]["time"] = entry["time"] or merged[key]["time"]
                merged[key]["date"] = entry["date"] or merged[key]["date"]
            else:
                copy = dict(entry)
                copy["count"] = 1
                merged[key] = copy
        return list(merged.values())[-MAX_ROWS:]

    def _render(self, rows: list[dict], lines: list[str], size: int, mtime: int) -> None:
        tree = self.tree
        tree.delete(*tree.get_children())
        self._rows.clear()
        for index, entry in enumerate(rows):
            iid = str(index)
            message = entry["message"]
            if entry.get("count", 1) > 1:
                message = f"{message}  (×{entry['count']})"
            tag = LEVEL_TAGS.get(entry["level"], "accent" if entry["role"] == "cli" else "")
            tree.insert(
                "",
                "end",
                iid=iid,
                values=(entry["time"] or "—", entry["level"] or "—", entry["role"] or "—", message),
                tags=(tag,) if tag else (),
            )
            self._rows[iid] = entry
        if rows:
            try:
                tree.yview_moveto(1.0)
            except tk.TclError:
                pass
            tree.selection_set(str(len(rows) - 1))
            self._show_detail()

        errors = sum(1 for e in self._entries if e["level"] in ("ERROR", "FATAL"))
        warns = sum(1 for e in self._entries if e["level"] in ("WARN", "WARNING"))
        self.summary.configure(
            text=f"{len(rows)} rows · {errors} error{'s' if errors != 1 else ''} · "
            f"{warns} warning{'s' if warns != 1 else ''}",
            fg=T.RED if errors else T.ORANGE if warns else T.DIM,
        )
        self.size_badge.set(parsers.human_bytes(size) if size else "missing",
                            "accent" if size else "warn")
        stamp = datetime.fromtimestamp(mtime).strftime("%H:%M:%S") if mtime else "—"
        self.meta.configure(text=f"{len(self._entries)}/{len(lines)} lines · updated {stamp}")

    # ------------------------------------------------------------------ #
    def _show_detail(self) -> None:
        selection = self.tree.selection()
        entry = self._rows.get(selection[0]) if selection else None
        if entry is None:
            self.detail.set_text("Select a row to see the full entry.")
            return
        lines = [f"{entry['date'] or entry['time'] or '—'}   {entry['level'] or '—'}   "
                 f"{entry['role'] or '—'}"]
        lines.append("")
        lines.append("WHAT HAPPENED")
        lines.append(parsers.explain_log(entry["message"], entry["level"], entry["role"]))
        lines.append("")
        lines.append("THE MESSAGE")
        lines.append(entry["message"])
        if entry.get("count", 1) > 1:
            lines.append(f"(repeated {entry['count']} times)")
        extra = entry.get("extra") or {}
        if extra:
            lines.append("")
            lines.append("MORE FIELDS")
            for key, value in extra.items():
                lines.append(f"  {key}: {value}")
        if entry.get("raw") and entry["raw"] != entry["message"]:
            lines.append("")
            lines.append("ORIGINAL LOG LINE")
            lines.append(entry["raw"])
        self.detail.set_text("\n".join(lines))

    # ------------------------------------------------------------------ #
    def _toggle_auto(self) -> None:
        if self.auto_var.get():
            self.refresh(force=True)
            self._schedule()
        else:
            self._cancel()

    def _schedule(self) -> None:
        self._cancel()
        try:
            self._job = self.after(2500, self._tick)
        except tk.TclError:
            self._job = None

    def _tick(self) -> None:
        self._job = None
        if not self.winfo_exists():
            return
        if not self.winfo_ismapped():
            self._schedule()
            return
        self.refresh()
        if self.auto_var.get():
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
            self.auto_var.set(False)
            self._cancel()
