"""Debug capture for OpenCode Studio.

Two things live here:

* an in-memory ring buffer of events (CLI calls, async jobs, errors) that the
  **Debug** screen renders, and
* optional verbose logging — to ``studio.log`` always, and to stderr plus the
  OpenCode CLI when ``--debug`` is on.

Nothing in this module imports Tk, so it is safe to call from worker threads
and from the self-test.  ``record`` is cheap and never raises.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from . import paths

#: Ordered from most to least severe; used for filters and colours.
LEVELS = ("ERROR", "WARN", "INFO", "DEBUG", "TRACE")
_LEVEL_NUM = {
    "ERROR": logging.ERROR,
    "WARN": logging.WARNING,
    "WARNING": logging.WARNING,
    "INFO": logging.INFO,
    "DEBUG": logging.DEBUG,
    "TRACE": 5,
}

#: How many events the Debug screen can see.  Older ones fall off the front.
BUFFER_SIZE = 4000
LOG_MAX_BYTES = 1_500_000
LOG_KEEP = 2

_TRACE = 5
logging.addLevelName(_TRACE, "TRACE")

_SECRET = re.compile(
    r"(?i)\b(api[_-]?key|token|secret|password|passwd|authorization)\b\s*[=:]\s*\S+"
)
_BEARER = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._\-]{8,}")
_KEYLIKE = re.compile(r"\b(sk-[A-Za-z0-9]{10,}|ghp_[A-Za-z0-9]{10,}|cred_[A-Za-z0-9]{6,})")


@dataclass(frozen=True)
class Entry:
    """One captured event."""

    seq: int
    at: float
    level: str
    source: str
    message: str
    detail: str = ""
    duration: float = 0.0

    @property
    def clock(self) -> str:
        return time.strftime("%H:%M:%S", time.localtime(self.at))

    @property
    def millis(self) -> str:
        return f"{int(self.duration * 1000)} ms" if self.duration else ""


_lock = threading.Lock()
_entries: deque[Entry] = deque(maxlen=BUFFER_SIZE)
_sequence = 0
_verbose = False
_logger = logging.getLogger("ocstudio")
_logger.setLevel(logging.DEBUG)
_logger.propagate = False
_logger.addHandler(logging.NullHandler())
_configured = False

_open_code_flags = False


# --------------------------------------------------------------------------- #
# Scrubbing
# --------------------------------------------------------------------------- #
def scrub(text: str, limit: int = 4000) -> str:
    """Remove obvious secrets and cap very long output."""
    text = str(text or "")
    text = _SECRET.sub(lambda m: f"{m.group(1)}=<redacted>", text)
    text = _BEARER.sub(r"\1<redacted>", text)
    text = _KEYLIKE.sub("<redacted>", text)
    if len(text) > limit:
        text = text[:limit] + f"\n… ({len(text) - limit} more characters)"
    return text


def quote_argv(argv: Any) -> str:
    """Render an argv list for the log, quoting only when needed."""
    try:
        items = [str(part) for part in argv]
    except TypeError:
        return str(argv)
    out = []
    for item in items:
        if not item or any(ch in item for ch in ' \t"'):
            out.append('"' + item.replace('"', r"\"") + '"')
        else:
            out.append(item)
    return scrub(" ".join(out))


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
def studio_log_path() -> Path:
    return paths.app_data_dir() / "studio.log"


def configure(verbose: bool | None = None) -> None:
    """Set up file logging once and toggle stderr verbosity.

    ``verbose`` defaults to the ``OCSTUDIO_DEBUG`` environment variable so a
    plain ``python run.py`` can still be debugged without editing anything.
    """
    global _configured, _verbose
    if verbose is None:
        verbose = os.environ.get("OCSTUDIO_DEBUG", "").lower() in ("1", "true", "yes", "on")
    _verbose = bool(verbose)

    if not _configured:
        _configured = True
        try:
            paths.ensure_app_dirs()
            handler = RotatingFileHandler(
                studio_log_path(),
                maxBytes=LOG_MAX_BYTES,
                backupCount=LOG_KEEP,
                encoding="utf-8",
            )
            handler.setLevel(logging.INFO)
            handler.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)-5s %(message)s", "%Y-%m-%d %H:%M:%S")
            )
            _logger.addHandler(handler)
        except OSError:  # pragma: no cover - read-only home
            pass

    for handler in list(_logger.handlers):
        if isinstance(handler, logging.StreamHandler) and not isinstance(
            handler, logging.FileHandler
        ):
            _logger.removeHandler(handler)
    if _verbose:
        stream = logging.StreamHandler()
        stream.setLevel(logging.DEBUG)
        stream.setFormatter(logging.Formatter("%(asctime)s %(levelname)-5s %(message)s", "%H:%M:%S"))
        _logger.addHandler(stream)


def verbose() -> bool:
    return _verbose


def set_verbose(value: bool) -> None:
    configure(value)


def opencode_flags_enabled() -> bool:
    """Whether to add ``--log-level debug --print-logs`` to CLI calls."""
    return _open_code_flags


def set_opencode_flags(value: bool) -> None:
    global _open_code_flags
    _open_code_flags = bool(value)


# --------------------------------------------------------------------------- #
# Recording
# --------------------------------------------------------------------------- #
def record(
    level: str,
    source: str,
    message: str,
    *,
    detail: str = "",
    duration: float = 0.0,
) -> None:
    """Append an event and mirror it to the log file.  Never raises."""
    global _sequence
    level = (level or "INFO").upper()
    if level == "WARNING":
        level = "WARN"
    if level not in _LEVEL_NUM:
        level = "INFO"
    message = scrub(message, 2000)
    detail = scrub(detail, 12000)
    with _lock:
        _sequence += 1
        entry = Entry(
            seq=_sequence,
            at=time.time(),
            level=level,
            source=str(source or "app"),
            message=str(message),
            detail=detail,
            duration=float(duration or 0.0),
        )
        _entries.append(entry)
    try:
        _logger.log(
            _LEVEL_NUM[level],
            "%s: %s%s",
            entry.source,
            entry.message,
            f" ({entry.millis})" if entry.millis else "",
        )
    except Exception:  # noqa: BLE001 - logging must never break the app
        pass


def debug(source: str, message: str, **kwargs: Any) -> None:
    record("DEBUG", source, message, **kwargs)


def info(source: str, message: str, **kwargs: Any) -> None:
    record("INFO", source, message, **kwargs)


def warn(source: str, message: str, **kwargs: Any) -> None:
    record("WARN", source, message, **kwargs)


def error(source: str, message: str, **kwargs: Any) -> None:
    record("ERROR", source, message, **kwargs)


def exception(source: str, exc: BaseException, **kwargs: Any) -> None:
    """Record a failure with its traceback attached as detail."""
    import traceback

    detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    record("ERROR", source, f"{type(exc).__name__}: {exc}", detail=detail, **kwargs)


# --------------------------------------------------------------------------- #
# Reading
# --------------------------------------------------------------------------- #
def entries() -> list[Entry]:
    with _lock:
        return list(_entries)


def latest_seq() -> int:
    with _lock:
        return _sequence


def clear() -> None:
    global _sequence
    with _lock:
        _entries.clear()
        _sequence = 0


def counts() -> dict[str, int]:
    tally = {level: 0 for level in LEVELS}
    with _lock:
        for entry in _entries:
            tally[entry.level] = tally.get(entry.level, 0) + 1
    return tally


def describe_environment() -> list[tuple[str, str]]:
    """Key/value rows for the debug header."""
    return [
        ("verbose", "on" if _verbose else "off"),
        ("openCode flags", "on" if _open_code_flags else "off"),
        ("log file", str(studio_log_path())),
        ("events", str(len(_entries))),
    ]
