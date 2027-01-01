"""One model download at a time. Only fixed steps cross from the child to the page."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from collections.abc import Callable, Sequence
from typing import Any

from local_call_assistant import settings, speaker_model

NAME_MB = 355
NAME_STEPS = ("Downloading the name model", "Checking the tokenizer",
              "Checking the model settings", "Running the self test")
CHECK_INTERVAL = 0.3
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Download:
    """The owner chooses the child and its steps. A page may only stop the run it saw."""

    def __init__(self, command: Sequence[str], steps: Sequence[str], megabytes: int) -> None:
        self.command, self.steps, self.megabytes = command, steps, megabytes
        self._lock = threading.RLock()
        self._child: subprocess.Popen[bytes] | None = None
        self._run = self._done = 0
        self._launching = self._cancelled = False
        self._message = ""

    def state(self) -> dict[str, Any]:
        with self._lock:
            return {"run": self._run, "running": self._child is not None or self._launching,
                    "done": self._done, "total": len(self.steps), "message": self._message}

    def reserve(self) -> bool:
        """Take the one place for a run. It counts as running from here on."""
        with self._lock:
            if self._child is not None or self._launching:
                return False
            self._run += 1
            self._done = 0
            self._launching, self._cancelled = True, False
            self._message = self.steps[0]
            return True

    def _required_bytes(self) -> int:
        return self.megabytes * 1_000_000

    def _command(self) -> Sequence[str]:
        return self.command

    def launch(self) -> dict[str, Any]:
        """Start the reserved run. The lock is free meanwhile: the disk or Windows can be
        slow, and whoever asks for the state, or wants to record, must not wait for them."""
        child, problem = None, ""
        try:
            cache = settings.model_cache()
            cache.mkdir(parents=True, exist_ok=True)
            required = self._required_bytes()
            if shutil.disk_usage(cache).free < required:
                problem = f"Make room for {(required + 999_999) // 1_000_000} MB and try again."
            elif not self._cancelled:
                child = subprocess.Popen(
                    self._command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, creationflags=NO_WINDOW,
                    start_new_session=os.name != "nt")
        except Exception:  # noqa: BLE001 - whatever it was, the place must be free again
            problem = "Could not start the download. Check disk space and try again."
        with self._lock:
            self._launching = False
            self._child = child
            if self._cancelled:
                self._stop_child()
            elif problem:
                self._message = problem
            elif child is not None:
                try:
                    threading.Thread(target=self._follow, args=(child,), daemon=True).start()
                except RuntimeError:
                    self._stop_child()
            return self.state()

    def start(self) -> dict[str, Any]:
        return self.launch() if self.reserve() else self.state()

    def cancel(self, run: int | None = None) -> dict[str, Any]:
        with self._lock:
            if run is None or self._run == run:
                if self._launching:
                    self._cancelled = True  # launch() ends it as soon as it knows the child
                elif self._child is not None:
                    self._stop_child()
            return self.state()

    def _kill(self, child: subprocess.Popen[bytes]) -> None:
        child.kill()

    def _stop_child(self) -> None:
        if self._child is not None:
            self._kill(self._child)
            self._child.wait()
            self._child = None
        self._message = "Download cancelled."

    def _follow(self, child: subprocess.Popen[bytes]) -> None:
        with child:
            for line in child.stdout or ():
                with self._lock:
                    if self._child is not child:
                        return
                    marker = line.strip()
                    if marker.isdigit() and len(marker) <= 5 and int(marker) <= self.megabytes:
                        self._message = f"{self.steps[self._done]} ({int(marker)} MB)"
                    if marker == b"next" and self._done + 1 < len(self.steps):
                        self._done += 1
                        self._message = self.steps[self._done]
            code = child.wait()
        with self._lock:
            if self._child is not child:
                return
            self._child = None
            if code == 0 and self._done == len(self.steps) - 1:
                self._done += 1
                self._message = "The model is here and passed its self test."
            elif self._done == len(self.steps) - 1:
                self._message = "The model failed its self test. Check the installation."
            else:
                self._message = "Download failed. Check your connection and disk space, then try again."


class SpeakerDownload(Download):
    """Keep the worker alive through cancellation so it can remove both temporary files."""

    def __init__(self, root: Path) -> None:
        super().__init__((), ("Downloading the speaker model", "Checking the model"), 68)
        self.root = root
        self.stop = threading.Event()
        self._percent = 0

    def reserve(self) -> bool:
        with self._lock:
            if not super().reserve():
                return False
            self.stop.clear()
            self._percent = 0
            return True

    def launch(self) -> dict[str, Any]:
        try:
            threading.Thread(target=self._install, daemon=False).start()
        except RuntimeError:
            with self._lock:
                self._launching = False
                self._message = "Could not start the download."
        return self.state()

    def cancel(self, run: int | None = None) -> dict[str, Any]:
        with self._lock:
            if self._launching and run in (None, self._run):
                self.stop.set()
            if run is None:  # shutdown needs no disk check
                return super().state()
        return self.state()

    def running(self) -> bool:
        return super().state()["running"]

    def _progress(self, size: int) -> None:
        with self._lock:
            self._percent = min(99, 100 * size // speaker_model.ARCHIVE_SIZE)
            self._done = int(size == speaker_model.ARCHIVE_SIZE)
            self._message = (self.steps[1] if self._done else
                             f"{self.steps[0]} ({size // 1_000_000} of 68 MB)")

    def _install(self) -> None:
        try:
            if shutil.disk_usage(self.root).free < speaker_model.ARCHIVE_SIZE + speaker_model.SIZE:
                message = "Make room for 172 MB and try again."
            else:
                speaker_model.install(self.root, self.stop, self._progress)
                message = "The speaker model is ready. Turn on Tell voices apart and save."
        except Exception:  # Never expose download URLs, local paths or library messages.
            message = ("Download cancelled." if self.stop.is_set() else
                       "Download or model check failed. Check your connection and disk space, then try again.")
        with self._lock:
            self._message = message
            self._launching = False

    def state(self) -> dict[str, Any]:
        with self._lock:
            state = {**super().state(), "percent": self._percent}
        ready = not state["running"] and speaker_model.valid(speaker_model.path(self.root))
        return {**state, "ready": ready, "done": state["total"] if ready else state["done"]}


class SpeechDownload(Download):
    """One run number across all speech models, including the one for live text."""

    def __init__(self, in_call: Callable[[], bool]) -> None:
        super().__init__([sys.executable, "-B", "-P", "-m", "local_call_assistant.desktop.prepare",
                          "--no-settings", "--wait-for-check"], ("Downloading", "Trying out"), 0)
        self._in_call = in_call
        self._try_only = False
        self._unchecked: set[str] = set()
        self._name = ""
        self._have = 0

    def _kill(self, child: subprocess.Popen[bytes]) -> None:
        from local_call_assistant.web.worker import kill_tree

        kill_tree(child)

    def reserve_model(self, name: str, try_only: bool) -> bool:
        model = settings.DOWNLOADABLE[name]
        with self._lock:
            if not self.reserve():
                return False
            self._try_only = try_only
            self._name, self.megabytes, self._have = name, model.megabytes, 0
            self._message = f"Checking {name}." if try_only else f"Downloading {name}."
            return True

    def _command(self) -> Sequence[str]:
        command = [*self.command, "--model", self._name]
        if self._try_only:
            command.append("--no-download")
        return command

    def _required_bytes(self) -> int:
        if self._try_only:
            return 0
        # The catalogue and progress use 2**20 bytes per MB. Leave ten percent spare.
        return (self.megabytes * 2**20 * 11 + 9) // 10

    def state(self) -> dict[str, Any]:
        with self._lock:
            percent = 100 if self._done else min(99, 100 * self._have // max(1, self.megabytes))
            return {**super().state(), "model": self._name, "megabytes": self.megabytes,
                    "have": self._have, "percent": percent, "unchecked": sorted(self._unchecked),
                    "ok": self._done == len(self.steps)}

    def _stop_child(self) -> None:
        super()._stop_child()
        self._message = (f"Download of {self._name} cancelled. Files already on disk stay there, "
                         "even unfinished ones. You can try again.")

    def _allow_check(self, child: subprocess.Popen[bytes]) -> bool:
        # Never take the recording lock while holding the download lock.
        while True:
            if child.poll() is not None:
                raise BrokenPipeError
            wait = self._in_call()
            with self._lock:
                if child is not self._child:
                    return False
                self._unchecked.add(self._name)
                self._have, self._done = self.megabytes, 1
                if not wait:
                    self._message = f"Trying out {self._name}."
                    assert child.stdin is not None
                    child.stdin.write(b"1")
                    child.stdin.flush()
                    return True
                self._message = (f"Waiting for the recording or transcript to finish "
                                 f"before trying out {self._name}.")
            time.sleep(CHECK_INTERVAL)

    def _yield_to_call(self, child: subprocess.Popen[bytes]) -> None:
        """A call can also arrive after the try-out began. Release the card and retry
        from disk. The recording thread never waits for the child to stop or restart."""
        while child.poll() is None:
            time.sleep(CHECK_INTERVAL)
            if child.poll() is not None or not self._in_call():
                continue
            with self._lock:
                if child is not self._child:
                    return
                self._kill(child)
                child.wait()
                self._child = None
                self._launching = self._try_only = True
                self._message = "Waiting for the recording or transcript to finish."
            self.launch()  # same reservation, --no-download and a fresh check before trying
            return

    def _follow(self, child: subprocess.Popen[bytes]) -> None:
        watching = False
        result = b""
        with child:
            for line in child.stdout or ():
                marker = line.strip()
                if marker == b"check":
                    try:
                        if not self._allow_check(child):
                            return
                        if not watching:
                            threading.Thread(target=self._yield_to_call, args=(child,), daemon=True).start()
                            watching = True
                    except (OSError, RuntimeError):  # pipe closed or watcher could not start
                        self._kill(child)
                        break
                elif marker.isdigit() and len(marker) <= 5:
                    with self._lock:
                        if child is not self._child:
                            return
                        self._have = min(self.megabytes, int(marker))
                elif marker in (b"ready", b"offline", b"disk", b"other"):
                    result = marker
            code = child.wait()
        with self._lock:
            if child is not self._child:
                return
            self._child = None
            if result == b"ready" and code == 0 and self._done == 1:
                self._unchecked.discard(self._name)
                self._done = len(self.steps)
                self._message = (f"{self._name} is installed and works on this computer. "
                                 "Choose Save to use it.")
            elif result == b"disk":
                self._message = "There is no room on the disk. Make room and try again."
            elif self._done:
                self._message = (f"{self._name} did not run here. Try a smaller model "
                                 "or check the speech parts in setup.")
            elif self._try_only:
                self._message = "The model is no longer here. Choose Download to get it again."
            elif result == b"offline":
                self._message = "The download failed. Check whether you are online and try again."
            else:
                self._message = "Download failed. Check the connection, disk space and speech parts."


def name_download() -> Download:
    return Download([sys.executable, "-B", "-P", "-m", "local_call_assistant.desktop.download"],
                    NAME_STEPS, NAME_MB)


def _watch_parent() -> None:
    # Only the parent holds the write end. Even an abrupt exit closes it.
    try:
        os.read(0, 1)
    finally:
        os._exit(1)


def _download_names() -> None:
    from local_call_assistant.privacy import names

    from tqdm import tqdm

    class Progress(tqdm):
        """Report only the size of the large file, never tool messages or paths."""
        def update(self, n: int = 1) -> bool | None:
            changed = super().update(n)
            if changed and self.total and self.total > 100_000_000:
                print(self.n // 1_000_000, flush=True)
            return changed

    for name, checksum in names.FILES.items():
        try:
            names._fetch(name, checksum, local_only=True)
        except names.MissingModel:
            # Explicit retry must also repair a damaged copy in the shared cache.
            names._fetch(name, checksum, force=True, progress=Progress)
        print("next", flush=True)
    names.LocalNameFinder(local_only=True)


if __name__ == "__main__":
    threading.Thread(target=_watch_parent, daemon=True).start()
    _download_names()
