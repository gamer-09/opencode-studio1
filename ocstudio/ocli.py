"""Typed wrappers around the ``opencode`` CLI.

Every call is defensive: a missing binary, a timeout, or unexpected output
returns an empty/neutral value instead of raising, because a control panel must
still render when OpenCode is broken or absent.
"""

from __future__ import annotations

import json
import queue
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import debug, parsers, proc

EXE = "opencode"


def normalize_version(text: str) -> str:
    """``opencode v2.4.6`` → ``2.4.6`` so the UI can format one consistent way."""
    text = (text or "").strip()
    if text.lower().startswith("opencode"):
        text = text[len("opencode"):].strip()
    if text[:1].lower() == "v":
        text = text[1:]
    return text


@dataclass
class Snapshot:
    """A cached value with the wall-clock time it was produced."""

    value: Any
    at: float = field(default_factory=time.time)

    def fresh(self, ttl: float) -> bool:
        return (time.time() - self.at) < ttl


class StreamHandle:
    """Live handle to a ``opencode run`` process for in-app streaming.

    Two reader threads drain stdout/stderr into a queue as lines arrive, so
    the UI can poll with ``after`` and render output token-by-token.
    """

    def __init__(self, process: subprocess.Popen | None, *, timeout: float = 600.0, error: str | None = None) -> None:
        self._process = process
        self._queue: queue.Queue[str] = queue.Queue()
        self._started = time.perf_counter()
        self._timeout = timeout
        self.error = error
        if process is not None:
            for stream in (process.stdout, process.stderr):
                if stream is not None:
                    threading.Thread(target=self._reader, args=(stream,), daemon=True).start()

    def _reader(self, stream) -> None:
        try:
            for line in stream:
                self._queue.put(line.rstrip("\r\n"))
        except Exception:  # noqa: BLE001 - thread must never raise into the UI
            pass
        finally:
            if getattr(stream, "close", None):
                try:
                    stream.close()
                except Exception:  # noqa: BLE001
                    pass

    def poll_lines(self) -> list[str]:
        """Return every line currently queued (never blocks)."""
        lines: list[str] = []
        while True:
            try:
                lines.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return lines

    @property
    def done(self) -> bool:
        """Whether the child has exited and both readers are drained."""
        if self._process is None:
            return True
        return self._process.poll() is not None and self._queue.empty()

    @property
    def returncode(self) -> int | None:
        if self._process is None:
            return -1 if self.error else None
        return self._process.poll()

    def timed_out(self) -> bool:
        return (time.perf_counter() - self._started) > self._timeout

    def stop(self) -> None:
        """Terminate the child and its whole process tree when needed.

        On Windows the ``.cmd`` shim launches the real binary as a child, so
        terminating only the direct process would leave a run alive.
        """
        if self._process is None:
            return
        try:
            proc.kill_tree(self._process)
        except Exception:  # noqa: BLE001 - stopping must never raise into the UI
            pass


