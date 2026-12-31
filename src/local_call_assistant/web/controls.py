"""Closing the program and changing its settings, from the page.

These routes work on this computer only, like recording: nobody ends the program or
changes what it does from another device.

Nothing here cuts off a recording. Closing is refused while one is running; the page then
asks, stops and saves it, and closes afterwards. Work on a transcript can be interrupted,
but only after the page asked: it is tried again the next time, as often as the settings
allow. Once the end is decided, no recording and no such work starts any more.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import subprocess
import threading
import time
import tomllib
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from local_call_assistant import call_programs, settings, version
from local_call_assistant.config import LIVE_HELP_RULE_FILE, Config, config_path, load_config
from local_call_assistant.storage.atomic import create_new_text
from local_call_assistant.desktop import call_background, download, first_start, shortcuts, updates, window
from local_call_assistant.integrations import claude_cli
from local_call_assistant.live_help import checks, choices, list_file, sources
from local_call_assistant.web.auth import Gate, SignInLocked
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
SETTING_UP = "setup"
# The stages of live help in which a package for a call is open (OPEN_STAGES in page.js).
PACKAGE_OPEN = frozenset({"packing", "review", "searching"})
BESIDE_A_PACKAGE = ("End the package for the call first. Folders and the settings file are "
                    "not opened while a package is open.")
SETUP_RUNNING = ("The speech parts are being downloaded and set up. If you go on, that stops. "
                 "What is already downloaded is kept, and the setup goes on the next time.")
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
                 setup: first_start.FirstStart | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.server, self.service, self.gate = server, service, gate
        # The first start of the installed program (desktop/first_start.py), if this is it.
        self.setup = setup
        # Started from the desktop icon: it can start itself again, and it ends with its window.
        self.desktop = desktop
        self.show_page: Callable[[], None] | None = None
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
        self.download = download.name_download()
        self.speakers = download.SpeakerDownload(service.config.runtime_root)
        self.speech = download.SpeechDownload(self._call_work)
        self._checking = False
        self._selections = choices.Picks()
        self._list_revision = 0
        self._requests: list[str] = []
        self.updates = updates.Updates(self)
        self._offered: tuple[tuple[str, ...], list[claude_cli.Program]] | None = None
        self._numbers: list[int] = []
        service.start_recording = self._admitted(service.start_recording)
        service.worker.add = self._unless_closing(service.worker.add)

    def _admitted(self, start: Callable[..., Any]) -> Callable[..., Any]:
        def admitted(*args: Any, **kwargs: Any) -> Any:
            # Package selection and the consent written at start share this lock.
            # Keep the same order as _editing_list and the update checks.
            desk = getattr(self.service, "live_help", None)
            with desk._lock if desk else nullcontext(), self._lock:
                # A call comes first: neither a download nor a check holds it up.
                if self.outcome is not None:
                    raise RequestError(CLOSING, 409)
                if self.updates.phase == "updating":
                    raise RequestError(updates.UPDATING, 409)
                self.updates.interrupt(recording=True)
                self._list_revision += 1
                self._selections.clear()
                return start(*args, **kwargs)

        return admitted

    def _unless_closing(self, add: Callable[[str], None]) -> Callable[[str], None]:
        def add_unless_closing(job_id: str) -> None:
            with self._lock:
                # Not while the program closes, and not before its speech parts are set
                # up: the next start takes the recording up (Service.prepare).
                if (self.outcome is None and self.updates.phase != "updating"
                        and not (self.setup is not None and self.setup.held)):
                    add(job_id)

        return add_unless_closing

    def recording_now(self) -> bool:
        # Do not acquire the package lock from inside the controls lock.
        recorder = getattr(self.service, "recorder", None)
        status = recorder.status() if recorder else self.service.recorder_status()
        return status["state"] in RECORDING_STATES

    @contextmanager
    def work(self, path: str) -> Iterator[None]:
        # Reserve even before reading the body. An upload can spend minutes
        # arriving before there is anything in the worker queue.
        with self._lock:
            if self.updates.phase == "updating":
                raise RequestError(updates.UPDATING, 409)
            self._requests.append(path)
        try:
            yield
        finally:
            with self._lock:
                self._requests.remove(path)

    def admit_update(self, *, final: bool) -> None:
        # Keep disk reads out of both locks. Setup changes also reserve work.
        setup = self.setup
        needed = setup and (setup.held or setup.reason() is not None)
        desk = self.service.live_help
        with desk._lock if desk else nullcontext():
            # state() may read a rules file. Do that before the recording lock.
            package = desk and desk.state()["stage"] in PACKAGE_OPEN
            with self._lock:
                if self.outcome or self.updates.stop.is_set() or self.recording_now():
                    raise updates.Refused("Stop and save the recording first.")
                # The writer queues its transcript just after publishing idle.
                threads = {t.name for t in threading.enumerate()}
                if "lca-recorder" in threads:
                    raise updates.Refused("Wait for the recording to finish saving.")
                if "lca-live-transcript" in threads:
                    raise updates.Refused("Wait for the live text to finish.")
                if "/api/import" in self._requests:
                    raise updates.Refused("Wait for the upload to finish.")
                if any(self.service.worker.busy_with()):
                    raise updates.Refused("Wait for the transcript or summary to finish.")
                if package:
                    raise updates.Refused("End the package for the call first.")
                if setup and setup.running():
                    raise updates.Refused("Wait for setup to finish.")
                if needed:
                    raise updates.Refused("Set up the speech parts first.")
                if self._downloading():
                    raise updates.Refused("Wait for the model download to finish.")
                if self._checking:
                    raise updates.Refused("Wait for the check to finish.")
                if self._requests or self.service._card_busy.locked() or self.service._loading.locked():
                    raise updates.Refused("Wait for the current work to finish.")
                if final:
                    self.updates.phase = "updating"

    # ----- what is going on ----------------------------------------------------
    def state(self) -> dict[str, Any]:
        return {"desktop": self.desktop, "notice": self.notice, "busy": self.busy(),
                "ends_with_window": self.ends_with_window, "started": self.started,
                "version": version.in_words()}

    def busy(self) -> str | None:
        if self.recording_now():
            return RECORDING
        if self.setup is not None and self.setup.running():
            return SETTING_UP
        if self._downloading():
            return "download"
        if self._checking:
            return "checking"
        # A look for a new version is over in seconds and nothing is lost with it. It
        # neither asks before Quit nor turns an installer away.
        if self.updates.phase in ("get", "install", "updating"):
            return "update"
        working_on, waiting = self.service.worker.busy_with()
        return WORKING if working_on or waiting else None

    def _may_interrupt(self, anyway: bool, recording: str, working: str) -> None:
        busy = self.busy()
        if busy == RECORDING:
            raise Busy(RECORDING, recording)  # never, whatever the request says
        if busy == "update" and self.updates.phase != "updating" and not anyway:
            raise Busy(WORKING, "This stops the update and any work on a transcript or summary.")
        if busy == "checking":
            raise RequestError("Wait for the live help check to finish.", 409)
        if busy == "download" and not anyway:
            raise Busy(WORKING, "This stops the model download and any work on a transcript or summary.")
        if busy == SETTING_UP and not anyway:
            raise Busy(WORKING, SETUP_RUNNING)  # asked and answered like other work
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
            self.updates.close()
            self.download.cancel()
            self.speakers.cancel()
            self.speech.cancel()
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
            if pages or window.opening(self.service.config.runtime_root) or self.busy() is not None:
                alone_since = None
            elif seen or now - started >= FIRST_PAGE_SECONDS:
                alone_since = now if alone_since is None else alone_since
                if now - alone_since >= CLOSED_SECONDS:
                    with self._lock:  # looked at again, with no recording able to start
                        if not self.server.streams.count() and self.busy() is None:
                            self._end(CLOSED)

    def _downloading(self) -> bool:
        return (self.download.state()["running"] or self.speech.state()["running"]
                or self.speakers.running())

    def _call_work(self) -> bool:
        # The recorder can already say idle just before it queues the transcript.
        if any(t.name in ("lca-recorder", "lca-live-transcript") for t in threading.enumerate()):
            return True
        if self.recording_now():
            return True
        return any(self.service.worker.busy_with())

    def _available(self) -> None:
        if self.updates.phase == "updating":
            raise RequestError(updates.UPDATING, 409)
        if self.outcome is not None:
            raise RequestError(CLOSING, 409)
        if self._checking or self._downloading():
            raise RequestError("Wait for the check or download to finish, or cancel the download.", 409)

    def _before_call(self) -> None:
        self._available()
        if (self.recording_now()
                or self.setup is not None and self.setup.running()):
            raise RequestError("Finish the recording or setup first.", 409)

    def start_download(self, *, speakers: bool = False) -> dict[str, Any]:
        task = self.speakers if speakers else self.download
        with self._lock:
            self._before_call()
            reserved = task.reserve()
        # Outside the lock: a slow disk must not hold up a recording.
        return task.launch() if reserved else task.state()

    def start_speech(self, model: str, *, try_only: bool = False) -> dict[str, Any]:
        if not isinstance(model, str) or model not in settings.DOWNLOADABLE:
            raise RequestError("Choose a speech model from the download list.")
        with self._lock:
            self._before_call()
            if any(t.name == "lca-recorder" for t in threading.enumerate()):
                raise RequestError("Wait for the recording to finish saving.", 409)
            reserved = self.speech.reserve_model(model, try_only)
        return self.speech.launch() if reserved else self.speech.state()

    def check(self, action: str) -> dict[str, Any]:
        with self._lock:
            self._before_call()
            # A passive reminder must never stop someone starting a recording.
            active = action != "notice"
            if active:
                self._checking = True
        try:
            config = self.service.config
            if action == "trial":
                return {"message": checks.trial(config)}
            if action == "notice":
                return {"warn": checks.needs_attention(config)}
            saved = self._settings_now()
            if saved.live_help.rule_file != config.live_help.rule_file:
                result = checks.local(config, saved)
            else:
                result = checks.local(config)
            if (saved.live.model == config.live.model and config.live.model in settings.DOWNLOADABLE
                    and not settings.model_is_here(config.live.model)):
                result["lines"] = [
                    line.replace("The first live text downloads it.",
                                 "Settings can download it under Live text. Otherwise the first "
                                 "live text can download it without asking again.")
                    for line in result.get("lines", [])]
            return result
        except Exception:
            raise RequestError("Could not check live help. Check the settings file.", 409) from None
        finally:
            if active:
                with self._lock:
                    self._checking = False

    def _choices(self, config: Config) -> dict[str, Any]:
        try:
            current = claude_cli.discover(config.claude.command[0])[0]
            message = f"Claude found ({current.kind})."
        except claude_cli.ClaudeError as error:
            message = str(error)
        try:
            found = claude_cli.discover()
        except claude_cli.ClaudeError:
            found = []
        with self._lock:
            # New numbers for a changed list. An old tab cannot select the new
            # program at the same position, even after another tab refreshes.
            offer = (config.claude.command, found)
            if self._offered != offer:
                self._offered = offer
                self._numbers = [secrets.randbits(52) for _ in found]
            choices = [{"number": number, "kind": program.kind}
                       for number, program in zip(self._numbers, found)] if len(found) > 1 else []
        return {"message": message, "choices": choices}

    def _pick(self, config: Config, number: object) -> settings.Change:
        try:
            found = claude_cli.discover()
        except claude_cli.ClaudeError:
            found = []
        if (not _is_number(number) or len(found) < 2 or number not in self._numbers
                or self._offered != (config.claude.command, found)):
            raise RequestError("Open Settings again and choose a program from the current list.", 409)
        path = found[self._numbers.index(number)].path
        return settings.Change("claude", "command", [str(path)])

    # ----- settings --------------------------------------------------------------
    def settings(self) -> dict[str, Any]:
        now = self._settings_now()
        calls = self.service.calls
        found = set()
        if os.name == "nt":
            from local_call_assistant.capture.windows_sessions import found_programs
            found = found_programs()
        return {**settings.describe(now), "shortcuts": shortcuts.state(),
                "programs": call_programs.rows(now.programs, calls.seen.copy() if calls else {}, found),
                "watch_failed": bool(calls and (calls.window_failed or calls.watcher and calls.watcher.failed)),
                "startup": call_background.enabled(),
                "claude": self._choices(now), "download": self.download.state(),
                "speech": self.speech.state(), "speakers": self.speakers.state(),
                "needs_restart": self._runs_on_older(now),
                "setup": self.setup is not None, "ends_with_window": self.ends_with_window,
                "from_setup": self.setup.chosen() if self.setup is not None else {},
                "where": {"recordings": str(now.runtime_root),
                          "settings": str(config_path(now.runtime_root)),
                          "old_window": str(old) if (old := self._old_window()) else None,
                          "models": str(settings.model_cache()),
                          "parts": str(self.setup.parts) if self.setup is not None else None}}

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
        running = self.service.config
        if running.programs != now.programs or running.claude.command != now.claude.command:
            return True
        if (running.live, running.live_help) != (now.live, now.live_help):
            return True  # also what only the file can change, such as the list of clients
        runs, says = settings.describe(running), settings.describe(now)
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
        if (not isinstance(values, dict) or not isinstance(anyway, bool)
                or set(body) - {"values", "anyway", "program", "programs", "startup"}):
            raise RequestError("the request is malformed")
        with self._lock:  # one save at a time, and nothing starts between check and end
            try:
                # Against the file as it is now, which is what the page showed: a change
                # made in an editor meanwhile can be taken back here too.
                now = self._settings_now()
                changes = settings.changes_from(values, now)
                rules = now.programs
                if "programs" in body:
                    calls = self.service.calls
                    try:
                        lines = call_programs.changes(now.programs, body["programs"],
                                                      calls.seen.copy() if calls else {})
                        rules = call_programs.parse(lines)
                        if rules != now.programs:
                            changes.append(settings.Change("recording", "programs", lines))
                    except ValueError:
                        raise settings.SettingsError("Choose a program from the list.") from None
                speech = self.speech.state()
                if not now.homeserver.enabled:
                    for change in changes:
                        if change.key != "model":
                            continue
                        if speech["running"] and change.value == speech["model"]:
                            raise RequestError("Wait for the speech model to finish its try-out before saving.", 409)
                        if change.value in speech["unchecked"]:
                            raise RequestError("Try the speech model again before saving or choose another.", 409)
                if "program" in body:
                    changes.append(self._pick(now, body["program"]))
                # Whether a new start is needed is a question of its own: the program
                # runs with the settings it started with, and the file may say something
                # else by now, with nothing left to write.
                restart = bool(changes) or self._runs_on_older(now)
                if restart and (self.desktop or self.busy() == RECORDING):
                    self._may_interrupt(
                        anyway, "A recording is running. Stop and save it first, then change "
                        "the settings.", "A transcript or summary is being written. Saving "
                        f"starts the program again, and {CUT_OFF}.")
                start = values.get("call_start", now.call_start).strip()
                watches = call_programs.Choices(start, now.call_end, rules).watches()
                with _startup_change(body, watches):
                    if not restart:
                        return {"restart": None}
                    if changes:
                        settings.save(self.service.config.runtime_root, changes)
            except settings.SettingsError as error:
                raise RequestError(str(error), 409) from None
            if not self.desktop:
                return {"restart": "by hand"}
            self._end(RESTART)
            return {"restart": "now"}

    @contextmanager
    def _no_package(self) -> Iterator[None]:
        """Nothing private is put on the screen beside an open package for a call.

        The screen may be shared, and the file window lists recordings by name. The page
        hides these buttons then, but a second window only hears of the package at its
        next look. The desk's lock is kept until the window is asked for, so no package
        starts in between; it is taken before this object's own lock, never after it.
        """
        desk = self.service.live_help
        if desk is None:  # live help is switched off: there are no packages
            yield
            return
        with desk._lock:
            if desk.state()["stage"] in PACKAGE_OPEN:
                raise RequestError(BESIDE_A_PACKAGE, 409)
            yield

    @contextmanager
    def _editing_list(self) -> Iterator[Config]:
        desk = self.service.live_help
        with desk._lock if desk else nullcontext():
            if desk and desk.package_open():
                raise RequestError(BESIDE_A_PACKAGE, 409)
            with self._lock:
                self._before_call()
                # Never fall back to a previously configured destination on a parse error.
                yield load_config(self.service.config.runtime_root)

    def _list_generation(self) -> int:
        desk = self.service.live_help
        return self._list_revision + (desk._generation if desk else 0)

    def _select(self, body: dict[str, Any], session: str) -> dict[str, Any]:
        with self._editing_list() as config:
            generation = self._list_generation()
        client, kind = body["client"], body["kind"]
        if not session or not isinstance(client, str) or not client:
            raise list_file.Problem("Choose Mine or a client first.")
        paths = choices.browse(kind)
        with self._editing_list():
            if generation != self._list_generation():
                raise list_file.Problem(choices.EXPIRED)
        if len(paths) > sources.MAX_ROWS:
            raise list_file.Problem(sources.MALFORMED)
        for path in paths:
            sources.local_path(config, path, kind)
        with self._editing_list():
            if generation != self._list_generation():
                raise list_file.Problem(choices.EXPIRED)
            tokens = [self._selections.issue(
                choices.Choice(session, generation, client, kind, (p,))) for p in paths]
            return {"tokens": tokens, "names": [Path(p).name for p in paths]}

    def _resolve_picks(self, body: dict[str, Any], session: str,
                       generation: int) -> dict[str, choices.Choice]:
        picked = {}
        for row in body.get("sources", []):
            if isinstance(row, dict) and "token" in row:
                choice = self._selections.take(row.pop("token"), session, generation, row.get("client"))
                if row.get("kind") != choice.kind or "path" in row:
                    raise list_file.Problem(choices.EXPIRED)
                row["path"] = choice.paths[0]
                picked[row["id"]] = choice
        return picked

    def clients_and_sources(self, body: dict[str, Any], session: str = "") -> dict[str, Any]:
        try:
            if body.get("action") == "choose" and set(body) == {"action", "kind", "client"}:
                return self._select(body, session)
            with self._editing_list() as config:
                generation = self._list_generation()
                if body == {"action": "open"}:
                    return _open_list(config)
            # A slow drive or summary must not hold up recording. Check both guards again
            # before returning anything private or committing a prepared change.
            picked = self._resolve_picks(body, session, generation)
            result = sources.prepare(config, body)
            with self._editing_list() as now:
                if (now.live_help.rule_file != config.live_help.rule_file
                        or now.obsidian.inbox != config.obsidian.inbox):
                    raise list_file.Problem(list_file.CHANGED)
                if picked and generation != self._list_generation():
                    raise list_file.Problem(choices.EXPIRED)
                if isinstance(result, dict):
                    if picked:  # each preview and save needs a distinct token
                        result["tokens"] = {key: self._selections.issue(pick)
                                            for key, pick in picked.items()}
                    return result
                if result.path != list_file.location(now):
                    raise list_file.Problem(list_file.CHANGED)
                result.publish()
                self._list_revision += 1
                self._selections.clear()
                desk = self.service.live_help
                if desk:
                    desk.list_changed()
                running = self.service.config
                return {"needs_restart": (running.live_help != now.live_help
                                          or running.obsidian.inbox != now.obsidian.inbox)}
        except RequestError:
            raise
        except list_file.Problem as error:
            raise RequestError(str(error), 409) from None
        except Exception:
            # No exception from the filesystem, parser or child process goes to HTTP or logs.
            raise RequestError("Cannot use the list. Check the settings file and access.", 409) from None

    def open_settings_file(self) -> dict[str, Any]:
        """Show the settings file in the editor every Windows has."""
        path = config_path(self.service.config.runtime_root)
        with self._no_package():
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

    def _old_window(self) -> Path | None:
        """The browser folder of earlier versions, if one was left here.

        The program never deletes it: files of the user's own could be in there too.
        """
        folder = self.service.config.runtime_root / "window"
        return folder if (folder / "Local State").is_file() else None

    def open_folder(self, *, old_window: bool = False) -> dict[str, Any]:
        """Show the folder with the recordings, or the old browser folder, in Windows' own file window."""
        folder = self._old_window() if old_window else self.service.config.runtime_root
        if folder is None:
            raise RequestError("That folder is no longer there.", 404)
        opened = False
        with self._no_package():
            if os.name == "nt" and folder.is_dir():
                try:
                    os.startfile(folder)  # noqa: S606 - the program's own folder, never a path from a request
                    opened = True
                except OSError as error:
                    logger.warning("the folder could not be opened: %s", error.strerror)
        return {"folder": str(folder), "opened": opened}

    # ----- the first start -------------------------------------------------------------
    def _first_start(self) -> first_start.FirstStart:
        if self.setup is None:
            raise RequestError("there is no such page", 404)
        return self.setup

    def setup_state(self) -> dict[str, Any]:
        return {**self._first_start().state(), "ends_with_window": self.ends_with_window}

    def start_setup(self, body: dict[str, Any]) -> dict[str, Any]:
        """Start what the summary showed, or (again) once more what was confirmed before."""
        setup = self._first_start()
        again = body.get("again") is True
        model, card, megabytes = body.get("model"), body.get("graphics_card"), body.get("megabytes")
        # The download the page showed comes with the yes; without it nothing starts.
        if not again and (not isinstance(model, str) or not isinstance(card, bool)
                          or not _is_number(megabytes)):
            raise RequestError("the request is malformed")
        # Again means one run: the one this window showed when it failed.
        if again and not _is_number(body.get("run")):
            raise RequestError("the request is malformed")
        with self._lock:  # not once the end is decided
            self._available()
            run = setup.again(body["run"]) if again else setup.begin(model, card, megabytes)
        if self.updates.enabled and not self.updates.data["asked"]:
            try:
                self.updates.preference(None)
            except updates.Refused:
                pass  # setup still works and daily checks stay off
        return {"run": run}

    def stop_setup(self, body: dict[str, Any]) -> dict[str, Any]:
        """Stop the run this window shows. Another run is not this window's to stop."""
        if not _is_number(body.get("run")):
            raise RequestError("the request is malformed")
        return {"stopped": self._first_start().stop(body["run"])}

    def finish_setup(self) -> dict[str, Any]:
        """Start again with the new parts, once everything is there."""
        setup = self._first_start()
        with self._lock:
            if setup.running() or setup.reason() is not None:
                raise RequestError("the setup is not finished yet", 409)
            if not setup.held:
                return {"restart": None}  # nothing was held back, so nothing has to start again
            if not self.desktop:
                return {"restart": "by hand"}
            self._available()
            self._end(RESTART)
            return {"restart": "now"}


