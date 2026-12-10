"""Files & Images: upload attachments, vision analysis, and skill management.

Users can attach files and images so the AI can see them.  The page also
fetches the OpenCode vision skill from GitHub (Liu-Zhangzhu/opencode-vision-skill)
and runs its ``image-reader`` tool against attached images so a text-only model
gets a plain-language description of what the picture shows.
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .. import debug, paths, theme as T
from ..widgets import Badge, Card, MonoText, SearchBar, empty_state

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tiff"}
SKILL_REPO = "https://github.com/Liu-Zhangzhu/opencode-vision-skill.git"


def _is_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTS


class FilesView(tk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, bg=T.BG)
        self.app = app
        self._job: str | None = None

        self.columnconfigure(0, weight=2, uniform="files")
        self.columnconfigure(1, weight=1, uniform="files")
        self.rowconfigure(0, weight=1)

        # ---- left: attachments ------------------------------------- #
        left = Card(self, "Attachments", subtitle="files and images the AI can see")
        left.grid(row=0, column=0, sticky="nsew", padx=(26, 8), pady=(10, 8))

        bar = tk.Frame(left.body, bg=T.PANEL)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Button(bar, text="Add file…", style="TButton", command=self._add_file).pack(
            side="left"
        )
        ttk.Button(bar, text="Add image…", style="TButton", command=self._add_image).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(bar, text="Clear", style="Ghost.TButton", command=self._clear).pack(
            side="right"
        )

        self.attach_list = tk.Listbox(
            left.body,
            bg=T.PANEL_ALT,
            fg=T.FG,
            selectbackground=T.ACCENT_SOFT,
            selectforeground="#1b1b1b",
            font=T.fonts(self)["mono_small"],
            highlightthickness=0,
            bd=0,
            height=10,
        )
        self.attach_list.pack(fill="both", expand=True)
        self.attach_list.bind("<<ListboxSelect>>", lambda _e: self._show_attachment())

        self.attach_detail = MonoText(left.body, height=8, readonly=True, wrap="word")
        self.attach_detail.pack(fill="both", expand=True, pady=(10, 0))
        self.attach_detail.set_text("Select an attachment to preview it.")

        # ---- right: vision ----------------------------------------- #
        right = Card(self, "Vision (image understanding)", subtitle="describe what an image shows")
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 26), pady=(10, 8))

        self.vision_status = Badge(right.actions, "offline", kind="muted", bg=T.PANEL)
        self.vision_status.pack(side="right", padx=(0, 8))
        ttk.Button(
            right.actions,
            text="Get vision skill",
            style="Ghost.TButton",
            command=self._install_vision_skill,
        ).pack(side="right")

        tk.Label(
            right.body,
            text="Pick an attached image and run the vision reader to get a "
            "plain-language description of what it shows.",
            bg=T.PANEL,
            fg=T.MUTED,
            font=T.fonts(self)["small"],
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(0, 10))

        self.vision_tool_var = tk.StringVar(value="image-reader")
        tool = ttk.Combobox(
            right.body,
            textvariable=self.vision_tool_var,
            state="readonly",
            width=20,
            values=["image-reader", "pdf-reader", "ppt-reader", "screenshot"],
        )
        tool.pack(anchor="w", pady=(0, 8))

        btns = tk.Frame(right.body, bg=T.PANEL)
        btns.pack(fill="x", pady=(0, 8))
        ttk.Button(btns, text="Analyze selected", style="Accent.TButton",
                   command=self._run_vision).pack(side="left")
        ttk.Button(btns, text="Open skill folder", style="Ghost.TButton",
                   command=self._open_skill_folder).pack(side="left", padx=(8, 0))

        self.vision_out = MonoText(right.body, height=12, readonly=True, wrap="word")
        self.vision_out.pack(fill="both", expand=True)
        self.vision_out.set_text("Get the vision skill, attach an image, then press Analyze selected.")

        self._refresh_attachments()

    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        self._refresh_attachments()
        self._vision_ready()

    def _refresh_attachments(self) -> None:
        self.attach_list.delete(0, "end")
        for attachment in self.app.attachments:
            mark = "🖼 " if attachment["kind"] == "image" else "📄 "
            self.attach_list.insert("end", f"{mark}{attachment['name']}")
        if self.app.attachments:
            self.attach_list.selection_set(0)
            self._show_attachment()
        else:
            self.attach_detail.set_text("No attachments yet. Add a file or image.")

    def _show_attachment(self) -> None:
        selection = self.attach_list.curselection()
        if not selection:
            return
        index = int(selection[0])
        try:
            attachment = self.app.attachments[index]
        except IndexError:
            return
        path = Path(attachment["path"])
        lines = [
            f"Name: {attachment['name']}",
            f"Kind: {attachment['kind']}",
            f"Path: {path}",
            f"Size: {self._size(path)}",
            "",
        ]
        try:
            text = path.read_text(encoding="utf-8", errors="replace")[:4000]
            lines.append("CONTENT (first 4 KB):")
            lines.append(text)
        except (OSError, IsADirectoryError):
            lines.append("(binary file — content not shown as text)")
        self.attach_detail.set_text("\n".join(lines))

    @staticmethod
    def _size(path: Path) -> str:
        try:
            size = path.stat().st_size
        except OSError:
            return "?"
        for limit, suffix in (
            (1024**4, "TB"), (1024**3, "GB"), (1024**2, "MB"), (1024, "KB"),
        ):
            if size >= limit:
                return f"{size / limit:.1f} {suffix}"
        return f"{size} B"

    def _add_file(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Attach a file", initialdir=str(self.app.project_dir)
        )
        if chosen:
            self.app.add_attachment(chosen)
            self._refresh_attachments()

    def _add_image(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Attach an image",
            initialdir=str(self.app.project_dir),
            filetypes=[("Images", "*.png *.jpg *.jpeg *.gif *.bmp *.webp *.tiff"),
                       ("All files", "*.*")],
        )
        if chosen:
            self.app.add_attachment(chosen)
            self._refresh_attachments()

    def _clear(self) -> None:
        if not self.app.attachments:
            return
        if not messagebox.askyesno("Clear attachments", "Remove all attached files?"):
            return
        self.app.attachments.clear()
        self._refresh_attachments()
        self.attach_detail.set_text("Attachments cleared.")
        self.app.toast("Attachments cleared", "info")

    # ------------------------------------------------------------------ #
    # Vision skill
    # ------------------------------------------------------------------ #
    def _vision_ready(self) -> None:
        skill = paths.skills_dir() / "vision" / "SKILL.md"
        ready = skill.is_file()
        self.vision_status.set("ready" if ready else "offline",
                               "ok" if ready else "muted")

    def _install_vision_skill(self) -> None:
        if self._job:
            self.app.toast("Already downloading the vision skill…", "warn")
            return
        self.vision_status.set("working…", "muted")
        self.vision_out.set_text("Downloading vision skill from GitHub…")

        def work() -> str:
            dest = paths.skills_dir() / "vision"
            try:
                dest.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                return f"Could not create skills folder: {exc}"
            # Shallow clone so we only get the SKILL.md + tools we need.
            try:
                result = subprocess.run(
                    ["git", "clone", "--depth", "1", SKILL_REPO, str(dest)],
                    capture_output=True, text=True, timeout=120,
                )
            except FileNotFoundError:
                return ("git is not installed — install git, or manually copy the vision skill "
                        "from https://github.com/Liu-Zhangzhu/opencode-vision-skill "
                        "into ~/.config/opencode/skills/vision/")
            if result.returncode != 0:
                # Maybe it already exists; try a pull instead.
                pull = subprocess.run(
                    ["git", "-C", str(dest), "pull", "--ff-only"],
                    capture_output=True, text=True, timeout=60,
                )
                if pull.returncode != 0:
                    return f"git clone failed:\n{result.stderr.strip() or result.stdout.strip()}"
            return f"Vision skill installed at {dest}"

        def done(text: str) -> None:
            self._job = None
            self.vision_out.set_text(text)
            self._vision_ready()
            if text.startswith("Vision skill installed"):
                self.app.toast("Vision skill ready — attach an image and analyze", "ok")
            else:
                self.app.toast("Vision skill install failed", "error")

        self._job = "vision-install"
        self.app.run_async(work, done=done, busy="Installing vision skill…")

    def _open_skill_folder(self) -> None:
        self.app._open_dir(paths.skills_dir())

    # ------------------------------------------------------------------ #
    # Run the vision tool
    # ------------------------------------------------------------------ #
    def _run_vision(self) -> None:
        selection = self.attach_list.curselection()
        if not selection:
            self.app.toast("Select an attached image first", "warn")
            return
        index = int(selection[0])
        attachment = self.app.attachments[index]
        if attachment["kind"] != "image":
            self.app.toast("Vision works on image attachments", "warn")
            return

        skill = paths.skills_dir() / "vision" / "SKILL.md"
        if not skill.is_file():
            self.app.toast("Get the vision skill first", "warn")
            return

        # The skill's tools live next to the cloned repo.
        tool_dir = paths.skills_dir() / "vision"
        tool_name = self.vision_tool_var.get()
        tool_map = {
            "image-reader": "image-reader.py",
            "pdf-reader": "pdf-reader.py",
            "ppt-reader": "ppt-reader.py",
            "screenshot": "screenshot.py",
        }
        tool_script = tool_dir / tool_map.get(tool_name, "image-reader.py")
        if not tool_script.is_file():
            self.vision_out.set_text(
                f"Vision tool not found: {tool_script}\n"
                "Install the vision skill first."
            )
            return

        target = attachment["path"] if tool_name != "screenshot" else ""
        args = ["python", str(tool_script)]
        if target:
            args.append(target)

        self.vision_out.set_text(f"Running {tool_name} on {attachment['name']}…")

        def work() -> str:
            try:
                result = subprocess.run(
                    args, capture_output=True, text=True, timeout=300,
                    cwd=str(self.app.project_dir),
                )
            except FileNotFoundError:
                return "Python not found on PATH — install Python to run the vision tool."
            except subprocess.TimeoutExpired:
                return "Vision tool timed out (>5 minutes)."
            output = (result.stdout or "").strip()
            if result.returncode != 0:
                err = (result.stderr or "").strip()
                return f"Tool exited {result.returncode}:\n{err}\n\n{output}"
            return output or "(no output — the tool may still be downloading its model)"

        def done(text: str) -> None:
            self.vision_out.set_text(text)
            self.app.debug if False else None
            debug.record("cli", "vision", f"{tool_name} → {attachment['name']}")
            self.app.toast("Vision analysis complete", "ok")

        self.app.run_async(work, done=done, busy=f"Running {tool_name}…")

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
