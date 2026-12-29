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
# What the Windows installer brings (packaging/windows/installer.iss).
PROGRAM_FOLDER, CODE_FOLDER, PYTHON_FOLDER = "program", "app", "python"
# While the installer installs, updates or removes the program it holds a mutex of this
# name, and the program does not start. packaging/windows/Bundle.psd1 has the same name.
MAINTENANCE_MUTEX = "LocalCallAssistant.Maintenance.6A591081-EB5E-4ACE-BDFA-9BA4D87F3440"
SYNCHRONIZE = 0x00100000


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


def program_folder() -> Path | None:
    """The folder the Windows installer put the program into (packaging/windows), or
    None when it was started another way."""
    if not on_windows():
        return None
    try:
        return installed_into(Path(__file__).resolve(), Path(sys.executable).resolve())
    except OSError:
        return None


def installed_into(here: Path, python: Path) -> Path | None:
    """The folder, for this file and the Python that runs it.

    The installer brings one folder "program" with the code in "app" and its Python in
    "python"; the speech parts are downloaded into "parts" beside it. An update or the
    removal replaces all of that, so nothing of the user's may be kept in there.
    """
    if len(here.parents) < 5:
        return None
    code, program = here.parents[2], here.parents[3]
    if (code.name, program.name) != (CODE_FOLDER, PROGRAM_FOLDER):
        return None
    return program.parent if python.is_relative_to(program / PYTHON_FOLDER) else None


def kept_inside(runtime_root: Path, settings_file: Path) -> str | None:
    """Why the installed program must not start, or None.

    Recordings and settings must not be in the folder that an update or the removal
    replaces. However the program is started, this is asked first.
    """
    program = program_folder()
    if program is None:
        return None
    for what, place in (("The folder for your recordings", runtime_root),
                        ("Your settings file", settings_file)):
        try:
            inside = place.resolve().is_relative_to(program)
        except OSError:
            inside = False
        if inside:
            return (f"{what} is set to a place inside the program folder:\n{place}\n\n"
                    "Nothing was started, because an update or the removal of the program "
                    f"replaces what is in that folder.\n\nChoose a place outside\n{program}\n"
                    "and start it again.")
    return None


def being_maintained() -> bool:
    """Whether the Windows installer installs, updates or removes this program right now.

    Only the program it installed asks: one started from the source folder is not what
    the installer replaces.
    """
    return program_folder() is not None and mutex_exists(MAINTENANCE_MUTEX)


def mutex_exists(name: str) -> bool:
    import ctypes

    kernel = ctypes.windll.kernel32
    kernel.OpenMutexW.restype = ctypes.c_void_p
    handle = kernel.OpenMutexW(SYNCHRONIZE, False, name)
    if not handle:
        return False
    kernel.CloseHandle(ctypes.c_void_p(handle))
    return True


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