# ----- routes ------------------------------------------------------------------

def _is_number(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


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


@contextmanager
def _startup_change(body: dict[str, Any], watches: bool) -> Iterator[None]:
    """A refused settings file must not leave a new startup entry behind."""
    before, legacy = call_background.registration()
    if "startup" not in body and not before:
        yield
        return
    wanted = body.get("startup", watches)
    if before is None or type(wanted) is not bool:
        raise settings.SettingsError("Start with Windows needs the installed program.")
    if wanted and not watches:
        raise settings.SettingsError("Choose Ask me for at least one program first.")
    if wanted is before and not legacy:
        yield
        return
    try:
        call_background.change(wanted)
    except (ValueError, OSError):
        raise settings.SettingsError("Could not change Start with Windows.") from None
    try:
        yield
    except Exception:
        try:
            call_background.change(before, legacy=legacy)
        except (ValueError, OSError):
            raise settings.SettingsError("Save failed. Check Start with Windows again.") from None
        raise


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


def get_updates(handler: Handler) -> None:
    handler._json(_controls(handler).updates.state())


def post_updates(handler: Handler) -> None:
    manager = _controls(handler).updates
    try:
        length = handler._length()
        if length > 256:
            raise RequestError("The request is too large.", 413)
        raw = handler.rfile.read(length)
        if len(raw) != length:
            raise ValueError
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=updates.manifest.unique)
        if type(body) is not dict:
            raise ValueError
        action = body.get("action")
        if action == "daily" and set(body) == {"action", "yes"} and type(body["yes"]) is bool:
            manager.preference(body["yes"])
        elif action == "check" and set(body) == {"action"}:
            manager.start(action)
        elif (action in ("get", "later", "cancel", "install")
              and set(body) == ({"action", "offer", "wait"} if action == "install" else {"action", "offer"})
              and type(body["offer"]) is int and 0 < body["offer"] < 2**53
              and type(body.get("wait", False)) is bool):
            manager.start(action, body["offer"], body.get("wait", False))
        else:
            raise ValueError
    except RequestError:
        raise
    except (ValueError, RecursionError):
        raise RequestError("The request is malformed.") from None
    except updates.Refused as error:
        raise RequestError(str(error), 409) from None
    except OSError:
        raise RequestError("The update could not start.", 409) from None
    handler._json(manager.state())


