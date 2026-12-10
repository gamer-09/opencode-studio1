"""Plan: the AI breaks a user request into ordered to-do steps.

The user types what they want done, clicks "Generate plan", and OpenCode breaks it
into ordered steps.  Steps are checked off as work progresses; when every step is
done the list clears itself so the next request starts clean — nothing is left
to guesswork.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .. import debug, theme as T
from ..widgets import Card, MonoText

PAD = 26


class PlanView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app
        self._steps: list[dict] = []
        self._job: str | None = None

        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        # ---- request input ---------------------------------------- #
        req = Card(self, "What should I work on?", subtitle="describe the request in plain language")
        req.grid(row=0, column=0, sticky="ew", padx=PAD, pady=(10, 8))
        req.columnconfigure(0, weight=1)

        self.request_var = tk.StringVar()
        entry = ttk.Entry(req.body, textvariable=self.request_var, width=60)
        entry.pack(fill="x", pady=(0, 8))
        entry.bind("<Return>", lambda _e: self._generate())

        btns = tk.Frame(req.body, bg=T.PANEL)
        btns.pack(fill="x")
        ttk.Button(btns, text="Generate plan", style="Accent.TButton",
                   command=self._generate).pack(side="left")
        ttk.Button(btns, text="Clear all", style="Ghost.TButton",
                   command=self._clear_all).pack(side="left", padx=(8, 0))

        self.progress_var = tk.StringVar(value="0 / 0 steps")
        self.progress = tk.Label(
            req.body, textvariable=self.progress_var, bg=T.PANEL, fg=T.MUTED,
            font=T.fonts(self)["small"], anchor="e",
        )
        self.progress.pack(anchor="e", pady=(6, 0))

        # ---- steps list ------------------------------------------- #
        list_card = Card(self, "Steps", subtitle="check each one off as it is done")
        list_card.grid(row=1, column=0, sticky="nsew", padx=PAD, pady=(8, 8))
        list_card.columnconfigure(0, weight=1)
        list_card.rowconfigure(0, weight=1)

        self.steps_frame = tk.Frame(list_card.body, bg=T.PANEL)
        self.steps_frame.pack(fill="both", expand=True)
        self.steps_frame.columnconfigure(0, weight=1)

        # ---- AI context ------------------------------------------- #
        ctx = Card(self, "What the AI sees", subtitle="plan sent with the request")
        ctx.grid(row=2, column=0, sticky="ew", padx=PAD, pady=(8, 10))
        ctx.columnconfigure(0, weight=1)

        self.plan_text = MonoText(ctx.body, height=5, readonly=True, wrap="word")
        self.plan_text.pack(fill="x")
        self.plan_text.set_text("No steps yet — enter a request and generate a plan.")

        self.refresh()

    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        self._steps = list(self.app._plan_steps)
        self._render()

    def _render(self) -> None:
        for child in self.steps_frame.winfo_children():
            child.destroy()
        done = sum(1 for step in self._steps if step.get("done"))
        total = len(self._steps)
        self.progress_var.set(f"{done} / {total} steps")
        if not self._steps:
            empty = tk.Label(
                self.steps_frame, text="No steps yet.",
                bg=T.PANEL, fg=T.DIM, font=T.fonts(self)["body"], anchor="w",
            )
            empty.pack(fill="x", pady=20)
            self._update_plan_text()
            return
        for index, step in enumerate(self._steps):
            self._step_row(index, step)
        self._update_plan_text()
        if done == total and total > 0:
            self.app.toast("All steps complete — plan cleared", "ok")
            self.after(1200, self._clear_all)

    def _step_row(self, index: int, step: dict) -> None:
        row = tk.Frame(self.steps_frame, bg=T.PANEL_ALT, highlightthickness=1,
                       highlightbackground=T.BORDER)
        row.pack(fill="x", pady=2, padx=2)
        row.columnconfigure(1, weight=1)

        var = tk.BooleanVar(value=step.get("done", False))
        check = tk.Checkbutton(
            row, variable=var, bg=T.PANEL_ALT,
            command=lambda i=index, v=var: self._toggle(i, v.get()),
        )
        check.grid(row=0, column=0, padx=(8, 6), pady=6, sticky="w")

        label = tk.Label(
            row, text=step["text"], bg=T.PANEL_ALT,
            fg=T.DIM if step.get("done") else T.FG,
            font=T.fonts(self)["body"], anchor="w",
        )
        label.grid(row=0, column=1, sticky="ew", pady=6)

        ttk.Button(row, text="✕", style="Link.TButton", width=3,
                   command=lambda i=index: self._remove(i)).grid(
            row=0, column=2, padx=(6, 8), pady=6, sticky="e")

    def _toggle(self, index: int, done: bool) -> None:
        self._steps[index]["done"] = done
        self.app._plan_steps[:] = self._steps
        self._render()
        debug.record("plan", "step", f"{'done' if done else 'open'}: {self._steps[index]['text']}")

    def _generate(self) -> None:
        request = self.request_var.get().strip()
        if not request:
            self.app.toast("Type what you want done first", "warn")
            return

        self._job = "gen"
        self.app.run_async(
            lambda: self._generate_work(request),
            done=self._gen_done,
            busy="Asking AI to generate a plan…",
        )

    def _generate_work(self, request: str) -> list[str]:
        rules = self.app.rules_text()
        prompt = (
            "Break the following request into ordered, actionable steps. "
            "Each step should be one line, start with a verb, and be something "
            "a developer can check off. Consider these project rules:\n\n"
            f"{rules}\n\n"
            f"REQUEST: {request}\n\n"
            "Return one step per line, no numbering, no bullets, no intro text."
        )
        result = self.app.ocli.run_prompt(prompt, timeout=180)
        if not result.ok:
            return []
        text = (result.stdout or result.stderr or "").strip()
        return [line.strip() for line in text.splitlines() if line.strip()][:10]

    def _gen_done(self, steps: list[str]) -> None:
        self._job = None
        self._steps = [{"text": s, "done": False} for s in steps]
        self.app._plan_steps[:] = self._steps
        self.request_var.set("")
        self._render()
        self.app.toast(f"Generated {len(steps)} steps", "ok")

    def _remove(self, index: int) -> None:
        self._steps.pop(index)
        self.app._plan_steps[:] = self._steps
        self._render()

    def _clear_all(self) -> None:
        self._steps.clear()
        self.app._plan_steps.clear()
        self._render()
        self.plan_text.set_text("No steps yet — enter a request and generate a plan.")

    def _update_plan_text(self) -> None:
        if not self._steps:
            self.plan_text.set_text("No steps yet — enter a request and generate a plan.")
            return
        lines = ["The AI should follow these steps in order:"]
        for index, step in enumerate(self._steps, start=1):
            mark = "[x]" if step.get("done") else "[ ]"
            lines.append(f"{index}. {mark} {step['text']}")
        if all(step.get("done") for step in self._steps):
            lines.append("")
            lines.append("All steps complete.")
        self.plan_text.set_text("\n".join(lines))

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self:
            pass
