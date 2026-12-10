"""Skills and plugins: what is installed and where it lives."""

from __future__ import annotations

import base64
import json
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from urllib.error import URLError
from urllib.request import Request, urlopen

from .. import parsers, paths, theme as T
from ..widgets import Badge, Card, MonoText, make_tree

PAD = 26


def scan_skills(project_dir: Path) -> list[dict[str, str]]:
    """Find SKILL.md files in the global and project skill folders."""
    found: list[dict[str, str]] = []
    sources = (
        ("global", paths.skills_dir()),
        ("project", paths.project_skills_dir(project_dir)),
    )
    for source, root in sources:
        try:
            if not root.is_dir():
                continue
            entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for entry in entries:
            skill_md = entry / "SKILL.md" if entry.is_dir() else entry if entry.suffix.lower() == ".md" else None
            if skill_md is None or not skill_md.is_file():
                continue
            try:
                text = skill_md.read_text(encoding="utf-8", errors="replace")[:8000]
            except OSError:
                continue
            meta = parsers.parse_skill_frontmatter(text)
            description = (meta.get("description") or "").strip()
            if not description:
                for line in text.splitlines():
                    if line.startswith("# "):
                        description = line[2:].strip()
                        break
            found.append(
                {
                    "name": meta.get("name") or entry.stem,
                    "description": description,
                    "source": source,
                    "path": str(skill_md),
                }
            )
    return found


class ExtensionsView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app
        self._skills: list[dict[str, str]] = []

        self.columnconfigure(0, weight=3, uniform="ext")
        self.columnconfigure(1, weight=2, uniform="ext")
        self.rowconfigure(0, weight=1)

        # Skills -------------------------------------------------------- #
        skills_card = Card(self, "Skills", subtitle="SKILL.md packages")
        skills_card.grid(row=0, column=0, sticky="nsew", padx=(PAD, 8), pady=(10, 8))
        ttk.Button(skills_card.actions, text="Open folder", style="Ghost.TButton",
                   command=lambda: self.app._open_dir(paths.skills_dir())).pack(side="right")
        ttk.Button(skills_card.actions, text="Search online…", style="Ghost.TButton",
                   command=self._search_online).pack(side="right", padx=(0, 8))
        self.skills_badge = Badge(skills_card.actions, "—", kind="muted", bg=T.PANEL)
        self.skills_badge.pack(side="right", padx=(0, 8))

        self.skills_tree, _ = make_tree(
            skills_card.body,
            [("name", "SKILL", 150, "w"), ("source", "SOURCE", 70, "w"), ("desc", "DESCRIPTION", 250, "w")],
            height=9,
        )
        self.skills_tree.bind("<<TreeviewSelect>>", lambda _e: self._show_skill())

        self.skill_detail = tk.Label(
            skills_card.body, text="", bg=T.PANEL, fg=T.MUTED, font=T.fonts(self)["mono_small"],
            anchor="w", justify="left", wraplength=560,
        )
        self.skill_detail.pack(fill="x", pady=(10, 0))

        # Plugins ------------------------------------------------------- #
        plugins_card = Card(self, "Plugins", subtitle="installed plugins")
        plugins_card.grid(row=0, column=1, sticky="nsew", padx=(8, PAD), pady=(10, 8))
        ttk.Button(plugins_card.actions, text="Check updates", style="Ghost.TButton",
                   command=self.check_updates).pack(side="right")
        ttk.Button(plugins_card.actions, text="Search online…", style="Ghost.TButton",
                   command=self._search_online_plugins).pack(side="right", padx=(0, 8))
        self.plugins_badge = Badge(plugins_card.actions, "—", kind="muted", bg=T.PANEL)
        self.plugins_badge.pack(side="right", padx=(0, 8))

        self.plugins_tree, _ = make_tree(
            plugins_card.body,
            [("name", "PLUGIN", 280, "w")],
            height=9,
        )

        self.plugin_output = MonoText(plugins_card.body, height=6, readonly=True)
        self.plugin_output.pack(fill="both", expand=True, pady=(10, 0))
        self.plugin_output.set_text("Check updates to see dependency status.")

        note = tk.Label(
            self,
            text="Skills and plugins are enabled through OpenCode's configuration. Studio lists what is "
                 "installed and never rewrites package files.",
            bg=T.BG, fg=T.DIM, font=T.fonts(self)["tiny"], anchor="w",
        )
        note.grid(row=1, column=0, columnspan=2, sticky="ew", padx=PAD, pady=(0, PAD - 8))

    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        self._skills = scan_skills(self.app.project_dir)
        tree = self.skills_tree
        tree.delete(*tree.get_children())
        for index, skill in enumerate(self._skills):
            tree.insert("", "end", iid=str(index),
                        values=(skill["name"], skill["source"], skill["description"][:140]))
        self.skills_badge.set(f"{len(self._skills)} installed", "accent" if self._skills else "muted")
        if self._skills:
            tree.selection_set("0")
            self._show_skill()
        else:
            self.skill_detail.configure(text="No SKILL.md packages found in the global or project skill folders.")

        self.app.run_async(self.app.ocli.plugins, done=self._render_plugins,
                           busy="Loading plugins…")

    def _show_skill(self) -> None:
        selection = self.skills_tree.selection()
        if not selection:
            return
        try:
            skill = self._skills[int(selection[0])]
        except (ValueError, IndexError):
            return
        self.skill_detail.configure(
            text=f"{skill['description'] or '(no description)'}\n{paths.pretty_path(skill['path'])}"
        )

    def _render_plugins(self, plugins: list[str]) -> None:
        if not self.winfo_exists():
            return
        tree = self.plugins_tree
        tree.delete(*tree.get_children())
        for name in plugins or []:
            tree.insert("", "end", values=(name,))
        self.plugins_badge.set(f"{len(plugins or [])} installed", "accent" if plugins else "muted")
        if not plugins:
            self.plugin_output.set_text("No plugins found.")

    def check_updates(self) -> None:
        self.plugin_output.set_text("Checking…")
        self.app.run_async(self.app.ocli.plugin_check, done=self._checked, busy="Checking plugin updates…")

    def _checked(self, result) -> None:
        self.plugin_output.set_text(result.text or "(no output)")
        self.app.toast("Plugin check finished", "ok" if result.ok else "warn")

    # ------------------------------------------------------------------ #
    # Online skill search
    # ------------------------------------------------------------------ #
    def _search_online(self) -> None:
        """Open a dialog to search GitHub for opencode-skill repositories and install them."""
        dialog = SkillSearchDialog(self, self.app)
        self.wait_window(dialog)
        if dialog.installed_skill:
            self.refresh()

    def _search_online_plugins(self) -> None:
        """Open a dialog to search GitHub for opencode-plugin repositories and install them."""
        dialog = PluginSearchDialog(self, self.app)
        self.wait_window(dialog)
        if dialog.installed_plugin:
            self.refresh()