def post_quit(handler: Handler) -> None:
    body, controls = handler._body(), _controls(handler)

    def end() -> dict[str, bool]:
        visible = window.is_open(controls.service.config.runtime_root)
        controls.quit(_flag(body, "anyway"))
        return {"window": True} if visible else {}

    _answer(handler, end)


def post_show(handler: Handler) -> None:
    # A second desktop click must reach the server that owns the pipes. A
    # page session alone cannot summon a window on the user's desktop.
    controls = _controls(handler)
    key = handler._body().get("key")
    try:
        if not (controls.show_page and isinstance(key, str) and controls.gate.sign_in(key)):
            raise RequestError("The desktop launcher is required.", 403)
    except SignInLocked:
        raise RequestError("Try again later.", 429) from None
    with controls._lock:
        if controls.outcome is not None:
            raise RequestError(CLOSING, 409)
        controls.show_page()
    handler._json({})


def post_code(handler: Handler) -> None:
    """A code that signs one more window in, for the desktop icon when the program runs."""
    handler._body()
    handler._json({"code": _controls(handler).gate.new_code()})


def get_settings(handler: Handler) -> None:
    handler._json(_controls(handler).settings())


def post_settings(handler: Handler) -> None:
    body, controls = handler._body(), _controls(handler)
    _answer(handler, lambda: controls.save_settings(body))


