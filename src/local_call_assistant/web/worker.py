"""Runs ``lca process <job>`` for one job at a time, each in its own process.

A crash in the speech model then cannot take the page (or a running recording)
with it, and withdrawing consent can stop the work at once, together with
everything it started.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

KILL_WAIT_SECONDS = 10.0

logger = logging.getLogger(__name__)


def process_command(root: Path, job_id: str) -> list[str]:
    return [sys.executable, "-m", "local_call_assistant", "--home", str(root), "process", job_id]


class Worker:
    def __init__(self, root: Path, command=process_command) -> None:
        self._root = root
        self._command = command
        self._changed = threading.Condition()
        self._waiting: deque[str] = deque()
        self._job: str | None = None
        self._process: subprocess.Popen[bytes] | None = None
        self._closed = False
        self._ended_by_us = False
        self._problems: dict[str, str] = {}
        self._thread = threading.Thread(target=self._run, name="lca-worker", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def add(self, job_id: str) -> None:
        with self._changed:
            self._problems.pop(job_id, None)
            if job_id not in self._waiting:
                self._waiting.append(job_id)
                self._changed.notify_all()

    def busy_with(self) -> tuple[str | None, list[str]]:
        with self._changed:
            return self._job, list(self._waiting)

    def problem(self, job_id: str) -> str | None:
        """Why the last attempt ended without any result, if the manifest cannot say."""
        with self._changed:
            return self._problems.get(job_id)

    def stop_job(self, job_id: str) -> None:
        """Forget a job; if it is being processed, end that process and all it started."""
        with self._changed:
            if job_id in self._waiting:
                self._waiting.remove(job_id)
            if self._job != job_id or self._process is None:
                return
            process, self._ended_by_us = self._process, True
            kill_tree(process)
            self._changed.wait_for(lambda: self._process is not process, KILL_WAIT_SECONDS)

    def close(self) -> None:
        with self._changed:
            self._closed = True
            self._waiting.clear()
            if self._process is not None:
                self._ended_by_us = True
                kill_tree(self._process)
            self._changed.notify_all()
        if self._thread.is_alive():
            self._thread.join(KILL_WAIT_SECONDS)

    def _run(self) -> None:
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._closed or self._waiting)
                if self._closed:
                    return
                job_id = self._waiting.popleft()
                # Started under the lock, so that stop_job never misses it.
                process = self._start(job_id)
                self._job, self._process, self._ended_by_us = job_id, process, False
            code = None if process is None else process.wait()
            if process is not None and code not in (0, 1):
                _end_group(process)  # something it started may have outlived it
            with self._changed:
                # 1: a stage failed, which the manifest shows. A crash in the speech
                # model gives some other code, negative on POSIX.
                if code not in (0, 1) and not self._ended_by_us:
                    self._problems[job_id] = ("the processing program could not be started"
                                              if code is None else
                                              f"the processing program ended with code {code}")
                    logger.warning("job %s: %s", job_id, self._problems[job_id])
                self._job = self._process = None
                self._changed.notify_all()

    def _start(self, job_id: str) -> subprocess.Popen[bytes] | None:
        options: dict[str, object] = (
            {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt"
            else {"start_new_session": True})
        try:
            return subprocess.Popen(self._command(self._root, job_id), stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
        except OSError:
            return None


def kill_tree(process: subprocess.Popen[bytes]) -> None:
    """End a process started by this module and everything it started."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        done = subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], check=False,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        if done.returncode != 0:
            logger.warning("programs started by the processing may still be running")
        process.kill()
        return
    _end_group(process)


def _end_group(process: subprocess.Popen[bytes]) -> None:
    """POSIX: kill what is left of the process's own group (see start_new_session)."""
    if os.name == "nt":
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):  # macOS says the latter for an ended group
        pass
