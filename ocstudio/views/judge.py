"""Judge: the AI reviews its own output.

The judge sends recent AI output (command results, debug events) together with
the project rules back to OpenCode and asks it to return a verdict — Good / Not
good / Needs work — plus brief reasoning.  Nothing is judged by hand; the AI
model does the judging.
"""

from __future__ import annotations

import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk

from .. import debug, paths, theme as T
from ..widgets import Badge, Card, MonoText

PAD = 26


def build_judge_prompt(rules: str, output: str) -> str:
    """The prompt Chat and the Judge view both send to the model."""
    return (
        "You are a strict code reviewer. Judge the following AI output "
        "and return a short verdict (Good / Not good / Needs work) followed "
        "by brief reasoning. Consider these project rules:\n\n"
        f"{rules}\n\n"
        "--- AI OUTPUT TO JUDGE ---\n"
        f"{output[:3000]}\n"
        "--- END ---\n\n"
        "Reply with exactly two lines:\n"
        "VERDICT: <Good | Not good | Needs work>\n"
        "REASONS: <one sentence>"
    )


def parse_judgement(text: str) -> tuple[str, str]:
    """Pull ``VERDICT:`` / ``REASONS:`` out of a judge reply.

    Falls back to ``("—", text)`` when the model ignores the format, so Chat
    always has something to show.
    """
    verdict = "—"
    reasons = text
    for line in text.splitlines():
        stripped = line.strip()
        upper = stripped.upper()
        if upper.startswith("VERDICT:"):
            verdict = stripped[len("VERDICT:"):].strip()
        elif upper.startswith("REASONS:"):
            reasons = stripped[len("REASONS:"):].strip()
    return verdict, reasons


