"""Application shell: window chrome, navigation, async plumbing, palette."""

from __future__ import annotations

import queue
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any, Callable

from . import __app_name__, __version__, debug, paths, theme as T
from .ocli import OCli
from .widgets import Badge, Dot, Spinner

#: (key, label, description) — the sidebar order.
NAV = [
    ("dashboard", "Dashboard", "Overview, health and usage"),
    ("launch", "Launch", "Start OpenCode and inspect the project"),
    ("models", "Models", "Browse models and set the default"),
    ("config", "Configuration", "CLI settings, config files, backups"),
    ("agents", "Agents", "Agents, tools and permissions"),
    ("mcp", "MCP Servers", "Model Context Protocol servers"),
    ("sessions", "Sessions", "Browse and resume past sessions"),
    ("chat", "Chat", "Send prompts and stream output inside Studio"),
    ("extensions", "Skills & Plugins", "Installed skills and plugins"),
    ("logs", "Logs", "What the server is doing, in plain rows"),
    ("debug", "Debug", "Command log, timings and raw output"),
]  # judge / simulation / plan / files / rules are now AI context inside Chat, not separate pages

VIEW_MODULES = {
    "dashboard": ("dashboard", "DashboardView"),
    "launch": ("launch", "LaunchView"),
    "models": ("models", "ModelsView"),
    "config": ("config", "ConfigView"),
    "agents": ("agents", "AgentsView"),
    "mcp": ("mcp", "McpView"),
    "sessions": ("sessions", "SessionsView"),
    "chat": ("chat", "ChatView"),
    "extensions": ("extensions", "ExtensionsView"),
    "logs": ("logs", "LogsView"),
    "debug": ("debug", "DebugView"),
}  # files/rules/judge/simulation/plan removed — now AI-context inside Chat


