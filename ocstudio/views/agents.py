"""Agents: inspect the resolved agents and author new ones in config."""

from __future__ import annotations

import re
import tkinter as tk
from tkinter import messagebox, ttk
from pathlib import Path
from typing import Any

from .. import configstore, paths, theme as T
from ..widgets import Badge, Card, ScrollFrame, make_tree

PAD = 26
TOOLS = [
    "bash", "edit", "write", "read", "grep", "glob", "list",
    "patch", "webfetch", "websearch", "task", "todowrite", "todoread", "skill",
]
ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


class AgentsView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app
        self._agents: list[dict[str, Any]] = []

        self.columnconfigure(0, weight=5, uniform="agents")
        self.columnconfigure(1, weight=7, uniform="agents")
        self.rowconfigure(0, weight=1)

        left = Card(self, "Agents", subtitle="resolved at runtime")
        left.grid(row=0, column=0, sticky="nsew", padx=(PAD, 8), pady=(10, PAD))
        ttk.Button(left.actions, text="New agent…", style="Accent.TButton",
                   command=self.open_new_agent).pack(side="right")

        self.tree, _ = make_tree(
            left.body,
            [("name", "AGENT", 160, "w"), ("mode", "MODE", 90, "w"), ("tools", "TOOLS", 55, "e")],
            height=18,
        )
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_selected())

        self.detail_card = Card(self, "Details")
        self.detail_card.grid(row=0, column=1, sticky="nsew", padx=(8, PAD), pady=(10, PAD))

        self.detail_scroll = ScrollFrame(self.detail_card.body, bg=T.PANEL)
        self.detail_scroll.pack(fill="both", expand=True)
        self.detail_body = tk.Frame(self.detail_scroll.inner, bg=T.PANEL)
        self.detail_body.pack(fill="both", expand=True)
        self.detail_body.columnconfigure(0, weight=1)

        header = tk.Frame(self.detail_body, bg=T.PANEL)
        header.pack(fill="x")
        self.name_label = tk.Label(header, text="Select an agent", bg=T.PANEL, fg=T.FG,
                                   font=T.fonts(self)["h2"], anchor="w")
        self.name_label.pack(side="left")
        self.mode_badge = Badge(header, "", kind="muted", bg=T.PANEL)
        self.mode_badge.pack(side="left", padx=(10, 0))
        ttk.Button(header, text="Remove from config", style="Danger.TButton",
                   command=self.delete_agent).pack(side="right")

        self.desc_label = tk.Label(
            self.detail_body, text="", bg=T.PANEL, fg=T.MUTED, font=T.fonts(self)["small"],
            anchor="w", justify="left", wraplength=560,
        )
        self.desc_label.pack(fill="x", pady=(6, 14))

        tk.Label(self.detail_body, text="PERMISSIONS", bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["tiny"], anchor="w").pack(fill="x", pady=(0, 4))
        self.perm_tree, _ = make_tree(
            self.detail_body,
            [("action", "ACTION", 120, "w"), ("resource", "RESOURCE", 230, "w"), ("effect", "EFFECT", 85, "w")],
            height=6,
        )

        tk.Label(self.detail_body, text="TOOLS", bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["tiny"], anchor="w").pack(fill="x", pady=(14, 4))
        self.tools_holder = tk.Frame(self.detail_body, bg=T.PANEL)
        self.tools_holder.pack(fill="x")

    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.app.run_async(self.app.ocli.debug_agents, done=self._render,
                           busy="Loading agents…")

    def _render(self, agents: list[dict]) -> None:
        if not self.winfo_exists():
            return
        self._agents = agents or []
        tree = self.tree
        tree.delete(*tree.get_children())
        for agent in self._agents:
            agent_id = str(agent.get("id") or agent.get("name") or "?")
            perms = agent.get("permissions") or []
            denied = sum(1 for p in perms if str(p.get("effect")) == "deny")
            tools = "all" if not denied else f"-{denied}"
            tags = ("muted",) if agent.get("hidden") else ()
            tree.insert("", "end", iid=agent_id,
                        values=(agent.get("name") or agent_id, agent.get("mode") or "primary", tools),
                        tags=tags)
        if self._agents:
            first = str(self._agents[0].get("id") or self._agents[0].get("name"))
            tree.selection_set(first)
            self._show_selected()

    def _selected(self) -> dict | None:
        selection = self.tree.selection()
        if not selection:
            return None
        agent_id = selection[0]
        for agent in self._agents:
            if str(agent.get("id") or agent.get("name")) == agent_id:
                return agent
        return None

    def _show_selected(self) -> None:
        agent = self._selected()
        if not agent:
            return
        self.detail_scroll.scroll_to_top()
        agent_id = str(agent.get("id") or agent.get("name"))
        self.name_label.configure(text=agent.get("name") or agent_id)
        mode = str(agent.get("mode") or "primary")
        self.mode_badge.set(mode, "ok" if mode == "primary" else "info")
        self.desc_label.configure(text=agent.get("description") or "No description")

        tree = self.perm_tree
        tree.delete(*tree.get_children())
        perms = agent.get("permissions") or []
        if not perms:
            tree.insert("", "end", values=("—", "No explicit permissions", ""), tags=("muted",))
        for perm in perms:
            effect = str(perm.get("effect") or "")
            tag = "ok" if effect == "allow" else "warn" if effect == "ask" else "error"
            tree.insert("", "end", values=(perm.get("action") or "*", perm.get("resource") or "*", effect),
                        tags=(tag,))

        for child in self.tools_holder.winfo_children():
            child.destroy()
        denied_tools = {str(p.get("action")) for p in perms if str(p.get("effect")) == "deny"}
        for index, tool in enumerate(TOOLS):
            row, col = divmod(index, 5)
            enabled = tool not in denied_tools
            tk.Label(
                self.tools_holder,
                text=f"{tool}",
                bg=T.PANEL_ALT if enabled else T.PANEL,
                fg=T.GREEN if enabled else T.DIM,
                font=T.fonts(self)["tiny"],
                padx=8, pady=3,
            ).grid(row=row, column=col, sticky="w", padx=(0, 6), pady=3)

    # ------------------------------------------------------------------ #
    def _target_config(self) -> Path:
        return paths.existing_project_config(self.app.project_dir) or paths.global_config_file()

    def open_new_agent(self) -> None:
        AgentDialog(self, self.app, on_saved=self.refresh)

    def delete_agent(self) -> None:
        agent = self._selected()
        if not agent:
            self.app.toast("Select an agent first", "warn")
            return
        agent_id = str(agent.get("id") or agent.get("name"))
        target = self._target_config()
        doc = configstore.load_document(target)
        data = doc.as_dict()
        bucket = "agents" if isinstance(data.get("agents"), dict) else "agent" if isinstance(data.get("agent"), dict) else None
        if bucket is None or agent_id not in (data.get(bucket) or {}):
            messagebox.showinfo(
                "Built-in agent",
                f"'{agent_id}' is built in and is not defined in your configuration files,\n"
                "so there is nothing to remove.",
                parent=self,
            )
            return
        if not messagebox.askyesno("Remove agent", f"Remove '{agent_id}' from {target.name}?", parent=self):
            return
        try:
            configstore.update_json_file(target, lambda d: d.get(bucket, {}).pop(agent_id, None))
        except configstore.ConfigError as exc:
            self.app.toast(str(exc), "error", 9000)
            return
        self.app.toast(f"Removed {agent_id}", "ok")
        self.refresh()


