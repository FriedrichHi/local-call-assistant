"""What the Windows launcher set up, if this program was started from it.

The launcher (launcher/windows) keeps its Python environment, and a record of what it
did, in the folder .call-assistant inside the project. Started any other way, for
example with ``lca serve`` from an environment of your own, there is no such record.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

SETUP_FOLDER, SETUP_FILE = ".call-assistant", "setup.json"
# There while a setup, an update or the removal is under way, or after one was cut off.
UNFINISHED_FILE = "incomplete"
LAUNCHER = Path("launcher") / "windows"


def app_folder() -> Path:
    return Path(__file__).resolve().parents[3]


def on_windows() -> bool:
    return os.name == "nt"


def from_launcher() -> bool:
    """Whether this Python is the one the launcher set up, with or without its record."""
    try:
        return on_windows() and Path(sys.prefix).resolve().is_relative_to(app_folder() / SETUP_FOLDER)
    except OSError:
        return False


def record() -> dict[str, Any] | None:
    """The launcher's record, or None if this Python is not the one it set up."""
    setup = app_folder() / SETUP_FOLDER
    try:
        if not from_launcher():
            return None
        # PowerShell 5 can put a byte order mark in front.
        found = json.loads((setup / SETUP_FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None