class OCli:
    """Thin, cached façade over the OpenCode CLI for one project directory."""

    def __init__(self, project_dir: Path | None = None) -> None:
        self.project_dir = Path(project_dir) if project_dir else None
        self._cache: dict[str, Snapshot] = {}

    # -- internals ---------------------------------------------------------- #
    def _cached(self, key: str, ttl: float, factory: Callable[[], Any]) -> Any:
        hit = self._cache.get(key)
        if hit and hit.fresh(ttl):
            return hit.value
        value = factory()
        self._cache[key] = Snapshot(value)
        return value

    def clear_cache(self) -> None:
        self._cache.clear()

    def _run(
        self,
        *args: str,
        timeout: float = 60.0,
        cwd: Path | None = None,
        stdin_text: str | None = None,
    ) -> proc.Result:
        argv = list(args)
        if debug.opencode_flags_enabled():
            # Global flags must precede the subcommand.  ``--print-logs`` sends
            # the CLI's own log stream to stderr, which the Debug screen shows.
            argv = ["--log-level", "debug", "--print-logs", *argv]
        return proc.run(
            EXE,
            argv,
            cwd=str(cwd or self.project_dir) if (cwd or self.project_dir) else None,
            timeout=timeout,
            stdin_text=stdin_text,
        )

    def _json(self, *args: str, timeout: float = 60.0) -> Any:
        result = self._run(*args, timeout=timeout)
        if not result.ok:
            return None
        text = (result.stdout or "").strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            # Some commands prefix a log line; retry from the first bracket.
            for opener in ("[", "{"):
                idx = text.find(opener)
                if idx > 0:
                    try:
                        return json.loads(text[idx:])
                    except json.JSONDecodeError:
                        continue
            return None

    # -- availability ------------------------------------------------------- #
    def available(self) -> bool:
        return proc.is_available(EXE)

    def version(self) -> str:
        def load() -> str:
            if not self.available():
                return ""
            result = self._run("--version", timeout=20)
            if not result.ok:
                return ""
            return normalize_version(result.stdout)

        return self._cached("version", 300, load)

    # -- service ------------------------------------------------------------ #
    def service_url(self) -> str | None:
        def load() -> str | None:
            result = self._run("service", "status", timeout=20)
            if not result.ok and not result.stdout.strip():
                return None
            return parsers.parse_service_url(result.stdout) or parsers.parse_service_url(
                result.stderr
            )

        return self._cached("service", 10, load)

    def service_running(self) -> bool:
        return bool(self.service_url())

    def restart_service(self) -> proc.Result:
        result = self._run("service", "restart", timeout=90)
        self.clear_cache()
        return result

    def reload(self) -> proc.Result:
        result = self._run("reload", timeout=45)
        self.clear_cache()
        return result

    # -- catalogues --------------------------------------------------------- #
    def models(self) -> list[str]:
        return self._cached(
            "models",
            600,
            lambda: parsers.parse_models(self._run("models", timeout=120).stdout),
        )

    def sessions(self) -> list[dict[str, str]]:
        return self._cached(
            "sessions",
            15,
            lambda: parsers.parse_sessions(self._run("session", "list", timeout=45).stdout),
        )

    def auth(self) -> list[dict[str, str]]:
        return self._cached(
            "auth",
            60,
            lambda: parsers.parse_auth(self._run("auth", "list", timeout=30).stdout),
        )

    def mcp_servers(self) -> list[dict[str, str]]:
        result = self._run("mcp", "list", timeout=30)
        return parsers.parse_mcp(result.stdout or result.stderr)

    def plugins(self) -> list[str]:
        result = self._run("plugin", "list", timeout=45)
        return parsers.parse_plugins(result.stdout or result.stderr)

    def plugin_check(self) -> proc.Result:
        return self._run("plugin", "check", timeout=180)

    def add_mcp(self, name: str, url: str, global_scope: bool = True) -> proc.Result:
        args = ["mcp", "add", name]
        if global_scope:
            args.append("--global")
        args += ["--url", url]
        result = self._run(*args, timeout=45)
        self.clear_cache()
        return result

    # -- sessions ----------------------------------------------------------- #
    def delete_session(self, session_id: str) -> proc.Result:
        result = self._run("session", "delete", session_id, timeout=45)
        self.clear_cache()
        return result

    def export_session(self, session_id: str) -> proc.Result:
        return self._run("session", "export", session_id, timeout=90)

    def session_messages(self, session_id: str) -> list[dict]:
        """Return the user/assistant messages of *session_id* in order.

        Each dict is ``{"role": "user" | "assistant", "text": str}``.
        Returns an empty list on any error so the caller can degrade gracefully.
        """
        result = self._run("session", "export", session_id, timeout=90)
        if not result.ok:
            return []
        try:
            data = json.loads(result.stdout or "{}")
        except json.JSONDecodeError:
            return []
        if not isinstance(data, dict):
            return []
        out: list[dict] = []
        for msg in data.get("messages", []) or []:
            if not isinstance(msg, dict):
                continue
            mtype = msg.get("type", "")
            if mtype == "user":
                text = msg.get("text", "")
                if text:
                    out.append({"role": "user", "text": text})
            elif mtype == "assistant":
                content = msg.get("content", []) or []
                parts = []
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        t = part.get("text", "")
                        if t:
                            parts.append(t)
                text = "\n".join(parts)
                if text:
                    out.append({"role": "assistant", "text": text})
        return out

    # -- non-interactive runs ----------------------------------------------- #
    def _run_args(
        self,
        message: str,
        model: str | None = None,
        agent: str | None = None,
        session_id: str | None = None,
        continue_last: bool = False,
        thinking: bool = False,
        auto: bool = False,
        json_output: bool = False,
    ) -> list[str]:
        """Build the same argv list that ``run_prompt`` uses, for reuse in streaming."""
        args = ["run"]
        if message:
            args.append(message)
        if model:
            args += ["--model", model]
        if agent:
            args += ["--agent", agent]
        if session_id:
            args += ["--session", session_id]
        elif continue_last:
            args.append("--continue")
        if thinking:
            args.append("--thinking")
        if auto:
            args.append("--auto")
        if json_output:
            args += ["--format", "json"]
        return args

    def run_prompt(
        self,
        message: str,
        *,
        model: str | None = None,
        agent: str | None = None,
        session_id: str | None = None,
        continue_last: bool = False,
        thinking: bool = False,
        auto: bool = False,
        json_output: bool = False,
        timeout: float = 600.0,
    ) -> proc.Result:
        # Send the message over stdin rather than as a positional argument.
        # On Windows the ``opencode.cmd`` shim runs through cmd.exe, which
        # treats a newline inside an argument as a command separator — a
        # multi-line prompt would be cut off at the first line.
        args = self._run_args(
            "", model=model, agent=agent, session_id=session_id,
            continue_last=continue_last, thinking=thinking, auto=auto,
            json_output=json_output,
        )
        argv = proc.build_argv(EXE, args)
        if not argv:
            return proc.Result(error=f"'{EXE}' was not found on PATH")
        return self._run(*args, timeout=timeout, stdin_text=message)

    # -- streaming run (reader threads -> queue) --------------------------- #
    def run_prompt_stream(
        self,
        message: str,
        *,
        model: str | None = None,
        agent: str | None = None,
        session_id: str | None = None,
        continue_last: bool = False,
        thinking: bool = False,
        auto: bool = False,
        json_output: bool = False,
        timeout: float = 600.0,
    ) -> StreamHandle:
        """Start a prompt and return a handle the caller polls for lines.

        When *json_output* is True the child is started with ``--format json``
        (newline-delimited JSON events) and the queue receives the raw JSONL
        lines; the UI parses them into clean text + thinking.
        """
        args = self._run_args(
            "", model=model, agent=agent, session_id=session_id,
            continue_last=continue_last, thinking=thinking, auto=auto,
            json_output=json_output,
        )
        argv = proc.build_argv(EXE, args)
        if not argv:
            return StreamHandle(None, error=f"'{EXE}' was not found on PATH")
        cwd = str(self.project_dir) if self.project_dir else None
        try:
            process = subprocess.Popen(
                argv,
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.PIPE if message else subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError as exc:
            return StreamHandle(None, error=str(exc))
        if message and process.stdin is not None:
            stdin = process.stdin

            def feed() -> None:
                try:
                    stdin.write(message)
                    stdin.flush()
                except (BrokenPipeError, OSError):
                    pass
                finally:
                    try:
                        stdin.close()
                    except OSError:
                        pass

            threading.Thread(target=feed, daemon=True).start()
        return StreamHandle(process, timeout=timeout)

    # -- introspection ------------------------------------------------------ #
    def stats(self, days: int = 30) -> dict[str, Any]:
        raw = self._json("stats", "--json", "--days", str(days), timeout=90) or {}
        return parsers.flatten_stats(raw if isinstance(raw, dict) else {})

    def debug_config(self) -> list[dict[str, Any]]:
        data = self._json("debug", "config", timeout=45)
        return data if isinstance(data, list) else []

    def debug_agents(self) -> list[dict[str, Any]]:
        data = self._json("debug", "agents", timeout=45)
        return data if isinstance(data, list) else []

    def api_info(self) -> dict[str, Any]:
        data = self._json("api", "get", "/api/info", timeout=20)
        return data if isinstance(data, dict) else {}
