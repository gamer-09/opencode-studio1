"""Models browser: search, filter by provider, set a default."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .. import configstore, parsers, paths, theme as T
from ..widgets import Badge, Card, SearchBar, make_tree

PAD = 26


class ModelsView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app
        self._all: list[str] = []
        self._loading = False

        wrap = tk.Frame(self, bg=T.BG)
        wrap.pack(fill="both", expand=True, padx=PAD, pady=(4, PAD))

        card = Card(wrap, "Model catalogue", subtitle="from `opencode models`")
        card.pack(fill="both", expand=True)

        toolbar = tk.Frame(card.body, bg=T.PANEL)
        toolbar.pack(fill="x", pady=(0, 10))

        self.search = SearchBar(toolbar, placeholder="Filter models…", on_change=lambda _v: self._apply_filter(), width=30)
        self.search.pack(side="left")

        self.provider_var = tk.StringVar(value="All providers")
        self.provider_box = ttk.Combobox(toolbar, textvariable=self.provider_var, state="readonly", width=22, values=["All providers"])
        self.provider_box.pack(side="left", padx=(10, 0))
        self.provider_box.bind("<<ComboboxSelected>>", lambda _e: self._apply_filter())

        ttk.Button(toolbar, text="Reload", style="Ghost.TButton", command=self.reload).pack(side="right")
        self.count_badge = Badge(toolbar, "—", kind="muted")
        self.count_badge.pack(side="right", padx=(0, 10))

        self.tree, _ = make_tree(
            card.body,
            [("provider", "PROVIDER", 170, "w"), ("model", "MODEL", 520, "w")],
            height=10,
        )
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_select())
        self.tree.bind("<Double-1>", lambda _e: self.copy_selected())

        footer = tk.Frame(card.body, bg=T.PANEL)
        footer.pack(fill="x", pady=(12, 0))

        self.selected_var = tk.StringVar(value="No model selected")
        tk.Label(footer, textvariable=self.selected_var, bg=T.PANEL, fg=T.MUTED,
                 font=T.fonts(self)["mono_small"], anchor="w").pack(side="left")

        ttk.Button(footer, text="Set global default", style="TButton",
                   command=lambda: self.set_default(global_scope=True)).pack(side="right")
        ttk.Button(footer, text="Set project default", style="Accent.TButton",
                   command=lambda: self.set_default(global_scope=False)).pack(side="right", padx=(0, 8))
        ttk.Button(footer, text="Copy id", style="TButton",
                   command=self.copy_selected).pack(side="right", padx=(0, 8))

    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        if not self._all:
            self.reload()

    def reload(self) -> None:
        if self._loading:
            return
        self._loading = True
        self.count_badge.set("loading", "muted")
        self.app.ocli.clear_cache()
        self.app.run_async(self.app.ocli.models, done=self._loaded,
                           error=self._failed, busy="Loading models…")

    def _failed(self, exc: BaseException) -> None:
        self._loading = False
        self.count_badge.set("error", "error")
        self.app.toast(f"Models: {exc}", "error")

    def _loaded(self, models: list[str]) -> None:
        self._loading = False
        if not self.winfo_exists():
            return
        self._all = list(models or [])
        providers = sorted({m.split("/", 1)[0] for m in self._all if "/" in m})
        self.provider_box.configure(values=["All providers", *providers])
        self._apply_filter()
        if not self._all:
            self.app.toast("No models returned — is OpenCode configured?", "warn")

    def _apply_filter(self) -> None:
        query = self.search.value.lower()
        provider = self.provider_var.get()
        rows = [
            m
            for m in self._all
            if (not query or query in m.lower())
            and (provider == "All providers" or m.split("/", 1)[0] == provider)
        ]
        tree = self.tree
        tree.delete(*tree.get_children())
        for model in rows:
            provider_name, _, name = model.partition("/")
            tree.insert("", "end", iid=model, values=(provider_name, name or model))
        self.count_badge.set(f"{len(rows):,} / {len(self._all):,}", "accent" if rows else "warn")

    def _on_select(self) -> None:
        selection = self.tree.selection()
        self.selected_var.set(selection[0] if selection else "No model selected")

    def selected_model(self) -> str | None:
        selection = self.tree.selection()
        return selection[0] if selection else None

    def copy_selected(self) -> None:
        model = self.selected_model()
        if not model:
            self.app.toast("Select a model first", "warn")
            return
        try:
            self.app.clipboard_clear()
            self.app.clipboard_append(model)
            self.app.toast(f"Copied {model}", "ok")
        except tk.TclError:
            pass

    def set_default(self, *, global_scope: bool) -> None:
        model = self.selected_model()
        if not model:
            self.app.toast("Select a model first", "warn")
            return
        target = paths.global_config_file() if global_scope else (
            paths.existing_project_config(self.app.project_dir)
            or self.app.project_dir / "opencode.jsonc"
        )
        try:
            configstore.update_json_file(
                target, lambda data: data.__setitem__("model", model),
                schema="https://opencode.ai/config.json",
            )
        except configstore.ConfigError as exc:
            self.app.toast(str(exc), "error", 9000)
            return
        where = "global" if global_scope else "project"
        self.app.toast(f"{where} default → {model}", "ok")
        self.app.set_status(f"{where.capitalize()} default model set to {model}")