class Studio(tk.Tk):
    def __init__(
        self,
        project_dir: str | Path | None = None,
        start_view: str = "chat",
        verbose: bool | None = None,
    ) -> None:
        super().__init__()
        debug.configure(verbose)
        self.project_dir = Path(project_dir or Path.cwd()).resolve()
        self.ocli = OCli(self.project_dir)
        self.opencode_available = False
        self.opencode_version = ""
        debug.info(
            "app",
            f"Starting OpenCode Studio {__version__}",
            detail=f"project: {self.project_dir}\nlog: {debug.studio_log_path()}",
        )

        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ocstudio")
        self._queue: queue.Queue[tuple[str, Callable | None, Any, BaseException | None, bool]] = queue.Queue()
        self._drain_job: str | None = None
        self._closing = False
        self._busy = 0
        self._boot_token = 0
        self._views: dict[str, tk.Frame] = {}
        self._nav_items: dict[str, tk.Frame] = {}
        self._current = ""
        self._collapsed = False
        self._original_nav_labels: dict[str, str] = {}
        self._toast_job: str | None = None
        self._palette: CommandPalette | None = None
        #: Files the user has uploaded / attached so they can be referenced by
        #: other views (e.g. pasted into an OpenCode prompt).
        self.attachments: list[dict[str, str]] = []
        #: Project rules the AI must follow; persisted to ``.opencode/rules.md``.
        #: Loaded synchronously here so the very first ChatView widget shows the
        #: rules already on disk. If we waited for the async boot, the widget
        #: would start empty and sending a prompt would wipe the rules file.
        self.rules: list[str] = []
        self.load_rules()
        #: To-do steps for the current request; cleared when all are done.
        self._plan_steps: list[dict] = []
        #: Simulation run results.
        self._sim_results: list[dict] = []

        self.title(f"{__app_name__} — {self.project_dir.name}")
        # Fit the screen: a 1320x860 default is pointless on a 1280x800 display.
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        width = min(1320, max(1000, screen_w - 120))
        height = min(880, max(640, screen_h - 160))
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 2 - 24)
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.minsize(min(1000, width), min(620, height))
        T.apply(self)

        paths.ensure_app_dirs()
        self._build()
        self._bind_keys()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._drain_job = self.after(80, self._drain)
        self.show(start_view if start_view in VIEW_MODULES else "chat")
        self.after(120, self._boot)

    # ------------------------------------------------------------------ #
    # Construction
    # ------------------------------------------------------------------ #
    def _build(self) -> None:
        self.columnconfigure(0, minsize=150)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)
        self._build_sidebar()
        self._build_header()
        self.content = tk.Frame(self, bg=T.BG)
        self.content.grid(row=1, column=1, sticky="nsew")
        self.content.columnconfigure(0, weight=1)
        self.content.rowconfigure(0, weight=1)
        self._build_statusbar()

    def _build_sidebar(self) -> None:
        f = T.fonts(self)
        # Sidebar width: expanded 150px, collapsed 40px (icon-only)
        self._sidebar_width = 150 if not self._collapsed else 40
        side = tk.Frame(self, bg=T.SIDEBAR, width=self._sidebar_width)
        side.grid(row=0, column=0, rowspan=2, sticky="nsw")
        # Children are packed, so pack propagation is what must be stopped —
        # otherwise the column sizes to the widest child (the canvas requests
        # ~378px) and the width option above is ignored.
        side.pack_propagate(False)
        self._sidebar = side

        # Toggle button for collapse/expand
        self._collapse_btn = tk.Frame(side, bg=T.SIDEBAR, cursor="hand2")
        self._collapse_btn.pack(anchor="w", padx=6, pady=4)
        self._collapse_bar = tk.Frame(self._collapse_btn, bg=T.ACCENT, width=3)
        self._collapse_bar.pack(side="left", fill="y")
        self._collapse_text = tk.Label(
            self._collapse_btn,
            text="▶" if self._collapsed else "◀",
            bg=T.SIDEBAR,
            fg=T.MUTED,
            font=f["body"],
            anchor="w",
        )
        self._collapse_text.pack(side="left", padx=4)
        for _w in (self._collapse_btn, self._collapse_bar, self._collapse_text):
            _w.bind("<Button-1>", self._toggle_sidebar)
        self._collapse_btn.bind("<Enter>", lambda _e: self._collapse_btn.configure(cursor="hand2"))
        self._collapse_btn.bind("<Leave>", lambda _e: self._collapse_btn.configure(cursor=""))

        brand = tk.Frame(side, bg=T.SIDEBAR)
        self._brand = brand
        brand.pack(fill="x", padx=10, pady=(10, 2))
        tk.Label(brand, text="OPENCODE", bg=T.SIDEBAR, fg=T.FG, font=f["h2"]).pack(anchor="w")
        row = tk.Frame(brand, bg=T.SIDEBAR)
        row.pack(anchor="w")
        tk.Label(row, text="STUDIO", bg=T.SIDEBAR, fg=T.ACCENT, font=f["h3"]).pack(side="left")
        tk.Label(row, text=f"v{__version__}", bg=T.SIDEBAR, fg=T.DIM, font=f["tiny"]).pack(
            side="left", padx=(8, 0), pady=(3, 0)
        )

        tk.Frame(side, bg=T.BORDER_SOFT, height=1).pack(fill="x", padx=10, pady=(8, 4))

        # Scrollable nav — pack directly inside a canvas so we can scroll when
        # 15 items don't fit on small screens.  Canvas width hugs the content.
        self._nav_canvas = tk.Canvas(side, bg=T.SIDEBAR, highlightthickness=0, borderwidth=0)
        self._nav_scroll = ttk.Scrollbar(side, orient="vertical", command=self._nav_canvas.yview)
        self._nav_canvas.configure(yscrollcommand=self._nav_scroll.set)

        nav_inner = tk.Frame(self._nav_canvas, bg=T.SIDEBAR)
        self._nav_window = self._nav_canvas.create_window(
            (0, 0), window=nav_inner, anchor="nw"
        )
        nav_inner.bind(
            "<Configure>",
            lambda _e: self._nav_canvas.configure(scrollregion=self._nav_canvas.bbox("all")),
        )
        self._nav_canvas.bind(
            "<Configure>",
            lambda _e: self._nav_canvas.itemconfigure(
                self._nav_window, width=self._nav_canvas.winfo_width()
            ),
        )
        self._bind_nav_wheel()

        self._nav_canvas.pack(side="left", fill="both", expand=True)
        self._nav_scroll.pack(side="right", fill="y")

        nav = tk.Frame(nav_inner, bg=T.SIDEBAR)
        nav.pack(fill="x", pady=2)
        for key, label, _desc in NAV:
            self._nav_items[key] = self._make_nav_item(nav, key, label)

        self._bottom_divider = tk.Frame(side, bg=T.BORDER_SOFT, height=1)
        self._bottom_divider.pack(fill="x", padx=10, pady=6, side="bottom")

        self.project_box = tk.Frame(side, bg=T.SIDEBAR)
        self.project_box.pack(fill="x", side="bottom", padx=12, pady=(0, 6))
        tk.Label(
            self.project_box, text="PROJECT", bg=T.SIDEBAR, fg=T.DIM, font=f["tiny"], anchor="w"
        ).pack(fill="x")
        self.project_name = tk.Label(
            self.project_box,
            text=self.project_dir.name,
            bg=T.SIDEBAR,
            fg=T.FG_SOFT,
            font=f["body_bold"],
            anchor="w",
        )
        self.project_name.pack(fill="x")
        self.project_path = tk.Label(
            self.project_box,
            text=paths.ellipsize(paths.pretty_path(self.project_dir), 20),
            bg=T.SIDEBAR,
            fg=T.DIM,
            font=f["tiny"],
            anchor="w",
            justify="left",
        )
        self.project_path.pack(fill="x")
        switch = tk.Label(
            self.project_box,
            text="change folder…",
            bg=T.SIDEBAR,
            fg=T.AQUA,
            font=f["tiny"],
            anchor="w",
            cursor="hand2",
        )
        switch.pack(fill="x", pady=(4, 0))
        switch.bind("<Button-1>", lambda _e: self.pick_project())

    def _toggle_sidebar(self, _event: tk.Event) -> None:
        """Toggle the sidebar between expanded and collapsed (icon-only) mode."""
        self._collapsed = not self._collapsed
        self._sidebar_width = 150 if not self._collapsed else 40
        self._collapse_text.configure(text="▶" if self._collapsed else "◀")
        self._sidebar.configure(width=self._sidebar_width)
        self.grid_columnconfigure(0, minsize=self._sidebar_width)
        if self._collapsed:
            self._brand.pack_forget()
            self._bottom_divider.pack_forget()
            self.project_box.pack_forget()
        else:
            # Re-pack in the same order as _build_sidebar so the bottom
            # blocks return below the nav instead of above it.
            self._brand.pack(fill="x", padx=10, pady=(10, 2), after=self._collapse_btn)
            self._bottom_divider.pack(fill="x", padx=10, pady=6, side="bottom")
            self.project_box.pack(fill="x", side="bottom", padx=12, pady=(0, 6))
        self._update_nav_labels()

    def _update_nav_labels(self) -> None:
        """Update nav item labels to match current collapse state."""
        for key, item in self._nav_items.items():
            label = item._label
            original = label.cget("text")
            if self._collapsed:
                # Store original if not already stored, then show abbreviation
                if key not in self._original_nav_labels:
                    self._original_nav_labels[key] = original
                # Show first 3 chars + "..."
                label.configure(text=original[:3] + "...")
            else:
                # Restore original full text
                if key in self._original_nav_labels:
                    label.configure(text=self._original_nav_labels[key])
                    del self._original_nav_labels[key]

    def _bind_nav_wheel(self) -> None:
        """Let the mouse wheel scroll the sidebar nav when the pointer is over it."""

        def on_wheel(event):
            if not self.winfo_exists():
                return
            try:
                if self._nav_canvas.winfo_containing(event.x_root, event.y_root) is None:
                    return
            except tk.TclError:
                return
            delta = -1 if getattr(event, "delta", 0) > 0 else 1
            self._nav_canvas.yview_scroll(delta * 3, "units")
            return "break"

        self._nav_canvas.bind("<Enter>", lambda _e: self._nav_canvas.bind_all("<MouseWheel>", on_wheel))
        self._nav_canvas.bind("<Leave>", lambda _e: self._nav_canvas.unbind_all("<MouseWheel>"))

    def _make_nav_item(self, parent: tk.Misc, key: str, label: str) -> tk.Frame:
        f = T.fonts(self)
        item = tk.Frame(parent, bg=T.SIDEBAR, cursor="hand2")
        item.pack(fill="x", padx=4, pady=0)
        bar = tk.Frame(item, bg=T.SIDEBAR, width=3)
        bar.pack(side="left", fill="y")
        text = tk.Label(
            item,
            text=label,
            bg=T.SIDEBAR,
            fg=T.MUTED,
            font=f["body"],
            anchor="w",
            padx=8,
            pady=4,
            cursor="hand2",
        )
        text.pack(side="left", fill="x", expand=True)
        item._bar = bar  # type: ignore[attr-defined]
        item._label = text  # type: ignore[attr-defined]
        for widget in (item, text, bar):
            widget.bind("<Button-1>", lambda _e, k=key: self.show(k))
        for widget in (item, text):
            widget.bind("<Enter>", lambda _e, k=key: self._nav_hover(k, True))
            widget.bind("<Leave>", lambda _e, k=key: self._nav_hover(k, False))
        return item

    def _nav_hover(self, key: str, entering: bool) -> None:
        if key == self._current:
            return
        item = self._nav_items.get(key)
        if not item:
            return
        item.configure(bg=T.PANEL if entering else T.SIDEBAR)
        item._label.configure(bg=T.PANEL if entering else T.SIDEBAR, fg=T.FG if entering else T.MUTED)

    def _build_header(self) -> None:
        f = T.fonts(self)
        header = tk.Frame(self, bg=T.BG)
        header.grid(row=0, column=1, sticky="ew", padx=26, pady=(20, 8))
        header.columnconfigure(0, weight=1)

        titles = tk.Frame(header, bg=T.BG)
        titles.grid(row=0, column=0, sticky="w")
        self.page_title = tk.Label(titles, text="Dashboard", bg=T.BG, fg=T.FG, font=f["h1"], anchor="w")
        self.page_title.pack(anchor="w")
        self.page_subtitle = tk.Label(
            titles, text="", bg=T.BG, fg=T.MUTED, font=f["small"], anchor="w"
        )
        self.page_subtitle.pack(anchor="w", pady=(2, 0))

        actions = tk.Frame(header, bg=T.BG)
        actions.grid(row=0, column=1, sticky="e")
        ttk.Button(actions, text="Commands", style="TButton", command=self.open_palette).pack(
            side="left", padx=(0, 8)
        )
        tk.Label(
            actions,
            text="Ctrl K",
            bg=T.PANEL_ALT,
            fg=T.DIM,
            font=f["tiny"],
            padx=6,
            pady=3,
        ).pack(side="left", padx=(0, 14))
        ttk.Button(actions, text="Refresh", style="Ghost.TButton", command=self.refresh).pack(side="left")

    def _build_statusbar(self) -> None:
        f = T.fonts(self)
        bar = tk.Frame(self, bg=T.PANEL_ALT, height=34)
        bar.grid(row=2, column=1, sticky="ew")
        bar.pack_propagate(False)

        inner = tk.Frame(bar, bg=T.PANEL_ALT)
        inner.pack(fill="both", expand=True, padx=18)

        self.status_dot = Dot(inner, T.DIM, size=10, bg=T.PANEL_ALT)
        self.status_dot.pack(side="left", pady=(0, 0))
        self.status_var = tk.StringVar(value="Starting…")
        tk.Label(
            inner, textvariable=self.status_var, bg=T.PANEL_ALT, fg=T.MUTED, font=f["small"]
        ).pack(side="left", padx=(8, 0))

        self.spinner = Spinner(inner, bg=T.PANEL_ALT, fg=T.ACCENT)
        self.spinner.pack(side="left", padx=(10, 0))

        self.toast_label = tk.Label(
            inner, text="", bg=T.PANEL_ALT, fg=T.GREEN, font=f["small"], anchor="e"
        )
        self.toast_label.pack(side="right")

        tk.Label(
            inner,
            text=f"{__app_name__} {__version__}",
            bg=T.PANEL_ALT,
            fg=T.DIM,
            font=f["tiny"],
        ).pack(side="right", padx=(0, 14))

    def _bind_keys(self) -> None:
        self.bind("<Control-k>", lambda _e: self.open_palette())
        self.bind("<Control-K>", lambda _e: self.open_palette())
        self.bind("<Control-r>", lambda _e: self.refresh())
        self.bind("<F5>", lambda _e: self.refresh())
        for index, (key, _label, _desc) in enumerate(NAV, start=1):
            if index <= 9:
                self.bind(f"<Control-Key-{index}>", lambda _e, k=key: self.show(k))
            elif index == 10:
                self.bind("<Control-Key-0>", lambda _e, k=key: self.show(k))
            else:
                # Items 11..15 → Ctrl+Shift+1..5
                self.bind(f"<Control-Shift-Key-{index - 10}>", lambda _e, k=key: self.show(k))
        self.bind("<Control-Shift-D>", lambda _e: self.show("debug"))
        self.bind("<Control-Shift-d>", lambda _e: self.show("debug"))
        self.bind("<Control-equal>", lambda _e: self._zoom(1))
        self.bind("<Control-minus>", lambda _e: self._zoom(-1))

    def _zoom(self, delta: int) -> None:
        """Scale every named font — cheap accessibility win."""
        f = T.fonts(self)
        for font in f.values():
            try:
                size = int(float(font.cget("size")))
                font.configure(size=max(7, min(28, size + delta)))
            except (tk.TclError, ValueError):
                continue

    # ------------------------------------------------------------------ #
    # Async plumbing
    # ------------------------------------------------------------------ #
    def run_async(
        self,
        work: Callable[[], Any],
        *,
        done: Callable[[Any], None] | None = None,
        error: Callable[[BaseException], None] | None = None,
        busy: str | None = None,
    ) -> None:
        """Run *work* off the UI thread; callbacks fire on the UI thread."""
        if busy:
            self.busy_start(busy)
        label = getattr(work, "__name__", None) or "job"
        started = time.perf_counter()

        def runner() -> None:
            try:
                result = work()
            except BaseException as exc:  # noqa: BLE001 - surfaced to the UI
                debug.exception("async", exc, duration=time.perf_counter() - started)
                self._queue.put(("error", error, exc, None, bool(busy)))
            else:
                debug.record(
                    "DEBUG",
                    "async",
                    f"{label} finished",
                    duration=time.perf_counter() - started,
                )
                self._queue.put(("done", done, result, None, bool(busy)))

        try:
            self._executor.submit(runner)
        except RuntimeError:  # executor already shut down
            if busy:
                self.busy_end()

    def _drain(self) -> None:
        if self._closing:
            return
        completed = 0
        while completed < 50:
            try:
                kind, callback, payload, exc, had_busy = self._queue.get_nowait()
            except queue.Empty:
                break
            completed += 1
            if had_busy:
                self.busy_end()
            try:
                if kind == "done" and callback:
                    callback(payload)
                elif kind == "error":
                    if callback:
                        callback(exc)  # type: ignore[arg-type]
                    else:
                        self.toast(f"{exc}", "error")
            except Exception as err:  # noqa: BLE001 - a broken callback must not kill the loop
                debug.exception("ui", err)
                self.toast(f"UI error: {err}", "error")
        self._drain_job = self.after(70, self._drain)

    def busy_start(self, text: str = "Working…") -> None:
        self._busy += 1
        self.spinner.start()
        self.set_status(text)

    def busy_end(self) -> None:
        self._busy = max(0, self._busy - 1)
        if self._busy == 0:
            self.spinner.stop()

    def set_status(self, text: str) -> None:
        try:
            self.status_var.set(text)
        except tk.TclError:
            pass

    def toast(self, message: str, kind: str = "ok", ms: int = 5000) -> None:
        color = T.KIND_COLORS.get(kind, T.MUTED)
        try:
            self.toast_label.configure(text=message, fg=color)
        except tk.TclError:
            return
        if self._toast_job:
            try:
                self.after_cancel(self._toast_job)
            except (tk.TclError, ValueError):
                pass
        self._toast_job = self.after(ms, lambda: self.toast_label.configure(text=""))

    # ------------------------------------------------------------------ #
    # Navigation
    # ------------------------------------------------------------------ #
    def show(self, key: str) -> None:
        if key not in VIEW_MODULES:
            return
        if key not in self._views:
            module_name, class_name = VIEW_MODULES[key]
            try:
                module = __import__(f"ocstudio.views.{module_name}", fromlist=[class_name])
                view_class = getattr(module, class_name)
                view = view_class(self.content, self)
            except Exception as exc:  # noqa: BLE001 - show the failure instead of dying
                debug.exception("ui", exc)
                self.toast(f"{class_name} failed to open: {exc}", "error", 9000)
                self._views[key] = self._error_view(exc)
                self._activate(key)
                return
            view.grid(row=0, column=0, sticky="nsew")
            self._views[key] = view

        self._activate(key)
        debug.debug("ui", f"showing {key}")
        view = self._views[key]
        refresh = getattr(view, "refresh", None)
        if callable(refresh):
            try:
                refresh()
            except Exception as exc:  # noqa: BLE001
                self.toast(f"Refresh failed: {exc}", "error")

    def _error_view(self, exc: BaseException) -> tk.Frame:
        frame = tk.Frame(self.content, bg=T.BG)
        tk.Label(
            frame,
            text="This view failed to load",
            bg=T.BG,
            fg=T.RED,
            font=T.fonts(self)["h2"],
        ).pack(pady=(60, 8))
        tk.Label(
            frame,
            text=f"{type(exc).__name__}: {exc}",
            bg=T.BG,
            fg=T.MUTED,
            font=T.fonts(self)["mono_small"],
            wraplength=620,
            justify="center",
        ).pack()
        return frame

    def _activate(self, key: str) -> None:
        self._current = key
        for nav_key, item in self._nav_items.items():
            active = nav_key == key
            bg = T.PANEL if active else T.SIDEBAR
            item.configure(bg=bg)
            item._bar.configure(bg=T.ACCENT if active else T.SIDEBAR)
            item._label.configure(bg=bg, fg=T.FG if active else T.MUTED)
        for view_key, view in self._views.items():
            if view_key == key:
                view.grid()
            else:
                view.grid_remove()
        for nav_key, label, desc in NAV:
            if nav_key == key:
                self.page_title.configure(text=label)
                self.page_subtitle.configure(text=desc)
                break
        try:
            self.title(f"{__app_name__} — {self.project_dir.name} · {key}")
        except tk.TclError:
            pass

    def refresh(self) -> None:
        self.ocli.clear_cache()
        self._boot()
        view = self._views.get(self._current)
        if view is not None and hasattr(view, "refresh"):
            try:
                view.refresh()
            except Exception as exc:  # noqa: BLE001
                self.toast(f"Refresh failed: {exc}", "error")

    # ------------------------------------------------------------------ #
    # Project switching
    # ------------------------------------------------------------------ #
    def pick_project(self) -> None:
        chosen = filedialog.askdirectory(
            title="Choose a project folder",
            initialdir=str(self.project_dir),
            mustexist=True,
        )
        if chosen:
            self.switch_project(Path(chosen))

    def switch_project(self, path: Path) -> None:
        path = Path(path).resolve()
        if not path.is_dir():
            self.toast(f"Not a folder: {path}", "error")
            return
        for view in self._views.values():
            view.destroy()
        self._views.clear()
        self.project_dir = path
        self.ocli = OCli(path)
        debug.info("app", f"Project switched to {path}")
        self.project_name.configure(text=path.name)
        self.project_path.configure(text=paths.ellipsize(paths.pretty_path(path), 26))
        self.title(f"{__app_name__} — {path.name}")
        # Load the new project's rules *before* the views are rebuilt so the
        # fresh ChatView is populated from disk instead of starting blank.
        self.load_rules()
        # Recreate the current view for the new project (the old one was destroyed).
        self.show(self._current or "dashboard")
        self._boot()
        self.toast(f"Project → {path.name}", "info")

    # ------------------------------------------------------------------ #
    # Boot
    # ------------------------------------------------------------------ #
    def _boot(self) -> None:
        self._boot_token += 1
        token = self._boot_token
        project = self.project_dir

        def collect() -> dict[str, Any]:
            return {
                "available": self.ocli.available(),
                "version": self.ocli.version(),
                "url": self.ocli.service_url(),
                "project": project,
            }

        def done(data: dict[str, Any]) -> None:
            # Ignore results that belong to a project the user already left.
            if token != self._boot_token or data.get("project") != self.project_dir:
                return
            self._apply_boot(data)

        self.run_async(collect, done=done, busy="Connecting to OpenCode…")

    def _apply_boot(self, data: dict[str, Any]) -> None:
        self.opencode_available = bool(data.get("available"))
        self.opencode_version = data.get("version") or ""
        url = data.get("url")
        debug.info(
            "app",
            f"boot: available={self.opencode_available} version={self.opencode_version or '?'} "
            f"service={url or 'down'}",
        )
        if not self.opencode_available:
            self.status_dot.set_color(T.RED)
            self.set_status("opencode not found on PATH — install it or fix PATH")
            self.toast("opencode CLI not found", "error", 8000)
            return
        if url:
            self.status_dot.set_color(T.GREEN)
            self.set_status(f"opencode v{self.opencode_version or '?'} · service {url}")
        else:
            self.status_dot.set_color(T.ORANGE)
            self.set_status(f"opencode v{self.opencode_version or '?'} · service not running")
        # Load project rules so views can show them.
        self.load_rules()
        if self._current:
            view = self._views.get(self._current)
            if view is not None and getattr(view, "on_boot", None):
                try:
                    view.on_boot()
                except Exception:  # noqa: BLE001
                    pass

    # ------------------------------------------------------------------ #
    # Command palette
    # ------------------------------------------------------------------ #
    def commands(self) -> list[tuple[str, str, Callable[[], None]]]:
        items: list[tuple[str, str, Callable[[], None]]] = []
        for key, label, desc in NAV:
            items.append((f"Go to {label}", f"navigate {key} {desc}", lambda k=key: self.show(k)))
        items += [
            ("Start chat session", "chat prompt send streaming", lambda: self.show("chat")),
            ("Refresh everything", "reload f5", self.refresh),
            ("Open debug log", "events commands timings", lambda: self.show("debug")),
            ("Toggle OpenCode debug output", "log-level debug print-logs verbose", self.action_toggle_opencode_debug),
            ("Toggle Studio verbose log", "stderr logging", self.action_toggle_verbose),
            ("Reload OpenCode config", "reload service", self.action_reload),
            ("Restart OpenCode service", "restart server daemon", self.action_restart),
            ("Launch OpenCode in this project", "start new terminal", self.action_launch),
            ("Change project folder", "switch project directory", self.pick_project),
            ("Open config folder", "explorer settings", self.action_open_config),
            ("Open logs folder", "log directory", self.action_open_logs),
            ("Copy project context for AI", "rules attachments debug", self.action_copy_context),
            ("Ask AI to judge output", "judge verdict review", lambda: self.show("judge")),
            ("Generate simulation scenarios", "simulation aggressive test", lambda: self.show("simulation")),
            ("Generate plan from request", "plan steps todo", lambda: self.show("plan")),
            ("Copy project path", "clipboard", self.action_copy_project),
            ("Toggle font size up", "zoom", lambda: self._zoom(1)),
            ("Toggle font size down", "zoom", lambda: self._zoom(-1)),
        ]
        return items

    def open_palette(self) -> None:
        if self._palette is not None:
            try:
                self._palette.destroy()
            except tk.TclError:
                pass
            self._palette = None
        self._palette = CommandPalette(self, self.commands())

    # ------------------------------------------------------------------ #
    # Shared actions
    # ------------------------------------------------------------------ #
    def action_reload(self) -> None:
        self.run_async(
            self.ocli.reload,
            done=lambda r: self.toast("Config reloaded" if r.ok else r.message, "ok" if r.ok else "error"),
            busy="Reloading config…",
        )

    def action_restart(self) -> None:
        self.run_async(
            self.ocli.restart_service,
            done=lambda r: (
                self.toast("Service restarted" if r.ok else r.message, "ok" if r.ok else "error"),
                self._boot(),
            ),
            busy="Restarting service…",
        )

    def action_launch(self) -> None:
        self.show("launch")

    def action_open_config(self) -> None:
        self._open_dir(paths.global_config_dir())

    def action_open_logs(self) -> None:
        self._open_dir(paths.log_file().parent)

    def action_toggle_opencode_debug(self) -> None:
        value = not debug.opencode_flags_enabled()
        debug.set_opencode_flags(value)
        self.ocli.clear_cache()
        debug.info("app", f"OpenCode debug output {'enabled' if value else 'disabled'}")
        self.toast(
            "OpenCode debug output on — next refresh uses --log-level debug"
            if value
            else "OpenCode debug output off",
            "info",
        )

    def action_toggle_verbose(self) -> None:
        value = not debug.verbose()
        debug.set_verbose(value)
        debug.info("app", f"Studio verbose logging {'enabled' if value else 'disabled'}")
        self.toast(f"Studio verbose logging {'on' if value else 'off'}", "info")

    def action_copy_project(self) -> None:
        try:
            self.clipboard_clear()
            self.clipboard_append(str(self.project_dir))
            self.toast("Project path copied", "ok")
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ #
    # Attachments (files / images the user wants the AI to see)
    # ------------------------------------------------------------------ #
    def add_attachment(self, path: str, label: str | None = None) -> None:
        """Record a file the user has uploaded so views can reference it."""
        p = Path(path)
        entry = {
            "path": str(p),
            "name": p.name,
            "label": label or p.name,
            "kind": "image" if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"} else "file",
        }
        # Avoid duplicates.
        if any(a["path"] == entry["path"] for a in self.attachments):
            return
        self.attachments.append(entry)
        self.toast(f"Attached {p.name}", "ok")

    def attachments_text(self) -> str:
        """A plain list the AI can read (paths only, no secrets)."""
        if not self.attachments:
            return "(no attachments)"
        lines = ["Attached files:"]
        for a in self.attachments:
            lines.append(f"- {a['name']} ({a['kind']}): {a['path']}")
        return "\n".join(lines)

    # ------------------------------------------------------------------ #
    # Project rules (what the AI must follow)
    # ------------------------------------------------------------------ #
    def rules_path(self) -> Path:
        return self.project_dir / ".opencode" / "rules.md"

    def load_rules(self) -> None:
        path = self.rules_path()
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            self.rules = []
            return
        self.rules = [line.rstrip("\n") for line in text.splitlines() if line.strip()]

    def save_rules(self) -> None:
        path = self.rules_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(self.rules) + ("\n" if self.rules else ""), encoding="utf-8")
        except OSError as exc:
            self.toast(f"Could not save rules: {exc}", "error")

    def rules_text(self) -> str:
        if not self.rules:
            return "(no project rules set)"
        return "\n".join(self.rules)

    def action_copy_context(self) -> None:
        """Copy rules + attachments + debug summary as AI-readable context."""
        parts = ["PROJECT CONTEXT", "=" * 40, ""]
        parts.append(f"Project: {self.project_dir}")
        parts.append("")
        parts.append("PROJECT RULES (the AI must follow these):")
        parts.append(self.rules_text())
        parts.append("")
        parts.append("ATTACHED FILES (the AI can see these):")
        parts.append(self.attachments_text())
        parts.append("")
        parts.append("DEBUG SUMMARY (recent issues the AI should know about):")
        try:
            from . import debug as _debug
            entries = _debug.entries()
            if entries:
                parts.append("Recent errors/warnings:")
                for entry in entries[-10:]:
                    if entry.level in ("ERROR", "WARN"):
                        parts.append(f"- {entry.clock} {entry.source}: {entry.message}")
            else:
                parts.append("(none)")
        except Exception:  # noqa: BLE001
            parts.append("(unavailable)")
        text = "\n".join(parts)
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.toast("Project context copied — paste it to the AI", "ok")
        except tk.TclError:
            pass

    def _open_dir(self, path: Path) -> None:
        import os
        import subprocess

        try:
            if os.name == "nt":
                os.startfile(str(path))  # type: ignore[attr-defined]
            else:  # pragma: no cover - non-Windows
                subprocess.Popen(["xdg-open", str(path)])
        except OSError as exc:
            self.toast(f"Could not open folder: {exc}", "error")

    # ------------------------------------------------------------------ #
    # Shutdown
    # ------------------------------------------------------------------ #
    def _on_close(self) -> None:
        self._closing = True
        for job in (self._drain_job, self._toast_job):
            if job:
                try:
                    self.after_cancel(job)
                except (tk.TclError, ValueError):
                    pass
        try:
            self.spinner.stop()
        except tk.TclError:
            pass
        try:
            self._executor.shutdown(wait=False, cancel_futures=True)
        except TypeError:  # pragma: no cover - Python < 3.9
            self._executor.shutdown(wait=False)
        try:
            self.destroy()
        except tk.TclError:
            pass