class JudgeView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app
        self._job: str | None = None

        self.columnconfigure(0, weight=2, uniform="judge")
        self.columnconfigure(1, weight=1, uniform="judge")
        self.rowconfigure(0, weight=1)

        # ---- left: pick AI output to judge ------------------------- #
        left = Card(self, "AI output to judge", subtitle="recent commands & debug events")
        left.grid(row=0, column=0, sticky="nsew", padx=(PAD, 8), pady=(10, 8))

        bar = tk.Frame(left.body, bg=T.PANEL)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Button(bar, text="Refresh", style="Ghost.TButton",
                   command=self._load_events).pack(side="right")

        self.event_tree, _ = self._make_event_tree(left.body)
        self.event_tree.bind("<<TreeviewSelect>>", lambda _e: self._fill_selected())

        self.output = MonoText(left.body, height=10, wrap="word")
        self.output.pack(fill="both", expand=True, pady=(10, 0))
        self.output.set_text("Select a debug event above, or paste AI output to judge.")

        # ---- right: AI verdict ------------------------------------- #
        right = Card(self, "AI verdict", subtitle="the AI judges its own output")
        right.grid(row=0, column=1, sticky="nsew", padx=(8, PAD), pady=(10, 8))

        ttk.Button(right.actions, text="Ask AI to judge", style="Accent.TButton",
                   command=self._ask_ai_judge).pack(side="right")

        tk.Label(right.body, text="Verdict", bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["small"], anchor="w").pack(anchor="w", pady=(0, 4))
        self.verdict_var = tk.StringVar(value="—")
        self.verdict_label = tk.Label(
            right.body, textvariable=self.verdict_var, bg=T.PANEL, fg=T.FG,
            font=T.fonts(self)["h2"], anchor="w",
        )
        self.verdict_label.pack(fill="x", pady=(0, 10))

        tk.Label(right.body, text="Reasoning", bg=T.PANEL, fg=T.DIM,
                 font=T.fonts(self)["small"], anchor="w").pack(anchor="w", pady=(0, 4))
        self.reasoning = MonoText(right.body, height=8, wrap="word", readonly=True)
        self.reasoning.pack(fill="both", expand=True, pady=(0, 10))
        self.reasoning.set_text("Click 'Ask AI to judge' to have OpenCode review the selected output.")

        # ---- bottom: history -------------------------------------- #
        hist = Card(self, "Judgement history", subtitle="what the AI has accepted / rejected")
        hist.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=PAD, pady=(8, 10))
        hist.rowconfigure(0, weight=1)
        hist.columnconfigure(0, weight=1)

        self.history_tree, _ = self._make_hist_tree(hist.body)

        self._events: list[dict] = []
        self.refresh()

    # ------------------------------------------------------------------ #
    def _make_event_tree(self, parent) -> tuple[ttk.Treeview, ttk.Scrollbar]:
        from ..widgets import make_tree
        return make_tree(
            parent,
            [("when", "WHEN", 110, "w"), ("source", "SOURCE", 80, "w"),
             ("message", "EVENT", 360, "w")],
            height=7,
        )

    def _make_hist_tree(self, parent) -> tuple[ttk.Treeview, ttk.Scrollbar]:
        from ..widgets import make_tree
        return make_tree(
            parent,
            [("when", "WHEN", 110, "w"), ("verdict", "VERDICT", 90, "w"),
             ("reasons", "REASONS", 520, "w")],
            height=5,
        )

    def refresh(self) -> None:
        self._load_events()
        self._load_history()

    def _load_events(self) -> None:
        tree = self.event_tree
        tree.delete(*tree.get_children())
        self._events = []
        entries = debug.entries()[-200:]
        for entry in entries:
            if entry.level in ("DEBUG", "TRACE"):
                continue
            self._events.append(entry)
            tree.insert("", "end",
                        values=(entry.clock, entry.source.upper(), entry.message[:120]),
                        tags=("error" if entry.level == "ERROR" else "",))

    def _fill_selected(self) -> None:
        selection = self.event_tree.selection()
        if not selection:
            return
        index = int(selection[0])
        try:
            entry = self._events[index]
        except IndexError:
            return
        detail = entry.detail or entry.message
        self.output.set_text(
            f"[{entry.clock}] {entry.source.upper()} — {entry.message}\n\n{detail}"
        )

    def _ask_ai_judge(self) -> None:
        output = self.output.get_text().strip()
        if not output or output.startswith("Select a debug event"):
            self.app.toast("Select a debug event or paste output to judge", "warn")
            return

        self.verdict_var.set("Judging…")
        self.reasoning.set_text("Asking OpenCode to review the output…")

        def work() -> str:
            prompt = build_judge_prompt(self.app.rules_text(), output)
            result = self.app.ocli.run_prompt(prompt, timeout=180)
            if not result.ok:
                return f"AI judge failed: {result.message or result.text}"
            return (result.stdout or result.stderr or "").strip()

        def done(text: str) -> None:
            self._job = None
            verdict, reasons = parse_judgement(text)
            self.verdict_var.set(verdict)
            self.reasoning.set_text(reasons)
            self.app._last_verdict = verdict
            self.app._last_reasoning = reasons
            self._record_history(verdict, reasons, output[:200])
            self._load_history()
            kind = "ok" if verdict == "Good" else "warn" if verdict == "Needs work" else "error"
            self.app.toast(f"AI verdict: {verdict}", kind)

        self._job = "judge"
        self.app.run_async(work, done=done, busy="Asking AI to judge…")

    def _record_history(self, verdict: str, reasons: str, output_excerpt: str) -> None:
        path = paths.app_data_dir() / "judgements.md"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            when = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(
                    f"## {when}\n"
                    f"- verdict: {verdict}\n"
                    f"- reasons: {reasons}\n"
                    f"- output: {output_excerpt.replace(chr(10), ' | ')}…\n\n"
                )
        except OSError:  # pragma: no cover - best effort
            pass

    def _load_history(self) -> None:
        tree = self.history_tree
        tree.delete(*tree.get_children())
        path = paths.app_data_dir() / "judgements.md"
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        entries = []
        current = None
        for line in text.splitlines():
            if line.startswith("## "):
                if current:
                    entries.append(current)
                current = {"when": line[3:].strip(), "verdict": "", "reasons": ""}
            elif line.startswith("- verdict:") and current is not None:
                current["verdict"] = line[len("- verdict:"):].strip()
            elif line.startswith("- reasons:") and current is not None:
                current["reasons"] = line[len("- reasons:"):].strip()
        if current:
            entries.append(current)
        for entry in entries[-30:]:
            kind = "ok" if entry["verdict"] == "Good" else "error" if entry["verdict"] == "bad" else "warn"
            tree.insert("", "end",
                        values=(entry["when"], entry["verdict"], entry["reasons"][:120]),
                        tags=(kind,))

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self:
            self._cancel()

    def _cancel(self) -> None:
        if self._job:
            try:
                self.after_cancel(self._job)
            except (tk.TclError, ValueError):
                pass
            self._job = None