class AgentDialog(tk.Toplevel):
    def __init__(self, parent: AgentsView, app, on_saved) -> None:
        super().__init__(parent)
        self.app = app
        self.on_saved = on_saved
        self.title("New agent")
        self.configure(bg=T.PANEL)
        self.geometry("640x680")
        self.transient(parent.winfo_toplevel())
        self.resizable(False, True)

        body = tk.Frame(self, bg=T.PANEL)
        body.pack(fill="both", expand=True, padx=22, pady=18)

        tk.Label(body, text="Create agent", bg=T.PANEL, fg=T.FG,
                 font=T.fonts(self)["h2"], anchor="w").pack(fill="x")
        tk.Label(body, text="Written to the project config when it exists, otherwise global.",
                 bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"], anchor="w").pack(fill="x", pady=(2, 14))

        self.id_var = tk.StringVar()
        self.mode_var = tk.StringVar(value="primary")
        self.effect_var = tk.StringVar(value="deny")

        self._labeled_entry(body, "Agent id", self.id_var, "e.g. release-notes")
        self._labeled_combo(body, "Mode", self.mode_var, ["primary", "subagent"])

        tk.Label(body, text="Description", bg=T.PANEL, fg=T.FG_SOFT,
                 font=T.fonts(self)["small"], anchor="w").pack(fill="x", pady=(10, 4))
        self.desc = tk.Text(body, height=3, wrap="word")
        T.style_text(self.desc, mono=False, wrap="word")
        self.desc.configure(highlightthickness=1, highlightbackground=T.BORDER, padx=10, pady=8)
        self.desc.pack(fill="x")

        self._labeled_combo(body, "Default permission", self.effect_var, ["deny", "ask", "allow"])

        tk.Label(body, text="TOOLS ENABLED", bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["tiny"], anchor="w").pack(fill="x", pady=(14, 4))
        tools = tk.Frame(body, bg=T.PANEL)
        tools.pack(fill="x")
        self.tool_vars: dict[str, tk.BooleanVar] = {}
        for index, tool in enumerate(TOOLS):
            row, col = divmod(index, 4)
            var = tk.BooleanVar(value=True)
            self.tool_vars[tool] = var
            ttk.Checkbutton(tools, text=tool, variable=var).grid(
                row=row, column=col, sticky="w", padx=(0, 16), pady=2
            )

        buttons = tk.Frame(body, bg=T.PANEL)
        buttons.pack(fill="x", side="bottom", pady=(18, 0))
        ttk.Button(buttons, text="Cancel", style="Ghost.TButton", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Create agent", style="Accent.TButton",
                   command=self.save).pack(side="right", padx=(0, 8))

        self.id_var.trace_add("write", lambda *_a: self._validate())
        self.grab_set()
        self.bind("<Escape>", lambda _e: self.destroy())

    def _labeled_entry(self, parent, label: str, var: tk.StringVar, hint: str) -> None:
        tk.Label(parent, text=label, bg=T.PANEL, fg=T.FG_SOFT,
                 font=T.fonts(self)["small"], anchor="w").pack(fill="x", pady=(8, 4))
        ttk.Entry(parent, textvariable=var).pack(fill="x")
        tk.Label(parent, text=hint, bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["tiny"], anchor="w").pack(fill="x", pady=(2, 0))

    def _labeled_combo(self, parent, label: str, var: tk.StringVar, values: list[str]) -> None:
        tk.Label(parent, text=label, bg=T.PANEL, fg=T.FG_SOFT,
                 font=T.fonts(self)["small"], anchor="w").pack(fill="x", pady=(10, 4))
        ttk.Combobox(parent, textvariable=var, values=values, state="readonly").pack(fill="x")

    def _validate(self) -> bool:
        agent_id = self.id_var.get().strip()
        return bool(ID_RE.match(agent_id))

    def save(self) -> None:
        agent_id = self.id_var.get().strip()
        if not ID_RE.match(agent_id):
            self.app.toast("Agent id must be lowercase letters, digits, dot, dash or underscore", "error")
            return
        description = self.desc.get("1.0", "end-1c").strip()
        enabled = [t for t, v in self.tool_vars.items() if v.get()]
        spec: dict[str, Any] = {
            "description": description or agent_id,
            "mode": self.mode_var.get(),
        }
        disabled = {t: False for t in TOOLS if t not in enabled}
        if disabled:
            spec["tools"] = disabled
        effect = self.effect_var.get()
        if effect != "allow":
            spec["permission"] = {"*": effect}

        target = self.app.project_dir / "opencode.jsonc"
        if not target.is_file():
            existing = paths.existing_project_config(self.app.project_dir)
            target = existing or paths.global_config_file()

        def mutate(data: dict[str, Any]) -> None:
            bucket = "agents" if isinstance(data.get("agents"), dict) or "agent" not in data else "agent"
            data.setdefault(bucket, {})
            if not isinstance(data[bucket], dict):
                data[bucket] = {}
            data[bucket][agent_id] = spec

        try:
            backup = configstore.update_json_file(target, mutate, schema="https://opencode.ai/config.json")
        except configstore.ConfigError as exc:
            self.app.toast(str(exc), "error", 9000)
            return

        self.app.toast(f"Agent '{agent_id}' created (backup: {backup.name if backup else 'none'})", "ok")
        self.destroy()
        self.on_saved()
        self.app.run_async(self.app.ocli.reload, done=lambda _r: None)