class CommandPalette(tk.Toplevel):
    """A borderless fuzzy command launcher (Ctrl+K)."""

    def __init__(self, app: Studio, commands: list[tuple[str, str, Callable[[], None]]]) -> None:
        super().__init__(app)
        self.app = app
        self._commands = commands
        self._results: list[tuple[str, str, Callable[[], None]]] = []
        self._index = 0

        f = T.fonts(app)
        width, height = 680, 420
        x = app.winfo_rootx() + max(0, (app.winfo_width() - width) // 2)
        y = app.winfo_rooty() + 120

        self.overrideredirect(True)
        try:
            self.attributes("-topmost", True)
        except tk.TclError:
            pass
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.configure(bg=T.ACCENT_SOFT)

        shell = tk.Frame(self, bg=T.PANEL)
        shell.pack(fill="both", expand=True, padx=1, pady=1)

        self.var = tk.StringVar()
        entry = tk.Entry(
            shell,
            textvariable=self.var,
            bg=T.PANEL_ALT,
            fg=T.FG,
            insertbackground=T.ACCENT,
            relief="flat",
            font=f["h3"],
            highlightthickness=0,
        )
        entry.pack(fill="x", padx=14, pady=(14, 10), ipady=8)
        entry.focus_force()

        tk.Label(
            shell,
            text="Type to filter · ↑↓ to move · Enter to run · Esc to close",
            bg=T.PANEL,
            fg=T.DIM,
            font=f["tiny"],
            anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 6))

        self.listbox = tk.Listbox(
            shell,
            bg=T.PANEL,
            fg=T.FG_SOFT,
            selectbackground=T.ACCENT_SOFT,
            selectforeground="#1b1b1b",
            activestyle="none",
            highlightthickness=0,
            bd=0,
            font=f["body"],
        )
        self.listbox.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        self.var.trace_add("write", lambda *_a: self._refilter())
        entry.bind("<Down>", self._move_down)
        entry.bind("<Up>", self._move_up)
        entry.bind("<Return>", self._run_current)
        entry.bind("<Escape>", lambda _e: self.close())
        self.listbox.bind("<ButtonRelease-1>", self._click)
        self.listbox.bind("<Double-Button-1>", self._run_current)
        self.bind("<FocusOut>", lambda _e: None)

        self._refilter()
        try:
            self.grab_set()
        except tk.TclError:
            pass

    # -- behaviour ------------------------------------------------------- #
    def _refilter(self) -> None:
        query = self.var.get().strip().lower()
        if not query:
            self._results = list(self._commands)
        else:
            scored: list[tuple[int, tuple[str, str, Callable[[], None]]]] = []
            for command in self._commands:
                label, keywords, _cb = command
                haystack = f"{label} {keywords}".lower()
                score = _fuzzy_score(query, haystack)
                if score is not None:
                    scored.append((score, command))
            scored.sort(key=lambda pair: pair[0])
            self._results = [c for _s, c in scored]
        self.listbox.delete(0, "end")
        for label, keywords, _cb in self._results:
            self.listbox.insert("end", f"  {label}    ·  {keywords.split()[0] if keywords else ''}")
        if self._results:
            self._index = 0
            self.listbox.selection_set(0)
            self.listbox.activate(0)

    def _move_down(self, _event: tk.Event) -> str:
        if not self._results:
            return "break"
        self._index = (self._index + 1) % len(self._results)
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(self._index)
        self.listbox.see(self._index)
        return "break"

    def _move_up(self, _event: tk.Event) -> str:
        if not self._results:
            return "break"
        self._index = (self._index - 1) % len(self._results)
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(self._index)
        self.listbox.see(self._index)
        return "break"

    def _click(self, _event: tk.Event) -> None:
        selection = self.listbox.curselection()
        if selection:
            self._index = selection[0]

    def _run_current(self, _event: tk.Event | None = None) -> str:
        if not self._results:
            return "break"
        index = min(self._index, len(self._results) - 1)
        _label, _keywords, callback = self._results[index]
        self.close()
        try:
            callback()
        except Exception as exc:  # noqa: BLE001
            self.app.toast(f"Command failed: {exc}", "error")
        return "break"

    def close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.app._palette = None
        self.destroy()