def _open_list(config: Config) -> dict[str, Any]:
    path = list_file.location(config)
    if list_file.entry(path) is None:
        raise RequestError("There is no file yet.", 409)
    if os.name == "nt" and path.name == LIVE_HELP_RULE_FILE:
        # No private name on a command line. A custom filename gets the manual fallback.
        editor = Path(os.environ["SystemRoot"]) / "System32" / "notepad.exe"
        try:
            subprocess.Popen([str(editor), LIVE_HELP_RULE_FILE], cwd=path.parent,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        except OSError:
            return {"opened": False, "file": str(path)}
        return {"opened": True}
    return {"opened": False, "file": str(path)}


def post_sources(handler: Handler) -> None:
    try:
        if handler._only("Content-Type") != "application/json":
            raise ValueError
        length = handler._length()
        if length > list_file.MAX_BYTES:
            raise RequestError("The list is too large for this page.", 413)
        raw = handler.rfile.read(length)
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=updates.manifest.unique)
        if len(raw) != length or type(body) is not dict:
            raise ValueError
    except RequestError:
        raise
    except (ValueError, RecursionError):
        raise RequestError("The request is malformed.") from None
    handler._json(_controls(handler).clients_and_sources(body, handler._session_id()))


def post_check(handler: Handler, action: str) -> None:
    if handler._body():
        raise RequestError("the request is malformed")
    handler._json(_controls(handler).check(action))


