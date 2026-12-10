"""Configuration editor.

Three tabs:

* **CLI & TUI** — a form over ``~/.config/opencode/cli.json`` (theme, diffs,
  session display).  Unknown keys are preserved; blank fields are *deleted*
  rather than written as ``false``/``""`` so we never invent settings.
* **OpenCode** — a JSONC editor for ``opencode.jsonc`` (global or project) with
  live validation that reports the original line and column.
* **Effective** — what OpenCode actually merged, from ``opencode debug config``.

Every write is atomic and backed up first.
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Callable

from .. import configstore, jsonc, parsers, paths, theme as T
from ..widgets import Badge, Card, MonoText, SearchBar, make_tree

PAD = 26
UNSET = object()


def describe_config_keys(value: Any) -> str:
    """A one-line, plain-English summary of a config document's top-level keys."""
    if not isinstance(value, dict):
        return "not an object"
    keys = [str(key) for key in value if not str(key).startswith("$")]
    if not keys:
        return "no settings yet"
    shown = ", ".join(keys[:6]) + ("…" if len(keys) > 6 else "")
    return f"{len(keys)} setting{'s' if len(keys) != 1 else ''}: {shown}"

#: key, label, kind, choices/description
CLI_FIELDS: list[tuple[str, str, str, Any]] = [
    ("theme.name", "Theme", "choice", ["gruvbox", "opencode", "tokyonight", "catppuccin", "dracula", "one-dark"]),
    ("animations", "Animations", "bool", None),
    ("diffs.view", "Diff layout", "choice", ["split", "unified"]),
    ("diffs.wrap", "Diff wrapping", "choice", ["word", "none", "char"]),
    ("session.sidebar", "Sidebar", "choice", ["auto", "always", "never"]),
    ("session.scrollbar", "Scrollbar", "bool", None),
    ("session.thinking", "Thinking blocks", "choice", ["hide", "show", "collapse"]),
]


