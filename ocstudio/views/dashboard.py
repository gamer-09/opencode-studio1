"""Dashboard: health, usage KPIs, recent activity and config sources."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .. import configstore, parsers, paths, theme as T
from ..widgets import Badge, Card, Dot, StatTile, ScrollFrame, make_tree

PAD = 26


class DashboardView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app
        self._busy = False

        self._scroll = ScrollFrame(self, bg=T.BG)
        self._scroll.pack(fill="both", expand=True)
        self.inner = tk.Frame(self._scroll.inner, bg=T.BG)
        self.inner.pack(fill="both", expand=True, padx=PAD, pady=(4, PAD))

        self.banner = self._build_banner()
        self.body = tk.Frame(self.inner, bg=T.BG)
        self.body.pack(fill="both", expand=True)
        self.body.columnconfigure(0, weight=2, uniform="dash")
        self.body.columnconfigure(1, weight=1, uniform="dash")

        self._build_tiles()
        self._build_quick_actions()
        self._build_environment()
        self._build_recent_sessions()
        self._build_providers()
        self._build_sources()

    # ------------------------------------------------------------------ #
    def _build_banner(self) -> tk.Frame:
        banner = tk.Frame(self.inner, bg="#3a2a12", highlightthickness=1, highlightbackground=T.ORANGE)
        # Shown only when the CLI is genuinely missing; the layout audit treats
        # it as a transient widget rather than a squeezed one.
        banner._ocstudio_transient = True  # type: ignore[attr-defined]
        row = tk.Frame(banner, bg="#3a2a12")
        row.pack(fill="x", padx=16, pady=12)
        tk.Label(row, text="OpenCode CLI not found", bg="#3a2a12", fg=T.ORANGE,
                 font=T.fonts(self)["body_bold"]).pack(anchor="w")
        tk.Label(
            row,
            text="Install it with `npm i -g opencode-ai`, then press Retry. "
                 "Studio will still open, but live data will be empty.",
            bg="#3a2a12", fg=T.FG_SOFT, font=T.fonts(self)["small"], anchor="w", justify="left",
        ).pack(anchor="w", pady=(2, 0))
        ttk.Button(row, text="Retry", style="Ghost.TButton", command=self.refresh).pack(anchor="w", pady=(8, 0))
        return banner

    def _build_tiles(self) -> None:
        row = tk.Frame(self.body, bg=T.BG)
        row.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 16))
        for index in range(4):
            row.columnconfigure(index, weight=1, uniform="tile")
        self.tile_sessions = StatTile(row, "Sessions", "—", "last 30 days", color=T.AQUA)
        self.tile_cost = StatTile(row, "Spend", "—", "last 30 days", color=T.GREEN)
        self.tile_tools = StatTile(row, "Tool success", "—", "—", color=T.ACCENT)
        self.tile_cache = StatTile(row, "Cache reads", "—", "tokens served", color=T.PURPLE)
        for index, tile in enumerate(
            (self.tile_sessions, self.tile_cost, self.tile_tools, self.tile_cache)
        ):
            tile.grid(row=0, column=index, sticky="nsew", padx=(0 if index == 0 else 8, 0))

    def _build_quick_actions(self) -> None:
        card = Card(self.body, "Quick actions")
        card.grid(row=1, column=0, sticky="nsew", padx=(0, 8), pady=(0, 16))
        grid = tk.Frame(card.body, bg=T.PANEL)
        grid.pack(fill="both", expand=True)
        for index in range(3):
            grid.columnconfigure(index, weight=1, uniform="qa")
        actions = [
            ("Start OpenCode", self.app.action_launch, "Accent.TButton"),
            ("Reload config", self.app.action_reload, "TButton"),
            ("Restart service", self.app.action_restart, "TButton"),
            ("Browse models", lambda: self.app.show("models"), "TButton"),
            ("Edit configuration", lambda: self.app.show("config"), "TButton"),
            ("Open logs", self.app.action_open_logs, "TButton"),
        ]
        for index, (label, callback, style) in enumerate(actions):
            row, col = divmod(index, 3)
            ttk.Button(grid, text=label, style=style, command=callback).grid(
                row=row, column=col, sticky="ew", padx=(0 if col == 0 else 8, 0), pady=(0, 8)
            )

    def _build_environment(self) -> None:
        card = Card(self.body, "Environment")
        card.grid(row=1, column=1, sticky="nsew", padx=(8, 0), pady=(0, 16))
        self.env_rows = tk.Frame(card.body, bg=T.PANEL)
        self.env_rows.pack(fill="both", expand=True)

        self.env = {}
        for key, label in (
            ("version", "OpenCode"),
            ("service", "Service"),
            ("project", "Project"),
        ):
            row = tk.Frame(self.env_rows, bg=T.PANEL)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=label, bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"],
                     anchor="w", width=10).pack(side="left")
            value = tk.Label(row, text="—", bg=T.PANEL, fg=T.FG_SOFT,
                             font=T.fonts(self)["mono_small"], anchor="w", justify="left")
            value.pack(side="left", fill="x", expand=True)
            self.env[key] = value

        tk.Label(
            self.env_rows,
            text="configs, backups and logs are listed below",
            bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"], anchor="w",
            justify="left", wraplength=250,
        ).pack(fill="x", pady=(10, 0))

        self.service_dot = Dot(card.actions, T.MUTED, size=10, bg=T.PANEL)
        self.service_dot.pack(side="right")
        self.service_badge = Badge(card.actions, "checking", kind="muted", bg=T.PANEL)
        self.service_badge.pack(side="right", padx=(0, 8))

    def _build_recent_sessions(self) -> None:
        card = Card(self.body, "Recent sessions")
        card.grid(row=2, column=0, sticky="nsew", padx=(0, 8), pady=(0, 16))
        ttk.Button(card.actions, text="All sessions", style="Link.TButton",
                   command=lambda: self.app.show("sessions")).pack(side="right")
        self.sessions_tree, _ = make_tree(
            card.body,
            [("title", "TITLE", 280, "w"), ("when", "WHEN", 130, "w"), ("id", "ID", 100, "w")],
            height=6,
        )
        self.sessions_tree.bind("<Double-1>", self._copy_session)

    def _build_providers(self) -> None:
        card = Card(self.body, "Providers")
        card.grid(row=2, column=1, sticky="nsew", padx=(8, 0), pady=(0, 16))
        self.providers_holder = tk.Frame(card.body, bg=T.PANEL)
        self.providers_holder.pack(fill="both", expand=True)

    def _build_sources(self) -> None:
        card = Card(self.body, "Files & config sources", subtitle="merged root → project")
        card.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=(0, 0))
        self.sources_tree, _ = make_tree(
            card.body,
            [("type", "TYPE", 110, "w"), ("path", "PATH", 520, "w"), ("keys", "DETAIL", 140, "e")],
            height=6,
        )

    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        if self._busy:
            return
        self._busy = True
        app = self.app

        def collect():
            return {
                "version": app.ocli.version(),
                "service": app.ocli.service_url(),
                "stats": app.ocli.stats(30),
                "sessions": app.ocli.sessions(),
                "auth": app.ocli.auth(),
                "docs": app.ocli.debug_config(),
            }

        app.run_async(collect, done=self._render, error=self._failed, busy="Loading dashboard…")

    def _failed(self, exc: BaseException) -> None:
        self._busy = False
        self.app.toast(f"Dashboard: {exc}", "error")

    def on_boot(self) -> None:
        self.refresh()

    # ------------------------------------------------------------------ #
    def _render(self, data: dict) -> None:
        self._busy = False
        if not self.winfo_exists():
            return
        app = self.app
        # Treat a reported version as "installed" even if the app-level boot
        # probe has not finished yet, so the warning banner never flashes on a
        # healthy machine.
        available = app.opencode_available or bool(data.get("version"))

        if available:
            self.banner.pack_forget()
        else:
            self.banner.pack(fill="x", pady=(0, 16), before=self.body)

        self._render_tiles(data.get("stats") or {})
        self._render_environment(data)
        self._render_sessions(data.get("sessions") or [])
        self._render_providers(data.get("auth") or [])
        self._render_sources(data.get("docs") or [])

    def _render_tiles(self, stats: dict) -> None:
        sessions = stats.get("sessions", 0)
        self.tile_sessions.set(
            str(sessions),
            f"{parsers.human_number(stats.get('prompts', 0))} prompts · "
            f"{parsers.human_number(stats.get('steps', 0))} steps",
        )
        self.tile_cost.set(
            parsers.human_money(stats.get("cost", 0)),
            f"{parsers.human_number(stats.get('tokens_in', 0))} in / "
            f"{parsers.human_number(stats.get('tokens_out', 0))} out",
        )
        rate = stats.get("success_rate", 0.0)
        failures = stats.get("tool_failed", 0)
        self.tile_tools.set(
            f"{rate * 100:.1f}%",
            f"{parsers.human_number(stats.get('tool_ok', 0))} ok · {failures} failed",
            color=T.GREEN if rate >= 0.97 else T.ORANGE if rate >= 0.9 else T.RED,
        )
        self.tile_cache.set(
            parsers.human_number(stats.get("cache_read", 0)),
            f"{parsers.human_number(stats.get('tokens_reasoning', 0))} reasoning tokens",
        )

    def _render_environment(self, data: dict) -> None:
        app = self.app
        version = data.get("version") or ""
        self.env["version"].configure(text=f"v{version}" if version else "not installed")
        service = data.get("service")
        self.env["service"].configure(text=service or "not running")
        if service:
            self.service_dot.set_color(T.GREEN)
            self.service_badge.set("online", "ok")
        else:
            self.service_dot.set_color(T.ORANGE)
            self.service_badge.set("offline", "warn")
        self.env["project"].configure(text=paths.ellipsize(paths.pretty_path(app.project_dir), 26))

    def _render_sessions(self, sessions: list[dict]) -> None:
        tree = self.sessions_tree
        tree.delete(*tree.get_children())
        if not sessions:
            tree.insert("", "end", values=("No sessions in this project yet", "", ""), tags=("muted",))
            return
        for session in sessions[:8]:
            tree.insert(
                "",
                "end",
                iid=session["id"],
                values=(
                    session.get("title") or "(untitled)",
                    parsers.short_time(session.get("when", "")),
                    session["id"][:16],
                ),
            )

    def _copy_session(self, _event: tk.Event) -> None:
        selection = self.sessions_tree.selection()
        if not selection:
            return
        try:
            self.app.clipboard_clear()
            self.app.clipboard_append(selection[0])
            self.app.toast("Session id copied", "ok")
        except tk.TclError:
            pass

    def _render_providers(self, auth: list[dict]) -> None:
        for child in self.providers_holder.winfo_children():
            child.destroy()
        if not auth:
            tk.Label(
                self.providers_holder,
                text="No credentials stored.",
                bg=T.PANEL,
                fg=T.DIM,
                font=T.fonts(self)["small"],
            ).pack(anchor="w", pady=6)
            return
        for entry in auth:
            row = tk.Frame(self.providers_holder, bg=T.PANEL)
            row.pack(fill="x", pady=2)
            Dot(row, T.GREEN, size=8, bg=T.PANEL).pack(side="left", pady=(2, 0))
            tk.Label(row, text=entry.get("provider") or entry.get("name"), bg=T.PANEL, fg=T.FG_SOFT,
                     font=T.fonts(self)["body"], anchor="w").pack(side="left", padx=(8, 0))
            Badge(row, entry.get("status") or "stored", kind="ok", bg=T.PANEL).pack(side="right")

    def _render_sources(self, docs: list[dict]) -> None:
        tree = self.sources_tree
        tree.delete(*tree.get_children())

        rows: list[tuple[str, str, str, tuple[str, ...]]] = []

        cli_doc = configstore.load_document(paths.cli_config_file())
        cli_detail = f"{len(cli_doc.as_dict())} keys" if cli_doc.ok else "unreadable"
        rows.append(("cli", paths.pretty_path(paths.cli_config_file()), cli_detail,
                     ("error",) if not cli_doc.ok else ()))

        for doc in docs:
            info = doc.get("info") or {}
            keys = len(info) if isinstance(info, dict) else 0
            kind = str(doc.get("type") or "file")
            rows.append((kind, paths.pretty_path(doc.get("path") or "—"), f"{keys} keys",
                         ("accent",) if kind == "document" else ()))

        backup_dir = paths.backups_dir()
        rows.append(("backups", paths.pretty_path(backup_dir),
                     f"{len(configstore.list_backups())} files", ("muted",)))

        log_path = paths.log_file()
        log_detail = "missing"
        try:
            if log_path.is_file():
                log_detail = parsers.human_bytes(log_path.stat().st_size)
            else:
                log_detail = "missing"
        except OSError:
            log_detail = "unreadable"
        rows.append(("log", paths.pretty_path(log_path), log_detail,
                     () if log_path.is_file() else ("warn",)))

        for kind, path, detail, tags in rows:
            tree.insert("", "end", values=(kind, path, detail), tags=tags)
