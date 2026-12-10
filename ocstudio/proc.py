"""Safe subprocess helpers.

Everything goes through an argument **list** with ``shell=False`` so that values
typed by the user (model names, MCP URLs, prompts) can never be interpreted by a
shell.  On Windows, ``opencode`` is normally a ``.cmd`` shim, which
``CreateProcess`` cannot execute directly, so those are routed through
``cmd.exe /d /c`` explicitly.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field

from . import debug
from .parsers import strip_ansi

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
CREATE_NEW_CONSOLE = 0x00000010 if os.name == "nt" else 0
_SCRIPT_EXTS = (".cmd", ".bat")


@dataclass(frozen=True)
class Result:
    """Outcome of a one-shot command."""

    argv: tuple[str, ...] = ()
    code: int = 0
    stdout: str = ""
    stderr: str = ""
    error: str | None = None
    duration: float = 0.0
    _extra: dict = field(default_factory=dict, repr=False)

    @property
    def ok(self) -> bool:
        return self.error is None and self.code == 0

    @property
    def text(self) -> str:
        """Combined output, preferring stdout but keeping stderr visible."""
        parts = [strip_ansi(self.stdout).strip()]
        if strip_ansi(self.stderr).strip():
            parts.append(strip_ansi(self.stderr).strip())
        return "\n".join(p for p in parts if p)

    @property
    def message(self) -> str:
        if self.error:
            return self.error
        if self.ok:
            return strip_ansi(self.stdout).strip()
        detail = strip_ansi(self.stderr).strip() or strip_ansi(self.stdout).strip()
        return detail or f"exited with code {self.code}"


def which(program: str) -> str | None:
    return shutil.which(program)


def is_available(program: str) -> bool:
    return which(program) is not None


def build_argv(program: str, args: list[str] | tuple[str, ...]) -> list[str] | None:
    """Resolve *program* into a runnable argv list, or ``None`` if missing."""
    path = which(program) or (program if os.path.isfile(program) else None)
    if not path:
        return None
    argv = [path, *args]
    if os.name == "nt" and path.lower().endswith(_SCRIPT_EXTS):
        comspec = os.environ.get("COMSPEC") or "cmd.exe"
        argv = [comspec, "/d", "/c", *argv]
    return argv


def run(
    program: str,
    args: list[str] | tuple[str, ...] = (),
    *,
    cwd: str | os.PathLike | None = None,
    timeout: float = 60.0,
    env: dict[str, str] | None = None,
    stdin_text: str | None = None,
) -> Result:
    """Run a command and capture its output.  Never raises.

    ``stdin_text`` (when given) is piped to the child's stdin.  This is the
    safe way to hand a prompt to ``opencode run`` on Windows: the CLI's
    ``.cmd`` shim is launched through ``cmd.exe``, which splits a multi-line
    argument at the first newline.
    """
    import time

    started = time.perf_counter()
    display = " ".join([program, *(str(a) for a in args)])

    argv = build_argv(program, args)
    if argv is None:
        result = Result(
            argv=(program, *args),
            code=127,
            error=f"'{program}' was not found on PATH",
            duration=time.perf_counter() - started,
        )
        _log_run(display, cwd, result)
        return result

    run_env = None
    if env:
        run_env = {**os.environ, **env}

    try:
        run_kwargs = {
            "cwd": str(cwd) if cwd else None,
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": timeout,
            "creationflags": CREATE_NO_WINDOW,
            "env": run_env,
        }
        if stdin_text is None:
            run_kwargs["stdin"] = subprocess.DEVNULL
        else:
            run_kwargs["input"] = stdin_text
        completed = subprocess.run(argv, **run_kwargs)
    except subprocess.TimeoutExpired:
        result = Result(
            argv=tuple(argv),
            code=-1,
            error=f"Timed out after {timeout:g}s",
            duration=time.perf_counter() - started,
        )
        _log_run(display, cwd, result)
        return result
    except OSError as exc:
        result = Result(
            argv=tuple(argv),
            code=-1,
            error=str(exc),
            duration=time.perf_counter() - started,
        )
        _log_run(display, cwd, result)
        return result

    result = Result(
        argv=tuple(argv),
        code=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
        duration=time.perf_counter() - started,
    )
    _log_run(display, cwd, result)
    return result


def _log_run(display: str, cwd: str | os.PathLike | None, result: Result) -> None:
    """Mirror a completed command into the debug buffer."""
    try:
        stdout = strip_ansi(result.stdout).strip()
        stderr = strip_ansi(result.stderr).strip()
        lines = [f"$ {display}"]
        if cwd:
            lines.append(f"cwd: {cwd}")
        if result.error:
            lines.append(f"error: {result.error}")
        else:
            lines.append(f"exit: {result.code}")
        lines.append(f"took: {result.duration * 1000:.0f} ms")
        if stdout:
            lines.append("stdout:\n" + _indent(stdout))
        if stderr:
            lines.append("stderr:\n" + _indent(stderr))
        detail = "\n".join(lines)
        level = "ERROR" if result.error and result.code not in (127,) else "WARN" if not result.ok else "INFO"
    except Exception:  # noqa: BLE001 - debug output must never break a call
        return
    debug.record(level, "cli", display, detail=detail, duration=result.duration)


def _indent(text: str) -> str:
    return "\n".join("  " + line for line in text.splitlines())


def kill_tree(process: subprocess.Popen | None) -> None:
    """Terminate *process* **and any children it spawned**.

    On Windows the real ``opencode`` binary runs underneath the ``.cmd`` shim
    (and sometimes a launcher), so ``terminate()`` on the direct child leaves
    the actual run alive.  That orphan keeps its session busy, which makes the
    next prompt look like it has frozen.  ``taskkill /T`` walks the whole tree.
    """
    if process is None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                creationflags=CREATE_NO_WINDOW,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
    except OSError:
        pass


def spawn_detached(
    argv: list[str],
    *,
    cwd: str | os.PathLike | None = None,
    console: bool = True,
) -> subprocess.Popen | None:
    """Start a long-running program (e.g. the TUI) in its own console.

    Returns the process, or ``None`` when the executable cannot be started.
    Never raises: callers report the failure through the UI.
    """
    if not argv:
        return None
    try:
        if os.name == "nt":
            process = subprocess.Popen(
                argv,
                cwd=str(cwd) if cwd else None,
                creationflags=CREATE_NEW_CONSOLE if console else CREATE_NO_WINDOW,
                close_fds=True,
            )
        else:  # pragma: no cover - non-Windows fallback
            process = subprocess.Popen(
                argv,
                cwd=str(cwd) if cwd else None,
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    except OSError:
        return None
    try:
        debug.record(
            "INFO",
            "spawn",
            " ".join(str(part) for part in argv),
            detail=f"cwd: {cwd or '.'}\npid: {process.pid}",
        )
    except Exception:  # noqa: BLE001
        pass
    return process
