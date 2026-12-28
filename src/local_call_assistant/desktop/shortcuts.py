"""The icon on the desktop and the entry in the Start menu, switched on and off from the page.

Only where the Windows launcher set the program up. Its script Set-Shortcuts.ps1 is
what makes and removes them, here as during the setup, so there is one way they are made.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from local_call_assistant.desktop import installed
from local_call_assistant.settings import SettingsError

SCRIPT = "Set-Shortcuts.ps1"
PLACES = ("desktop", "start_menu")
SCRIPT_SECONDS = 60
NAME_TAKEN = 3  # exit code of the script: an icon with this name belongs to something else


def state() -> dict[str, bool] | None:
    """Which of the two exist. None where the launcher did not set the program up."""
    recorded = installed.record()
    if recorded is None:
        return None
    made = recorded.get("shortcuts")
    made = made if isinstance(made, dict) else {}
    return {place: _exists(made.get(place)) for place in PLACES}


def _exists(path: object) -> bool:
    return isinstance(path, str) and bool(path) and Path(path).is_file()


def change(wanted: dict[str, bool]) -> dict[str, bool]:
    if installed.record() is None:
        raise SettingsError("The icons belong to the Windows launcher, and this program "
                            "was not started from it.")
    script = installed.app_folder() / installed.LAUNCHER / SCRIPT
    command = ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
               "-ExecutionPolicy", "Bypass", "-File", str(script),
               *(part for place, switch in zip(PLACES, ("-Desktop", "-StartMenu"))
                 for part in (switch, str(int(wanted[place]))))]
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=SCRIPT_SECONDS, check=False,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SettingsError("The icons could not be changed.") from error
    now = state()
    if done.returncode == NAME_TAKEN:
        raise SettingsError("An icon with the name of Call Assistant exists already and "
                            "belongs to something else, so it was left as it is. Rename or "
                            "delete that icon, then tick the box again.")
    if done.returncode != 0 or now is None:
        raise SettingsError("The icons could not be changed.")
    return now