def get_download(handler: Handler, kind: str = "download") -> None:
    controls = _controls(handler)
    handler._json((controls.speakers if kind == "speakers" else controls.download).state())


def post_download(handler: Handler, kind: str = "download") -> None:
    body, controls = handler._body(), _controls(handler)
    if not body:
        handler._json(controls.start_download(speakers=kind == "speakers"))
    elif set(body) == {"cancel"} and _is_number(body["cancel"]):
        task = controls.speakers if kind == "speakers" else controls.download
        handler._json(task.cancel(body["cancel"]))
    else:
        raise RequestError("the request is malformed")


def get_speech(handler: Handler) -> None:
    handler._json(_controls(handler).speech.state())


def post_speech(handler: Handler) -> None:
    body, controls = handler._body(), _controls(handler)
    if set(body) == {"model"}:
        handler._json(controls.start_speech(body["model"]))
    elif set(body) == {"retry"}:
        handler._json(controls.start_speech(body["retry"], try_only=True))
    elif set(body) == {"cancel"} and _is_number(body["cancel"]):
        handler._json(controls.speech.cancel(body["cancel"]))
    else:
        raise RequestError("the request is malformed")


def post_shortcuts(handler: Handler) -> None:
    body, controls = handler._body(), _controls(handler)
    handler._json(controls.save_shortcuts(body))


