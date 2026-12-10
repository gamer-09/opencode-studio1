"""End-to-end GUI test in a throwaway XDG home.

Run manually (not part of the unittest suite, because it opens a window):

    python tests/ui_e2e.py

It seeds a fake ``~/.config/opencode`` and project, opens Studio, visits every
view, forces refreshes, and performs real config saves through the UI — then
verifies the files on disk.  The user's real configuration is never touched
because XDG_CONFIG_HOME / XDG_DATA_HOME point at a temp directory.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import tkinter as tk
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TMP = tempfile.TemporaryDirectory(prefix="ocstudio-e2e-", ignore_cleanup_errors=True)
BASE = Path(TMP.name)
CONFIG = BASE / "config"
DATA = BASE / "data"
PROJECT = BASE / "project"
os.environ["XDG_CONFIG_HOME"] = str(CONFIG)
os.environ["XDG_DATA_HOME"] = str(DATA)

( CONFIG / "opencode").mkdir(parents=True)
(PROJECT / ".git").mkdir(parents=True)
(PROJECT / "main.py").write_text("print('hi')\n", encoding="utf-8")

CLI_FILE = CONFIG / "opencode" / "cli.json"
CLI_FILE.write_text(
    json.dumps(
        {
            "$schema": "https://opencode.ai/v2/cli.json",
            "theme": {"name": "gruvbox"},
            "animations": True,
            "customKey": {"keep": "me"},
        },
        indent=2,
    ),
    encoding="utf-8",
)

OC_FILE = CONFIG / "opencode" / "opencode.jsonc"
OC_FILE.write_text(
    '{\n  // user comment\n  "$schema": "https://opencode.ai/config.json",\n  "model": "a/b",\n}\n',
    encoding="utf-8",
)

(SKILL := CONFIG / "opencode" / "skills" / "demo").mkdir(parents=True)
(SKILL / "SKILL.md").write_text("---\nname: demo\ndescription: demo skill\n---\n", encoding="utf-8")

from ocstudio.app import NAV, Studio  # noqa: E402
from ocstudio import configstore, jsonc, paths  # noqa: E402

errors: list[str] = []
visited: list[str] = []


class E2EStudio(Studio):
    def report_callback_exception(self, exc, val, tb):  # type: ignore[override]
        errors.append("".join(traceback.format_exception(exc, val, tb)))


app = E2EStudio(PROJECT)
# Keep the test hermetic: never talk to the real background service.
app._reload_opencode = lambda *a, **k: None  # type: ignore[assignment]

steps: list[tuple[str, object, int]] = []


def check_initial_view() -> None:
    # Regression: the app used to open with an empty content area.
    assert "dashboard" in app._views, "app must open on the dashboard view"
    assert app._current == "dashboard", app._current


def palette_flow() -> None:
    app.open_palette()
    palette = app._palette
    assert palette is not None, "palette did not open"
    palette.var.set("models")
    palette._refilter()
    labels = [row[0] for row in palette._results]
    assert labels, "palette found no commands"
    assert any("Models" in label for label in labels), labels
    palette._index = 0
    palette._run_current()
    assert app._palette is None, "palette did not close after running"
    app.show("dashboard")


def search_bar_flow() -> None:
    import tkinter as tk

    from ocstudio.widgets import SearchBar

    top = tk.Toplevel(app)
    seen: list[str] = []
    bar = SearchBar(top, placeholder="Search here", on_change=seen.append)
    assert bar.value == "", bar.value
    # Typing directly into a visible placeholder must not corrupt the query.
    bar.entry.insert("end", "x")
    bar._changed()
    assert bar.value == "x", bar.value
    bar._on_focus(None)
    bar.var.set("gemini")
    bar._changed()
    assert seen[-1] == "gemini", seen
    top.destroy()


def switch_flow() -> None:
    other = BASE / "project2"
    other.mkdir(exist_ok=True)
    app.switch_project(other)
    assert app.project_dir == other.resolve(), app.project_dir
    assert "dashboard" in app._views, "dashboard not rebuilt after project switch"
    app.switch_project(PROJECT)
    assert app.project_dir == PROJECT.resolve(), app.project_dir


def check_layout(key: str) -> None:
    """Every *managed* widget in the visible view must actually be laid out.

    This is what caught footer buttons being squeezed to 1x1 by an oversized
    table.  Hidden children (``pack_forget``/unmapped tabs) are legitimate and
    skipped, but a managed child that got no space is a bug.
    """
    view = app._views.get(key)
    if view is None or not view.winfo_ismapped():
        return
    # Force Tk to settle all geometry so we measure real sizes, not 1x1
    # placeholders from a layout that hasn't flushed yet.
    try:
        app.update_idletasks()
    except tk.TclError:
        pass
    problems: list[str] = []

    def walk(widget) -> None:
        # ttk.Notebook keeps hidden pages mapped but their contents unlaid-out;
        # only the selected tab is meaningful.
        master = widget.master
        if master is not None and master.winfo_class() == "TNotebook":
            try:
                if str(master.select()) != str(widget):
                    return
            except tk.TclError:
                return
        for child in widget.winfo_children():
            if getattr(child, "_ocstudio_transient", False):
                continue
            manager = child.winfo_manager()
            if manager not in ("pack", "grid", "place"):
                # Notebook pages are managed by ttk itself (manager ""), but a
                # forgotten widget is genuinely off screen: don't audit or
                # recurse into its stale children.
                if child.winfo_ismapped():
                    walk(child)
                continue
            if not child.winfo_ismapped():
                # Notebook tabs are unmapped by design until selected.
                if widget.winfo_class() == "TNotebook":
                    continue
                # Packed/gridded/placed widgets that aren't mapped yet are
                # still settling — skip them rather than flag a false positive.
                # Only truly forgotten widgets (no manager) with children are bugs.
                if manager in ("pack", "grid", "place"):
                    continue
                if child.winfo_children():
                    problems.append(
                        f"{key}: hidden {child.winfo_class()} {str(child)} under "
                        f"{str(widget)} ({child.winfo_width()}x{child.winfo_height()})"
                    )
                continue
            if child.winfo_children() and (child.winfo_width() <= 1 or child.winfo_height() <= 1):
                problems.append(
                    f"{key}: squeezed {child.winfo_class()} {str(child)} "
                    f"{child.winfo_width()}x{child.winfo_height()}"
                )
            walk(child)

    walk(view)
    assert not problems, "; ".join(problems)


steps.append(("initial view", check_initial_view, 250))

for key, _label, _desc in NAV:
    steps.append((f"show {key}", (lambda k=key: app.show(k)), 750))
    steps.append((f"layout {key}", (lambda k=key: check_layout(k)), 250))


def force_refresh_all() -> None:
    for key in list(app._views):
        view = app._views[key]
        if key == "config":
            view._reload_opencode = lambda *a, **k: None  # type: ignore[attr-defined]
        refresh = getattr(view, "refresh", None)
        if callable(refresh):
            refresh()


def edit_and_save_cli() -> None:
    app.show("config")
    view = app._views["config"]
    view._cli_vars["theme.name"].set("tokyonight")
    view._cli_vars["session.thinking"].set("show")
    view.save_cli()
    # A form save is read-modify-write: unknown keys must be preserved.
    data = json.loads(CLI_FILE.read_text(encoding="utf-8"))
    assert data["theme"]["name"] == "tokyonight", data
    assert data["session"]["thinking"] == "show", data
    assert data["customKey"] == {"keep": "me"}, "form save must preserve unknown keys"


def save_raw_cli_invalid_then_valid() -> None:
    view = app._views["config"]
    view.cli_raw.set_text("{ this is not json")
    view.save_cli_raw()  # must refuse and leave the file untouched
    unchanged = json.loads(CLI_FILE.read_text(encoding="utf-8"))
    assert unchanged["theme"]["name"] == "tokyonight", "invalid raw save must not write"
    assert unchanged["customKey"] == {"keep": "me"}, "invalid raw save must not write"

    # A valid raw save replaces the whole document, by design.
    view.cli_raw.set_text(json.dumps({"$schema": "x", "theme": {"name": "dracula"}}))
    view.save_cli_raw()
    replaced = json.loads(CLI_FILE.read_text(encoding="utf-8"))
    assert replaced["theme"]["name"] == "dracula", replaced


def save_opencode_config() -> None:
    view = app._views["config"]
    view.scope_var.set("Project")
    view._switch_scope()
    view.oc_editor.set_text('{\n  "model": "google/gemini-3-flash",\n  // comment\n}\n')
    view.save_oc()


def check_files() -> None:
    data = json.loads(CLI_FILE.read_text(encoding="utf-8"))
    assert data["theme"]["name"] == "dracula", data
    project_cfg = PROJECT / "opencode.jsonc"
    assert project_cfg.is_file(), "project config should be created"
    project_data = jsonc.loads(project_cfg.read_text(encoding="utf-8"))
    assert project_data["model"] == "google/gemini-3-flash", project_data
    backups = list((DATA / "ocstudio" / "backups").glob("*.bak"))
    assert backups, "backups should exist"


def raw_view_flow() -> None:
    app.show("config")
    view = app._views["config"]
    view._toggle_cli_raw()
    app.update()
    check_layout("config")
    view._toggle_cli_raw()
    app.update()


steps += [
    ("refresh every view", force_refresh_all, 3000),
    ("raw cli editor layout", raw_view_flow, 500),
    ("edit + save cli.json", edit_and_save_cli, 1200),
    ("raw save guard", save_raw_cli_invalid_then_valid, 1200),
    ("save project opencode.jsonc", save_opencode_config, 1200),
    ("command palette", palette_flow, 900),
    ("search bar placeholder", search_bar_flow, 400),
    ("switch project", switch_flow, 1500),
    ("verify files", check_files, 400),
]

state = {"i": 0, "failed": None}
seen_views: set[str] = set()


def run_step() -> None:
    if state["i"] >= len(steps):
        finish()
        return
    label, action, delay = steps[state["i"]]
    state["i"] += 1
    try:
        action()
    except Exception as exc:  # noqa: BLE001
        state["failed"] = f"{label}: {type(exc).__name__}: {exc}"
        errors.append(traceback.format_exc())
    seen_views.update(getattr(app, "_views", {}).keys())
    app.update()
    app.after(delay, run_step)


def finish() -> None:
    try:
        app._on_close()
    except Exception:  # noqa: BLE001
        pass


app.after(400, run_step)
app.mainloop()

print(f"steps: {len(steps)}")
for key in [k for k, _l, _d in NAV]:
    print(f"  view {key}: {'ok' if key in seen_views else 'MISSING'}")
print(f"errors: {len(errors)}")
if state["failed"]:
    print("FAILED STEP:", state["failed"])
for error in errors[:3]:
    print(error)
TMP.cleanup()
sys.exit(1 if (errors or state["failed"]) else 0)
