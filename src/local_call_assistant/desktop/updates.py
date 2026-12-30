"""One update at a time. Only reservation and final admission use the recording lock."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Any

from local_call_assistant.config import config_path
from local_call_assistant.desktop import installed, update_files as files, update_manifest as manifest
from local_call_assistant.desktop.update_transport import Transport, remaining
from local_call_assistant.storage.atomic import atomic_write_text
from local_call_assistant.version import VERSION, in_words

if TYPE_CHECKING:
    from local_call_assistant.desktop.first_start import FirstStart
    from local_call_assistant.web.controls import Controls

RELEASES = f"https://github.com/{manifest.REPOSITORY}/releases"
DAY = 86400
HANDOVER = 180
NOT_READY = "Updates are not set up in this version."
UPDATING = "The program is being updated."
UNKNOWN = "The program cannot tell whether the update went through."
FAILED = (f"The update did not go through. Version {in_words()} is running. "
          "Your recordings and settings were not changed.")
STALE = "That update is no longer available. Check again."
RESULTS = {
    "none": "No check yet.", "current": "No newer version was found.",
    "available": "A newer version is available.", "failed": "The check did not finish safely. Try again.",
    "stopped": "The check stopped for a recording.", "cancelled": "The check stopped.",
}
DEFAULTS = dict(daily=None, asked=False, last=0, result="none", highest="", digest="", later="")


class Refused(Exception):
    """Only fixed messages suitable for the page."""


def history(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text("utf-8"), object_pairs_hook=manifest.unique)
    except FileNotFoundError:
        return DEFAULTS.copy()
    if (type(data) is not dict or data.keys() != DEFAULTS.keys()
            or type(data["daily"]) not in (bool, type(None)) or type(data["asked"]) is not bool
            or type(data["last"]) is not int or not 0 <= data["last"] < 10**11
            or data["result"] not in RESULTS):
        raise ValueError
    for field in ("later", "highest"):
        if data[field] != "":
            manifest.number(data[field])
    if data["highest"] or data["digest"] != "":
        if not re.fullmatch(manifest.DIGEST, data["digest"]):
            raise ValueError
        manifest.number(data["highest"])
    return data


def result(note: Path) -> str:
    try:
        raw = note.read_text("utf-8")
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeError):
        return UNKNOWN
    try:
        info = json.loads(raw, object_pairs_hook=manifest.unique)
        if (info.keys() != {"from", "to", "time", "digest"} or type(info["time"]) is not int
                or not 0 < info["time"] <= time.time()
                or not re.fullmatch(manifest.DIGEST, info["digest"])
                or manifest.number(info["from"], stable=False) >= manifest.number(info["to"])):
            return UNKNOWN
        if VERSION == info["to"]:
            return f"Updated to {VERSION}."
        return FAILED if VERSION == info["from"] else UNKNOWN
    except (ValueError, TypeError, AttributeError, RecursionError):
        return UNKNOWN


def parts_size(record: dict[str, Any], offer: dict[str, Any], setup: FirstStart | None = None) -> int:
    gpu = record.get("gpu_requirements_sha256")
    changed = gpu is not None and gpu != offer["gpu_requirements_sha256"]
    if not changed and record.get("requirements_sha256") == offer["requirements_sha256"]:
        return 0
    if gpu is not None and setup is not None:
        changed = not setup.gpu_here(record, fresh=True, offered=offer["gpu_requirements_sha256"])
    if changed:
        return offer["parts_megabytes"] + offer["gpu_megabytes"]
    return offer["parts_megabytes"]


class Updates:
    def __init__(self, controls: Controls, *, key: bytes = manifest.PUBLIC_KEY,
                 transport: Transport | None = None, releases: str = RELEASES,
                 local: Path | None = None) -> None:
        self.controls = controls
        self.program = installed.program_folder()
        self.key, self.transport, self.releases = key, transport or Transport(), releases
        self.local = local
        self.enabled = (self.program is not None and len(key) == 32 and any(key)
                        and key not in manifest.EXAMPLES)
        self.data = DEFAULTS.copy()
        self._write = threading.Lock()
        self.closed = threading.Event()
        self._held: list[ExitStack] = []
        self.stop = threading.Event()
        self.phase = self.message = self.outcome = ""
        self.offer: dict[str, Any] = {}
        self.ticket = self.parts = 0
        self.ready: Path | None = None
        self.progress = [0]
        self.interrupted = False
        self.broken = False
        if self.program is None:
            return
        self.root = controls.service.config.runtime_root
        settings = config_path(self.root)
        self.store = settings.with_name("updates.json")
        self.note = self.store.with_name("update-attempt.json")
        try:
            if settings in (self.store, self.note):
                raise ValueError
            self.data = history(self.store)
            self.outcome = result(self.note)
            if self.outcome:
                self.note.unlink(missing_ok=True)
        except Exception:
            self.enabled = False
            self.broken = True
        try:
            directory = self._directory()
            with files.pin(directory):
                files.clean(directory)
        except (OSError, RuntimeError):
            pass  # download checks the folder again before creating anything

    def _directory(self) -> Path:
        assert self.program is not None
        return files.folder(self.program, self.root, self.local)

    def save(self, **changes: Any) -> None:
        # Never take this mutex from recording admission. A stalled fsync only
        # delays the update and other changes to update preferences.
        with self._write:
            data = self.data | changes
            try:
                self.store.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_text(self.store, json.dumps(data))
            except OSError:
                raise Refused("The update settings could not be saved.") from None
            self.data = data

    def state(self) -> dict[str, Any]:
        with self.controls._lock:
            data, offer = self.data, self.offer
            setup = self.controls.setup
            state = dict(installed=self.program is not None, enabled=self.enabled,
                         question=self.enabled and not data["asked"], daily=data["daily"] is True,
                         setup=bool(setup and setup.held), last=data["last"],
                         result=RESULTS[data["result"]], outcome=self.outcome,
                         phase=self.phase, message=self.message)
            if self.broken:
                state["message"] = "The update settings could not be read."
            elif not self.enabled:
                state["message"] = NOT_READY
            if offer and offer["version"] != data["later"]:
                state.update(offer=self.ticket, version=offer["version"], size=offer["size"],
                             changes=offer["changes"], parts=self.parts, ready=self.ready is not None,
                             received=self.progress[0])
            return state

    def interrupt(self, recording: bool = False) -> None:
        if self.phase in ("check", "get", "install"):
            self.interrupted |= recording
            self.stop.set()

    def close(self) -> None:
        self.closed.set()
        self.interrupt()

    def schedule(self) -> None:
        if self.enabled:
            try:
                threading.Thread(target=self._daily, daemon=True).start()
            except RuntimeError:
                self.message = "Daily checks could not start. You can still check by hand."

    def _daily(self) -> None:
        while not self.closed.wait(60 + secrets.randbelow(240)):
            try:
                self.start("check", automatic=True)
            except Refused:
                continue

    def preference(self, value: bool | None) -> None:
        if self.program is None or self.broken:
            raise Refused(NOT_READY)
        if self.phase == "updating" or self.closed.is_set():
            raise Refused(UPDATING)
        if value is None:
            self.save(asked=True)
        else:
            if not value and self.phase == "check":
                self.interrupt()
            self.save(asked=True, daily=value)

    def start(self, action: str, ticket: int = 0, acknowledged: bool = False,
              *, automatic: bool = False) -> None:
        c = self.controls
        with c._lock:
            if not self.enabled:
                raise Refused(NOT_READY)
            if self.closed.is_set() or c.outcome or self.phase == "updating":
                raise Refused(UPDATING)
            if automatic and (self.data["daily"] is not True or time.time() - self.data["last"] < DAY
                              or c.setup and c.setup.held):
                return
            if action != "check" and (ticket != self.ticket or not self.offer
                                      or self.offer["version"] == self.data["later"]):
                raise Refused(STALE)
            if action == "cancel" and self.phase == "get":
                self.interrupt()
                return
            if self.phase:
                raise Refused("Wait for the update to finish.")
            if c.recording_now():
                raise Refused("Stop and save the recording first.")
            if action == "install":
                if self.ready is None:
                    raise Refused("Get the update first.")
                if self.parts and not acknowledged:
                    raise Refused("Confirm that you can wait for the speech parts first.")
            elif (action == "get" and self.ready) or action not in ("check", "get", "later"):
                raise Refused(STALE)
            self.phase, self.message = action, ""
            self.stop, self.interrupted, self.progress = threading.Event(), False, [0]
        try:
            threading.Thread(target=self._run, args=(action, automatic), daemon=True).start()
        except RuntimeError:
            with c._lock:
                self.phase = ""
            raise Refused("The update could not start.") from None

    def _run(self, action: str, automatic: bool) -> None:
        mine = self.stop
        message = ""
        try:
            if action == "check":
                try:
                    self._check(automatic)
                finally:
                    if self.stop.is_set():
                        self.save(result="stopped" if self.interrupted else "cancelled")
            elif action == "get":
                self._get()
            elif action == "later":
                self.save(later=self.offer["version"])
                with self.controls._lock:
                    self.ticket = 1 + secrets.randbelow(2**52)
            else:
                self._install()
        except files.LowSpace:
            message = "There is too little space. Leave room for the installer and another 1 GB."
        except Refused as error:
            message = str(error)
        except Exception:
            message = ("" if action == "install" and self.outcome == FAILED
                       else "The update could not be verified or opened. Try again.")
        finally:
            with self.controls._lock:
                if self.interrupted:
                    message = "The update stopped for a recording. You can try again."
                elif self.stop.is_set() and action == "get":
                    message = "Download cancelled."
                if mine is self.stop:
                    self.phase, self.message = "", message

    def _check(self, automatic: bool) -> None:
        self.save(last=int(time.time()), result="failed")
        deadline = time.monotonic() + 15
        url = self.releases + "/latest/download/update.json"
        if (automatic and self.data["daily"] is not True) or self.stop.is_set():
            return
        tags: set[str] = set()
        raw = b"".join(self.transport.stream(url, manifest.MAX_MANIFEST, deadline, self.stop, tags))
        remaining(deadline, self.stop)
        sig = b"".join(self.transport.stream(url + ".sig", 64, deadline, self.stop, tags))
        remaining(deadline, self.stop)
        offer = manifest.authenticate(self.key, raw, sig)
        remaining(deadline, self.stop)
        if tags - {"v" + offer["version"]}:
            raise ValueError
        new, digest = manifest.number(offer["version"]), hashlib.sha256(raw).hexdigest()
        high = self.data["highest"]
        if high and (new < manifest.number(high) or
                     new == manifest.number(high) and self.data["digest"] != digest):
            raise Refused("The release does not match the previous check.")
        available = new > manifest.number(VERSION, stable=False)
        setup = self.controls.setup
        parts = parts_size(setup.record(), offer, setup) if available and setup else 0
        self.save(highest=offer["version"], digest=digest,
                  later=self.data["later"] if automatic else "",
                  result="available" if available else "current")
        with self.controls._lock:
            if self.offer != offer:
                self.ready = None
            if self.offer != offer or self.parts != parts:
                self.ticket = 1 + secrets.randbelow(2**52)
            self.offer, self.parts = offer if available else {}, parts

    def _get(self) -> None:
        url = f"{self.releases}/download/v{self.offer['version']}/{self.offer['file']}"
        blocks = self.transport.stream(url, self.offer["size"], time.monotonic() + 1800, self.stop)
        directory = self._directory()
        with files.pin(directory):
            path = files.download(directory, blocks, self.offer, self.stop, self.progress)
        with self.controls._lock:
            if not self.stop.is_set():
                self.ready = path

    def _install(self) -> None:
        c, path = self.controls, self.ready
        assert path is not None
        c.admit_update(final=False)
        if path.parent != self._directory():
            raise Refused(STALE)
        with ExitStack() as stack:
            try:
                stack.enter_context(files.pin(path.parent))
                handle = stack.enter_context(files.hold(path))
                files.verify(iter(lambda: handle.read(65536), b""), self.offer, self.stop)
            except (ValueError, OSError):
                if not self.stop.is_set():
                    self.ready = None
                raise
            if path.parent != self._directory():
                raise Refused(STALE)
            if c.setup and parts_size(c.setup.record(), self.offer, c.setup) != self.parts:
                raise Refused(STALE)
            c.admit_update(final=True)
            self._handover(path, stack)

    def _timeout(self, attempt: threading.Event) -> None:
        # Even a stalled CreateProcess or note write must release the recorder.
        with self.controls._lock:
            if self.stop is attempt and self.phase == "updating" and not self.closed.is_set():
                attempt.set()
                self.outcome, self.phase = FAILED, ""

    def _handover(self, path: Path, stack: ExitStack) -> None:
        # The installer calls --quit. Only it decides to close and reopen us.
        attempt = self.stop
        note = json.dumps({"from": VERSION, "to": self.offer["version"], "time": int(time.time()),
                           "digest": self.data["digest"]})
        timer = threading.Timer(HANDOVER, self._timeout, (attempt,))
        timer.daemon = True
        timer.start()
        try:
            atomic_write_text(self.note, note)
            if self.closed.is_set() or attempt.is_set():
                return
            child = files.launch(path)
            held = stack.pop_all()
            self._held.append(held)
            while not attempt.is_set() and child.poll() is None:
                if self.closed.wait(0.2):
                    return
            if child.poll() is not None:  # it ended and we still run: nothing uses the file
                self._held.remove(held)
                held.close()
        finally:
            try:
                if not self.closed.is_set() and not attempt.is_set():
                    self.outcome = FAILED
                    self.note.unlink(missing_ok=True)
            finally:
                timer.cancel()
