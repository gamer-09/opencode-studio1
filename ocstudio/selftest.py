"""Self-check: ``python -m ocstudio.selftest``.

Verifies the pure logic, then probes the live OpenCode installation, then
optionally opens the window for a few seconds (``--ui``) to prove it renders.
Exit code is non-zero if anything fails.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class Report:
    def __init__(self) -> None:
        self.failures = 0
        self.checks = 0

    def check(self, name: str, fn) -> None:
        self.checks += 1
        try:
            ok, detail = fn()
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] {name}" + (f" — {detail}" if detail else ""))
        if not ok:
            self.failures += 1

    def section(self, title: str) -> None:
        print(f"\n{title}")


def run_unit_tests() -> tuple[bool, str]:
    import os
    import unittest

    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=str(ROOT / "tests"), pattern="test_*.py", top_level_dir=str(ROOT))
    with open(os.devnull, "w", encoding="utf-8") as stream:
        result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
    total = result.testsRun
    bad = len(result.failures) + len(result.errors)
    return bad == 0, f"{total - bad}/{total} tests passed"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OpenCode Studio self-check")
    parser.add_argument("--ui", action="store_true", help="open the window briefly")
    parser.add_argument("--project", default=None, help="project directory to probe")
    args = parser.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):  # pragma: no cover
        pass

    print("OpenCode Studio — self-check")
    report = Report()

    report.section("Logic")
    report.check("unit test suite", run_unit_tests)

    from . import configstore, jsonc, parsers, paths, proc

    report.check("JSONC comments + trailing commas", lambda: (
        jsonc.loads('{\n // note\n "a": [1,2,],\n}') == {"a": [1, 2]},
        "parsed",
    ))
    report.check("JSONC error reports real line", lambda: (
        (lambda: _line_of(jsonc, '{\n  "a": @bad\n}'))() == 2,
        "line 2",
    ))
    report.check("models parser", lambda: (
        parsers.parse_models("a/b\nc/d\n") == ["a/b", "c/d"], "2 models"
    ))
    report.check("stats flattening", lambda: (
        parsers.flatten_stats({"sessions": 2, "tools": {"totals": {"calls": 4, "succeeded": 3}}}).get("tool_calls") == 4,
        "counted",
    ))
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "cfg.jsonc"
        target.write_text('{"keep": 1}', encoding="utf-8")

        def write():
            configstore.update_json_file(target, lambda d: d.update({"model": "x/y"}))
            return jsonc.loads(target.read_text(encoding="utf-8")) == {"keep": 1, "model": "x/y"}

        report.check("atomic config write preserves keys", lambda: (write(), "ok"))

    report.section("Environment")
    report.check("python", lambda: (sys.version_info >= (3, 9), sys.version.split()[0]))
    report.check("tkinter available", lambda: (_have_tk(), "import ok"))
    report.check("opencode on PATH", lambda: (proc.is_available("opencode"), proc.which("opencode") or "not found"))
    report.check("global config dir", lambda: (paths.global_config_dir().is_dir(), str(paths.global_config_dir())))
    report.check("cli.json present", lambda: (paths.cli_config_file().is_file(), str(paths.cli_config_file())))
    report.check("log file present", lambda: (paths.log_file().is_file(), str(paths.log_file())))

    from .ocli import OCli

    project = Path(args.project).resolve() if args.project else Path.cwd()
    cli = OCli(project)
    if cli.available():
        report.section("Live OpenCode")
        version = cli.version()
        report.check("opencode --version", lambda: (bool(version), version))
        report.check("service status", lambda: (True, cli.service_url() or "not running"))
        report.check("debug config parses", lambda: (True, f"{len(cli.debug_config())} documents"))
        report.check("debug agents parses", lambda: (True, f"{len(cli.debug_agents())} agents"))

    if args.ui:
        report.section("User interface")
        report.check("window renders all views", lambda: _smoke_ui(project))

    print()
    if report.failures:
        print(f"{report.failures} of {report.checks} checks failed")
        return 1
    print(f"All {report.checks} checks passed")
    return 0


def _line_of(jsonc, text: str) -> int:
    try:
        jsonc.loads(text)
    except jsonc.JsoncError as exc:
        return exc.line
    return 0


def _have_tk() -> bool:
    import tkinter  # noqa: F401

    return True


def _smoke_ui(project: Path) -> tuple[bool, str]:
    from .app import NAV, Studio

    errors: list[str] = []

    class SmokeStudio(Studio):
        def report_callback_exception(self, exc, val, tb):  # type: ignore[override]
            errors.append("".join(traceback.format_exception(exc, val, tb)))

    app = SmokeStudio(project)
    visited: list[str] = []
    index = 0

    def step() -> None:
        nonlocal index
        if index < len(NAV):
            key = NAV[index][0]
            visited.append(key)
            app.show(key)
            app.update()
            index += 1
            app.after(450, step)
        else:
            app.after(1200, finish)

    def finish() -> None:
        app._on_close()

    app.after(300, step)
    app.mainloop()
    detail = f"visited {len(visited)} views"
    if errors:
        return False, f"{len(errors)} callback error(s): {errors[0].splitlines()[-1][:120]}"
    return True, detail


if __name__ == "__main__":
    raise SystemExit(main())