class ConfigView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app
        self._cli_vars: dict[str, tk.StringVar] = {}
        self._cli_loading = False
        self._oc_path: Path = paths.global_config_file()
        self._oc_original = ""
        self._backup_items: list[Path] = []
        self._raw_open = False
        self._eff_raw = False
        self._eff_rows: list[dict] = []
        self._eff_row_map: dict[str, dict] = {}

        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True, padx=PAD, pady=(4, PAD))
        self.notebook = notebook

        self.cli_tab = tk.Frame(notebook, bg=T.BG)
        self.oc_tab = tk.Frame(notebook, bg=T.BG)
        self.eff_tab = tk.Frame(notebook, bg=T.BG)
        self.bak_tab = tk.Frame(notebook, bg=T.BG)
        notebook.add(self.cli_tab, text="  CLI & TUI  ")
        notebook.add(self.oc_tab, text="  OpenCode config  ")
        notebook.add(self.eff_tab, text="  Effective  ")
        notebook.add(self.bak_tab, text="  Backups  ")

        self._build_cli_tab()
        self._build_oc_tab()
        self._build_effective_tab()
        self._build_backups_tab()

    # ================================================================== #
    # CLI & TUI tab
    # ================================================================== #
    def _build_cli_tab(self) -> None:
        self.cli_tab.columnconfigure(0, weight=1)
        self.cli_tab.rowconfigure(0, weight=1)

        form_card = Card(self.cli_tab, "Terminal & TUI",
                         subtitle="cli.json · blank a field to unset it")
        form_card.grid(row=0, column=0, sticky="nsew", pady=(10, 0))

        head = tk.Frame(form_card.body, bg=T.PANEL)
        head.pack(fill="x", pady=(0, 10))
        self.cli_path_label = tk.Label(
            head,
            text=paths.pretty_path(paths.cli_config_file()),
            bg=T.PANEL,
            fg=T.DIM,
            font=T.fonts(self)["mono_small"],
            anchor="w",
            padx=2,
        )
        self.cli_path_label.pack(side="left", fill="x", expand=True)
        self.raw_toggle = ttk.Button(head, text="Edit raw file", style="Ghost.TButton",
                                     command=self._toggle_cli_raw)
        self.raw_toggle.pack(side="right", padx=(0, 10))
        self.cli_status = Badge(head, "—", kind="muted", bg=T.PANEL)
        self.cli_status.pack(side="right", padx=(0, 10))

        # The form and the raw editor swap places, so neither is ever squeezed.
        self.cli_form = tk.Frame(form_card.body, bg=T.PANEL)
        self.cli_form.pack(fill="both", expand=True)

        grid = tk.Frame(self.cli_form, bg=T.PANEL)
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)

        for row, (key, label, kind, choices) in enumerate(CLI_FIELDS):
            tk.Label(grid, text=label, bg=T.PANEL, fg=T.FG_SOFT,
                     font=T.fonts(self)["body"], anchor="w").grid(
                row=row, column=0, sticky="w", pady=5, padx=(0, 14)
            )
            var = tk.StringVar()
            self._cli_vars[key] = var
            if kind == "bool":
                holder = tk.Frame(grid, bg=T.PANEL)
                holder.grid(row=row, column=1, sticky="ew", pady=5)
                # classic tk.Checkbutton supports tristatevalue; ttk's does not
                check = tk.Checkbutton(
                    holder,
                    variable=var,
                    onvalue="true",
                    offvalue="false",
                    tristatevalue="",
                    text="enabled",
                    command=self._cli_dirty,
                    bg=T.PANEL,
                    fg=T.FG_SOFT,
                    activebackground=T.PANEL,
                    activeforeground=T.FG,
                    selectcolor=T.PANEL_ALT,
                    highlightthickness=0,
                    bd=0,
                    font=T.fonts(self)["body"],
                    anchor="w",
                    cursor="hand2",
                )
                check.pack(side="left")
                clear = tk.Label(holder, text="clear", bg=T.PANEL, fg=T.AQUA,
                                 font=T.fonts(self)["tiny"], cursor="hand2")
                clear.pack(side="left", padx=(10, 0))
                clear.bind("<Button-1>", lambda _e, v=var: (v.set(""), self._cli_dirty()))
            else:
                widget = ttk.Combobox(grid, textvariable=var, values=choices or [], state="normal")
                widget.grid(row=row, column=1, sticky="ew", pady=5)
                widget.bind("<<ComboboxSelected>>", lambda _e: self._cli_dirty())
                widget.bind("<KeyRelease>", lambda _e: self._cli_dirty())

        btns = tk.Frame(self.cli_form, bg=T.PANEL)
        btns.pack(side="bottom", fill="x", pady=(18, 0))
        ttk.Button(btns, text="Save settings", style="Accent.TButton",
                   command=self.save_cli).pack(side="left")
        ttk.Button(btns, text="Reload", style="Ghost.TButton",
                   command=self.load_cli).pack(side="left", padx=(8, 0))
        ttk.Button(btns, text="Theme color…", style="Ghost.TButton",
                   command=self._pick_theme_color).pack(side="right")

        # The raw file editor stays out of the way until asked for.
        holder = tk.Frame(form_card.body, bg=T.PANEL)
        self.cli_raw_holder = holder

        tk.Label(holder, text="Raw cli.json", bg=T.PANEL, fg=T.FG_SOFT,
                 font=T.fonts(self)["h3"], anchor="w").pack(fill="x")
        tk.Label(
            holder,
            text="Saving here replaces the whole file, comments included. "
                 "Use the form for comment-preserving edits.",
            bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"], anchor="w",
        ).pack(fill="x", pady=(2, 8))

        # Buttons are packed from the bottom first so the editor can never
        # squeeze them off the card on a short window.
        raw_btns = tk.Frame(holder, bg=T.PANEL)
        raw_btns.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(raw_btns, text="Save raw", style="TButton",
                   command=self.save_cli_raw).pack(side="left")
        ttk.Button(raw_btns, text="Format", style="Ghost.TButton",
                   command=self.format_cli_raw).pack(side="left", padx=(8, 0))
        self.cli_raw_status = tk.Label(raw_btns, text="", bg=T.PANEL, fg=T.MUTED,
                                       font=T.fonts(self)["tiny"], anchor="e")
        self.cli_raw_status.pack(side="right", padx=(0, 10))

        self.cli_raw = MonoText(holder, height=16, show_cursor=True)
        self.cli_raw.pack(fill="both", expand=True)
        self.cli_raw.text.bind("<KeyRelease>", lambda _e: self._cli_dirty())

    def _toggle_cli_raw(self) -> None:
        self._raw_open = not self._raw_open
        if self._raw_open:
            self.cli_form.pack_forget()
            self.cli_raw_holder.pack(fill="both", expand=True)
            self.raw_toggle.configure(text="Back to form")
        else:
            self.cli_raw_holder.pack_forget()
            self.cli_form.pack(fill="both", expand=True)
            self.raw_toggle.configure(text="Edit raw file")


    def _cli_dirty(self) -> None:
        if not self._cli_loading:
            self.cli_status.set("unsaved", "warn")

    # ------------------------------------------------------------------ #
    # Theme color picker
    # ------------------------------------------------------------------ #
    def _pick_theme_color(self) -> None:
        """Open a color chooser and apply the selected color as the app accent."""
        from tkinter import colorchooser

        initial = T.ACCENT
        result = colorchooser.askcolor(color=initial, title="Choose theme accent color",
                                       parent=self.winfo_toplevel())
        if not result or not result[1]:
            return  # user cancelled

        hex_color = result[1]  # e.g. "#ff5566"

        # Update theme constants in place so T.apply() picks them up.
        T.ACCENT = hex_color
        # Derive a softer variant for pressed/active states.
        T.ACCENT_SOFT = self._soften(hex_color)

        # Re-apply the theme to ttk styles and root options.
        T.apply(self.app)

        # Persist the choice in cli.json.
        try:
            configstore.update_json_file(
                paths.cli_config_file(),
                lambda data: configstore.set_nested(data, "theme.accent", hex_color),
                schema="https://opencode.ai/v2/cli.json",
            )
        except configstore.ConfigError:
            pass  # persistence is best-effort

        self.cli_status.set("unsaved", "warn")
        self.app.toast(f"Theme accent set to {hex_color} — applies live", "ok")

    @staticmethod
    def _soften(hex_color: str) -> str:
        """Return a slightly darker variant of a #RRGGBB color."""
        hex_color = hex_color.lstrip("#")
        r = int(hex_color[0:2], 16)
        g = int(hex_color[2:4], 16)
        b = int(hex_color[4:6], 16)
        # Darken by ~20%
        r = max(0, int(r * 0.8))
        g = max(0, int(g * 0.8))
        b = max(0, int(b * 0.8))
        return f"#{r:02x}{g:02x}{b:02x}"


    def load_cli(self) -> None:
        doc = configstore.load_document(paths.cli_config_file())
        data = doc.as_dict()
        self._cli_loading = True
        try:
            for key, _label, kind, _choices in CLI_FIELDS:
                value = configstore.get_nested(data, key, UNSET)
                var = self._cli_vars[key]
                if value is UNSET:
                    var.set("")
                elif kind == "bool":
                    var.set("true" if value else "false")
                else:
                    var.set(str(value))
            self.cli_raw.set_text(doc.raw.strip() or "{\n}\n")
        finally:
            self._cli_loading = False
        if doc.error:
            self.cli_status.set("invalid", "error")
            self.cli_raw_status.configure(text=f"line {doc.error.line}: {doc.error.message}", fg=T.RED)
        else:
            self.cli_status.set("clean", "muted")
            self.cli_raw_status.configure(text="", fg=T.MUTED)

    def _apply_cli_form(self, data: dict[str, Any]) -> None:
        for key, _label, kind, _choices in CLI_FIELDS:
            raw = self._cli_vars[key].get().strip()
            if raw == "":
                configstore.delete_nested(data, key)
                continue
            if kind == "bool":
                configstore.set_nested(data, key, raw == "true")
            else:
                configstore.set_nested(data, key, raw)

    def save_cli(self) -> None:
        if not self._form_is_meaningful():
            self.app.toast("cli.json has invalid JSON — fix it in Raw first", "error")
            return
        try:
            backup = configstore.update_json_file(
                paths.cli_config_file(),
                self._apply_cli_form,
                schema="https://opencode.ai/v2/cli.json",
            )
        except configstore.ConfigError as exc:
            self.app.toast(str(exc), "error", 9000)
            return
        self.load_cli()
        self.app.toast("cli.json saved — applies live", "ok")
        self.app.set_status(f"Saved cli.json (backup: {backup.name if backup else 'none'})")
        self._reload_opencode()

    def _form_is_meaningful(self) -> bool:
        doc = configstore.load_document(paths.cli_config_file())
        return doc.ok

    def save_cli_raw(self) -> None:
        text = self.cli_raw.get_text()
        value, err = jsonc.safe_loads(text)
        if err:
            self.cli_raw_status.configure(text=f"line {err.line}: {err.message}", fg=T.RED)
            self.cli_status.set("invalid", "error")
            return
        if not isinstance(value, dict):
            self.cli_raw_status.configure(text="Top level must be an object", fg=T.RED)
            return
        try:
            backup = configstore.atomic_write(paths.cli_config_file(), text if text.endswith("\n") else text + "\n")
        except configstore.ConfigError as exc:
            self.app.toast(str(exc), "error", 9000)
            return
        self.cli_raw_status.configure(text="saved", fg=T.GREEN)
        self.app.toast(f"cli.json written (backup: {backup.name if backup else 'none'})", "ok")
        self.load_cli()
        self._reload_opencode()

    def format_cli_raw(self) -> None:
        value, err = jsonc.safe_loads(self.cli_raw.get_text())
        if err:
            self.cli_raw_status.configure(text=f"line {err.line}: {err.message}", fg=T.RED)
            return
        self.cli_raw.set_text(jsonc.dumps(value).rstrip("\n"))
        self.cli_raw_status.configure(text="formatted", fg=T.MUTED)

    # ================================================================== #
    # OpenCode config tab
    # ================================================================== #
    def _build_oc_tab(self) -> None:
        self.oc_tab.columnconfigure(0, weight=1)
        self.oc_tab.rowconfigure(1, weight=1)

        bar = tk.Frame(self.oc_tab, bg=T.BG)
        bar.grid(row=0, column=0, sticky="ew", pady=(12, 8))

        tk.Label(bar, text="Editing", bg=T.BG, fg=T.DIM, font=T.fonts(self)["small"]).pack(side="left")
        self.scope_var = tk.StringVar(value="Global")
        scope = ttk.Combobox(bar, textvariable=self.scope_var, state="readonly",
                             values=["Global", "Project"], width=12)
        scope.pack(side="left", padx=(8, 10))
        scope.bind("<<ComboboxSelected>>", lambda _e: self._switch_scope())

        self.oc_path_label = tk.Label(bar, text="", bg=T.BG, fg=T.MUTED,
                                      font=T.fonts(self)["mono_small"], anchor="w")
        self.oc_path_label.pack(side="left", fill="x", expand=True)

        self.oc_badge = Badge(bar, "—", kind="muted", bg=T.BG)
        self.oc_badge.pack(side="right", padx=(10, 0))

        card = Card(self.oc_tab, "opencode.jsonc")
        card.grid(row=1, column=0, sticky="nsew", pady=(0, 0))
        self.oc_editor = MonoText(card.body, height=12, show_cursor=True)
        self.oc_editor.pack(fill="both", expand=True)
        self.oc_editor.text.bind("<KeyRelease>", lambda _e: self._oc_changed())

        status_row = tk.Frame(card.body, bg=T.PANEL)
        status_row.pack(fill="x", pady=(8, 0))
        self.oc_status = tk.Label(status_row, text="", bg=T.PANEL, fg=T.MUTED,
                                  font=T.fonts(self)["mono_small"], anchor="w", justify="left")
        self.oc_status.pack(side="left", fill="x", expand=True)

        btns = tk.Frame(card.body, bg=T.PANEL)
        btns.pack(fill="x", pady=(10, 0))
        ttk.Button(btns, text="Validate", style="TButton",
                   command=self.validate_oc).pack(side="left")
        ttk.Button(btns, text="Save", style="Accent.TButton",
                   command=self.save_oc).pack(side="left", padx=(8, 0))
        ttk.Button(btns, text="Revert", style="Ghost.TButton",
                   command=self.load_oc).pack(side="left", padx=(8, 0))
        ttk.Button(btns, text="Format", style="Ghost.TButton",
                   command=self.format_oc).pack(side="left", padx=(8, 0))
        tk.Label(
            btns,
            text="comments are preserved only while you don't save",
            bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"],
        ).pack(side="right")

    def _switch_scope(self) -> None:
        if self.scope_var.get() == "Project":
            existing = paths.existing_project_config(self.app.project_dir)
            self._oc_path = existing or (self.app.project_dir / "opencode.jsonc")
        else:
            self._oc_path = paths.global_config_file()
        self.load_oc()

    def _oc_changed(self) -> None:
        text = self.oc_editor.get_text()
        if text == self._oc_original:
            self.oc_badge.set("clean", "muted")
            self.oc_status.configure(text="", fg=T.MUTED)
        else:
            self.oc_badge.set("modified", "warn")
            value, err = jsonc.safe_loads(text)
            if err:
                self.oc_status.configure(text=f"line {err.line}, col {err.column}: {err.message}", fg=T.RED)
            else:
                self.oc_status.configure(
                    text=f"valid — {describe_config_keys(value)}",
                    fg=T.GREEN,
                )

    def load_oc(self) -> None:
        doc = configstore.load_document(self._oc_path)
        self._oc_original = doc.raw
        self.oc_editor.set_text(doc.raw.rstrip() or "{\n  \"$schema\": \"https://opencode.ai/config.json\"\n}\n")
        self.oc_path_label.configure(text=paths.pretty_path(self._oc_path))
        created = self._oc_path.is_file()
        self.oc_badge.set("exists" if created else "new file", "ok" if created else "info")
        if doc.error:
            self.oc_status.configure(text=f"line {doc.error.line}: {doc.error.message}", fg=T.RED)
        else:
            value, err = jsonc.safe_loads(doc.raw)
            if err:
                self.oc_status.configure(text="", fg=T.MUTED)
            else:
                self.oc_status.configure(text=describe_config_keys(value), fg=T.MUTED)

    def validate_oc(self) -> bool:
        value, err = jsonc.safe_loads(self.oc_editor.get_text())
        if err:
            self.oc_status.configure(
                text=jsonc.format_errors(err, self.oc_editor.get_text()).split("\n")[0],
                fg=T.RED,
            )
            self.app.toast(f"Invalid JSONC: line {err.line}", "error")
            return False
        if not isinstance(value, dict):
            self.oc_status.configure(text="Top level must be an object", fg=T.RED)
            return False
        self.oc_status.configure(text=f"Valid — {describe_config_keys(value)}", fg=T.GREEN)
        return True

    def save_oc(self) -> None:
        if not self.validate_oc():
            return
        text = self.oc_editor.get_text()
        try:
            backup = configstore.atomic_write(
                self._oc_path, text if text.endswith("\n") else text + "\n"
            )
        except configstore.ConfigError as exc:
            self.app.toast(str(exc), "error", 9000)
            return
        self.app.toast(f"Saved {self._oc_path.name}", "ok")
        self.app.set_status(f"Saved {paths.pretty_path(self._oc_path)}")
        self.load_oc()
        self._reload_opencode(verify=True)

    def format_oc(self) -> None:
        value, err = jsonc.safe_loads(self.oc_editor.get_text())
        if err:
            self.app.toast(f"Cannot format: line {err.line}", "error")
            return
        self.oc_editor.set_text(jsonc.dumps(value).rstrip("\n"))
        self._oc_changed()

    # ================================================================== #
    # Effective config tab
    # ================================================================== #
    def _build_effective_tab(self) -> None:
        self.eff_tab.rowconfigure(2, weight=1)
        self.eff_tab.columnconfigure(0, weight=1)

        bar = tk.Frame(self.eff_tab, bg=T.BG)
        bar.grid(row=0, column=0, sticky="ew", pady=(12, 6))
        tk.Label(
            bar,
            text="Settings OpenCode actually uses, merged from every config file",
            bg=T.BG, fg=T.MUTED, font=T.fonts(self)["small"],
        ).pack(side="left")
        ttk.Button(bar, text="Reload", style="Ghost.TButton",
                   command=self.refresh_effective).pack(side="right")
        self.eff_raw_toggle = ttk.Button(bar, text="Raw JSON", style="Ghost.TButton",
                                         command=self._toggle_eff_raw)
        self.eff_raw_toggle.pack(side="right", padx=(0, 8))
        self.eff_badge = Badge(bar, "—", kind="muted", bg=T.BG)
        self.eff_badge.pack(side="right", padx=(0, 10))

        filters = tk.Frame(self.eff_tab, bg=T.BG)
        filters.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.eff_search = SearchBar(
            filters, placeholder="Filter settings…",
            on_change=lambda _v: self._fill_effective(), width=34, bg=T.BG,
        )
        self.eff_search.pack(side="left")
        self.eff_count = tk.Label(filters, text="", bg=T.BG, fg=T.DIM,
                                  font=T.fonts(self)["tiny"])
        self.eff_count.pack(side="left", padx=(12, 0))

        holder = tk.Frame(self.eff_tab, bg=T.BG)
        holder.grid(row=2, column=0, sticky="nsew")
        self.eff_holder = holder

        # Summary (default) ------------------------------------------------ #
        self.eff_summary = tk.Frame(holder, bg=T.BG)
        card = Card(self.eff_summary, "Effective settings", subtitle="later files win")
        card.pack(fill="both", expand=True)
        self.eff_detail_bar = tk.Frame(card.body, bg=T.PANEL_ALT)
        self.eff_detail_bar.pack(side="bottom", fill="x", pady=(10, 0))
        self.eff_detail = tk.Label(
            self.eff_detail_bar,
            text="Select a setting to see its full value and where it comes from.",
            bg=T.PANEL_ALT, fg=T.MUTED, font=T.fonts(self)["small"],
            anchor="w", justify="left", wraplength=960, padx=10, pady=6,
        )
        self.eff_detail.pack(fill="x")

        self.eff_tree, _ = make_tree(
            card.body,
            [
                ("setting", "SETTING", 320, "w"),
                ("value", "VALUE", 294, "w"),
                ("source", "FROM", 220, "w"),
            ],
            height=10,
        )
        self.eff_tree.bind("<<TreeviewSelect>>", lambda _e: self._show_eff_detail())
        self.eff_summary.pack(fill="both", expand=True)

        # Raw JSON (on demand) --------------------------------------------- #
        self.eff_raw_frame = tk.Frame(holder, bg=T.BG)
        self.eff_raw_frame._ocstudio_transient = True  # type: ignore[attr-defined]
        raw_card = Card(self.eff_raw_frame, "Raw documents", subtitle="verbatim debug config")
        raw_card.pack(fill="both", expand=True)
        self.eff_text = MonoText(raw_card.body, height=16, readonly=True)
        self.eff_text.pack(fill="both", expand=True)

    def _toggle_eff_raw(self) -> None:
        self._eff_raw = not self._eff_raw
        if self._eff_raw:
            self.eff_summary.pack_forget()
            self.eff_raw_frame.pack(fill="both", expand=True)
            self.eff_raw_toggle.configure(text="Summary")
        else:
            self.eff_raw_frame.pack_forget()
            self.eff_summary.pack(fill="both", expand=True)
            self.eff_raw_toggle.configure(text="Raw JSON")

    def refresh_effective(self) -> None:
        self.app.run_async(
            self.app.ocli.debug_config,
            done=self._render_effective,
            busy="Reading effective config…",
        )

    def _fill_effective(self) -> None:
        query = self.eff_search.value.lower()
        rows = [
            row for row in self._eff_rows
            if not query
            or query in f"{row['section']} {row['setting']} {row['value']}".lower()
        ]
        tree = self.eff_tree
        tree.delete(*tree.get_children())
        self._eff_row_map.clear()
        for index, row in enumerate(rows):
            iid = str(index)
            tag = "muted" if row["value"] in ("off", "null") else ""
            tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    row["setting"],
                    row["value"],
                    paths.pretty_path(row["source"]),
                ),
                tags=(tag,) if tag else (),
            )
            self._eff_row_map[iid] = row
        self.eff_count.configure(text=f"{len(rows)} of {len(self._eff_rows)} settings")

    def _show_eff_detail(self) -> None:
        selection = self.eff_tree.selection()
        row = self._eff_row_map.get(selection[0]) if selection else None
        if row is None:
            self.eff_detail.configure(
                text="Select a setting to see its full value and where it comes from.",
                fg=T.MUTED,
            )
            return
        self.eff_detail.configure(
            text=f"{row['setting']}  =  {row.get('full', row['value'])}\n"
                 f"from {paths.pretty_path(row['source'])}",
            fg=T.FG_SOFT,
        )

    def _render_effective(self, docs: list[dict]) -> None:
        if not self.winfo_exists():
            return
        docs = docs or []
        if not docs:
            self._eff_rows = []
            self._fill_effective()
            self.eff_badge.set("nothing found", "warn")
            self.eff_detail.configure(text="No configuration documents found. Is OpenCode installed?")
            self.eff_text.set_text("No configuration documents found.\nIs OpenCode installed and working?")
            return

        self._eff_rows = parsers.summarize_effective(docs)
        self._fill_effective()
        with_info = sum(
            1 for doc in docs if isinstance(doc, dict) and isinstance(doc.get("info"), dict)
        )
        self.eff_badge.set(
            f"{len(self._eff_rows)} settings · {with_info} source{'s' if with_info != 1 else ''}",
            "accent" if self._eff_rows else "muted",
        )

        lines: list[str] = []
        for doc in docs:
            path = paths.pretty_path(doc.get("path") or "—")
            lines.append(f"// {doc.get('type', 'file')}: {path}")
            info = doc.get("info") or {}
            lines.append(jsonc.dumps(info).rstrip("\n"))
            lines.append("")
        self.eff_text.set_text("\n".join(lines).rstrip())

    # ================================================================== #
    # Backups tab
    # ================================================================== #
    def _build_backups_tab(self) -> None:
        self.bak_tab.rowconfigure(1, weight=1)
        self.bak_tab.columnconfigure(0, weight=1)

        bar = tk.Frame(self.bak_tab, bg=T.BG)
        bar.grid(row=0, column=0, sticky="ew", pady=(12, 8))
        tk.Label(bar, text="A copy is written before every save — restore if an edit goes wrong.",
                 bg=T.BG, fg=T.MUTED, font=T.fonts(self)["small"]).pack(side="left")
        ttk.Button(bar, text="Refresh", style="Ghost.TButton",
                   command=self.refresh_backups).pack(side="right")

        card = Card(self.bak_tab, "Backups")
        card.grid(row=1, column=0, sticky="nsew")
        from ..widgets import make_tree

        self.bak_tree, _ = make_tree(
            card.body,
            [("file", "FILE", 220, "w"), ("when", "CREATED", 160, "w"),
             ("size", "SIZE", 80, "e"), ("path", "PATH", 370, "w")],
            height=9,
        )
        btns = tk.Frame(card.body, bg=T.PANEL)
        btns.pack(fill="x", pady=(10, 0))
        ttk.Button(btns, text="Restore selected", style="TButton",
                   command=self.restore_backup).pack(side="left")
        ttk.Button(btns, text="Open folder", style="Ghost.TButton",
                   command=lambda: self.app._open_dir(paths.backups_dir())).pack(side="left", padx=(8, 0))
        tk.Label(btns, text="restoring also backs up the current file first",
                 bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"]).pack(side="right")

    def refresh_backups(self) -> None:
        items = configstore.list_backups()
        self._backup_items = items
        tree = self.bak_tree
        tree.delete(*tree.get_children())
        if not items:
            tree.insert("", "end", values=("No backups yet", "", "", ""), tags=("muted",))
            return
        for index, path in enumerate(items):
            try:
                stat = path.stat()
                size = f"{stat.st_size / 1024:.1f} KB"
                when = __import__("datetime").datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            except OSError:
                size, when = "?", "?"
            tree.insert("", "end", iid=str(index), values=(path.name, when, size, paths.pretty_path(path)))

    def restore_backup(self) -> None:
        selection = self.bak_tree.selection()
        if not selection:
            self.app.toast("Select a backup first", "warn")
            return
        path = self._backup_items[int(selection[0])]
        target_name = path.name.split(".bak")[0]
        stem = target_name.rsplit(".", 1)[0]
        candidates = [p for p in paths.global_config_dir().glob(f"{stem}.*") if p.suffix in (".json", ".jsonc")]
        if not candidates:
            self.app.toast("Could not work out the original file", "error")
            return
        if len(candidates) > 1:
            preferred = [p for p in candidates if p.name == stem]
            candidates = preferred or candidates
        target = candidates[0]
        if not messagebox.askyesno(
            "Restore backup",
            f"Replace {target.name} with this backup?\n\n{path.name}",
            parent=self,
        ):
            return
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            configstore.atomic_write(target, text)
        except (OSError, configstore.ConfigError) as exc:
            self.app.toast(f"Restore failed: {exc}", "error")
            return
        self.app.toast(f"Restored {target.name}", "ok")
        self.refresh_backups()
        self.load_cli()
        self.load_oc()
        self._reload_opencode()

    # ================================================================== #
    def _reload_opencode(self, verify: bool = False) -> None:
        def work():
            return self.app.ocli.reload()

        def done(result) -> None:
            if verify:
                self.refresh_effective()
            if not result.ok:
                self.app.toast(f"Config saved, but reload reported: {result.message}", "warn", 8000)

        self.app.run_async(work, done=done)

    def refresh(self) -> None:
        self.load_cli()
        if self.scope_var.get() == "Project":
            self._switch_scope()
        else:
            self._oc_path = paths.global_config_file()
            self.load_oc()
        self.refresh_effective()
        self.refresh_backups()
