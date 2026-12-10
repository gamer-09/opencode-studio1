"""Pure functions that turn OpenCode CLI text output into Python data.

Keeping these free of I/O and GUI code makes them trivial to unit-test and
lets the UI stay dumb.  Every parser is deliberately tolerant: OpenCode's
human-readable output is not a stable contract, so unknown lines are kept
rather than discarded.
"""

from __future__ import annotations

import re
from typing import Any

_MULTISPACE = re.compile(r"\s{2,}")
_BULLET = re.compile(r"^[\s\-*•>]+")
_NO_MCP = re.compile(r"no\s+mcp\s+servers", re.IGNORECASE)
_NO_PLUGINS = re.compile(r"no\s+plugins", re.IGNORECASE)

#: ANSI colour/control sequences, including the OSC hyperlink form.
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")


def strip_ansi(text: str) -> str:
    """Remove terminal escape codes so raw CLI output can be read."""
    return _ANSI.sub("", text or "")


def _lines(text: str) -> list[str]:
    text = strip_ansi(text)
    return [ln.rstrip() for ln in text.replace("\r\n", "\n").split("\n")]


def parse_models(text: str) -> list[str]:
    """``opencode models`` prints one ``provider/model`` per line."""
    seen: set[str] = set()
    models: list[str] = []
    for line in _lines(text):
        candidate = line.strip()
        if not candidate or "/" not in candidate:
            continue
        if " " in candidate:  # headings / help text
            continue
        if candidate in seen:
            continue
        seen.add(candidate)
        models.append(candidate)
    return models


def parse_sessions(text: str) -> list[dict[str, str]]:
    """``opencode session list`` prints ``id<TAB>title<TAB>date``.

    Session ids are ``ses_``-prefixed.  When at least one line carries that
    prefix we use it to reject headers; if the format ever changes we fall back
    to accepting any multi-column row.
    """
    rows: list[list[str]] = []
    for line in _lines(text):
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split("\t")]
        if len(parts) < 2:
            parts = [p.strip() for p in _MULTISPACE.split(line.strip()) if p.strip()]
        if parts:
            rows.append(parts)

    prefixed = any(row[0].startswith("ses_") for row in rows if row)
    header_words = {"id", "session", "session id", "sessions", "sessionid"}
    sessions: list[dict[str, str]] = []
    for parts in rows:
        session_id = parts[0]
        if prefixed and not session_id.startswith("ses_"):
            continue  # header or unrelated noise
        if not prefixed:
            if len(parts) < 3:
                continue
            if session_id.strip().lower() in header_words:
                continue
        sessions.append(
            {
                "id": session_id,
                "title": parts[1] if len(parts) > 1 else "",
                "when": parts[2] if len(parts) > 2 else "",
            }
        )
    return sessions


def parse_auth(text: str) -> list[dict[str, str]]:
    """``opencode auth list`` prints ``name  provider  status`` columns."""
    entries: list[dict[str, str]] = []
    for line in _lines(text):
        raw = line.strip()
        if not raw or raw.lower().startswith(("no ", "name ")):
            continue
        cols = [c.strip() for c in _MULTISPACE.split(raw) if c.strip()]
        if len(cols) == 1:
            cols = raw.split()
        if not cols:
            continue
        entries.append(
            {
                "name": cols[0],
                "provider": cols[1] if len(cols) > 1 else cols[0],
                "status": " ".join(cols[2:]) if len(cols) > 2 else "",
            }
        )
    return entries


def parse_plugins(text: str) -> list[str]:
    """``opencode plugin list`` prints bullet lines or a 'no plugins' message."""
    if _NO_PLUGINS.search(text or ""):
        return []
    plugins: list[str] = []
    for line in _lines(text):
        raw = line.strip()
        if not raw or raw.lower().startswith("plugins"):
            continue
        name = _BULLET.sub("", raw).strip()
        if name and name not in plugins:
            plugins.append(name)
    return plugins


def parse_mcp(text: str) -> list[dict[str, str]]:
    """Parse ``opencode mcp list``; format varies, so stay permissive."""
    if _NO_MCP.search(text or ""):
        return []
    servers: list[dict[str, str]] = []
    for line in _lines(text):
        raw = line.strip()
        if not raw:
            continue
        low = raw.lower()
        if low.startswith(("name ", "servers", "mcp ")):
            continue
        cols = [c.strip() for c in _MULTISPACE.split(raw) if c.strip()]
        if not cols:
            continue
        if len(cols) == 1:
            cols = raw.split()
        servers.append(
            {
                "name": cols[0],
                "status": " ".join(cols[1:]),
                "raw": raw,
            }
        )
    return servers


def parse_service_url(text: str) -> str | None:
    """``opencode service status`` prints the server URL on stdout."""
    for line in _lines(text):
        raw = line.strip()
        if raw.startswith(("http://", "https://")):
            return raw
    return None


def _num(value: Any) -> float:
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return 0.0


