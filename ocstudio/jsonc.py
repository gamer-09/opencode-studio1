"""A small, dependency-free JSONC parser.

OpenCode config files are JSON-with-comments.  Python's :mod:`json` cannot read
those, so we *mask* comments (and optional trailing commas) with spaces while
preserving every byte offset.  Masking instead of deleting means the line/column
numbers reported by :mod:`json` still point at the right spot in the original
file, which is what makes the editor's error messages useful.
"""

from __future__ import annotations

import json
from typing import Any


class JsoncError(ValueError):
    """A parse error carrying a 1-based line and column."""

    def __init__(self, message: str, line: int = 1, column: int = 1) -> None:
        self.message = message
        self.line = line
        self.column = column
        super().__init__(f"{message} (line {line}, column {column})")


def _mask_comments(text: str) -> str:
    """Replace comment bodies with spaces, keeping newlines and offsets."""
    out = list(text)
    i, n = 0, len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            end = text.find("\n", i)
            end = n if end == -1 else end
            for k in range(i, end):
                out[k] = " "
            i = end
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            end = n if end == -1 else end + 2
            for k in range(i, end):
                if text[k] not in "\r\n":
                    out[k] = " "
            i = end
            continue
        i += 1
    return "".join(out)


def _mask_trailing_commas(text: str) -> str:
    """Blank out commas that are immediately followed by a closing bracket."""
    out = list(text)
    i, n = 0, len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            i += 1
            continue
        if ch == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                out[i] = " "
        i += 1
    return "".join(out)


def sanitize(text: str) -> str:
    """Return *text* with comments and trailing commas masked out."""
    if text.startswith("\ufeff"):
        text = " " + text[1:]  # keep offsets stable
    return _mask_trailing_commas(_mask_comments(text))


def loads(text: str) -> Any:
    """Parse JSONC text.  Raises :class:`JsoncError` with position details."""
    if text is None:
        text = ""
    stripped = text.strip()
    if not stripped:
        return {}
    cleaned = sanitize(text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as exc:
        # json reports positions against the masked text, which has identical
        # offsets to the original, so these numbers are directly usable.
        raise JsoncError(exc.msg, exc.lineno, exc.colno) from None
    except ValueError as exc:  # pragma: no cover - defensive
        raise JsoncError(str(exc)) from None


def safe_loads(text: str) -> tuple[Any | None, JsoncError | None]:
    """Parse without raising.  Returns ``(value, error)``."""
    try:
        return loads(text), None
    except JsoncError as exc:
        return None, exc


def dumps(value: Any, indent: int = 2) -> str:
    """Serialise to pretty JSON with a trailing newline."""
    return json.dumps(value, indent=indent, ensure_ascii=False) + "\n"


def format_errors(exc: JsoncError, text: str, context_lines: int = 1) -> str:
    """Render a friendly error block with a caret pointing at the column."""
    lines = text.splitlines() or [""]
    idx = max(0, min(exc.line - 1, len(lines) - 1))
    start = max(0, idx - context_lines)
    end = min(len(lines), idx + context_lines + 1)
    gutter = len(str(end))
    rendered: list[str] = []
    for n in range(start, end):
        marker = ">" if n == idx else " "
        rendered.append(f"{marker} {n + 1:>{gutter}} | {lines[n]}")
        if n == idx:
            pad = " " * (exc.column - 1)
            rendered.append(f"  {' ' * gutter} | {pad}^")
    return f"{exc.message} (line {exc.line}, column {exc.column})\n" + "\n".join(rendered)
