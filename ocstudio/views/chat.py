"""In-app chat: run prompts inside Studio with streaming output and AI context.

Uses the shared ``ScrollFrame`` (from ``widgets.py``) so the whole chat
scrolls when content exceeds the window height, and mouse-wheel events
are correctly delivered to the transcript text widget.
"""

from __future__ import annotations

import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any

from .. import debug, paths, theme as T
from ..chat_protocol import (
    Directive,
    apply_plan_actions,
    parse_stream_event,
    protocol_prompt,
    render_markdown,
)
from ..ocli import OCli, StreamHandle
from ..widgets import ScrollFrame
from .extensions import scan_skills
from .judge import build_judge_prompt, parse_judgement
from .simulation import run_scenario

PAD = 18

#: How many automatic follow-ups (answer → AI, judge → AI, simulation → AI)
#: one user turn may trigger before Studio stops the loop.
MAX_AUTO_TURNS = 4

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
# Cap of text we inline for an attached text file, so a huge file does not
# blow up the prompt. The full path is always included regardless.
TEXT_INLINE_LIMIT = 12000
BUILTIN_COMMANDS = [
    "/help", "/init", "/review", "/fix", "/test", "/explain",
    "/refactor", "/plan", "/commit", "/undo", "/compact", "/models",
]


class ChatView(ScrollFrame):
    """Chat/repl view that streams OpenCode prompt output inside Studio.

    Lives inside a ScrollFrame so the whole chat scrolls when content
    exceeds the window height.  All child widgets are gridded into the
    ``inner`` frame of the parent ``ScrollFrame``.
    """

    def __init__(self, parent: tk.Misc, app) -> None:
        # ScrollFrame.__init__ creates a canvas + vscrollbar + an inner frame.
        # We pass bg=T.BG so the canvas matches the rest of Studio.
        super().__init__(parent, bg=T.BG)
        self.app = app
        self.ocli: OCli = app.ocli
        self._handle: StreamHandle | None = None
        self._lines: list[str] = []
        self._pump_id: str | None = None
        self._skills: list[dict[str, str]] = []
        self._session_ids: list[str] = []
        # True between pressing Send and the child actually starting; guards
        # against Ctrl+Enter stacking several runs on top of each other.
        self._starting = False
        self._run_started = 0.0
        # Bumped on Stop/New so a run that finishes starting after the user
        # cancelled it is discarded instead of hijacking the view.
        self._run_token = 0
        # True when the user asked to start a brand-new session (rather than
        # continue an existing one); used to auto-select it once created.
        self._created_session = False
        # Control lines the model emitted during the last turn (ASK/PLAN/...).
        self._actions: list[Directive] = []
        self._processing_actions = False
        # Automatic follow-ups sent back to the AI for this user turn.
        self._auto_turns = 0
        # Last visible assistant output; default target for ``JUDGE:``.
        self._last_output = ""
        # Live stream buffers (used when reading JSON events).
        self._live_thought = ""
        self._live_answer = ""
        self._live_mode = "plain"  # "plain" or "json"
        # Raw (role, text) pairs for every message block rendered into the
        # transcript, so old messages can be re-formatted through markdown.
        self._transcript_messages: list[tuple[str, str]] = []
        # Line number where live stream output begins (right after the
        # "Assistant\n" header). Used to wipe and replace just the live
        # region on each pump tick.
        self._live_line: int | None = None

        # Layout rows (0-6):  0=project bar, 1=transcript (weight=1),
        #                     2=attachments, 3=rules, 4=plan, 5=verdict,
        #                     6=prompt entry (fixed at bottom)
        # Layout rows (0-6):  0=project bar, 1=transcript (weight=1),
        #                     2=attachments, 3=rules, 4=plan, 5=verdict,
        #                     6=prompt entry (fixed at bottom)
        # The transcript (row 1) gets weight=1 so it fills available space
        # beneath — this is the "output page" the user requested,
        # always visible and large.
        for r in range(7):
            self.inner.rowconfigure(r, weight=0)
        self.inner.rowconfigure(1, weight=1)   # transcript expands
        self.inner.columnconfigure(0, weight=1)

        self._build_project_bar()
        self._build_transcript()       # row 1
        self._build_attachments()      # row 2
        self._build_rules()            # row 3
        self._build_plan()             # row 4
        self._build_verdict()          # row 5
        self._build_prompt_bar()       # row 6 — single prompt entry at bottom
        self.inner.rowconfigure(6, weight=0)
        self.inner.columnconfigure(0, weight=1)

        self._build_prompt_bar()
        self.refresh()

    def refresh(self) -> None:
        """Sync every panel with current app state (safe to call any time)."""
        if not self.winfo_exists():
            return
        self.ocli = self.app.ocli
        self._project_var.set(paths.pretty_path(self.app.project_dir))
        self._refresh_rules()
        self._refresh_plan()
        self._refresh_judge()
        self._render_attachments()
        self._refresh_skills()

    def on_boot(self) -> None:
        """Called by the app after async boot completes.

        Boot may (re)load rules from disk *after* this view was built, so
        repopulate the editor from the freshly loaded rules.
        """
        if not self.winfo_exists():
            return
        self._refresh_rules()

    # ------------------------------------------------------------------ #
    # Project bar — change the file path from inside Chat
    # ------------------------------------------------------------------ #
    def _build_project_bar(self) -> None:
        bar = tk.Frame(self.inner, bg=T.PANEL, highlightthickness=1, highlightbackground=T.BORDER)
        bar.grid(row=0, column=0, sticky="ew", padx=PAD, pady=(PAD, 8))
        bar.columnconfigure(1, weight=1)

        tk.Label(bar, text="Project", bg=T.PANEL, fg=T.FG_SOFT,
                 font=T.fonts(self)["small"], anchor="w").grid(row=0, column=0, sticky="w", padx=(8, 4), pady=6)
        self._project_var = tk.StringVar(value="")
        tk.Label(bar, textvariable=self._project_var, bg=T.PANEL, fg=T.FG,
                 font=T.fonts(self)["mono_small"], anchor="w").grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(bar, text="Change folder…", command=self._change_project).grid(row=0, column=2, padx=(4, 4), pady=6)
        ttk.Button(bar, text="Open folder", command=lambda: self.app._open_dir(self.app.project_dir)).grid(row=0, column=3, padx=(0, 8), pady=6)

    def _change_project(self) -> None:
        self.app.pick_project()

    # ------------------------------------------------------------------ #
    # Transcript — always visible, large, with its own scrollbar
    # ------------------------------------------------------------------ #
    def _build_transcript(self) -> None:
        wrap = tk.Frame(self.inner, bg=T.PANEL, highlightthickness=1, highlightbackground=T.BORDER)
        wrap.grid(row=1, column=0, sticky="nsew", padx=PAD, pady=(0, 8))
        wrap.columnconfigure(0, weight=1)
        wrap.rowconfigure(0, weight=1)

        self.transcript = tk.Text(wrap, wrap="word", bg=T.PANEL, fg=T.FG,
                                   font=T.fonts(self)["mono_small"], highlightthickness=0,
                                   bd=0, state="disabled")
        self.transcript.grid(row=0, column=0, sticky="nsew")

        tscroll = ttk.Scrollbar(wrap, orient="vertical", command=self.transcript.yview)
        tscroll.grid(row=0, column=1, sticky="ns")
        self.transcript.configure(yscrollcommand=tscroll.set)

        fonts = T.fonts(self)
        self.transcript.tag_configure("user", foreground=T.ACCENT, font=fonts["mono_bold"])
        self.transcript.tag_configure("assistant", foreground=T.FG)
        # AI thinking — highly distinctive so you can always tell it apart
        # from the final answer. Uses a contrasting background + bold colour.
        self.transcript.tag_configure("thought", foreground=T.ORANGE, background=T.PANEL_ALT,
                                      font=fonts["mono_small"], lmargin1=10, lmargin2=10)
        self.transcript.tag_configure("thought_label", foreground=T.ORANGE, background=T.PANEL_ALT,
                                      font=fonts["mono_bold"])
        self.transcript.tag_configure("thought_heading", foreground=T.ORANGE, background=T.PANEL_ALT,
                                      font=fonts["mono_bold"])
        self.transcript.tag_configure("thought_code", foreground=T.GREEN, background=T.PANEL_ALT,
                                      font=fonts["mono_small"], lmargin1=20, lmargin2=20)
        self.transcript.tag_configure("thought_rule", foreground=T.DIM, background=T.PANEL_ALT,
                                      font=fonts["mono_small"])
        self.transcript.tag_configure("thought_quote", foreground=T.MUTED, background=T.PANEL_ALT,
                                      font=fonts["mono_small"])
        self.transcript.tag_configure("heading", foreground=T.ACCENT, font=fonts["mono_bold"])
        self.transcript.tag_configure("code", foreground=T.GREEN, background=T.BG_ALT,
                                      font=fonts["mono_small"], lmargin1=12, lmargin2=12)
        self.transcript.tag_configure("code_lang", foreground=T.DIM, font=fonts["mono_small"],
                                      lmargin1=12, lmargin2=12)
        self.transcript.tag_configure("quote", foreground=T.MUTED, font=fonts["mono_small"])
        self.transcript.tag_configure("system", foreground=T.AQUA)
        self.transcript.tag_configure("ask", foreground=T.ORANGE)
        self.transcript.tag_configure("error", foreground=T.RED)
        self.transcript.tag_configure("dim", foreground=T.DIM)

        self._tx_append("Ready. Enter a prompt and press Send (or Ctrl+Enter).\n", "dim")

    # -- transcript helpers ------------------------------------------- #
    def _tx_append(self, text: str, tag: str | None = None) -> None:
        """Append finished text to the transcript (widget is read-only)."""
        if not self.winfo_exists():
            return
        widget = self.transcript
        widget.configure(state="normal")
        widget.insert("end", text, (tag,) if tag else ())
        widget.configure(state="disabled")
        widget.see("end")

    def _tx_clear(self) -> None:
        widget = self.transcript
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.configure(state="disabled")
        self._transcript_messages.clear()

    def reformat_transcript(self) -> None:
        """Re-render every stored message through markdown so old raw text
        (rendered before the formatting fix) gets styled properly."""
        if not self._transcript_messages:
            return
        widget = self.transcript
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", "Ready. Enter a prompt and press Send (or Ctrl+Enter).\n", ("dim",))
        for role, text in self._transcript_messages:
            widget.insert("end", f"\n{role.title()}\n", ("system",))
            if role == "user":
                widget.insert("end", text + "\n", ("user",))
            elif role == "assistant":
                for item in render_markdown(text.rstrip()):
                    widget.insert("end", item.text, (self._tag_for(item.kind, "assistant"),))
        widget.configure(state="disabled")
        widget.see("end")
        self._set_live_mark()
        self.app.toast("Transcript re-formatted", "ok")

    def _begin_live(self) -> None:
        """Start a fresh live region at the end of the transcript."""
        self._tx_append("\nAssistant\n", "system")
        widget = self.transcript
        widget.configure(state="normal")
        # Record the line right after the "Assistant\n" header so each pump
        # tick can wipe and replace just the live region — one updating line.
        idx = widget.search("Assistant\n", "1.0", "end")
        self._live_line = int(idx.split(".")[0]) + 1 if idx else None
        widget.configure(state="disabled")

    def _render_live(self, text: str, tag: str = "assistant") -> None:
        """Replace the streaming region with *text*, leaving history intact."""
        if not self.winfo_exists():
            return
        widget = self.transcript
        widget.configure(state="normal")
        # Wipe previous live content at the stored line, keeping the mandatory
        # trailing newline so the line index stays valid on the next tick.
        if self._live_line is not None:
            widget.delete(f"{self._live_line}.0", "end-1c")
        if text:
            widget.insert(f"{self._live_line}.0", text, (tag,))
        widget.configure(state="disabled")
        widget.see("end")

    # ------------------------------------------------------------------ #
    # Attachments
    # ------------------------------------------------------------------ #
    def _build_attachments(self) -> None:
        card = tk.Frame(self.inner, bg=T.PANEL, highlightthickness=1, highlightbackground=T.BORDER)
        card.grid(row=2, column=0, sticky="ew", padx=PAD, pady=(0, 8))

        head = tk.Frame(card, bg=T.PANEL)
        head.pack(fill="x", padx=8, pady=(6, 2))
        tk.Label(head, text="Attachments", bg=T.PANEL, fg=T.FG_SOFT,
                 font=T.fonts(self)["small"], anchor="w").pack(side="left")
        ttk.Button(head, text="Attach file or image…", command=self._attach_file).pack(side="right", padx=(4, 0))
        self._clear_att_btn = ttk.Button(head, text="Clear", command=self._clear_attachments, state="disabled")
        self._clear_att_btn.pack(side="right")

        self._att_list_frame = tk.Frame(card, bg=T.PANEL_ALT, highlightthickness=1, highlightbackground=T.BORDER)
        self._att_list_frame.pack(fill="x", padx=8, pady=(2, 8))
        try:
            self.drop_target_register("DND_Files")
            self.dnd_bind("<<Drop>>", self._on_drop)
        except Exception:
            pass

    def _on_drop(self, event) -> None:
        raw = str(event.data).strip()
        for p in self._split_drop(raw):
            self.app.add_attachment(p)
        self._render_attachments()

    @staticmethod
    def _split_drop(raw: str) -> list[str]:
        out: list[str] = []
        i = 0
        while i < len(raw):
            if raw[i] == "{":
                j = raw.find("}", i)
                if j < 0:
                    break
                out.append(raw[i + 1:j])
                i = j + 1
            elif raw[i].isspace():
                i += 1
            else:
                j = i
                while j < len(raw) and not raw[j].isspace():
                    j += 1
                out.append(raw[i:j])
                i = j
        return out

    def _attach_file(self) -> None:
        chosen = filedialog.askopenfilenames(
            title="Attach files or images",
            initialdir=str(self.app.project_dir),
            filetypes=[
                ("All files", "*.*"),
                ("Images", "*.png *.jpg *.jpeg *.gif *.bmp *.webp"),
            ],
        )
        for path in chosen:
            self.app.add_attachment(path)
        if chosen:
            self._render_attachments()

    def _clear_attachments(self) -> None:
        self.app.attachments.clear()
        self._render_attachments()

    def _remove_attachment(self, index: int) -> None:
        atts = getattr(self.app, "attachments", [])
        if 0 <= index < len(atts):
            del atts[index]
        self._render_attachments()

    def _render_attachments(self) -> None:
        if not hasattr(self, "_att_list_frame"):
            return
        atts = getattr(self.app, "attachments", [])
        for w in self._att_list_frame.winfo_children():
            w.destroy()
        for i, a in enumerate(atts):
            kind = a.get("kind", "file") if isinstance(a, dict) else "file"
            name = a.get("name", "?") if isinstance(a, dict) else "?"
            path = a.get("path", "") if isinstance(a, dict) else ""
            row = tk.Frame(self._att_list_frame, bg=T.PANEL_ALT)
            row.pack(fill="x", pady=1)
            mark = "🖼" if kind == "image" else "📄"
            tk.Label(row, text=f"{mark} {name} ({kind})", bg=T.PANEL_ALT, fg=T.FG,
                     font=T.fonts(self)["tiny"], anchor="w").pack(side="left", fill="x", expand=True, padx=6)
            tk.Label(row, text=paths.ellipsize(path, 60), bg=T.PANEL_ALT, fg=T.DIM,
                     font=T.fonts(self)["tiny"], anchor="w").pack(side="left", padx=4)
            ttk.Button(row, text="×", width=3,
                       command=lambda i=i: self._remove_attachment(i)).pack(side="right", padx=4)
        if not atts:
            tk.Label(self._att_list_frame, text="No attachments — click \"Attach file or image…\" or drop files here.",
                     bg=T.PANEL_ALT, fg=T.DIM, font=T.fonts(self)["tiny"]).pack(pady=8)
        self._clear_att_btn.configure(state="normal" if atts else "disabled")

    def _attachments_context(self) -> str:
        """Text prepended to the prompt so the AI actually sees attachments."""
        atts = getattr(self.app, "attachments", [])
        if not atts:
            return ""
        parts: list[str] = []
        for a in atts:
            p = Path(a.get("path", ""))
            kind = a.get("kind", "file")
            parts.append(f"[attached {kind}: {p}]")
            if kind != "image" and p.suffix.lower() not in IMAGE_SUFFIXES and p.is_file():
                try:
                    parts.append(p.read_text(encoding="utf-8", errors="replace")[:TEXT_INLINE_LIMIT])
                except OSError:
                    pass
        return "\n".join(parts) + "\n\n"

    # ------------------------------------------------------------------ #
    # Project rules — editable, saved to .opencode/rules.md
    # ------------------------------------------------------------------ #
    def _build_rules(self) -> None:
        card = tk.Frame(self.inner, bg=T.PANEL, highlightthickness=1, highlightbackground=T.BORDER)
        card.grid(row=3, column=0, sticky="ew", padx=PAD, pady=(0, 8))

        head = tk.Frame(card, bg=T.PANEL)
        head.pack(fill="x", padx=8, pady=(6, 2))
        tk.Label(head, text="Project rules (AI context)", bg=T.PANEL, fg=T.FG_SOFT,
                 font=T.fonts(self)["small"], anchor="w").pack(side="left")
        ttk.Button(head, text="Open rules folder",
                   command=lambda: self.app._open_dir(self.app.rules_path().parent)).pack(side="right", padx=(4, 0))
        ttk.Button(head, text="Save rules", command=self._save_rules).pack(side="right")

        self._rules_text = tk.Text(card, height=3, wrap="word", bg=T.PANEL_ALT, fg=T.FG,
                                    font=T.fonts(self)["mono_small"], highlightthickness=1,
                                    highlightbackground=T.BORDER)
        self._rules_text.pack(fill="x", padx=8, pady=(2, 8))
        # Track whether the user has actually edited the rules since they were
        # last loaded/saved. This lets us tell "empty because the user cleared
        # it" apart from "empty because the widget was never populated".
        self._rules_dirty = False
        self._rules_text.bind("<KeyRelease>", self._on_rules_key)
        tk.Label(card, text="One rule per line. Saved to .opencode/rules.md and sent with every prompt.",
                 bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["tiny"], anchor="w").pack(fill="x", padx=8, pady=(0, 6))

    def _refresh_rules(self) -> None:
        if not hasattr(self, "_rules_text"):
            return
        current = self._rules_text.get("1.0", "end-1c")
        saved = self.app.rules_text()
        if saved == "(no project rules set)":
            saved = ""
        if current.strip() != saved.strip():
            # Don't clobber edits the user is actively typing.
            if getattr(self, "_rules_dirty", False) and current.strip():
                return
            self._rules_text.delete("1.0", "end")
            self._rules_text.insert("1.0", saved)
        self._rules_dirty = False

    def _on_rules_key(self, _event: tk.Event | None = None) -> None:
        """Mark the rules editor as user-edited (see ``_save_rules``)."""
        self._rules_dirty = True

    def _save_rules(self, *, notify: bool = True) -> None:
        """Persist the editor contents to ``.opencode/rules.md``.

        Guards against the startup race where the widget is still blank while
        the file on disk has rules: if the user has not actually typed
        (``_rules_dirty`` is False) and the editor is empty, we keep the
        existing rules instead of wiping them.
        """
        text = self._rules_text.get("1.0", "end-1c")
        new_rules = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
        current = [ln.rstrip() for ln in self.app.rules if ln.strip()]
        if new_rules == current:
            # Nothing changed — don't rewrite the file (or nag with a toast).
            self._rules_dirty = False
            return
        if not new_rules and current and not self._rules_dirty:
            # Blank editor but real rules on disk: the widget was almost
            # certainly never populated. Preserve the file rather than clobber.
            self._refresh_rules()
            return
        self.app.rules = new_rules
        self.app.save_rules()
        self._rules_dirty = False
        if notify:
            self.app.toast("Project rules saved", "ok")

    # ------------------------------------------------------------------ #
    # Plan steps & AI verdict
    # ------------------------------------------------------------------ #
    def _build_plan(self) -> None:
        card = tk.Frame(self.inner, bg=T.PANEL, highlightthickness=1, highlightbackground=T.BORDER)
        card.grid(row=4, column=0, sticky="ew", padx=PAD, pady=(0, 8))
        tk.Label(card, text="Plan steps (AI-generated)", bg=T.PANEL, fg=T.FG_SOFT,
                 font=T.fonts(self)["small"], anchor="w").pack(anchor="w", padx=8, pady=(6, 2))
        self._plan_text = tk.Text(card, height=3, wrap="word", bg=T.PANEL, fg=T.MUTED,
                                   font=T.fonts(self)["mono_small"], state="disabled",
                                   highlightthickness=0, bd=0)
        self._plan_text.pack(fill="x", padx=8, pady=(0, 6))
        self._plan_text.insert("1.0", "No plan yet — send a prompt to generate steps.")

    def _refresh_plan(self) -> None:
        if not hasattr(self, "_plan_text"):
            return
        steps = getattr(self.app, "_plan_steps", [])
        self._plan_text.configure(state="normal")
        self._plan_text.delete("1.0", "end")
        if not steps:
            self._plan_text.insert("1.0", "No plan yet — send a prompt to generate steps.")
        else:
            lines = [f"{'✓' if s.get('done') else '○'} Step {i+1}: {s.get('text','')}" for i, s in enumerate(steps)]
            if all(s.get("done") for s in steps):
                lines.append("All steps complete.")
            self._plan_text.insert("1.0", "\n".join(lines))
        self._plan_text.configure(state="disabled")

    def _build_verdict(self) -> None:
        card = tk.Frame(self.inner, bg=T.PANEL, highlightthickness=1, highlightbackground=T.BORDER)
        card.grid(row=5, column=0, sticky="ew", padx=PAD, pady=(0, 8))
        tk.Label(card, text="AI verdict", bg=T.PANEL, fg=T.FG_SOFT,
                 font=T.fonts(self)["small"], anchor="w").pack(anchor="w", padx=8, pady=(6, 2))
        self._verdict_var = tk.StringVar(value="—")
        tk.Label(card, textvariable=self._verdict_var, bg=T.PANEL, fg=T.FG,
                 font=T.fonts(self)["h2"], anchor="w").pack(anchor="w", padx=8, pady=(0, 2))
        self._reasoning_text = tk.Text(card, height=2, wrap="word", bg=T.PANEL, fg=T.MUTED,
                                        font=T.fonts(self)["mono_small"], state="disabled",
                                        highlightthickness=0, bd=0)
        self._reasoning_text.pack(fill="x", padx=8, pady=(0, 6))
        self._reasoning_text.insert("1.0", "Waiting for AI verdict...")

    def _refresh_judge(self) -> None:
        if not hasattr(self, "_reasoning_text"):
            return
        verdict = getattr(self.app, "_last_verdict", None)
        reasoning = getattr(self.app, "_last_reasoning", "")
        self._verdict_var.set(str(verdict) if verdict else "—")
        self._reasoning_text.configure(state="normal")
        self._reasoning_text.delete("1.0", "end")
        self._reasoning_text.insert("1.0", reasoning or "Waiting for AI verdict...")
        self._reasoning_text.configure(state="disabled")

    # ------------------------------------------------------------------ #
    # Prompt bar — single entry at the bottom
    # ------------------------------------------------------------------ #
    def _build_prompt_bar(self) -> None:
        controls = tk.Frame(self.inner, bg=T.PANEL, highlightthickness=1, highlightbackground=T.BORDER)
        controls.grid(row=6, column=0, sticky="ew", padx=PAD, pady=(4, PAD))
        controls.columnconfigure(1, weight=1)

        top = tk.Frame(controls, bg=T.PANEL)
        top.pack(fill="x", padx=8, pady=(6, 4))
        top.columnconfigure(1, weight=1)
        tk.Label(top, text="Prompt", bg=T.PANEL, fg=T.FG_SOFT,
                 font=T.fonts(self)["small"], anchor="w").grid(row=0, column=0, sticky="w", padx=(0, 4))
        self.prompt_entry = tk.Text(top, height=3, wrap="word", bg=T.PANEL_ALT, fg=T.FG,
                                     font=T.fonts(self)["body"], highlightthickness=1,
                                     highlightbackground=T.BORDER)
        self.prompt_entry.grid(row=0, column=1, sticky="ew", padx=4)

        # Ctrl+Enter sends; plain Enter inserts a newline (multi-line prompts).
        self.prompt_entry.bind("<Control-Return>", self._on_send)
        self.prompt_entry.bind("<KeyRelease>", self._on_prompt_key)

        side = tk.Frame(top, bg=T.PANEL)
        side.grid(row=0, column=2, sticky="n", padx=(4, 0))
        self._send_btn = ttk.Button(side, text="Send", command=self._on_send)
        self._send_btn.pack(fill="x", pady=(0, 4))
        ttk.Button(side, text="New", command=self._on_new).pack(fill="x", pady=(0, 4))
        self._stop_btn = ttk.Button(side, text="Stop", command=self._on_stop, state="disabled")
        self._stop_btn.pack(fill="x")

        # Manual triggers — let the user force Plan / Judge / Simulation even
        # when the AI does not emit a directive.
        man = tk.Frame(side, bg=T.PANEL)
        man.pack(fill="x", pady=(8, 0))
        ttk.Button(man, text="Plan", command=self._manual_plan).pack(fill="x", pady=(0, 2))
        ttk.Button(man, text="Judge", command=self._manual_judge).pack(fill="x", pady=(0, 2))
        ttk.Button(man, text="Simulate", command=self._manual_simulate).pack(fill="x", pady=(0, 2))
        ttk.Button(man, text="Reformat transcript", command=self.reformat_transcript).pack(fill="x")

        opts = tk.Frame(controls, bg=T.PANEL)
        opts.pack(fill="x", padx=8, pady=(0, 6))
        tk.Label(opts, text="Model", bg=T.PANEL, fg=T.MUTED, font=T.fonts(self)["tiny"]).pack(side="left")
        self._model_var = tk.StringVar(value="")
        self._model_menu = ttk.Combobox(opts, textvariable=self._model_var, state="readonly", width=22)
        self._model_menu.pack(side="left", padx=(4, 12))
        tk.Label(opts, text="Session", bg=T.PANEL, fg=T.MUTED, font=T.fonts(self)["tiny"]).pack(side="left")
        self._session_var = tk.StringVar(value="")
        self._session_menu = ttk.Combobox(opts, textvariable=self._session_var, state="readonly", width=22)
        self._session_menu.pack(side="left", padx=(4, 12))
        self._session_menu.bind("<<ComboboxSelected>>", self._on_session_selected)
        self._continue_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="Continue last", variable=self._continue_var).pack(side="left", padx=(0, 12))
        self._auto_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="Auto-approve", variable=self._auto_var).pack(side="left")

        # Command / skill completion popup (shown when prompt starts with /)
        self._popup = tk.Listbox(top, height=6, bg=T.PANEL_ALT, fg=T.FG,
                                  selectbackground=T.ACCENT_SOFT, selectforeground="#1b1b1b",
                                  font=T.fonts(self)["mono_small"], highlightthickness=1,
                                  highlightbackground=T.BORDER)
        self._popup.grid(row=1, column=1, sticky="ew", padx=4, pady=(2, 0))
        self._popup.grid_remove()
        self._populate_models()
        self._populate_sessions()

    def _populate_models(self) -> None:
        try:
            values = [m or "default" for m in self.ocli.models()] or ["default"]
        except Exception as e:
            debug.debug("chat", f"model list failed: {e}")
            values = ["default"]
        self._model_menu.configure(values=values)
        self._model_menu.current(0)

    def _populate_sessions(self, *, keep: bool = True) -> None:
        """Refresh the session picker.

        Index 0 is always an explicit "＋ New session" entry so the user can
        deliberately start a fresh conversation instead of continuing a session
        that may be busy or stuck. When *keep* is set, the current choice is
        preserved across refreshes.
        """
        current = self._selected_session_id() if keep else ""
        try:
            sessions = self.ocli.sessions()
            ids = [s.get("id", "") for s in sessions]
            names = [s.get("title") or s.get("id", "unknown") for s in sessions]
        except Exception as e:
            debug.debug("chat", f"session list failed: {e}")
            ids, names = [], []
        self._session_ids = [""] + ids
        self._session_menu.configure(values=["+ New session"] + names)
        if current and current in self._session_ids:
            self._session_menu.current(self._session_ids.index(current))
        else:
            self._session_menu.current(0)

    def _selected_session_id(self) -> str:
        idx = self._session_menu.current()
        if 0 <= idx < len(self._session_ids):
            return self._session_ids[idx]
        return ""

    def select_session(self, session_id: str) -> bool:
        """Programmatically select *session_id* in the session picker.

        Loads the session's conversation history into the transcript so the
        chat resumes from where it left off.  Used by the Sessions page when
        the user clicks Resume.

        Returns True if the session was found and selected, False otherwise.
        """
        if session_id not in self._session_ids:
            return False
        self._session_menu.current(self._session_ids.index(session_id))
        self._session_var.set(self._session_menu.get())
        self._load_session_history(session_id)
        return True

    def _on_session_selected(self, _event=None) -> None:
        """User picked a session from the dropdown — continue that session.

        The chosen session becomes the active target for the next Send, so a
        follow-up prompt continues this conversation instead of starting a new
        one.  Its history is loaded into the transcript.  Show a toast so the
        choice is visible.
        """
        session_id = self._selected_session_id()
        if session_id:
            self.app.toast(f"Continuing session {session_id[:8]}…", "ok")
            self._load_session_history(session_id)
        else:
            self.app.toast("New session — next send starts a fresh conversation", "ok")
            self._tx_clear()
            self._lines.clear()
            self._tx_append("Ready. Enter a prompt and press Send (or Ctrl+Enter).\n", "dim")
            self._set_live_mark()

    def _set_live_mark(self) -> None:
        """Place the live mark at the end of the transcript (no header line)."""
        widget = self.transcript
        widget.configure(state="normal")
        self._live_line = None
        widget.configure(state="disabled")

    def _load_session_history(self, session_id: str) -> None:
        """Fetch *session_id*'s messages and display them in the transcript.

        Runs async so the UI never blocks.  After the last message the live
        mark is positioned so new streaming output appears after the history.
        """
        self._tx_clear()
        self._lines.clear()

        def work() -> list[dict]:
            return self.ocli.session_messages(session_id)

        def done(messages: list[dict]) -> None:
            if not self.winfo_exists():
                return
            widget = self.transcript
            widget.configure(state="normal")
            for msg in messages:
                role = msg.get("role", "")
                text = msg.get("text", "")
                widget.insert("end", f"\n{role.title()}\n", ("system",))
                if role == "user":
                    widget.insert("end", text + "\n", ("user",))
                    self._transcript_messages.append(("user", text))
                elif role == "assistant":
                    for item in render_markdown(text.rstrip()):
                        widget.insert("end", item.text, (self._tag_for(item.kind, "assistant"),))
                    self._transcript_messages.append(("assistant", text))
            widget.configure(state="disabled")
            widget.see("end")
            self._set_live_mark()
            if messages:
                self.app.toast(f"Loaded {len(messages)} message(s)", "ok")

        def error(exc: BaseException) -> None:
            debug.exception("chat", exc)
            self.app.toast(f"Could not load session history: {exc}", "error")

        self.app.run_async(work, done=done, error=error)

    # ------------------------------------------------------------------ #
    # Skills & commands
    # ------------------------------------------------------------------ #
    def _refresh_skills(self) -> None:
        try:
            self._skills = scan_skills(self.app.project_dir)
        except Exception:
            self._skills = []

    def _command_candidates(self, prefix: str) -> list[str]:
        items: list[str] = [c for c in BUILTIN_COMMANDS if c.startswith(prefix)]
        for s in self._skills:
            name = s.get("name", "")
            if name and ("/" + name).startswith(prefix):
                items.append("/" + name)
        return items

    def _on_prompt_key(self, _event: tk.Event | None = None) -> None:
        try:
            text = self.prompt_entry.get("1.0", "end-1c")
        except tk.TclError:
            return
        first = text.lstrip()
        if not first.startswith("/"):
            self._hide_popup()
            return
        token = first.split()[0]
        cands = self._command_candidates(token)
        if not cands:
            self._hide_popup()
            return
        self._popup.delete(0, "end")
        for c in cands:
            self._popup.insert("end", c)
        # Place popup under the prompt entry.
        # The popup is gridded inside top; we need to position it below the entry.
        # We place it in the grid under column 1, row 1 of top (which is already done in _build_prompt_bar)
        self._popup.grid(row=1, column=1, sticky="ew", padx=4, pady=(2, 0))
        self._popup.selection_set(0)

    def _hide_popup(self) -> None:
        try:
            self._popup.grid_remove()
        except tk.TclError:
            pass

    def _apply_completion(self, choice: str) -> None:
        self.prompt_entry.delete("1.0", "end")
        self.prompt_entry.insert("1.0", choice + " ")
        self.prompt_entry.mark_set("insert", "end-1c")
        self.prompt_entry.focus_set()
        self._hide_popup()

    # ------------------------------------------------------------------ #
    # Sending — builds full context prompt, streams output back
    # ------------------------------------------------------------------ #
    def _on_send(self, _event=None) -> str:
        # If the / popup is open, Enter accepts the completion.
        if self._popup.winfo_ismapped():
            sel = self._popup.curselection()
            if sel:
                self._apply_completion(self._popup.get(sel[0]))
                return "break"
        if self._handle is not None or self._starting:
            self.app.toast("A prompt is already running — press Stop first", "warn")
            return "break"
        # Save rules first so the AI gets the latest ones. Silent: the rules
        # usually haven't changed, and we don't want a toast on every send.
        self._save_rules(notify=False)
        # Refresh the rules text widget to match the saved rules.
        self._refresh_rules()
        prompt = self.prompt_entry.get("1.0", "end-1c").strip()
        if not prompt and not getattr(self.app, "attachments", []):
            self.app.toast("Type a prompt first", "warn")
            return "break"
        self.prompt_entry.delete("1.0", "end")
        self._hide_popup()
        self._actions.clear()
        self._auto_turns = 0
        self._send_btn.configure(state="disabled")
        self._stop_btn.configure(state="normal")
        self._start_run(prompt, display=prompt)
        return "break"

    def _on_new(self) -> None:
        if self._handle is not None or self._starting:
            self._on_stop()
        self._lines.clear()
        self._actions.clear()
        self._auto_turns = 0
        self._last_output = ""
        self._tx_clear()
        self._tx_append("Ready. Enter a prompt and press Send (or Ctrl+Enter).\n", "dim")
        self.prompt_entry.delete("1.0", "end")
        self._start_fresh = True
        if self._session_ids:
            self._session_menu.current(0)  # "+ New session"
        self.prompt_entry.focus_set()

    def _on_stop(self) -> None:
        self._run_token += 1
        if self._handle is not None:
            self._handle.stop()
        self._handle = None
        self._starting = False
        self._run_started = 0.0
        self._created_session = False
        self._actions.clear()
        self._processing_actions = False
        self._auto_turns = 0
        self._pump_cancel()
        self._commit_live()
        self._live_thought = ""
        self._live_answer = ""
        self._live_mode = "plain"
        self._tx_append("\n(stopped)\n", "dim")
        self._send_btn.configure(state="normal")
        self._stop_btn.configure(state="disabled")

    def _build_full_prompt(self, prompt: str, *, include_context: bool = True) -> str:
        """Rules + attachments + prompt. Auto follow-ups skip the context
        because the session already carries it."""
        if not include_context:
            return prompt
        parts: list[str] = []
        rules = self.app.rules_text()
        if rules and rules != "(no project rules set)":
            parts.append("PROJECT RULES (follow these):\n" + rules)
        parts.append(protocol_prompt())
        atts = self._attachments_context()
        if atts:
            parts.append(atts.rstrip())
        if prompt:
            parts.append(prompt)
        return "\n\n".join(p for p in parts if p)

    def _start_run(
        self,
        prompt: str,
        *,
        display: str | None = None,
        auto: bool = False,
        note: str | None = None,
    ) -> None:
        """Send *prompt* to the current session, appending to the transcript.

        *auto* marks an automatic follow-up (an answer, a judge verdict or a
        simulation result) so Studio can stop a runaway loop.
        """
        if self._handle is not None or self._starting:
            self.app.toast("A prompt is already running — press Stop first", "warn")
            return
        if auto and self._auto_turns >= MAX_AUTO_TURNS:
            if display is not None:
                self._tx_append("\nYou (answer)\n", "user")
                self._tx_append(display.rstrip() + "\n")
            self._tx_append(
                "\n(Automatic follow-ups paused to avoid a loop — "
                "send a prompt to continue.)\n",
                "dim",
            )
            self._actions.clear()
            self._send_btn.configure(state="normal")
            self._stop_btn.configure(state="disabled")
            return
        self._auto_turns = self._auto_turns + 1 if auto else 0

        self._run_token += 1
        token = self._run_token
        self._starting = True
        self._run_started = time.perf_counter()
        self._lines.clear()
        self._last_output = ""
        self._live_thought = ""
        self._live_answer = ""
        self._live_mode = "json"

        if display is not None:
            self._tx_append("\nYou (answer)\n" if auto else "\nYou\n", "user")
            self._tx_append(display.rstrip() + "\n")
            self._transcript_messages.append(("user", display.rstrip()))
        if note:
            self._tx_append(note.rstrip() + "\n", "system")
        self._begin_live()
        self._render_live("Running… 0s\n", "dim")
        self._refresh_plan()
        self._refresh_judge()

        model = self._model_var.get().strip()
        model = None if model in ("", "default") else model
        idx = self._session_menu.current()
        session_id = self._session_ids[idx] if 0 <= idx < len(self._session_ids) else None
        continue_last = self._continue_var.get() and not session_id and not getattr(self, "_start_fresh", False)
        if getattr(self, "_start_fresh", False):
            session_id = None
            continue_last = False
            self._start_fresh = False
        self._created_session = not session_id and not continue_last
        full = self._build_full_prompt(prompt, include_context=not auto)

        def work() -> StreamHandle:
            return self.ocli.run_prompt_stream(
                full, model=model, session_id=session_id,
                continue_last=continue_last, auto=self._auto_var.get(),
                thinking=True, json_output=True, timeout=900,
            )

        def done(handle: StreamHandle) -> None:
            if token != self._run_token:
                if handle is not None and not handle.error:
                    handle.stop()
                return
            self._starting = False
            if handle is None or handle.error:
                msg = handle.error if handle is not None else "failed to start"
                self._run_started = 0.0
                self._created_session = False
                self._render_live(f"(failed to start: {msg})\n", "error")
                self._send_btn.configure(state="normal")
                self._stop_btn.configure(state="disabled")
                return
            self._handle = handle
            self._pump()

        def error(exc: BaseException) -> None:
            if token != self._run_token:
                return
            debug.exception("chat", exc)
            self._starting = False
            self._run_started = 0.0
            self._created_session = False
            self._render_live(f"(error: {exc})\n", "error")
            self._handle = None
            self._pump_cancel()
            self._send_btn.configure(state="normal")
            self._stop_btn.configure(state="disabled")

        self.app.run_async(work, done=done, error=error)

    # ------------------------------------------------------------------ #
    # Streaming pump
    # ------------------------------------------------------------------ #
    def _pump(self) -> None:
        if self._handle is None or not self.winfo_exists():
            return
        new = self._handle.poll_lines()
        if new:
            if self._live_mode == "json":
                for line in new:
                    items = parse_stream_event(line)
                    if not items:
                        # Raw non-JSON output (warnings, progress) — keep it
                        # visible instead of silently dropping it.
                        if line.strip() and not line.strip().startswith("{"):
                            self._lines.append(line)
                            self._live_answer += line + "\n"
                        continue
                    for item in items:
                        if item.kind == "thought":
                            self._live_thought += (item.text or "")
                        elif item.kind == "directive" and item.directive is not None:
                            self._actions.append(item.directive)
                        elif item.kind == "text":
                            self._live_answer += (item.text or "")
                self._last_output = self._live_answer
                if self._live_thought.strip() or self._live_answer.strip():
                    self._render_stream()
                elif self._run_started:
                    elapsed = time.perf_counter() - self._run_started
                    self._render_live(f"Running… {elapsed:.0f}s (thinking)\n", "dim")
            else:
                shown = list(new)
                self._lines.extend(shown)
                self._last_output = "\n".join(self._lines)
                self._render_live("\n".join(self._lines) + "\n")
        elif not self._lines and self._run_started:
            elapsed = time.perf_counter() - self._run_started
            if self._live_mode == "json":
                self._render_live(f"Running… {elapsed:.0f}s (waiting for model)\n", "dim")
            else:
                self._render_live(f"Running… {elapsed:.0f}s (waiting for first output)\n", "dim")
        if self._handle.timed_out():
            self._handle.stop()
            self._finish("Timed out — stopped.")
            return
        if self._handle.done:
            rc = self._handle.returncode
            self._finish("✓ finished" if rc == 0 else f"✗ exited with code {rc}")
            return
        self._pump_id = self.after(200, self._pump)

    def _finish(self, status: str) -> None:
        self._pump_cancel()
        self._handle = None
        self._starting = False
        self._run_started = 0.0
        if self.winfo_exists():
            self._commit_live()
            self._tx_append(f"\n{status}\n", "dim")
            self._send_btn.configure(state="normal")
            self._stop_btn.configure(state="disabled")
        self._live_thought = ""
        self._live_answer = ""
        self._live_mode = "plain"
        if self._created_session:
            # A fresh session was just created. Drop the cached session list so
            # it appears, then select the newest one so follow-up prompts
            # continue this conversation instead of opening yet another session.
            self._created_session = False
            self.ocli.clear_cache()
            self._populate_sessions(keep=False)
            if len(self._session_ids) > 1:
                self._session_menu.current(1)
        else:
            self._populate_sessions()
        if self.winfo_exists():
            self._process_actions()

    # ------------------------------------------------------------------ #
    # AI control lines: ASK / PLAN / JUDGE / SIMULATE
    # ------------------------------------------------------------------ #
    def _process_actions(self) -> None:
        """Apply the directives the model emitted during the last turn."""
        if self._processing_actions or not self.winfo_exists():
            return
        plan = [a.value for a in self._actions if a.kind == "PLAN"]
        done = [a.value for a in self._actions if a.kind == "PLAN_DONE"]
        if plan or done:
            steps = apply_plan_actions(getattr(self.app, "_plan_steps", []), plan, done)
            self.app._plan_steps[:] = steps
            self._refresh_plan()
            self._tx_append(f"\n📋 Plan updated — {len(steps)} step(s).\n", "system")
            self.app.toast(f"Plan updated — {len(steps)} step(s)", "ok")
            self._actions = [a for a in self._actions if a.kind not in ("PLAN", "PLAN_DONE")]

        if not self._actions:
            return

        action = self._actions.pop(0)
        if action.kind == "ASK":
            self._tx_append(f"\n❓ {action.value}\n", "ask")
            self.app.toast("AI is asking a question — answer in the popup", "ok")
            answer = AskDialog.ask(self, action.value)
            if answer is None or not answer.strip():
                self._tx_append("(question skipped)\n", "dim")
                self._process_actions()
                return
            self._start_run(
                f"The user answered your question:\n{answer}",
                display=answer,
                auto=True,
            )
            return

        if action.kind == "JUDGE":
            self.app.toast("Running AI judge…", "ok")
            self._run_judge_action(action.value)
            return

        if action.kind == "SIMULATE":
            self.app.toast(f"Running simulation: {action.value[:40]}…", "ok")
            self._run_simulation_action(action.value)
            return

        self._process_actions()

    def _run_judge_action(self, output: str) -> None:
        self._processing_actions = True
        token = self._run_token
        text = output or self._last_output
        self._tx_append("\n⚖ Asking Studio judge…\n", "system")
        rules = self.app.rules_text()

        def work():
            return self.ocli.run_prompt(build_judge_prompt(rules, text), timeout=180)

        def done(result) -> None:
            self._processing_actions = False
            if token != self._run_token or not self.winfo_exists():
                return
            if not getattr(result, "ok", False):
                self._tx_append(
                    f"Judge failed: {getattr(result, 'message', '') or 'no output'}\n",
                    "error",
                )
                self._process_actions()
                return
            reply = (result.stdout or result.stderr or "").strip()
            verdict, reasons = parse_judgement(reply)
            self.app._last_verdict = verdict
            self.app._last_reasoning = reasons
            self._refresh_judge()
            self._tx_append(f"⚖ Verdict: {verdict}\n{reasons}\n", "system")
            if verdict.strip().lower() in ("good", "✓ good"):
                self._tx_append("(Nothing to correct.)\n", "dim")
                self._process_actions()
                return
            self._start_run(
                "Studio reviewed your last output.\n"
                f"VERDICT: {verdict}\nREASONS: {reasons}\n"
                "Fix anything that is not good, then report what you changed.",
                auto=True,
            )

        def error(exc: BaseException) -> None:
            self._processing_actions = False
            if token != self._run_token:
                return
            self._tx_append(f"Judge failed: {exc}\n", "error")
            self._process_actions()

        self.app.run_async(work, done=done, error=error, busy="Judging output…")

    def _run_simulation_action(self, scenario: str) -> None:
        self._processing_actions = True
        token = self._run_token
        self._tx_append(f"\n🧪 Simulation: {scenario}\n", "system")

        def work():
            return run_scenario(self.ocli, scenario)

        def done(result: dict) -> None:
            self._processing_actions = False
            if token != self._run_token or not self.winfo_exists():
                return
            self.app._sim_results.append(result)
            del self.app._sim_results[:-60]
            status = "passed" if result.get("ok") else "failed"
            tag = "system" if result.get("ok") else "error"
            self._tx_append(f"🧪 {status}: {result.get('result', '')[:800]}\n", tag)
            self._start_run(
                "Studio ran this hostile test against the project.\n"
                f"SCENARIO: {scenario}\nRESULT: {status}\n{result.get('result', '')}\n"
                "Fix anything that is broken, then report what you changed.",
                auto=True,
            )

        def error(exc: BaseException) -> None:
            self._processing_actions = False
            if token != self._run_token:
                return
            self._tx_append(f"Simulation failed: {exc}\n", "error")
            self._process_actions()

        self.app.run_async(work, done=done, error=error, busy="Running simulation…")

    # ------------------------------------------------------------------ #
    # Manual triggers — user-forced Plan / Judge / Simulation
    # ------------------------------------------------------------------ #
    def _manual_plan(self) -> None:
        """Ask the AI to create a plan for the current conversation."""
        if self._handle is not None or self._starting:
            self.app.toast("A prompt is already running — press Stop first", "warn")
            return
        self._start_run(
            "Review this conversation and create a concrete todo plan "
            "for what needs to be done next. Emit one ``PLAN: <step>`` line "
            "per step, then begin the first step.",
            display="Create a plan",
            note="Manual plan request",
        )

    def _manual_judge(self) -> None:
        """Run the Studio judge on the last assistant output."""
        if self._processing_actions:
            self.app.toast("Already processing AI directives", "warn")
            return
        text = self._last_output or ""
        if not text.strip():
            self.app.toast("No assistant output to judge yet", "warn")
            return
        self._run_judge_action(text)

    def _manual_simulate(self) -> None:
        """Ask the user for a scenario, then run a simulation."""
        import tkinter.simpledialog as sd

        scenario = sd.askstring(
            "Simulation scenario",
            "Enter the hostile test prompt to run:",
            parent=self.winfo_toplevel(),
        )
        if not scenario or not scenario.strip():
            return
        self._run_simulation_action(scenario.strip())

    def _tag_for(self, kind: str, base: str) -> str:
        """Map a markdown block kind to a transcript tag."""
        if kind == "code":
            return "thought_code" if base == "thought" else "code"
        if kind == "code_lang":
            return "code_lang"
        if kind == "heading":
            return "thought_heading" if base == "thought" else "heading"
        if kind == "quote":
            return "thought_quote" if base == "thought" else "quote"
        if kind == "rule":
            return "thought_rule" if base == "thought" else "quote"
        return "thought" if base == "thought" else "assistant"

    def _write_blocks(self, widget: tk.Text, text: str, base: str) -> list[tuple[str, str]]:
        """Build (text, tag) pairs for *text* formatted as markdown.

        Returns pairs in reverse order so they can be inserted at the same
        fixed position and appear in correct forward order.
        """
        pairs: list[tuple[str, str]] = []
        for item in render_markdown(text.rstrip()):
            pairs.append((item.text, self._tag_for(item.kind, base)))
        return pairs

    def _render_stream(self) -> None:
        """Redraw the live region from the buffered thought/answer text.

        AI thinking is rendered with a contrasting background and a
        "🤔 Thinking" header so it is unmistakable from the final answer.
        A divider separates the two sections.
        """
        if not self.winfo_exists():
            return
        widget = self.transcript
        widget.configure(state="normal")
        # Wipe previous live content at the stored line, keeping the mandatory
        # trailing newline so the line index stays valid on the next tick.
        if self._live_line is not None:
            widget.delete(f"{self._live_line}.0", "end-1c")
        # Build (text, tag) pairs in forward order, then insert in reverse so
        # they appear correctly at the fixed _live_line index.
        pairs: list[tuple[str, str]] = []
        if self._live_thought.strip():
            pairs.append(("🤔 Thinking\n", "thought_label"))
            pairs.extend(self._write_blocks(widget, self._live_thought, "thought"))
            pairs.append(("─" * 40 + "\n", "thought_rule"))
        if self._live_answer:
            pairs.extend(self._write_blocks(widget, self._live_answer, "assistant"))
            self._transcript_messages.append(("assistant", self._live_answer))
        for text, tag in reversed(pairs):
            widget.insert(f"{self._live_line}.0", text, (tag,))
        widget.configure(state="disabled")
        widget.see("end")

    def _commit_live(self) -> None:
        """Finalize the live JSON buffers into permanent transcript text."""
        if self._live_mode != "json":
            self._render_live("\n".join(self._lines) + ("\n" if self._lines else ""))
            return
        self._render_stream()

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


