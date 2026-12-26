"""Closing the program and changing its settings, from the page.

These routes work on this computer only, like recording: nobody ends the program or
changes what it does from another device.

Nothing here cuts off a recording. Closing is refused while one is running; the page then
asks, stops and saves it, and closes afterwards. Work on a transcript can be interrupted,
but only after the page asked: it is tried again the next time, as often as the settings
allow. Once the end is decided, no recording and no such work starts any more.
"""

from __future__ import annotations

import logging
import os
import secrets
import subprocess
import threading
import time
import tomllib
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from local_call_assistant import settings
from local_call_assistant.config import Config, config_path, load_config
from local_call_assistant.storage.atomic import create_new_text
from local_call_assistant.desktop import shortcuts
from local_call_assistant.web.auth import Gate
from local_call_assistant.web.service import RequestError, Service

if TYPE_CHECKING:
    from local_call_assistant.web.server import Handler, PageServer

RECORDING_STATES = frozenset({"recording", "paused", "saving"})
RECORDING, WORKING = "recording", "working"
QUIT, RESTART, CLOSED = "quit", "restart", "closed"
WATCH_SECONDS = 1.0
# Without any open page for this long, and with nothing to do, the program ends.
CLOSED_SECONDS = 20.0
# How long the first window may take to appear before that counts.
FIRST_PAGE_SECONDS = 120.0
ANSWER_FIRST_SECONDS = 0.3
CLOSING = "Call Assistant is closing. Start it again to record."
CUT_OFF = ("that work is cut off. It is tried again the next time, unless it was tried too "
           "often before")

logger = logging.getLogger(__name__)


