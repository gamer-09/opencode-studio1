"""MCP servers: list status and add remote servers through the CLI."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .. import theme as T
from ..widgets import Badge, Card, empty_state, make_tree

PAD = 26


class McpView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app
        self._servers: list[dict[str, str]] = []

        card = Card(self, "MCP servers", subtitle="Model Context Protocol")
        card.pack(fill="both", expand=True, padx=PAD, pady=(10, PAD))

        ttk.Button(card.actions, text="Add server…", style="Accent.TButton",
                   command=self.open_add).pack(side="right")
        self.count_badge = Badge(card.actions, "—", kind="muted", bg=T.PANEL)
        self.count_badge.pack(side="right", padx=(0, 10))

        self.holder = tk.Frame(card.body, bg=T.PANEL)
        self.holder.pack(fill="both", expand=True)
        self.tree, _ = make_tree(
            self.holder,
            [("name", "SERVER", 190, "w"), ("status", "STATUS", 200, "w"), ("raw", "DETAIL", 420, "w")],
            height=10,
        )
        self.tree_frame = self.tree.master

        info = tk.Frame(card.body, bg=T.PANEL)
        info.pack(fill="x", pady=(14, 0))
        tk.Label(
            info,
            text="Remote servers authenticate with OAuth. If a server shows 'needs auth', run "
                 "`/mcps` inside the OpenCode TUI and sign in there — Studio never handles keys.",
            bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["small"], justify="left", anchor="w",
            wraplength=760,
        ).pack(fill="x")

        self.empty = empty_state(
            self.holder,
            "No MCP servers configured",
            "Add one with the button above, or run `opencode mcp add <name> --global --url <url>`.",
        )

    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        self.app.run_async(self.app.ocli.mcp_servers, done=self._render, busy="Loading MCP servers…")

    def _render(self, servers: list[dict]) -> None:
        if not self.winfo_exists():
            return
        self._servers = servers or []
        tree = self.tree
        tree.delete(*tree.get_children())
        for server in self._servers:
            status = (server.get("status") or "").strip()
            low = status.lower()
            tag = "error" if "fail" in low or "stopped" in low else "warn" if "auth" in low else "ok" if "connect" in low or "ready" in low else ""
            tree.insert("", "end", values=(server.get("name", "?"), status or "unknown", server.get("raw", "")), tags=(tag,) if tag else ())
        self.count_badge.set(f"{len(self._servers)} configured", "accent" if self._servers else "muted")
        if self._servers:
            self.empty.pack_forget()
            if not self.tree_frame.winfo_ismapped():
                self.tree_frame.pack(fill="both", expand=True)
        else:
            self.tree_frame.pack_forget()
            self.empty.pack(fill="both", expand=True)

    def open_add(self) -> None:
        AddMcpDialog(self, self.app, on_saved=self.refresh)


class AddMcpDialog(tk.Toplevel):
    def __init__(self, parent: McpView, app, on_saved) -> None:
        super().__init__(parent)
        self.app = app
        self.on_saved = on_saved
        self.title("Add MCP server")
        self.configure(bg=T.PANEL)
        self.geometry("560x320")
        self.transient(parent.winfo_toplevel())
        self.resizable(False, False)

        body = tk.Frame(self, bg=T.PANEL)
        body.pack(fill="both", expand=True, padx=22, pady=18)

        tk.Label(body, text="Add remote MCP server", bg=T.PANEL, fg=T.FG,
                 font=T.fonts(self)["h2"], anchor="w").pack(fill="x")
        tk.Label(body, text="Runs `opencode mcp add <name> --url <url>` — OAuth handled by OpenCode.",
                 bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"], anchor="w").pack(fill="x", pady=(2, 14))

        self.name_var = tk.StringVar()
        self.url_var = tk.StringVar()
        self.global_var = tk.BooleanVar(value=True)

        self._field(body, "Name", self.name_var, "e.g. github")
        self._field(body, "URL", self.url_var, "https://example.com/mcp")
        ttk.Checkbutton(body, text="Write to global config (recommended)", variable=self.global_var).pack(
            anchor="w", pady=(12, 0)
        )

        buttons = tk.Frame(body, bg=T.PANEL)
        buttons.pack(fill="x", side="bottom", pady=(18, 0))
        ttk.Button(buttons, text="Cancel", style="Ghost.TButton", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Add server", style="Accent.TButton",
                   command=self.save).pack(side="right", padx=(0, 8))

        self.grab_set()
        self.bind("<Escape>", lambda _e: self.destroy())

    def _field(self, parent, label: str, var: tk.StringVar, hint: str) -> None:
        tk.Label(parent, text=label, bg=T.PANEL, fg=T.FG_SOFT,
                 font=T.fonts(self)["small"], anchor="w").pack(fill="x", pady=(8, 4))
        entry = ttk.Entry(parent, textvariable=var)
        entry.pack(fill="x")
        tk.Label(parent, text=hint, bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["tiny"], anchor="w").pack(fill="x", pady=(2, 0))

    def save(self) -> None:
        name = self.name_var.get().strip()
        url = self.url_var.get().strip()
        if not name or not url:
            self.app.toast("Name and URL are required", "warn")
            return
        if not url.startswith(("http://", "https://")):
            self.app.toast("URL must start with http:// or https://", "warn")
            return

        self.app.run_async(
            lambda: self.app.ocli.add_mcp(name, url, self.global_var.get()),
            done=self._added,
            busy="Adding MCP server…",
        )

    def _added(self, result) -> None:
        if result.ok:
            self.app.toast(f"MCP '{self.name_var.get().strip()}' added", "ok")
            self.destroy()
            self.on_saved()
        else:
            self.app.toast(f"Add failed: {result.message}", "error", 9000)
