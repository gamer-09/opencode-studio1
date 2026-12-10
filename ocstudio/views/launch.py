"""Launch screen: start OpenCode in a real terminal, or run one prompt headlessly."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk

from .. import parsers, paths, proc, theme as T
from ..widgets import Badge, Card, MonoText, ScrollFrame, kv_row
from ..ocli import StreamHandle

PAD = 26


def quote(arg: str) -> str:
    if not arg or any(ch in arg for ch in ' \t"&|<>^'):
        escaped = arg.replace('"', r"\"")
        return f'"{escaped}"'
    return arg


class LaunchView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app
        self._preview_job: str | None = None
        self._handle: StreamHandle | None = None
        self._stream_lines: list[str] = []
        self._pump_id: str | None = None
        self._run_started: float = 0.0

        scroll = ScrollFrame(self, bg=T.BG)
        scroll.pack(fill="both", expand=True)
        body = tk.Frame(scroll.inner, bg=T.BG)
        body.pack(fill="both", expand=True, padx=PAD, pady=(4, PAD))
        body.columnconfigure(0, weight=3, uniform="launch")
        body.columnconfigure(1, weight=2, uniform="launch")

        self._build_launcher(body)
        self._build_project(body)
        self._build_headless(body)

    # ------------------------------------------------------------------ #
    def _build_launcher(self, parent: tk.Misc) -> None:
        card = Card(parent, "Launch in terminal (optional)", subtitle="opens a new console window — or use Chat in-app")
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=(0, 16))

        self.flag_continue = tk.BooleanVar(value=False)
        self.flag_auto = tk.BooleanVar(value=False)
        self.flag_standalone = tk.BooleanVar(value=False)
        self.flag_thinking = tk.BooleanVar(value=False)

        flags = tk.Frame(card.body, bg=T.PANEL)
        flags.pack(fill="x", pady=(0, 10))
        for index, (var, label, hint) in enumerate(
            (
                (self.flag_continue, "Continue last session", "--continue"),
                (self.flag_auto, "Auto-approve tools", "--auto"),
                (self.flag_standalone, "Private server", "--standalone"),
                (self.flag_thinking, "Show thinking", "--thinking"),
            )
        ):
            row, col = divmod(index, 2)
            box = ttk.Checkbutton(
                flags,
                text=label,
                variable=var,
                command=self._schedule_preview,
            )
            box.grid(row=row, column=col, sticky="w", padx=(0, 18), pady=2)

        fields = tk.Frame(card.body, bg=T.PANEL)
        fields.pack(fill="x", pady=(4, 10))
        fields.columnconfigure(1, weight=1)

        self.session_var = tk.StringVar()
        self.model_var = tk.StringVar()
        self.agent_var = tk.StringVar()

        for row, (label, var, placeholder) in enumerate(
            (
                ("Session", self.session_var, "ses_… (optional)"),
                ("Model", self.model_var, "provider/model#variant (optional)"),
                ("Agent", self.agent_var, "agent name (optional)"),
            )
        ):
            tk.Label(fields, text=label, bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["small"],
                     anchor="w", width=9).grid(row=row, column=0, sticky="w", pady=3)
            entry = ttk.Entry(fields, textvariable=var)
            entry.grid(row=row, column=1, sticky="ew", pady=3)
            var.trace_add("write", lambda *_a: self._schedule_preview())

        tk.Label(card.body, text="Initial prompt (optional)", bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["small"], anchor="w").pack(fill="x", pady=(6, 3))
        self.prompt = tk.Text(card.body, height=3, wrap="word")
        T.style_text(self.prompt, mono=False, wrap="word")
        self.prompt.configure(highlightthickness=1, highlightbackground=T.BORDER, padx=10, pady=8)
        self.prompt.pack(fill="x")
        self.prompt.bind("<KeyRelease>", lambda _e: self._schedule_preview())

        tk.Label(card.body, text="COMMAND", bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"],
                 anchor="w").pack(fill="x", pady=(14, 4))
        preview_wrap = tk.Frame(card.body, bg=T.PANEL_ALT, highlightthickness=1, highlightbackground=T.BORDER)
        preview_wrap.pack(fill="x")
        self.preview_var = tk.StringVar()
        tk.Label(
            preview_wrap,
            textvariable=self.preview_var,
            bg=T.PANEL_ALT,
            fg=T.AQUA,
            font=T.fonts(self)["mono_small"],
            anchor="w",
            justify="left",
            wraplength=560,
            padx=10,
            pady=8,
        ).pack(fill="x")

        buttons = tk.Frame(card.body, bg=T.PANEL)
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="Open terminal", style="Accent.TButton",
                   command=self.launch_terminal).pack(side="left")
        ttk.Button(buttons, text="Copy command", style="TButton",
                   command=self.copy_command).pack(side="left", padx=(8, 0))

        self._update_preview()

    def _build_project(self, parent: tk.Misc) -> None:
        card = Card(parent, "Project")
        card.grid(row=0, column=1, sticky="nsew", padx=(8, 0), pady=(0, 16))
        self.project_body = tk.Frame(card.body, bg=T.PANEL)
        self.project_body.pack(fill="both", expand=True)

        self.git_badge = Badge(card.actions, "…", kind="muted", bg=T.PANEL)
        self.git_badge.pack(side="right")

        self.project_rows = {}
        for key in ("name", "path", "branch", "changes", "entries", "config"):
            self.project_rows[key] = kv_row(self.project_body, key.title(), "—")
            self.project_rows[key].pack(fill="x", pady=2)

        buttons = tk.Frame(card.body, bg=T.PANEL)
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="Open folder", style="TButton",
                   command=lambda: self.app._open_dir(self.app.project_dir)).pack(side="left")
        ttk.Button(buttons, text="Copy path", style="TButton",
                   command=self.app.action_copy_project).pack(side="left", padx=(8, 0))

    def _build_headless(self, parent: tk.Misc) -> None:
        card = Card(parent, "Run one prompt", subtitle="non-interactive, output shown here")
        card.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(0, 0))

        top = tk.Frame(card.body, bg=T.PANEL)
        top.pack(fill="x")
        self.run_prompt = tk.Text(top, height=3, wrap="word")
        T.style_text(self.run_prompt, mono=False, wrap="word")
        self.run_prompt.configure(highlightthickness=1, highlightbackground=T.BORDER, padx=10, pady=8)
        self.run_prompt.pack(side="left", fill="both", expand=True)

        side = tk.Frame(top, bg=T.PANEL)
        side.pack(side="left", fill="y", padx=(10, 0))
        self._run_btn = ttk.Button(side, text="Run", style="Accent.TButton", command=self.run_headless)
        self._run_btn.pack(fill="x")
        self._stop_btn = ttk.Button(side, text="Stop", style="Ghost.TButton", command=self._stop_run, state="disabled")
        self._stop_btn.pack(fill="x", pady=(8, 0))
        ttk.Button(side, text="Clear", style="Ghost.TButton", command=self._clear_output).pack(fill="x", pady=(8, 0))

        self.run_status = tk.StringVar(value="Uses --model / --agent from above when set.")
        tk.Label(card.body, textvariable=self.run_status, bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["tiny"], anchor="w").pack(fill="x", pady=(8, 6))

        self.output = MonoText(card.body, height=14, wrap="word", readonly=True)
        self.output.pack(fill="both", expand=True)
        self.output.set_text("")

    # ------------------------------------------------------------------ #
    # Command assembly
    # ------------------------------------------------------------------ #
    def _args(self, *, for_run: bool = False) -> list[str]:
        args: list[str] = []
        session = self.session_var.get().strip()
        model = self.model_var.get().strip()
        agent = self.agent_var.get().strip()

        if for_run:
            args.append("run")
            message = self.run_prompt.get("1.0", "end-1c").strip()
            if message:
                args.append(message)
        else:
            prompt = self.prompt.get("1.0", "end-1c").strip()
            if prompt:
                args += ["--prompt", prompt]

        if session:
            args += ["--session", session]
        elif self.flag_continue.get():
            args.append("--continue")
        if model:
            args += ["--model", model]
        if agent:
            args += ["--agent", agent]
        if self.flag_auto.get():
            args.append("--auto")
        if not for_run:
            if self.flag_standalone.get():
                args.append("--standalone")
            if self.flag_thinking.get():
                args.append("--thinking")
        return args

    def _command_text(self) -> str:
        return " ".join(["opencode", *(quote(a) for a in self._args())])

    def _update_preview(self) -> None:
        try:
            self.preview_var.set(self._command_text())
        except tk.TclError:
            pass

    def _schedule_preview(self) -> None:
        if self._preview_job:
            try:
                self.after_cancel(self._preview_job)
            except (tk.TclError, ValueError):
                pass
        self._preview_job = self.after(120, self._update_preview)

    # ------------------------------------------------------------------ #
    # Actions
    # ------------------------------------------------------------------ #
    def launch_terminal(self) -> None:
        args = self._args()
        argv = proc.build_argv("opencode", args)
        if not argv:
            self.app.toast("opencode CLI not found on PATH", "error")
            return
        process = proc.spawn_detached(argv, cwd=self.app.project_dir)
        if process is None:
            self.app.toast("Could not launch OpenCode", "error")
            return
        self.app.toast("OpenCode launched in a new terminal", "ok")

    def copy_command(self) -> None:
        try:
            self.app.clipboard_clear()
            self.app.clipboard_append(self._command_text())
            self.app.toast("Command copied to clipboard", "ok")
        except tk.TclError:
            pass

    def run_headless(self) -> None:
        message = self.run_prompt.get("1.0", "end-1c").strip()
        if not message:
            self.app.toast("Type a prompt first", "warn")
            return
        if self._handle is not None:
            return
        session = self.session_var.get().strip() or None
        model = self.model_var.get().strip() or None
        agent = self.agent_var.get().strip() or None
        self._stream_lines = []
        self.output.set_text("Running…\n")
        self.run_status.set("Running — output streams below…")
        self._run_btn.configure(state="disabled")
        self._stop_btn.configure(state="normal")
        import time as _time
        self._run_started = _time.perf_counter()
        handle = self.app.ocli.run_prompt_stream(
            message, model=model, agent=agent, session_id=session,
            continue_last=self.flag_continue.get() and not session,
            auto=self.flag_auto.get(), timeout=900,
        )
        if handle.error:
            self._finish_stream(f"Failed: {handle.error}", ok=False)
            return
        self._handle = handle
        self._pump_stream()

    def _pump_stream(self) -> None:
        if self._handle is None or not self.winfo_exists():
            return
        self._stream_lines.extend(self._handle.poll_lines())
        if self._stream_lines:
            self.output.set_text("\n".join(self._stream_lines) + "\n")
        if self._handle.timed_out():
            self._handle.stop()
            self._finish_stream("Timed out after 900s — stopped.", ok=False)
            return
        if self._handle.done:
            rc = self._handle.returncode
            import time as _time
            elapsed = _time.perf_counter() - self._run_started
            text = "\n".join(self._stream_lines) or "(no output)"
            self._finish_stream(text, ok=(rc == 0), status=f"Finished in {elapsed:.1f}s · exit {rc}")
            return
        self._pump_id = self.after(200, self._pump_stream)

    def _finish_stream(self, text: str, *, ok: bool, status: str | None = None) -> None:
        self._pump_cancel()
        self._handle = None
        if self.winfo_exists():
            self.output.set_text(text if text.endswith("\n") or not text else text + "\n")
            self.run_status.set(status or ("Stopped" if not ok else "Finished"))
            self._run_btn.configure(state="normal")
            self._stop_btn.configure(state="disabled")
        self.app.toast("Prompt finished" if ok else "Prompt failed", "ok" if ok else "error")

    def _stop_run(self) -> None:
        if self._handle is None:
            return
        self._handle.stop()
        text = "\n".join(self._stream_lines) + ("\n" if self._stream_lines else "")
        self._finish_stream((text + "(stopped)\n") if text else "(stopped)\n", ok=False, status="Stopped")

    def _pump_cancel(self) -> None:
        if self._pump_id is not None:
            try:
                self.after_cancel(self._pump_id)
            except tk.TclError:
                pass
            self._pump_id = None

    def destroy(self) -> None:  # type: ignore[override]
        self._pump_cancel()
        if self._handle is not None:
            self._handle.stop()
            self._handle = None
        super().destroy()

    def _clear_output(self) -> None:
        if self._handle is not None:
            return
        self._stream_lines = []
        self.output.set_text("")
        self.run_status.set("Cleared")

    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        self._update_preview()
        project = self.app.project_dir
        self.project_rows["name"].winfo_children()[-1].configure(text=paths.ellipsize(project.name, 24))
        self.project_rows["path"].winfo_children()[-1].configure(
            text=paths.ellipsize(paths.pretty_path(project), 24)
        )
        config = paths.existing_project_config(project)
        self.project_rows["config"].winfo_children()[-1].configure(
            text=paths.ellipsize(paths.pretty_path(config), 24) if config else "global config only"
        )
        self.git_badge.set("loading", "muted")
        self.app.run_async(
            lambda: self._git_info(project),
            done=self._render_git,
            busy="Reading project…",
        )

    def _git_info(self, project: Path) -> dict:
        info = {"branch": "", "changed": 0, "untracked": 0, "entries": 0}
        if not proc.is_available("git"):
            return info
        def git(*args: str):
            return proc.run("git", list(args), cwd=str(project), timeout=20)

        branch = git("rev-parse", "--abbrev-ref", "HEAD")
        if branch.ok:
            info["branch"] = branch.stdout.strip()
        status = git("status", "--porcelain")
        if status.ok:
            lines = [ln for ln in status.stdout.splitlines() if ln.strip()]
            info["changed"] = sum(1 for ln in lines if not ln.startswith("??"))
            info["untracked"] = sum(1 for ln in lines if ln.startswith("??"))
        try:
            info["entries"] = len([p for p in project.iterdir() if not p.name.startswith(".")])
        except OSError:
            pass
        return info

    def _render_git(self, info: dict) -> None:
        if not self.winfo_exists():
            return
        branch = info.get("branch") or "no git repo"
        self.project_rows["branch"].winfo_children()[-1].configure(text=branch)
        changed = info.get("changed", 0)
        untracked = info.get("untracked", 0)
        self.project_rows["changes"].winfo_children()[-1].configure(
            text=f"{changed} modified · {untracked} untracked"
        )
        self.project_rows["entries"].winfo_children()[-1].configure(
            text=f"{info.get('entries', 0)} top-level items"
        )
        if info.get("branch"):
            self.git_badge.set("git", "ok")
        else:
            self.git_badge.set("no git", "muted")