class AskDialog(tk.Toplevel):
    """Modal box shown when the AI emits ``ASK: <question>``.

    The answer is returned from :meth:`ask` and sent back to the same chat
    session, so the model can continue with the user's decision.
    """

    def __init__(self, parent: tk.Misc, question: str) -> None:
        super().__init__(parent)
        self.result: str | None = None
        self.title("OpenCode needs a decision")
        self.configure(bg=T.PANEL)
        self.transient(parent.winfo_toplevel())
        self.resizable(True, True)

        width, height = 660, 360
        root = parent.winfo_toplevel()
        x = root.winfo_rootx() + max(0, (root.winfo_width() - width) // 2)
        y = root.winfo_rooty() + max(0, (root.winfo_height() - height) // 3)
        self.geometry(f"{width}x{height}+{x}+{y}")

        tk.Label(self, text="The AI needs your input", bg=T.PANEL, fg=T.ACCENT,
                 font=T.fonts(self)["h3"], anchor="w").pack(fill="x", padx=14, pady=(12, 4))
        tk.Label(self, text=question, bg=T.PANEL, fg=T.FG, font=T.fonts(self)["body"],
                 anchor="w", justify="left", wraplength=610).pack(fill="x", padx=14, pady=(0, 8))

        self.answer = tk.Text(self, height=6, wrap="word", bg=T.PANEL_ALT, fg=T.FG,
                              insertbackground=T.ACCENT, font=T.fonts(self)["body"],
                              highlightthickness=1, highlightbackground=T.BORDER)
        self.answer.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        self.answer.bind("<Control-Return>", self._send)
        self.answer.bind("<Escape>", lambda _e: self._cancel())

        bar = tk.Frame(self, bg=T.PANEL)
        bar.pack(fill="x", padx=14, pady=(0, 12))
        ttk.Button(bar, text="Skip", style="Ghost.TButton",
                   command=self._cancel).pack(side="right")
        ttk.Button(bar, text="Send answer", style="Accent.TButton",
                   command=self._send).pack(side="right", padx=(0, 8))
        tk.Label(bar, text="Ctrl+Enter sends · Esc skips", bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["tiny"]).pack(side="left")

        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _e: self._cancel())
        self.after(50, self.answer.focus_set)
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def _send(self, _event=None):
        text = self.answer.get("1.0", "end-1c").strip()
        self.result = text or None
        self.destroy()
        return "break"

    def _cancel(self) -> None:
        self.result = None
        self.destroy()

    @classmethod
    def ask(cls, parent: tk.Misc, question: str) -> str | None:
        dialog = cls(parent, question)
        parent.wait_window(dialog)
        return dialog.result
