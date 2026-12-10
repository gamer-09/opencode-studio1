#!/usr/bin/env python3
"""OpenCode Studio launcher.

Usage (from any project folder):

    python C:\\path\\to\\opencode-studio\\run.py
    python C:\\path\\to\\opencode-studio\\run.py C:\\some\\other\\project

Nothing is installed and no files are modified: this only starts the GUI.
"""

from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from ocstudio.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
