"""Project Rules: a list of rules the AI must follow for this project.

Rules are stored in ``.opencode/rules.md`` inside the project so they travel
with the code.  The rules are shown as plain text the AI can read, and other
views (Debug, Judge, Plan) surface them so nothing is done on guesswork.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .. import paths, theme as T
from ..widgets import Badge, Card, MonoText, empty_state

PAD = 26


class RulesView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app

        self.columnconfigure(0, weight=2, uniform="rules")
        self.columnconfigure(1, weight=1, uniform="rules")
        self.rowconfigure(0, weight=1)

        # ---- left: rules list -------------------------------------- #
        left = Card(self, "Project rules", subtitle="what the AI must follow")
        left.grid(row=0, column=0, sticky="nsew", padx=(PAD, 8), pady=(10, 8))

        bar = tk.Frame(left.body, bg=T.PANEL)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Button(bar, text="Add rule", style="TButton", command=self._add_rule).pack(side="left")
        ttk.Button(bar, text="Remove", style="Ghost.TButton",
                   command=self._remove_rule).pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="Save", style="Accent.TButton",
                   command=self._save_rules).pack(side="right")

        self.rules_list = tk.Listbox(
            left.body,
            bg=T.PANEL_ALT,
            fg=T.FG,
            selectbackground=T.ACCENT_SOFT,
            selectforeground="#1b1b1b",
            font=T.fonts(self)["body"],
            highlightthickness=0,
            bd=0,
            height=12,
        )
        self.rules_list.pack(fill="both", expand=True)
        self.rules_list.bind("<<ListboxSelect>>", lambda _e: self._show_rule())

        self.rule_edit = MonoText(left.body, height=6, wrap="word")
        self.rule_edit.pack(fill="both", expand=True, pady=(10, 0))
        self.rule_edit.text.bind("<KeyRelease>", lambda _e: self._mark_dirty())

        self._dirty = False
        self._selected_index: int | None = None

        # ---- right: AI-readable context ---------------------------- #
        right = Card(self, "Rules for the AI", subtitle="plain text the AI reads")
        right.grid(row=0, column=1, sticky="nsew", padx=(8, PAD), pady=(10, 8))

        ttk.Button(right.actions, text="Open folder", style="Ghost.TButton",
                   command=lambda: self.app._open_dir(
                       self.app.rules_path().parent)).pack(side="right")

        self.rules_text = MonoText(right.body, height=18, readonly=True, wrap="word")
        self.rules_text.pack(fill="both", expand=True)

        note = tk.Label(
            self,
            text="Rules live in ``.opencode/rules.md`` inside the project folder.  "
                 "Other views (Debug, Judge, Plan) read them so the AI never works "
                 "on guesswork.",
            bg=T.BG, fg=T.DIM, font=T.fonts(self)["tiny"], anchor="w",
        )
        note.grid(row=1, column=0, columnspan=2, sticky="ew", padx=PAD, pady=(0, PAD - 8))

        self.refresh()

    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        self.app.load_rules()
        self._dirty = False
        self._selected_index = None
        self._render_list()
        self._render_context()

    def _render_list(self) -> None:
        self.rules_list.delete(0, "end")
        for rule in self.app.rules:
            self.rules_list.insert("end", rule)
        if self.app.rules:
            self.rules_list.selection_set(0)
            self._selected_index = 0
            self._show_rule()
        else:
            self.rule_edit.set_text("")
            self.rules_text.set_text("(no project rules set)")

    def _render_context(self) -> None:
        self.rules_text.set_text(self.app.rules_text())

    def _show_rule(self) -> None:
        selection = self.rules_list.curselection()
        if not selection:
            return
        index = int(selection[0])
        try:
            rule = self.app.rules[index]
        except IndexError:
            return
        self._selected_index = index
        self.rule_edit.set_text(rule)

    def _mark_dirty(self) -> None:
        self._dirty = True

    def _add_rule(self) -> None:
        self.app.rules.append("(new rule)")
        self._render_list()
        self.rules_list.selection_set(len(self.app.rules) - 1)
        self._show_rule()
        self.rule_edit.text.focus_force()
        self._dirty = True

    def _remove_rule(self) -> None:
        if self._selected_index is None:
            return
        del self.app.rules[self._selected_index]
        self._selected_index = None
        self._render_list()
        self._dirty = True

    def _save_rules(self) -> None:
        if self._selected_index is not None:
            self.app.rules[self._selected_index] = self.rule_edit.get_text().strip() or "(new rule)"
        self.app.save_rules()
        self._dirty = False
        self._render_context()
        self.app.toast("Project rules saved", "ok")