def _fuzzy_score(query: str, haystack: str) -> int | None:
    """Subsequence match with a proximity bonus.  Lower is better."""
    if query in haystack:
        return haystack.index(query)
    position = -1
    gaps = 0
    for char in query:
        found = haystack.find(char, position + 1)
        if found == -1:
            return None
        gaps += found - position - 1
        position = found
    return 1000 + gaps


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="ocstudio",
        description="OpenCode Studio - a desktop control center for OpenCode.",
    )
    parser.add_argument(
        "directory",
        nargs="?",
        default=None,
        help="Project directory (defaults to the current working directory).",
    )
    parser.add_argument(
        "--view",
        default="dashboard",
        choices=[key for key, _label, _desc in NAV],
        help="Screen to open first (default: dashboard).",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Capture debug output (stderr + studio.log) and enable OpenCode's "
        "--log-level debug / --print-logs flags.",
    )
    parser.add_argument("--version", action="version", version=f"{__app_name__} {__version__}")
    args = parser.parse_args(argv)

    debug.configure(args.debug)
    if args.debug:
        debug.set_opencode_flags(True)

    project = Path(args.directory).expanduser() if args.directory else Path.cwd()
    project = project.resolve()
    if not project.is_dir():
        print(f"Not a directory: {project}")
        return 2

    if args.debug:
        print(f"Debug mode on — log: {debug.studio_log_path()}")

    try:
        app = Studio(project, start_view=args.view, verbose=args.debug)
    except tk.TclError as exc:
        print("Could not open a window:", exc)
        print("OpenCode Studio needs a graphical desktop; on a headless box use the CLI.")
        return 1
    app.mainloop()
    return 0
