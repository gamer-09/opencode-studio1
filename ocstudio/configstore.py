"""Reading and writing OpenCode config files safely.

Design rules:

* Never write through a live file: serialise to a temp file in the same
  directory, ``fsync``, then ``os.replace`` (atomic on Windows and POSIX).
* Always keep a timestamped backup before overwriting, so a bad edit made
  through the UI can never destroy configuration.
* Preserve every key the UI doesn't know about.  Editing is done as a
  read-modify-write on the parsed document, never as a full replacement.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import jsonc, paths

MAX_BACKUPS = 25


class ConfigError(Exception):
    """Raised when a config file cannot be read or written."""


def read_text(path: Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""
    except OSError as exc:
        raise ConfigError(f"Could not read {path}: {exc}") from exc


def backup_file(path: Path) -> Path | None:
    """Copy *path* into the backups directory; prune old copies."""
    path = Path(path)
    if not path.is_file():
        return None
    paths.ensure_app_dirs()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    target = paths.backups_dir() / f"{path.name}.{stamp}.bak"
    try:
        shutil.copy2(path, target)
    except OSError:
        return None
    prune_backups(path.name)
    return target


def prune_backups(name_prefix: str, keep: int = MAX_BACKUPS) -> None:
    try:
        candidates = sorted(
            paths.backups_dir().glob(f"{name_prefix}.*.bak"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return
    for stale in candidates[keep:]:
        try:
            stale.unlink()
        except OSError:
            pass


def atomic_write(path: Path, text: str, *, backup: bool = True) -> Path | None:
    """Write *text* to *path* atomically.  Returns the backup path if any."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_path = backup_file(path) if backup else None
    directory = path.parent
    handle = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=str(directory)
        )
        handle = os.fdopen(fd, "w", encoding="utf-8", newline="\n")
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
        handle.close()
        handle = None
        os.replace(tmp_name, path)
    except OSError as exc:
        if handle is not None:
            try:
                handle.close()
            except OSError:
                pass
        raise ConfigError(f"Could not write {path}: {exc}") from exc
    return backup_path


def save_json(path: Path, data: Any, *, backup: bool = True) -> Path | None:
    return atomic_write(path, jsonc.dumps(data), backup=backup)


@dataclass
class Document:
    """A parsed config file plus the raw text it came from."""

    path: Path
    raw: str = ""
    data: Any = None
    error: jsonc.JsoncError | None = None
    exists: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def label(self) -> str:
        return self.path.name

    @property
    def is_empty(self) -> bool:
        return not self.raw.strip()

    def as_dict(self) -> dict[str, Any]:
        return self.data if isinstance(self.data, dict) else {}


def load_document(path: Path) -> Document:
    path = Path(path)
    doc = Document(path=path)
    try:
        doc.exists = path.is_file()
        doc.raw = read_text(path)
    except ConfigError as exc:
        doc.error = jsonc.JsoncError(str(exc))
        return doc
    if not doc.raw.strip():
        doc.data = {}
        return doc
    doc.data, doc.error = jsonc.safe_loads(doc.raw)
    return doc


def update_json_file(
    path: Path,
    mutate: Callable[[dict[str, Any]], None],
    *,
    schema: str | None = None,
) -> Path | None:
    """Read-modify-write a JSON/JSONC file, preserving unknown keys.

    *mutate* receives the parsed dict and edits it in place.  If the file does
    not exist it is created with ``$schema`` set to *schema*.
    """
    path = Path(path)
    doc = load_document(path)
    if doc.error:
        raise ConfigError(
            f"Refusing to edit {path.name}: it does not parse — {doc.error}"
        )
    data = doc.as_dict()
    if not doc.exists and schema and "$schema" not in data:
        data = {"$schema": schema, **data}
    mutate(data)
    return save_json(path, data)


def set_nested(data: dict[str, Any], dotted: str, value: Any) -> None:
    """Assign ``value`` at ``a.b.c``, creating intermediate dicts."""
    keys = [k for k in dotted.split(".") if k]
    if not keys:
        raise ValueError("empty key path")
    node = data
    for key in keys[:-1]:
        child = node.get(key)
        if not isinstance(child, dict):
            child = {}
            node[key] = child
        node = child
    node[keys[-1]] = value


def delete_nested(data: dict[str, Any], dotted: str) -> bool:
    """Delete ``a.b.c``; returns True when something was removed."""
    keys = [k for k in dotted.split(".") if k]
    if not keys:
        return False
    node: Any = data
    for key in keys[:-1]:
        if not isinstance(node, dict) or key not in node:
            return False
        node = node[key]
    if isinstance(node, dict) and keys[-1] in node:
        del node[keys[-1]]
        return True
    return False


def get_nested(data: Any, dotted: str, default: Any = None) -> Any:
    node = data
    for key in [k for k in dotted.split(".") if k]:
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node


def coerce(value: Any) -> Any:
    """Turn a text field into a sensible JSON scalar."""
    if not isinstance(value, str):
        return value
    text = value.strip()
    if text == "":
        return None
    low = text.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "none"):
        return None
    try:
        if text.lstrip("-").isdigit():
            return int(text)
        return float(text)
    except ValueError:
        return value


def list_backups(name_prefix: str = "") -> list[Path]:
    try:
        pattern = f"{name_prefix}.*.bak" if name_prefix else "*.bak"
        return sorted(
            paths.backups_dir().glob(pattern),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    except (OSError, ValueError):
        return []