def post_open_settings_file(handler: Handler) -> None:
    handler._body()
    handler._json(_controls(handler).open_settings_file())


def _setup_answer(handler: Handler, act: Callable[[], dict[str, Any]]) -> None:
    """Answer with the result, or with what went wrong in the shape the page shows."""
    try:
        handler._json(act())
    except first_start.SetupError as error:
        handler._json({"error": error.problem.what, "problem": asdict(error.problem)}, 409)


def get_setup(handler: Handler) -> None:
    handler._json(_controls(handler).setup_state())


def post_setup_start(handler: Handler) -> None:
    body, controls = handler._body(), _controls(handler)
    _setup_answer(handler, lambda: controls.start_setup(body))


def post_setup_stop(handler: Handler) -> None:
    body, controls = handler._body(), _controls(handler)
    _setup_answer(handler, lambda: controls.stop_setup(body))


def post_setup_finish(handler: Handler) -> None:
    handler._body()
    handler._json(_controls(handler).finish_setup())


def post_open_folder(handler: Handler) -> None:
    old_window = handler._body().get("old_window") is True
    handler._json(_controls(handler).open_folder(old_window=old_window))


def get_file(handler: Handler, name: str) -> None:
    handler._static(name)


# (method, pattern, handler, only on this computer). All of them need a session.
ROUTE_SPECS = (
    ("GET", r"/static/(controls\.js|controls\.css|sources\.js|setup\.js|setup\.css|updates\.js)", get_file, False),
    ("GET", "/api/app", get_state, True),
    ("GET", "/api/app/updates", get_updates, True),
    ("POST", "/api/app/updates", post_updates, True),
    ("POST", "/api/app/quit", post_quit, True),
    ("POST", "/api/app/show", post_show, True),
    ("POST", "/api/app/code", post_code, True),
    ("GET", "/api/app/settings", get_settings, True),
    ("POST", "/api/app/settings", post_settings, True),
    ("POST", "/api/app/settings/sources", post_sources, True),
    ("POST", "/api/app/settings/open-file", post_open_settings_file, True),
    ("POST", r"/api/app/settings/(check|trial|notice)", post_check, True),
    ("GET", r"/api/app/settings/(download|speakers)", get_download, True),
    ("POST", r"/api/app/settings/(download|speakers)", post_download, True),
    ("GET", "/api/app/settings/speech", get_speech, True),
    ("POST", "/api/app/settings/speech", post_speech, True),
    ("POST", "/api/app/shortcuts", post_shortcuts, True),
    ("POST", "/api/app/open-folder", post_open_folder, True),
    ("GET", "/api/app/setup", get_setup, True),
    ("POST", "/api/app/setup/start", post_setup_start, True),
    ("POST", "/api/app/setup/stop", post_setup_stop, True),
    ("POST", "/api/app/setup/finish", post_setup_finish, True),
)