def flatten_stats(stats: dict[str, Any] | None) -> dict[str, Any]:
    """Reduce ``opencode stats --json`` into the numbers the dashboard shows."""
    stats = stats or {}
    tokens = stats.get("tokens") or {}
    cache = tokens.get("cache") or {}
    tools = stats.get("tools") or {}
    totals = tools.get("totals") or {}
    calls = _num(totals.get("calls"))
    succeeded = _num(totals.get("succeeded"))
    failed = _num(totals.get("failed"))
    finished = succeeded + failed
    return {
        "sessions": int(_num(stats.get("sessions"))),
        "prompts": int(_num(stats.get("prompts"))),
        "steps": int(_num(stats.get("steps"))),
        "cost": _num(stats.get("cost")),
        "tokens_in": int(_num(tokens.get("input"))),
        "tokens_out": int(_num(tokens.get("output"))),
        "tokens_reasoning": int(_num(tokens.get("reasoning"))),
        "cache_read": int(_num(cache.get("read"))),
        "tool_calls": int(calls),
        "tool_ok": int(succeeded),
        "tool_failed": int(failed),
        "success_rate": (succeeded / finished) if finished else 0.0,
        "tool_usage": list(tools.get("usage") or []),
    }


def parse_skill_frontmatter(text: str) -> dict[str, str]:
    """Read simple ``key: value`` pairs from a SKILL.md YAML frontmatter."""
    meta: dict[str, str] = {}
    if not text:
        return meta
    text = text.replace("\r\n", "\n")
    if not text.startswith("---"):
        return meta
    end = text.find("\n---", 3)
    if end == -1:
        return meta
    block = text[3:end]
    for line in block.split("\n"):
        if ":" not in line or line.lstrip().startswith("#"):
            continue
        key, _, value = line.partition(":")
        key = key.strip().lower()
        value = value.strip().strip("\"'")
        if key and value:
            meta[key] = value
    return meta


def human_number(value: float | int, precision: int = 1) -> str:
    """Compact number formatting: 1430 -> '1.4k', 2_300_000 -> '2.3M'."""
    try:
        n = float(value)
    except (TypeError, ValueError):
        return "0"
    for limit, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if abs(n) >= limit:
            trimmed = f"{n / limit:.{precision}f}".rstrip("0").rstrip(".")
            return f"{trimmed}{suffix}"
    if n == int(n):
        return f"{int(n):,}"
    return f"{n:.{precision}f}"


def human_money(value: float) -> str:
    """Format currency, keeping enough precision for sub-dollar costs."""
    try:
        n = float(value)
    except (TypeError, ValueError):
        return "$0.00"
    if 0 < abs(n) < 1:
        # 0.0273 -> '$0.0273', 0.05 -> '$0.05' (trimmed, never rounded to zero)
        text = f"{n:.4f}".rstrip("0")
        if text.endswith("."):
            text += "0"
        return f"${text}"
    return f"${n:,.2f}"


def human_bytes(value: float) -> str:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return "0 B"
    for limit, suffix in (
        (1024**4, "TB"),
        (1024**3, "GB"),
        (1024**2, "MB"),
        (1024, "KB"),
    ):
        if abs(n) >= limit:
            return f"{n / limit:.1f} {suffix}"
    return f"{int(n)} B"


def short_time(value: str) -> str:
    """Trim a long locale date for narrow table cells."""
    value = (value or "").strip()
    if not value:
        return ""
    if "," in value:  # e.g. '12/9/2026, 2:46:18 PM'
        date_part, _, time_part = value.partition(",")
        time_part = time_part.strip().split(" ")[0]
        return f"{date_part.strip()} {time_part}"
    return value


# --------------------------------------------------------------------------- #
# OpenCode structured logs
# --------------------------------------------------------------------------- #
#: Tokens look like ``key=value`` or ``key="quoted value"``.
_LOG_KV = re.compile(r'([A-Za-z][\w.\-]*)=("(?:[^"\\]|\\.)*"|\S+)')


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        body = value[1:-1]
        return body.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
    return value


def parse_log_line(line: str) -> dict[str, Any]:
    """Split one ``key=value`` log line into readable fields.

    OpenCode writes lines like::

        timestamp=… level=INFO message="watcher stopped" path=… role=server

    Lines that don't follow the shape (stack traces, banners) are kept whole so
    nothing is ever silently dropped.
    """
    raw = strip_ansi(line).rstrip("\r\n")
    fields: dict[str, str] = {}
    for match in _LOG_KV.finditer(raw):
        fields[match.group(1)] = _unquote(match.group(2))

    timestamp = fields.pop("timestamp", "")
    level = fields.pop("level", "").upper()
    role = fields.pop("role", "")
    message = fields.pop("message", "")
    if not message:
        message = raw.strip()
    return {
        "time": log_clock(timestamp),
        "date": log_date(timestamp),
        "level": level,
        "role": role,
        "message": message,
        "extra": fields,
        "timestamp": timestamp,
        "raw": raw,
    }


