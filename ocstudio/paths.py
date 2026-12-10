"""Filesystem locations for OpenCode and for this app's own data.

OpenCode follows the XDG spec, so we derive every path the same way it does
instead of hard-coding ``~/.config``.  Nothing in this module touches the
network or the GUI, which keeps it easy to unit-test.
"""

from __future__ import annotations

import os
from pathlib import Path

APP_DIRNAME = "ocstudio"

#: Config files OpenCode looks for, in the order it prefers them.
CONFIG_FILENAMES = ("opencode.jsonc", "opencode.json")
CLI_CONFIG_FILENAME = "cli.json"


def home() -> Path:
    return Path.home()


def _xdg_dir(env_var: str, fallback: Path) -> Path:
    raw = os.environ.get(env_var, "").strip()
    if raw:
        try:
            return Path(raw).expanduser()
        except (OSError, ValueError):  # pragma: no cover - defensive
            pass
    return fallback


def xdg_config_home() -> Path:
    return _xdg_dir("XDG_CONFIG_HOME", home() / ".config")


def xdg_data_home() -> Path:
    return _xdg_dir("XDG_DATA_HOME", home() / ".local" / "share")


# --------------------------------------------------------------------------- #
# OpenCode locations
# --------------------------------------------------------------------------- #
def global_config_dir() -> Path:
    return xdg_config_home() / "opencode"


def cli_config_file() -> Path:
    """Terminal/TUI preferences (themes, keybinds, diffs, session display)."""
    return global_config_dir() / CLI_CONFIG_FILENAME


def global_config_file() -> Path:
    """The global server/project config: ``opencode.json(c)``."""
    for name in CONFIG_FILENAMES:
        candidate = global_config_dir() / name
        if candidate.is_file():
            return candidate
    return global_config_dir() / CONFIG_FILENAMES[0]


def data_dir() -> Path:
    return xdg_data_home() / "opencode"


def log_file() -> Path:
    return data_dir() / "log" / "opencode.log"


def auth_file() -> Path:
    return data_dir() / "auth.json"


def skills_dir() -> Path:
    return global_config_dir() / "skills"


# --------------------------------------------------------------------------- #
# Project-level locations
# --------------------------------------------------------------------------- #
def project_config_candidates(project_dir: Path) -> list[Path]:
    """Every place a project may define config, most-specific last."""
    project_dir = Path(project_dir)
    found: list[Path] = []
    for name in CONFIG_FILENAMES:
        found.append(project_dir / name)
    for name in CONFIG_FILENAMES:
        found.append(project_dir / ".opencode" / name)
    return found


def existing_project_config(project_dir: Path) -> Path | None:
    for path in project_config_candidates(project_dir):
        if path.is_file():
            return path
    return None


def project_skills_dir(project_dir: Path) -> Path:
    return Path(project_dir) / ".opencode" / "skills"


def find_project_root(start: Path | None = None, max_up: int = 12) -> Path:
    """Walk upward looking for a project marker; fall back to *start*."""
    start = Path(start or Path.cwd()).resolve()
    current = start
    for _ in range(max_up):
        if (current / ".git").exists() or (current / "opencode.json").is_file():
            return current
        if (current / "opencode.jsonc").is_file():
            return current
        if (current / ".opencode").is_dir():
            return current
        if current.parent == current:
            break
        current = current.parent
    return start


# --------------------------------------------------------------------------- #
# This app's own data
# --------------------------------------------------------------------------- #
def app_data_dir() -> Path:
    return xdg_data_home() / APP_DIRNAME


def backups_dir() -> Path:
    return app_data_dir() / "backups"


def ensure_app_dirs() -> None:
    for directory in (app_data_dir(), backups_dir()):
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:  # pragma: no cover - read-only home
            pass


def pretty_path(path: Path | str) -> str:
    """Shorten an absolute path so it fits in a label."""
    try:
        return str(Path(path)).replace(str(home()), "~", 1)
    except (OSError, ValueError):  # pragma: no cover
        return str(path)


def ellipsize(text: str, limit: int = 40) -> str:
    """Shorten in the middle while keeping the folder name readable.

    ``C:\\Users\\me\\very\\long\\project`` becomes ``C:\\Us…\\project`` rather
    than wrapping or chopping the leaf name in half.
    """
    text = str(text)
    if limit < 5 or len(text) <= limit:
        return text

    separator = max(text.rfind("\\"), text.rfind("/"))
    leaf = text[separator + 1:] if separator >= 0 else text
    # Keep the whole leaf name whenever it fits, and only shorten the parent.
    if leaf and separator >= 0 and len(leaf) + 3 <= limit:
        head = limit - len(leaf) - 2
        if head >= 2:
            return text[:head].rstrip("\\/") + "…" + text[separator] + leaf

    head = max(2, (limit - 1) // 3)
    tail = limit - head - 1
    return text[:head].rstrip("\\/") + "…" + text[-tail:]
