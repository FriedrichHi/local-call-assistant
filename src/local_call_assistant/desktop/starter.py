"""What a click on the icon does.

Not running yet: start the page and open its window. Already running: only bring the
window up, or open a new one if it was closed. Nothing is printed, because there is no
console; what goes wrong is said in a small window, in plain words.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import logging
import os
import subprocess
import sys
import time
import tomllib
import traceback
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from local_call_assistant.config import Config, config_path, load_config
from local_call_assistant.desktop import installed, window
from local_call_assistant.storage.filelock import JobLock
from local_call_assistant.web.app import (
    ALREADY_RUNNING, PAGE_LOCK_NAME, Desktop, serve, sign_in_address,
)
from local_call_assistant.web.auth import KEY_FILE_NAME
from local_call_assistant.web.controls import RECORDING, RESTART
from local_call_assistant.web.server import LOOPBACK

NAME = "Call Assistant"
STATE_FILE = "app.json"
LOG_FILE = "app.log"
MAX_LOG_BYTES = 200_000
ANSWER_SECONDS = 20.0   # how long a program that is just starting may take to answer
END_SECONDS = 30.0      # how long a program that was asked to end may take
RETRY_SECONDS = 0.4
REQUEST_SECONDS = 5.0
# Exit codes of --quit, for the scripts that update and remove the program.
ENDED, STILL_RECORDING, STILL_WORKING, NO_ANSWER = 0, 3, 4, 5
# What the launcher installed, by the name it is recorded under.
REQUIREMENTS = (("requirements_sha256", "requirements.txt"),
                ("gpu_requirements_sha256", "requirements-gpu.txt"))


class Refused(Exception):
    def __init__(self, status: int, answer: dict[str, object]) -> None:
        super().__init__(str(answer.get("error", status)))
        self.status, self.answer = status, answer


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="call-assistant", description=NAME)
    parser.add_argument("--home", help="runtime root (default: per-user app data folder)")
    parser.add_argument("--quit", action="store_true", help="ask the running program to end")
    parser.add_argument("--anyway", action="store_true",
                        help="with --quit: also when a transcript is being written")
    args = parser.parse_args(argv)
    home = Path(args.home) if args.home else None
    try:
        config = load_config(home)
    except (ValueError, TypeError, tomllib.TOMLDecodeError, OSError) as error:
        if not args.quit:  # asked by a script, which must not wait for a click on a window
            tell(_settings_mistake(home, error))
        return 2
    try:
        if args.quit:
            return ask_to_end(config, args.anyway)
        return run(config, home)
    except Exception:  # noqa: BLE001 - there is no console to show it on
        tell(f"{NAME} ran into a problem and has to close.\n\nThe details are in\n"
             f"{_log(config.runtime_root, traceback.format_exc())}")
        return 1


def run(config: Config, home: Path | None) -> int:
    if _setup_changed():
        return _hand_over_to_launcher()
    root, first, ports = config.runtime_root, True, []
    while True:
        state = root / STATE_FILE
        def started(port: int, state: Path = state) -> None:
            if ports and port != ports[-1]:
                window.close(root)  # that window only knows the old port; a new one opens
            ports.append(port)
            _write_state(state, port)

        # After new settings the page comes back on the port its window knows.
        desktop = Desktop(open_url=lambda address: window.open_page(address, root),
                          started=started, port=ports[-1] if ports else None)
        from local_call_assistant.cli import build_pipeline  # imports the whole program

        try:
            code = serve(config, build_pipeline(config), open_browser=first, desktop=desktop)
        finally:
            _remove_own(state)
        if code == ALREADY_RUNNING:
            return bring_up(config)
        if desktop.outcome != RESTART:
            window.close(root)  # no dead window stays behind, and no browser in the background
            return code
        first = False
        try:
            config = load_config(home)
        except (ValueError, TypeError, tomllib.TOMLDecodeError, OSError) as error:
            tell(_settings_mistake(home, error))
            return 2


def _settings_mistake(home: Path | None, error: Exception) -> str:
    from local_call_assistant.config import default_runtime_root

    return (f"The settings file has a mistake, so {NAME} cannot start.\n\n{error}\n\n"
            f"Open this file in Notepad and correct or delete the line:\n"
            f"{config_path(home or default_runtime_root())}")


# ----- when it is already running -------------------------------------------------

def bring_up(config: Config) -> int:
    """Show the page of the program that is already running."""
    deadline = time.monotonic() + ANSWER_SECONDS
    while True:
        port = running_port(config)
        try:
            code = _new_code(config, port)
        except (OSError, Refused):
            if time.monotonic() >= deadline:
                tell(f"{NAME} is already running but does not answer.\n\nWait a moment and "
                     "try again. If it stays like this, restart the computer, or end "
                     "\"pythonw\" in the Task Manager.")
                return 1
            time.sleep(RETRY_SECONDS)
            continue
        if not window.bring_to_front(config.runtime_root):
            address = sign_in_address(port, code) if code else f"http://{LOOPBACK}:{port}/"
            window.open_page(address, config.runtime_root)
        return 0


def running_port(config: Config) -> int:
    """The port of the running program; it can differ from the settings (see Desktop)."""
    try:
        port = json.loads((config.runtime_root / STATE_FILE).read_text(encoding="utf-8"))["port"]
    except (OSError, ValueError, KeyError, TypeError):
        return config.page.port
    return port if type(port) is int and 0 < port < 65536 else config.page.port


def _new_code(config: Config, port: int) -> str | None:
    """A code that signs a new window in. None from a version that has no such codes."""
    cookie = _sign_in(config, port)
    try:
        return str(_post(port, "/api/app/code", {}, cookie)[0]["code"])
    except Refused as refused:
        if refused.status == 404:
            return None
        raise


def _sign_in(config: Config, port: int) -> str:
    key = (config.runtime_root / KEY_FILE_NAME).read_text(encoding="ascii").strip()
    _, cookie = _post(port, "/api/sign-in", {"key": key}, None)
    if not cookie:
        raise Refused(403, {})
    return cookie


def _post(port: int, path: str, body: dict[str, object],
          cookie: str | None) -> tuple[dict[str, object], str | None]:
    """One request to the running program, as its own page would send it."""
    host = f"{LOOPBACK}:{port}"
    headers = {"Host": host, "Origin": f"http://{host}", "Content-Type": "application/json"}
    if cookie:
        headers["Cookie"] = cookie
    connection = http.client.HTTPConnection(LOOPBACK, port, timeout=REQUEST_SECONDS)
    try:
        connection.request("POST", path, json.dumps(body).encode("utf-8"), headers)
        response = connection.getresponse()
        try:
            answer = json.loads(response.read() or b"{}")
        except ValueError:
            answer = {}
        if response.status != 200 or not isinstance(answer, dict):
            raise Refused(response.status, answer if isinstance(answer, dict) else {})
        set_cookie = response.getheader("Set-Cookie")
        return answer, set_cookie.split(";")[0] if set_cookie else None
    finally:
        connection.close()


def ask_to_end(config: Config, anyway: bool) -> int:
    """End the running program, for an update or removal. Never while it records."""
    if not _is_running(config):
        return ENDED
    try:
        _post(running_port(config), "/api/app/quit", {"anyway": anyway},
              _sign_in(config, running_port(config)))
    except Refused as refused:
        if refused.status == 409:
            return STILL_RECORDING if refused.answer.get("reason") == RECORDING else STILL_WORKING
        return NO_ANSWER
    except OSError:
        return NO_ANSWER
    deadline = time.monotonic() + END_SECONDS
    while _is_running(config):
        if time.monotonic() >= deadline:
            return NO_ANSWER
        time.sleep(RETRY_SECONDS)
    return ENDED


def _is_running(config: Config) -> bool:
    lock = JobLock(config.runtime_root / "locks" / PAGE_LOCK_NAME)
    if not lock.acquire():
        return True
    lock.release()
    return False


# ----- the note about the running program -------------------------------------------

def _write_state(state: Path, port: int) -> None:
    state.write_text(json.dumps({"pid": os.getpid(), "port": port}), encoding="utf-8")


def _remove_own(state: Path) -> None:
    try:
        if json.loads(state.read_text(encoding="utf-8")).get("pid") == os.getpid():
            state.unlink()
    except (OSError, ValueError, AttributeError):
        pass


# ----- after an update ----------------------------------------------------------------

def _setup_changed() -> bool:
    """Whether the launcher has to look at its setup before the program can start.

    That is so when an update needs other packages than the ones it installed, and when
    a setup was cut off or the program is being set up or removed right now. Only when
    this runs from the environment the launcher made: then it knows what to do.
    """
    if not installed.from_launcher():
        return False
    # First, and whether or not the record can be read: a setup that was cut off.
    if (installed.app_folder() / installed.SETUP_FOLDER / installed.UNFINISHED_FILE).exists():
        return True
    recorded = installed.record()
    if recorded is None:
        return False
    launcher = installed.app_folder() / installed.LAUNCHER
    try:
        return any(recorded.get(key) != hashlib.sha256((launcher / name).read_bytes()).hexdigest()
                   for key, name in REQUIREMENTS)
    except OSError:
        return False


def _hand_over_to_launcher() -> int:
    script = installed.app_folder() / installed.LAUNCHER / "Start-CallAssistant.ps1"
    subprocess.Popen(["powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass",
                      "-WindowStyle", "Hidden", "-File", str(script)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    return 0


# ----- saying what went wrong -----------------------------------------------------------

def tell(message: str) -> None:
    """Show a message in a small window; on the console where there are no windows."""
    if os.name != "nt":
        print(message, file=sys.stderr)
        return
    import ctypes

    icon_warning, in_front = 0x30, 0x10000
    ctypes.windll.user32.MessageBoxW(None, message, NAME, icon_warning | in_front)


def _log(root: Path, text: str) -> Path:
    """Keep what went wrong, for a bug report. Never anything from a recording."""
    path = root / "logs" / LOG_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > MAX_LOG_BYTES:
            path.unlink()
        with path.open("a", encoding="utf-8") as log:
            log.write(f"{datetime.now().isoformat(timespec='seconds')}\n{text}\n")
    except OSError:
        logging.getLogger(__name__).warning("the log could not be written")
    return path