def _iso(value: str):
    from datetime import datetime

    text = (value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def log_clock(value: str) -> str:
    moment = _iso(value)
    return moment.astimezone().strftime("%H:%M:%S") if moment else ""


def log_date(value: str) -> str:
    moment = _iso(value)
    return moment.astimezone().strftime("%Y-%m-%d %H:%M:%S") if moment else ""


# --------------------------------------------------------------------------- #
# Plain-language explanations
# --------------------------------------------------------------------------- #

#: Common OpenCode log messages translated into simple sentences.  Matching is
#: case-insensitive and substring-based so small wording changes still explain.
_EXPLANATIONS: dict[str, str] = {
    # file watching
    "watcher subscribe": "The server started watching your project files for changes.",
    "watcher started": "The file watcher is now running and tracking changes.",
    "watcher stopped": "The file watcher stopped tracking changes.",
    # CLI startup
    "cli starting": "OpenCode is starting up.",
    # events (keep generic "event" AFTER the more specific stream keys)
    "event stream connecting": "OpenCode is connecting to its event stream.",
    "event stream connected": "OpenCode is connected to its event stream.",
    "event stream disconnected": "The connection to the event stream was lost.",
    "event": "The server handled an event.",
    # plugins
    "plugin reconciliation started": "OpenCode is checking your installed plugins.",
    "plugin reconciliation completed": "Finished checking your plugins.",
    # location services
    "location services booted": "Location services started.",
    "location services evicted": "Location services were cleared.",
    # updates
    "update check": "OpenCode checked for a new version.",
    "OpenCode update available": "A new version of OpenCode is available to install.",
    # credentials / auth
    "credential created": "OpenCode saved a new credential (API key / token).",
    "credential removed": "OpenCode removed a saved credential.",
    "credential": "OpenCode worked with a saved credential.",
    # sessions
    "session.revert.stage": "OpenCode staged a session revert.",
    "session.revert.commit": "OpenCode committed a session revert.",
    "session.revert": "OpenCode reverted a session.",
    "drain session": "OpenCode tried to finish/close a session.",
    "Failed to drain": "OpenCode could not finish a session.",
    # models
    "Failed to fetch models": "OpenCode could not download the model list.",
    "Request too large for model": "The request was too big for the model to handle.",
    # HTTP
    "Sent HTTP response": "The server sent a response to a request.",
}


def explain_log(message: str, level: str = "", role: str = "") -> str:
    """Return a plain-language sentence explaining what a log entry means.

    OpenCode's structured logs are written for machines.  This turns the most
    common messages into a sentence anyone can read, falling back to a simple
    restatement for anything not recognised.
    """
    low = (message or "").strip().lower()
    for key, plain in _EXPLANATIONS.items():
        if key.lower() in low:
            return plain
    if level in ("ERROR", "FATAL"):
        return f"OpenCode ran into a problem: {message}"
    if level in ("WARN", "WARNING"):
        return f"OpenCode noticed something: {message}"
    return f"OpenCode did something: {message}"


# --------------------------------------------------------------------------- #
# Effective configuration
# --------------------------------------------------------------------------- #
def _walk_leaves(value: Any, prefix: tuple[str, ...]):
    """Yield ``(path, value)`` for every setting, treating lists as leaves."""
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _walk_leaves(child, prefix + (str(key),))
    elif isinstance(value, list):
        yield prefix, value
    else:
        yield prefix, value


def format_setting(value: Any, *, limit: int = 160) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if value is None:
        return "null"
    if isinstance(value, list):
        return f"{len(value)} item{'s' if len(value) != 1 else ''}"
    if isinstance(value, dict):
        return f"{len(value)} key{'s' if len(value) != 1 else ''}"
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def summarize_effective(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Turn ``opencode debug config`` documents into readable settings rows.

    Later documents win, matching OpenCode's merge order.  Each row records the
    setting path, its final value, and which file supplied it.
    """
    merged: dict[tuple[str, ...], tuple[Any, str]] = {}
    order: list[tuple[str, ...]] = []
    for doc in docs or []:
        if not isinstance(doc, dict):
            continue
        info = doc.get("info")
        if not isinstance(info, dict):
            continue
        source = str(doc.get("path") or doc.get("type") or "config")
        for path, value in _walk_leaves(info, ()):
            if not path:
                continue
            if path[0].startswith("$"):
                continue  # schema pointers are metadata, not settings
            if path not in merged:
                order.append(path)
            merged[path] = (value, source)

    rows: list[dict[str, Any]] = []
    for path in order:
        value, source = merged[path]
        rows.append(
            {
                "section": path[0],
                "setting": " › ".join(path),
                "path": ".".join(path),
                "value": format_setting(value, limit=42),
                "full": format_setting(value, limit=1000),
                "raw": value,
                "source": source,
            }
        )
    rows.sort(key=lambda row: (row["section"].lower(), row["path"].lower()))
    return rows