class SkillSearchDialog(tk.Toplevel):
    """Simple dialog to search GitHub for opencode-skill repositories and install one."""

    GITHUB_SEARCH_URL = "https://api.github.com/search/repositories?q=opencode-skill&per_page=20"

    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent)
        self.app = app
        self.installed_skill: str | None = None
        self._results: list[dict] = []

        self.title("Search skills online")
        self.configure(bg=T.PANEL)
        self.geometry("700x500")
        self.transient(parent.winfo_toplevel())
        self.resizable(True, True)

        body = tk.Frame(self, bg=T.PANEL)
        body.pack(fill="both", expand=True, padx=20, pady=16)
        body.columnconfigure(0, weight=1)
        # Rows: 0=title, 1=subtitle, 2=search bar, 3=table (expands), 4=buttons, 5=status
        body.rowconfigure(3, weight=1)

        tk.Label(body, text="Search GitHub for opencode skills", bg=T.PANEL, fg=T.FG,
                 font=T.fonts(self)["h2"], anchor="w").grid(row=0, column=0, sticky="w", pady=(0, 4))
        tk.Label(body, text="Finds repositories matching 'opencode-skill' and lets you install "
                 "their SKILL.md into your global skills folder.",
                 bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"], anchor="w").grid(row=1, column=0, sticky="w", pady=(0, 12))

        # Search bar
        bar = tk.Frame(body, bg=T.PANEL)
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        bar.columnconfigure(0, weight=1)
        self.query_var = tk.StringVar(value="opencode-skill")
        self.query_entry = ttk.Entry(bar, textvariable=self.query_var)
        self.query_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.search_btn = ttk.Button(bar, text="Search", style="Accent.TButton",
                                     command=self._do_search)
        self.search_btn.pack(side="left")

        # Buttons — packed at the very bottom so they always stay visible.
        btns = tk.Frame(body, bg=T.PANEL)
        btns.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        btns.columnconfigure(0, weight=1)
        self.install_btn = ttk.Button(btns, text="Install skill",
                                      style="Accent.TButton",
                                      command=self._install_selected,
                                      state="disabled")
        self.install_btn.pack(side="right", padx=(0, 8))
        ttk.Button(btns, text="Cancel", style="Ghost.TButton",
                   command=self.destroy).pack(side="right")

        self.status = tk.Label(body, text="", bg=T.PANEL, fg=T.DIM,
                               font=T.fonts(self)["tiny"], anchor="w")
        self.status.grid(row=5, column=0, sticky="ew", pady=(4, 0))

        # Results table — row 3 expands to fill remaining space.
        tree_frame = tk.Frame(body, bg=T.PANEL)
        tree_frame.grid(row=3, column=0, sticky="nsew")
        tree_frame.columnconfigure(0, weight=1)
        tree_frame.rowconfigure(0, weight=1)

        keys = ["name", "owner", "desc"]
        self.tree = ttk.Treeview(tree_frame, columns=keys, show="headings",
                                 height=12, selectmode="browse")
        self.tree.heading("name", text="SKILL", anchor="w")
        self.tree.heading("owner", text="OWNER", anchor="w")
        self.tree.heading("desc", text="DESCRIPTION", anchor="w")
        self.tree.column("name", width=300, minwidth=120, anchor="w", stretch=False)
        self.tree.column("owner", width=200, minwidth=80, anchor="w", stretch=False)
        self.tree.column("desc", width=500, minwidth=200, anchor="w", stretch=False)

        vscroll = ttk.Scrollbar(tree_frame, orient="vertical",
                                command=self.tree.yview)
        hscroll = ttk.Scrollbar(tree_frame, orient="horizontal",
                                command=self.tree.xview)
        self.tree.configure(yscrollcommand=vscroll.set,
                            xscrollcommand=hscroll.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        vscroll.grid(row=0, column=1, sticky="ns")
        hscroll.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update_buttons())

        # Auto-search on open
        self.after(50, self._do_search)

        self.grab_set()
        self.bind("<Escape>", lambda _e: self.destroy())

    # ------------------------------------------------------------------ #
    def _do_search(self) -> None:
        """Run the GitHub search in a background thread."""
        query = self.query_var.get().strip() or "opencode-skill"
        url = f"https://api.github.com/search/repositories?q={query}&per_page=20"

        def work() -> tuple[list[dict], str | None]:
            try:
                req = Request(url, headers={"Accept": "application/vnd.github+json",
                                           "User-Agent": "OpenCode-Studio"})
                with urlopen(req, timeout=15) as resp:
                    body = resp.read().decode("utf-8")
                data = json.loads(body)
                items = data.get("items", []) or []
                results = []
                for it in items:
                    results.append({
                        "name": it.get("name", ""),
                        "full_name": it.get("full_name", ""),
                        "desc": it.get("description") or "",
                        "owner": it.get("owner", {}).get("login", ""),
                    })
                return results, None
            except (URLError, json.JSONDecodeError, OSError) as exc:
                msg = str(exc)
                if "403" in msg or "rate limit" in msg.lower():
                    msg = "GitHub API rate limit reached. Try again later."
                return [], msg

        def done(payload: tuple[list[dict], str | None]) -> None:
            results, error = payload
            self.search_btn.configure(state="normal")
            self.tree.delete(*self.tree.get_children())
            self._results = results
            if error:
                self.status.configure(text=f"Search failed: {error}", fg=T.RED)
                return
            for i, r in enumerate(results):
                label = f"{r['name']}  ({r['owner']})"
                self.tree.insert("", "end", iid=str(i),
                                 values=(label, r["owner"], r["desc"][:70]))
            self.status.configure(text=f"Found {len(results)} skill(s)",
                                  fg=T.GREEN if results else T.DIM)
            self._update_buttons()

        self.search_btn.configure(state="disabled")
        self.status.configure(text="Searching…", fg=T.MUTED)
        self.app.run_async(work, done=done, busy="Searching GitHub…")

    def _update_buttons(self) -> None:
        sel = self.tree.selection()
        self.install_btn.configure(state="normal" if sel else "disabled")

    def _install_selected(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        index = int(sel[0])
        skill = self._results[index]
        self._download_skill(skill)

    def _download_skill(self, skill: dict) -> None:
        """Download the skill's SKILL.md from GitHub and save it locally."""
        repo = skill["full_name"]

        def work() -> str | None:
            contents_url = f"https://api.github.com/repos/{repo}/contents/SKILL.md"
            try:
                req = Request(contents_url, headers={"Accept": "application/vnd.github+json",
                                                   "User-Agent": "OpenCode-Studio"})
                with urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                content = base64.b64decode(data.get("content", "")).decode("utf-8", errors="replace")
            except (URLError, json.JSONDecodeError, OSError, KeyError) as exc:
                return f"Could not read SKILL.md from {repo}: {exc}"

            skills_dir = paths.skills_dir()
            try:
                skills_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                return f"Could not create skills folder: {exc}"

            safe_name = skill["name"].replace(" ", "-").replace("/", "-")
            target = skills_dir / f"{safe_name}.md"
            try:
                target.write_text(content, encoding="utf-8")
            except OSError as exc:
                return f"Could not write skill file: {exc}"
            return str(target)

        def done(result: str | None) -> None:
            if result is None:
                self.app.toast("Could not find SKILL.md in that repository", "warn")
                return
            if result.startswith("Could not"):
                self.app.toast(result, "error", 9000)
                return
            self.installed_skill = result
            self.app.toast(f"Skill '{skill['name']}' installed", "ok")
            self.destroy()

        def error(exc: BaseException) -> None:
            self.app.toast(f"Install failed: {exc}", "error", 9000)

        self.app.run_async(work, done=done, error=error, busy=f"Installing {skill['name']}…")


class PluginSearchDialog(tk.Toplevel):
    """Dialog to search GitHub for opencode-plugin repositories and install them."""

    GITHUB_SEARCH_URL = "https://api.github.com/search/repositories?q=opencode-plugin&per_page=20"

    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent)
        self.app = app
        self.installed_plugin: str | None = None
        self._results: list[dict] = []

        self.title("Search plugins online")
        self.configure(bg=T.PANEL)
        self.geometry("700x500")
        self.transient(parent.winfo_toplevel())
        self.resizable(True, True)

        body = tk.Frame(self, bg=T.PANEL)
        body.pack(fill="both", expand=True, padx=20, pady=16)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(3, weight=1)

        tk.Label(body, text="Search GitHub for opencode plugins", bg=T.PANEL, fg=T.FG,
                 font=T.fonts(self)["h2"], anchor="w").grid(row=0, column=0, sticky="w", pady=(0, 4))
        tk.Label(body, text="Finds repositories matching 'opencode-plugin' and lets you install "
                 "their plugin module into your global plugins folder.",
                 bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"], anchor="w").grid(row=1, column=0, sticky="w", pady=(0, 12))

        bar = tk.Frame(body, bg=T.PANEL)
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        bar.columnconfigure(0, weight=1)
        self.query_var = tk.StringVar(value="opencode-plugin")
        self.query_entry = ttk.Entry(bar, textvariable=self.query_var)
        self.query_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.search_btn = ttk.Button(bar, text="Search", style="Accent.TButton",
                                     command=self._do_search)
        self.search_btn.pack(side="left")

        btns = tk.Frame(body, bg=T.PANEL)
        btns.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        btns.columnconfigure(0, weight=1)
        self.install_btn = ttk.Button(btns, text="Install plugin",
                                      style="Accent.TButton",
                                      command=self._install_selected,
                                      state="disabled")
        self.install_btn.pack(side="right", padx=(0, 8))
        ttk.Button(btns, text="Cancel", style="Ghost.TButton",
                   command=self.destroy).pack(side="right")

        self.status = tk.Label(body, text="", bg=T.PANEL, fg=T.DIM,
                               font=T.fonts(self)["tiny"], anchor="w")
        self.status.grid(row=5, column=0, sticky="ew", pady=(4, 0))

        tree_frame = tk.Frame(body, bg=T.PANEL)
        tree_frame.grid(row=3, column=0, sticky="nsew")
        tree_frame.columnconfigure(0, weight=1)
        tree_frame.rowconfigure(0, weight=1)

        keys = ["name", "owner", "desc"]
        self.tree = ttk.Treeview(tree_frame, columns=keys, show="headings",
                                 height=12, selectmode="browse")
        self.tree.heading("name", text="PLUGIN", anchor="w")
        self.tree.heading("owner", text="OWNER", anchor="w")
        self.tree.heading("desc", text="DESCRIPTION", anchor="w")
        self.tree.column("name", width=300, minwidth=120, anchor="w", stretch=False)
        self.tree.column("owner", width=200, minwidth=80, anchor="w", stretch=False)
        self.tree.column("desc", width=500, minwidth=200, anchor="w", stretch=False)

        vscroll = ttk.Scrollbar(tree_frame, orient="vertical",
                                command=self.tree.yview)
        hscroll = ttk.Scrollbar(tree_frame, orient="horizontal",
                                command=self.tree.xview)
        self.tree.configure(yscrollcommand=vscroll.set,
                            xscrollcommand=hscroll.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        vscroll.grid(row=0, column=1, sticky="ns")
        hscroll.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update_buttons())

        self.after(50, self._do_search)

        self.grab_set()
        self.bind("<Escape>", lambda _e: self.destroy())

    def _do_search(self) -> None:
        query = self.query_var.get().strip() or "opencode-plugin"
        url = f"https://api.github.com/search/repositories?q={query}&per_page=20"

        def work() -> tuple[list[dict], str | None]:
            try:
                req = Request(url, headers={"Accept": "application/vnd.github+json",
                                           "User-Agent": "OpenCode-Studio"})
                with urlopen(req, timeout=15) as resp:
                    body = resp.read().decode("utf-8")
                data = json.loads(body)
                items = data.get("items", []) or []
                results = []
                for it in items:
                    results.append({
                        "name": it.get("name", ""),
                        "full_name": it.get("full_name", ""),
                        "desc": it.get("description") or "",
                        "owner": it.get("owner", {}).get("login", ""),
                    })
                return results, None
            except (URLError, json.JSONDecodeError, OSError) as exc:
                msg = str(exc)
                if "403" in msg or "rate limit" in msg.lower():
                    msg = "GitHub API rate limit reached. Try again later."
                return [], msg

        def done(payload: tuple[list[dict], str | None]) -> None:
            results, error = payload
            self.search_btn.configure(state="normal")
            self.tree.delete(*self.tree.get_children())
            self._results = results
            if error:
                self.status.configure(text=f"Search failed: {error}", fg=T.RED)
                return
            for i, r in enumerate(results):
                label = f"{r['name']}  ({r['owner']})"
                self.tree.insert("", "end", iid=str(i),
                                 values=(label, r["owner"], r["desc"][:70]))
            self.status.configure(text=f"Found {len(results)} plugin(s)",
                                  fg=T.GREEN if results else T.DIM)
            self._update_buttons()

        self.search_btn.configure(state="disabled")
        self.status.configure(text="Searching…", fg=T.MUTED)
        self.app.run_async(work, done=done, busy="Searching GitHub…")

    def _update_buttons(self) -> None:
        sel = self.tree.selection()
        self.install_btn.configure(state="normal" if sel else "disabled")

    def _install_selected(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        index = int(sel[0])
        plugin = self._results[index]
        self._download_plugin(plugin)

    def _download_plugin(self, plugin: dict) -> None:
        """Download a plugin module from GitHub and save it locally."""
        repo = plugin["full_name"]

        def work() -> str | None:
            contents_url = f"https://api.github.com/repos/{repo}/contents/plugin.py"
            try:
                req = Request(contents_url, headers={"Accept": "application/vnd.github+json",
                                                   "User-Agent": "OpenCode-Studio"})
                with urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                content = base64.b64decode(data.get("content", "")).decode("utf-8", errors="replace")
            except (URLError, json.JSONDecodeError, OSError, KeyError):
                return f"Could not read plugin.py from {repo}"

            plugins_dir = paths.global_config_dir() / "plugins"
            try:
                plugins_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                return f"Could not create plugins folder: {exc}"

            safe_name = plugin["name"].replace(" ", "-").replace("/", "-")
            target = plugins_dir / f"{safe_name}.py"
            try:
                target.write_text(content, encoding="utf-8")
            except OSError as exc:
                return f"Could not write plugin file: {exc}"
            return str(target)

        def done(result: str | None) -> None:
            if result is None:
                self.app.toast("Could not find plugin.py in that repository", "warn")
                return
            if result.startswith("Could not"):
                self.app.toast(result, "error", 9000)
                return
            self.installed_plugin = result
            self.app.toast(f"Plugin '{plugin['name']}' installed", "ok")
            self.destroy()

        def error(exc: BaseException) -> None:
            self.app.toast(f"Install failed: {exc}", "error", 9000)

        self.app.run_async(work, done=done, error=error, busy=f"Installing {plugin['name']}…")
