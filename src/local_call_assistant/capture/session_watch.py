"""Private Windows session snapshots. Only recording-local family numbers cross the pipe."""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

from local_call_assistant.capture.side_process import _Child, _lifeline, _read, _send

COMMAND = (sys.executable, "-B", "-m", "local_call_assistant.capture.session_watch")
MAX_FAMILIES = 1024
MAX_AGE = 2.5
# A shell starts unrelated programs. Stop walking before that shared ancestor.
SHELLS = {"explorer.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "services.exe",
          "svchost.exe", "windowsterminal.exe", "sihost.exe"}
# A different executable only joins its host for these known relationships.
HELPERS = {
    "msedgewebview2.exe": None,  # Embedded browser, shared by many apps. Follow its actual host.
    "ms-teams_modulehost.exe": "ms-teams.exe",  # Teams runs modules out of process.
    "cpthost.exe": "zoom.exe",  # Zoom's screen sharing host.
    "aomhost64.exe": "zoom.exe",  # Separate host observed under Zoom Workplace.
}
Processes = dict[int, tuple[int, str]]
OWN = 0


class Families:
    def __init__(self, owner: int, created: Callable[[int], int]) -> None:
        self.owner = owner
        self.created = created
        self.programs: dict[int, str] = {}
        self.previous: dict[int, tuple[int, str, int]] = {}
        self.mic_families: set[int] = set()
        self.mic_roots: set[int] = set()
        self.number = 0

    def _program(self, pid: int, name: str, born: int) -> int:
        # Remember a surviving helper's host, but never trust a recycled PID.
        old = self.previous.get(pid)
        if old and old[:2] == (born, name):
            return old[2]
        self.number += 1
        # An orphaned shared helper cannot identify its host by name.
        if name not in HELPERS:
            self.programs[self.number] = name
        return self.number

    def _same_program(self, numbers: set[int]) -> set[int]:
        # Qualify each root separately, but playback in any instance keeps
        # that program in use. Only send aliases that have used the mic.
        names = {self.programs[n] for n in numbers if n in self.programs}
        return numbers | {n for n in self.mic_families if self.programs.get(n) in names}

    def group(self, tree: Processes, mic: set[int], playing: set[int]) -> tuple[set[int], set[int], set[int]]:
        look = _Look(self, tree)
        inputs = {look.family(pid) for pid in mic}
        if OWN not in inputs:  # no positive evidence that Windows sees the recorder
            raise ValueError
        outputs = {look.family(pid) for pid in playing}
        inputs.discard(OWN)
        outputs.discard(OWN)
        nearby = look.neighbours(inputs | outputs)
        self.mic_families.update(inputs)
        self.mic_roots.intersection_update(tree)
        self.mic_roots.update(pid for pid in look.boundaries
                              if look.members[pid][2] in self.mic_families)
        self.previous = {pid: old for pid, old in self.previous.items() if pid in tree}
        self.previous.update(look.members)
        return inputs, self._same_program(outputs), self._same_program(nearby)


class _Look:
    def __init__(self, families: Families, tree: Processes) -> None:
        self.families = families
        self.tree = tree

        @cache
        def created(pid: int) -> int:
            born = families.created(pid)
            if born is None:
                raise ValueError
            return born

        self.created = created
        self.members: dict[int, tuple[int, str, int]] = {}
        self.boundaries: dict[int, int] = {}
        self.owner = families.owner
        self.launcher = self.parent(self.owner)

    def parent(self, pid: int) -> int:
        if pid not in self.tree:
            raise ValueError
        parent = self.tree[pid][0]
        if not parent or parent not in self.tree or self.tree[parent][1].casefold() in SHELLS:
            return 0
        start, born = self.created(pid), self.created(parent)
        if pid == parent:
            raise ValueError
        return parent if born <= start else 0

    def _joins(self, name: str, parent: int) -> bool:
        if not parent or parent == self.launcher:
            return False
        host = self.tree[parent][1].casefold()
        if name == host:
            return True
        if name not in HELPERS or HELPERS[name] not in (None, host):
            return False
        # A browser started by one of our Python children is external too.
        return host != self.tree[self.owner][1].casefold() or self.family(parent) != OWN

    def family(self, pid: int) -> int:
        path = set()
        while pid not in self.members:
            if pid in path or pid not in self.tree or not pid:
                raise ValueError
            path.add(pid)
            name = self.tree[pid][1].casefold()
            if pid in (self.owner, self.launcher):
                number = OWN
                break
            parent = self.parent(pid)
            if self._joins(name, parent):
                pid = parent
                continue
            number = self.families._program(pid, name, self.created(pid))
            if parent:
                self.boundaries[pid] = parent
            break
        else:
            number = self.members[pid][2]
        for member in path:
            self.members[member] = self.created(member), self.tree[member][1].casefold(), number
        return number

    def neighbours(self, active: set[int]) -> set[int]:
        # A previous microphone user can be the child of a still-playing
        # program. Check that direction too, without opening every process.
        nearby = set()
        families = self.families
        if not active:
            return nearby
        for pid in families.mic_roots:
            if pid in self.tree and self.created(pid) == families.previous[pid][0]:
                self.family(pid)
        names = {families.programs[n] for n in active if n in families.programs}
        for root, pid in self.boundaries.copy().items():
            child = self.members[root][2]
            parent = self.family(pid)
            if parent == OWN or child == parent:
                continue
            if child in active:
                nearby.add(parent)
            if parent in active or families.programs.get(parent) in names:
                nearby.add(child)
        return nearby


@dataclass(frozen=True)
class Sample:
    at: float
    mic: frozenset[int]
    playing: frozenset[int]
    complete: bool = True
    nearby: frozenset[int] = frozenset()


def decode(data: bytes, now: float) -> Sample:
    value = json.loads(data)
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError
    at, mic, playing, nearby = value
    if type(at) not in (int, float) or not 0 <= now - at < MAX_AGE:
        raise ValueError
    for side in (mic, playing, nearby):
        if (not isinstance(side, list) or len(side) > MAX_FAMILIES
                or any(type(n) is not int or not 0 < n < 2**32 for n in side)):
            raise ValueError
    return Sample(at, frozenset(mic), frozenset(playing), nearby=frozenset(nearby))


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
    from local_call_assistant.capture.windows_sessions import created, snapshot

    families = Families(int(json.loads(data)["owner"]), created)

    counts = None
    while True:
        at = time.perf_counter()
        try:
            tree, capture, render, devices = snapshot()
            mic, playing, nearby = families.group(tree, capture, render)
            changed = counts is not None and counts != devices
            counts = devices
            if changed:
                raise ValueError  # a device arrived or disappeared
        except (ValueError, OSError):
            # One inconclusive poll cancels the observation, not the watcher.
            _send(sys.stdout.buffer, b"?", b".")
        else:
            message = json.dumps([at, list(mic), list(playing), list(nearby)]).encode()
            _send(sys.stdout.buffer, b"S", message)
        time.sleep(max(0, at + 1 - time.perf_counter()))


if __name__ == "__main__":
    try:
        _serve()
    finally:
        os._exit(0)
