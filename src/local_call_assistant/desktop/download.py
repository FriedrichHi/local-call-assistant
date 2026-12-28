"""One model download at a time. Only fixed steps cross from the child to the page."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Sequence
from typing import Any

from local_call_assistant import settings

NAME_MB = 355
NAME_STEPS = ("Downloading the name model", "Checking the tokenizer",
              "Checking the model settings", "Running the self test")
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

    def launch(self) -> dict[str, Any]:
        """Start the reserved run. The lock is free meanwhile: the disk or Windows can be
        slow, and whoever asks for the state, or wants to record, must not wait for them."""
        child, problem = None, ""
        try:
            cache = settings.model_cache()
            cache.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(cache).free < self.megabytes * 1_000_000:
                problem = f"Make room for {self.megabytes} MB and try again."
            elif not self._cancelled:
                child = subprocess.Popen(
                    self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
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

    def _stop_child(self) -> None:
        if self._child is not None:
            self._child.kill()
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
