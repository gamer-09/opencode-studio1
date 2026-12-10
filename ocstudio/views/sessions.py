"""Sessions: search, resume, export and delete past sessions."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .. import parsers, theme as T
from ..widgets import Badge, Card, SearchBar, make_tree

PAD = 26


class SessionsView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app
        self._all: list[dict[str, str]] = []
        self._loading = False

        card = Card(self, "Sessions", subtitle="newest first, this project")
        card.pack(fill="both", expand=True, padx=PAD, pady=(10, PAD))

        self.count_badge = Badge(card.actions, "—", kind="muted", bg=T.PANEL)
        self.count_badge.pack(side="right", padx=(0, 10))

        toolbar = tk.Frame(card.body, bg=T.PANEL)
        toolbar.pack(fill="x", pady=(0, 10))
        self.search = SearchBar(toolbar, placeholder="Filter sessions…", on_change=lambda _v: self._apply_filter(), width=36)
        self.search.pack(side="left")

        self.tree, _ = make_tree(
            card.body,
            [("title", "TITLE", 340, "w"), ("when", "LAST USED", 160, "w"), ("id", "ID", 300, "w")],
            height=10,
        )
        self.tree.bind("<Double-1>", lambda _e: self.resume())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update_selection())

        footer = tk.Frame(card.body, bg=T.PANEL)
        footer.pack(fill="x", pady=(12, 0))
        self.selection_label = tk.Label(footer, text="No session selected", bg=T.PANEL, fg=T.MUTED,
                                        font=T.fonts(self)["mono_small"], anchor="w")
        self.selection_label.pack(side="left", fill="x", expand=True)

        ttk.Button(footer, text="Delete", style="Danger.TButton",
                   command=self.delete).pack(side="right")
        ttk.Button(footer, text="Export JSON", style="TButton",
                   command=self.export).pack(side="right", padx=(0, 8))
        ttk.Button(footer, text="Copy id", style="TButton",
                   command=self.copy_id).pack(side="right", padx=(0, 8))
        ttk.Button(footer, text="Resume", style="Accent.TButton",
                   command=self.resume).pack(side="right", padx=(0, 8))

    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        if self._loading:
            return
        self._loading = True
        self.count_badge.set("loading", "muted")
        self.app.ocli.clear_cache()
        self.app.run_async(self.app.ocli.sessions, done=self._render,
                           error=self._failed, busy="Loading sessions…")

    def _failed(self, exc: BaseException) -> None:
        self._loading = False
        self.app.toast(f"Sessions: {exc}", "error")

    def _render(self, sessions: list[dict]) -> None:
        self._loading = False
        if not self.winfo_exists():
            return
        self._all = sessions or []
        self._apply_filter()

    def _apply_filter(self) -> None:
        query = self.search.value.lower()
        rows = [
            s for s in self._all
            if not query or query in (s.get("title") or "").lower() or query in s.get("id", "").lower()
        ]
        tree = self.tree
        tree.delete(*tree.get_children())
        for session in rows:
            tree.insert("", "end", iid=session["id"],
                        values=(session.get("title") or "(untitled)",
                                parsers.short_time(session.get("when", "")),
                                session["id"]))
        self.count_badge.set(f"{len(rows)} / {len(self._all)}", "accent" if rows else "warn")

    # ------------------------------------------------------------------ #
    def _update_selection(self) -> None:
        selection = self.tree.selection()
        self.selection_label.configure(text=selection[0] if selection else "No session selected")

    def selected_id(self) -> str | None:
        selection = self.tree.selection()
        return selection[0] if selection else None

    def copy_id(self) -> None:
        session_id = self.selected_id()
        if not session_id:
            self.app.toast("Select a session first", "warn")
            return
        try:
            self.app.clipboard_clear()
            self.app.clipboard_append(session_id)
            self.app.toast("Session id copied", "ok")
        except tk.TclError:
            pass

    def resume(self) -> None:
        session_id = self.selected_id()
        if not session_id:
            self.app.toast("Select a session first", "warn")
            return
        # Switch to the Chat view and select this session so the user can
        # continue the conversation there instead of launching a terminal.
        self.app.show("chat")
        chat = self.app._views.get("chat")
        if chat is not None and hasattr(chat, "select_session"):
            if chat.select_session(session_id):
                self.app.toast(f"Resuming {session_id[:8]}… in Chat", "ok")
            else:
                self.app.toast("Session not found in chat picker", "warn")
        else:
            self.app.toast("Chat view not available", "error")

    def export(self) -> None:
        session_id = self.selected_id()
        if not session_id:
            self.app.toast("Select a session first", "warn")
            return
        target = filedialog.asksaveasfilename(
            title="Export session",
            defaultextension=".json",
            initialfile=f"{session_id}.json",
            filetypes=[("JSON", "*.json"), ("All files", "*.*")],
        )
        if not target:
            return

        def work():
            result = self.app.ocli.export_session(session_id)
            if not result.ok:
                return result
            try:
                Path(target).write_text(result.stdout, encoding="utf-8")
            except OSError as exc:
                result.error = f"Could not write file: {exc}"
            return result

        self.app.run_async(work, done=self._exported, busy="Exporting…")

    def _exported(self, result) -> None:
        if result.ok:
            self.app.toast("Session exported", "ok")
        else:
            self.app.toast(f"Export failed: {result.message}", "error", 9000)

    def delete(self) -> None:
        session_id = self.selected_id()
        if not session_id:
            self.app.toast("Select a session first", "warn")
            return
        if not messagebox.askyesno(
            "Delete session",
            f"Delete {session_id}?\n\nThis also deletes its child sessions and cannot be undone.",
            parent=self,
        ):
            return
        self.app.run_async(
            lambda: self.app.ocli.delete_session(session_id),
            done=self._deleted,
            busy="Deleting session…",
        )

    def _deleted(self, result) -> None:
        if result.ok:
            self.app.toast("Session deleted", "ok")
            self.refresh()
        else:
            self.app.toast(f"Delete failed: {result.message}", "error", 9000)
