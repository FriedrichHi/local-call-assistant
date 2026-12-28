"""Private Windows session snapshots. Only recording-local family numbers cross the pipe."""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
from dataclasses import dataclass

from local_call_assistant.capture.side_process import _Child, _lifeline, _read, _send

COMMAND = (sys.executable, "-B", "-m", "local_call_assistant.capture.session_watch")
MAX_FAMILIES = 1024
MAX_AGE = 2.5
# A shell starts unrelated programs. Stop walking before that shared ancestor.
SHELLS = {"explorer.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "services.exe",
          "svchost.exe", "windowsterminal.exe"}
Processes = dict[int, tuple[int, str]]


class Families:
    def __init__(self, owner: int) -> None:
        self.owner = owner
        self.previous: dict[int, tuple[str, int]] = {}
        self.number = 0

    def group(self, tree: Processes, mic: set[int], playing: set[int]) -> tuple[set[int], set[int]]:
        # Remember the group of surviving children when their launcher exits.
        current: dict[int, tuple[str, int]] = {}

        def family(pid: int) -> int:
            path = set()
            while pid not in current:
                if pid in path or pid not in tree:
                    raise ValueError
                path.add(pid)
                parent, name = tree[pid]
                if not parent or parent not in tree or tree[parent][1].casefold() in SHELLS:
                    old = self.previous.get(pid)
                    if old and old[0] == name:
                        number = old[1]
                    else:
                        self.number += 1
                        number = self.number
                    break
                pid = parent
            else:
                number = current[pid][1]
            for member in path:
                current[member] = (tree[member][1], number)
            return number

        own = family(self.owner)
        inputs = {family(pid) for pid in mic}
        outputs = {family(pid) for pid in playing}
        if own not in inputs:  # no positive evidence that Windows sees the recorder
            raise ValueError
        self.previous = {pid: old for pid, old in self.previous.items()
                         if pid in tree and tree[pid][1] == old[0]}
        self.previous.update(current)
        return inputs - {own}, outputs - {own}


@dataclass(frozen=True)
class Sample:
    at: float
    mic: frozenset[int]
    playing: frozenset[int]
    complete: bool = True


def decode(data: bytes, now: float) -> Sample:
    value = json.loads(data)
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError
    at, mic, playing = value
    if type(at) not in (int, float) or not 0 <= now - at < MAX_AGE:
        raise ValueError
    for side in (mic, playing):
        if (not isinstance(side, list) or len(side) > MAX_FAMILIES
                or any(type(n) is not int or not 0 < n < 2**32 for n in side)):
            raise ValueError
    return Sample(at, frozenset(mic), frozenset(playing))


class Watcher:
    """Never start a process, wait for a pipe or join a thread on the writer."""

    def __init__(self) -> None:
        self.cancel = threading.Event()
        self.samples: queue.Queue[Sample] = queue.Queue(maxsize=2)
        threading.Thread(target=self._listen, daemon=True).start()

    def poll(self) -> Sample | None:
        if self.cancel.is_set():
            return None
        try:
            return self.samples.get_nowait()
        except queue.Empty:
            return None

    def close(self) -> None:
        self.cancel.set()

    def _listen(self) -> None:
        try:
            child = _Child({"owner": str(os.getpid())}, self.cancel, command=COMMAND)
            previous = float("-inf")
            while not self.cancel.is_set():
                tag, data = _read(child.process.stdout, (b"S", b"?"))
                now = time.perf_counter()
                sample = (Sample(now, frozenset(), frozenset(), complete=False) if tag == b"?"
                          else decode(data, now))
                if sample.at - previous < 0.8:
                    break
                previous = sample.at
                child.active = time.monotonic()
                child.answered = True
                self.samples.put_nowait(sample)
        except Exception:
            # Even an exception message could contain identifying details.
            return
        finally:
            self.close()


def _serve() -> None:
    _, data = _read(sys.stdin.buffer, (b"?",))
    threading.Thread(target=_lifeline, daemon=True).start()
    families = Families(int(json.loads(data)["owner"]))
    from local_call_assistant.capture.windows_sessions import snapshot

    counts = None
    while True:
        at = time.perf_counter()
        try:
            tree, capture, render, devices = snapshot()
            mic, playing = families.group(tree, capture, render)
            changed = counts is not None and counts != devices
            counts = devices
            if changed:
                raise ValueError  # a device arrived or disappeared
        except (ValueError, OSError):
            # One inconclusive poll cancels the observation, not the watcher.
            _send(sys.stdout.buffer, b"?", b".")
        else:
            message = json.dumps([at, list(mic), list(playing)]).encode()
            _send(sys.stdout.buffer, b"S", message)
        time.sleep(max(0, at + 1 - time.perf_counter()))


if __name__ == "__main__":
    try:
        _serve()
    finally:
        os._exit(0)