class Busy(RequestError):
    """Something is running that the request would cut off."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message, 409)
        self.reason = reason


class Controls:
    def __init__(self, server: PageServer, service: Service, gate: Gate, *,
                 desktop: bool = False, notice: str = "",
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.server, self.service, self.gate = server, service, gate
        # Started from the desktop icon: it can start itself again, and it ends with its window.
        self.desktop = desktop
        self.notice = notice
        self.outcome: str | None = None  # why the program is ending, once it is
        # Another one each time the page starts: a window sees that the program it
        # waited for after new settings is the new one, not the old one still answering.
        self.started = secrets.token_hex(8)
        self.ends_with_window = False
        self._clock = clock
        # Deciding to end, starting a recording and starting work on a transcript take
        # this lock, so that nothing starts between "nothing is running" and the end.
        self._lock = threading.RLock()
        service.start_recording = self._admitted(service.start_recording)
        service.worker.add = self._unless_closing(service.worker.add)

    def _admitted(self, start: Callable[..., Any]) -> Callable[..., Any]:
        def admitted(*args: Any, **kwargs: Any) -> Any:
            with self._lock:
                if self.outcome is not None:
                    raise RequestError(CLOSING, 409)
                return start(*args, **kwargs)

        return admitted

    def _unless_closing(self, add: Callable[[str], None]) -> Callable[[str], None]:
        def add_unless_closing(job_id: str) -> None:
            with self._lock:
                if self.outcome is None:
                    add(job_id)  # otherwise the next start takes it up (Service.prepare)

        return add_unless_closing

    # ----- what is going on ----------------------------------------------------
    def state(self) -> dict[str, Any]:
        return {"desktop": self.desktop, "notice": self.notice, "busy": self.busy(),
                "ends_with_window": self.ends_with_window, "started": self.started}

    def busy(self) -> str | None:
        if self.service.recorder_status()["state"] in RECORDING_STATES:
            return RECORDING
        working_on, waiting = self.service.worker.busy_with()
        return WORKING if working_on or waiting else None

    def _may_interrupt(self, anyway: bool, recording: str, working: str) -> None:
        busy = self.busy()
        if busy == RECORDING:
            raise Busy(RECORDING, recording)  # never, whatever the request says
        if busy == WORKING and not anyway:
            raise Busy(WORKING, working)

    # ----- ending ----------------------------------------------------------------
    def quit(self, anyway: bool) -> None:
        with self._lock:
            self._may_interrupt(
                anyway, "A recording is running. Stop and save it first.",
                f"A transcript or summary is still being written. If you close now, {CUT_OFF}.")
            self._end(QUIT)

    def _end(self, outcome: str) -> None:
        with self._lock:
            if self.outcome is not None:
                return
            self.outcome = outcome
        threading.Thread(target=self._shut_down, name="lca-end", daemon=True).start()

    def _shut_down(self) -> None:
        time.sleep(ANSWER_FIRST_SECONDS)  # the request that asked for it gets its answer
        self.server.streams.end_all()  # a page that stays open connects to what comes next
        self.server.shutdown()

    def watch(self) -> None:
        """End the program once its last page is closed and nothing is left to do."""
        self.ends_with_window = True
        threading.Thread(target=self._watch, name="lca-watch", daemon=True).start()

    def _watch(self) -> None:
        started, seen, alone_since = self._clock(), False, None
        while self.outcome is None:
            time.sleep(WATCH_SECONDS)
            now = self._clock()
            pages = self.server.streams.count()
            seen = seen or pages > 0
            if pages or self.busy() is not None:
                alone_since = None
            elif seen or now - started >= FIRST_PAGE_SECONDS:
                alone_since = now if alone_since is None else alone_since
                if now - alone_since >= CLOSED_SECONDS:
                    with self._lock:  # looked at again, with no recording able to start
                        if not self.server.streams.count() and self.busy() is None:
                            self._end(CLOSED)

    # ----- settings --------------------------------------------------------------
    def settings(self) -> dict[str, Any]:
        return {**settings.describe(self._settings_now()), "shortcuts": shortcuts.state()}

    def _settings_now(self) -> Config:
        """The settings file as it is now, not as it was when the program started.

        Work on a recording reads the file each time (web/worker.py), so a change made
        in an editor counts for the next recording. What the page says, above all where
        the sound of a recording goes, has to be what happens.
        """
        root = self.service.config.runtime_root
        try:
            if not config_path(root).exists():
                return self.service.config
            return load_config(root)
        except (ValueError, TypeError, AttributeError, tomllib.TOMLDecodeError, OSError):
            return self.service.config  # with a mistake in the file nothing is processed

    def _runs_on_older(self, now: Config) -> bool:
        """Whether the file says something the running program does not know yet, such
        as who writes the summaries: the page then names one and the work uses another."""
        runs, says = settings.describe(self.service.config), settings.describe(now)
        return any(runs[part] != says[part]
                   for part in ("values", "transcription_elsewhere", "other_summaries"))

    def save_shortcuts(self, body: dict[str, Any]) -> dict[str, Any]:
        """Make or remove the icon on the desktop and the entry in the Start menu."""
        wanted = {place: body.get(place) for place in shortcuts.PLACES}
        if not all(isinstance(value, bool) for value in wanted.values()):
            raise RequestError("the request is malformed")
        try:
            return {"shortcuts": shortcuts.change(wanted)}
        except settings.SettingsError as error:
            raise RequestError(str(error), 409) from None

    def save_settings(self, body: dict[str, Any]) -> dict[str, Any]:
        values, anyway = body.get("values"), body.get("anyway", False)
        if not isinstance(values, dict) or not isinstance(anyway, bool):
            raise RequestError("the request is malformed")
        with self._lock:  # one save at a time, and nothing starts between check and end
            try:
                # Against the file as it is now, which is what the page showed: a change
                # made in an editor meanwhile can be taken back here too.
                now = self._settings_now()
                changes = settings.changes_from(values, now)
                # Whether a new start is needed is a question of its own: the program
                # runs with the settings it started with, and the file may say something
                # else by now, with nothing left to write.
                if not changes and not self._runs_on_older(now):
                    return {"restart": None}
                if self.desktop:  # it starts itself again, which would end what is running
                    self._may_interrupt(
                        anyway, "A recording is running. Stop and save it first, then change "
                        "the settings.", "A transcript or summary is being written. Saving "
                        f"starts the program again, and {CUT_OFF}.")
                if changes:
                    settings.save(self.service.config.runtime_root, changes)
            except settings.SettingsError as error:
                raise RequestError(str(error), 409) from None
            if not self.desktop:
                return {"restart": "by hand"}
            self._end(RESTART)
            return {"restart": "now"}

    def open_settings_file(self) -> dict[str, Any]:
        """Show the settings file in the editor every Windows has."""
        path = config_path(self.service.config.runtime_root)
        with self._lock:  # not while settings are being saved
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                create_new_text(path, settings.NEW_FILE_HEADER)  # never over a file
        opened = False
        if os.name == "nt":
            try:
                subprocess.Popen(["notepad.exe", str(path)], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                opened = True
            except OSError as error:
                logger.warning("the settings file could not be opened: %s", error.strerror)
        return {"file": str(path), "opened": opened}


# ----- routes ------------------------------------------------------------------

def _controls(handler: Handler) -> Controls:
    controls = handler.server.controls
    if controls is None:
        raise RequestError("there is no such page", 404)
    return controls


def _flag(body: dict[str, Any], name: str) -> bool:
    value = body.get(name, False)
    if not isinstance(value, bool):
        raise RequestError("the request is malformed")
    return value


def _answer(handler: Handler, act: Callable[[], dict[str, Any] | None]) -> None:
    """Answer with the result, or with the reason and what is in the way."""
    try:
        result = act()
    except Busy as busy:
        handler._json({"error": str(busy), "reason": busy.reason}, busy.status)
        return
    handler._json(result or {})


def get_state(handler: Handler) -> None:
    handler._json(_controls(handler).state())


def post_quit(handler: Handler) -> None:
    body, controls = handler._body(), _controls(handler)
    _answer(handler, lambda: controls.quit(_flag(body, "anyway")))


def post_code(handler: Handler) -> None:
    """A code that signs one more window in, for the desktop icon when the program runs."""
    handler._body()
    handler._json({"code": _controls(handler).gate.new_code()})


def get_settings(handler: Handler) -> None:
    handler._json(_controls(handler).settings())


def post_settings(handler: Handler) -> None:
    body, controls = handler._body(), _controls(handler)
    _answer(handler, lambda: controls.save_settings(body))


def post_shortcuts(handler: Handler) -> None:
    body, controls = handler._body(), _controls(handler)
    handler._json(controls.save_shortcuts(body))


def post_open_settings_file(handler: Handler) -> None:
    handler._body()
    handler._json(_controls(handler).open_settings_file())


def get_file(handler: Handler, name: str) -> None:
    handler._static(name)


# (method, pattern, handler, only on this computer). All of them need a session.
ROUTE_SPECS = (
    ("GET", r"/static/(controls\.js|controls\.css)", get_file, False),
    ("GET", "/api/app", get_state, True),
    ("POST", "/api/app/quit", post_quit, True),
    ("POST", "/api/app/code", post_code, True),
    ("GET", "/api/app/settings", get_settings, True),
    ("POST", "/api/app/settings", post_settings, True),
    ("POST", "/api/app/settings/open-file", post_open_settings_file, True),
    ("POST", "/api/app/shortcuts", post_shortcuts, True),
)
