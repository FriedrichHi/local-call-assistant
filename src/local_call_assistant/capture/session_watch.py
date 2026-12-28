"""Private Windows session snapshots. Only the local process receives the observations."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from functools import cache
from typing import TYPE_CHECKING

from local_call_assistant.capture.side_process import _Child, _read, _send

if TYPE_CHECKING:
    from local_call_assistant.capture.windows_sessions import Snapshots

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
        self.previous: dict[int, tuple[int | None, str, int]] = {}
        self.mic_families: set[int] = set()
        self.mic_roots: set[int] = set()
        self.number = 0

    def _program(self, pid: int, name: str, born: int | None) -> int:
        # Remember a surviving helper's host, but never trust a recycled PID.
        old = self.previous.get(pid)
        if old and old[2] != OWN and old[:2] == (born, name):
            return old[2]
        self.number += 1
        # An orphaned shared helper cannot identify its host by name.
        if born is None or name not in HELPERS:
            self.programs[self.number] = name
        return self.number

    def _same_program(self, numbers: set[int]) -> set[int]:
        # Qualify each root separately, but playback in any instance keeps
        # that program in use. Only send aliases that have used the mic.
        names = {self.programs[n] for n in numbers if n in self.programs}
        return numbers | {n for n in self.mic_families if self.programs.get(n) in names}

    def group(self, tree: Processes, mic: set[int], playing: set[int],
              *, recording: bool = True) -> tuple[set[int], set[int], set[int]]:
        if not mic:
            if recording:
                raise ValueError
            self.previous.clear()
            self.programs.clear()
            self.mic_roots.clear()
            self.mic_families.clear()
            return set(), set(), set()
        look = _Look(self, tree)
        inputs = {look.family(pid) for pid in mic}
        if recording and OWN not in inputs:  # no positive evidence that Windows sees the recorder
            raise ValueError
        outputs = {look.family(pid) for pid in playing}
        inputs.discard(OWN)
        outputs.discard(OWN)
        nearby = look.neighbours(inputs | outputs) if recording else set()
        if not recording:
            # Aliases and possible helpers are evidence for one recording only.
            self.mic_roots.clear()
            self.mic_families.clear()
        self.mic_families.update(inputs)
        self.mic_roots.intersection_update(tree)
        self.mic_roots.update(pid for pid in look.boundaries
                              if look.members[pid][2] in self.mic_families)
        self.previous = {pid: old for pid, old in self.previous.items() if pid in tree}
        self.previous.update(look.members)
        if not recording:
            alive = {n for _, _, n in self.previous.values()}
            self.programs = {n: f for n, f in self.programs.items() if n in alive}
        return inputs, self._same_program(outputs), self._same_program(nearby)


class _Look:
    def __init__(self, families: Families, tree: Processes) -> None:
        self.families = families
        self.tree = tree

        @cache
        def created(pid: int) -> int | None:
            try:
                born = families.created(pid)
            except OSError:
                return None  # protected process: use only its own basename
            if type(born) is not int or born <= 0:
                raise ValueError
            return born

        self.created = created
        self.members: dict[int, tuple[int | None, str, int]] = {}
        self.boundaries: dict[int, int] = {}
        self.owner = families.owner
        self.launcher = self.parent(self.owner)

    def parent(self, pid: int) -> int:
        if pid not in self.tree:
            raise ValueError
        parent = self.tree[pid][0]
        if not parent or parent not in self.tree or self.tree[parent][1].casefold() in SHELLS:
            return 0
        if pid == parent:
            raise ValueError
        return parent

    def _older(self, pid: int, parent: int) -> bool:
        start, born = self.created(pid), self.created(parent)
        return start is not None and born is not None and born <= start

    def _joins(self, name: str, parent: int) -> bool:
        if not parent:
            return False
        host = self.tree[parent][1].casefold()
        if name != host and (name not in HELPERS or HELPERS[name] not in (None, host)):
            return False
        if parent == self.launcher and self._older(self.owner, parent):
            return False
        if name == host:
            return True
        # A browser started by one of our Python children is external too.
        return host != self.tree[self.owner][1].casefold() or self.family(parent) != OWN

    def family(self, pid: int) -> int:
        path = set()
        while pid not in self.members:
            if pid in path or pid not in self.tree or not pid:
                raise ValueError
            path.add(pid)
            name = self.tree[pid][1].casefold()
            born = self.created(pid)
            if not name:
                raise ValueError
            if born is None:
                number = self.families._program(pid, name, None)
                break
            if pid == self.owner or (pid == self.launcher and self._older(self.owner, pid)):
                number = OWN
                break
            parent = self.parent(pid)
            if self._joins(name, parent) and self._older(pid, parent):
                pid = parent
                continue
            number = self.families._program(pid, name, born)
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
        # A different executable is only interesting if it could be the
        # active program or a past microphone user. Decide by name first.
        relevant = names | {families.programs[n] for n in families.mic_families
                            if n in families.programs}
        for root, pid in self.boundaries.copy().items():
            host = self.tree[pid][1].casefold()
            if host not in relevant and host not in HELPERS and pid not in self.members:
                continue
            if not self._older(root, pid):
                continue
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
    owners: dict[int, str] = field(default_factory=dict, repr=False)
    products: dict[str, str] = field(default_factory=dict, repr=False)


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


IDLE = 3
BUSY = 1
RETRY = (60, 300, 1800)


def read_sample(data: bytes, now: float) -> Sample:
    numbers, owners, products = json.loads(data)
    sample = decode(json.dumps(numbers).encode(), now)
    if (not isinstance(owners, dict) or set(owners) != {str(n) for n in sample.mic}
            or any(not isinstance(f, str) or len(f) > 260 for f in owners.values())
            or not isinstance(products, dict) or not products.keys() <= set(owners.values())
            or any(not isinstance(p, str) or len(p) > 256 for p in products.values())):
        raise ValueError
    return Sample(sample.at, sample.mic, sample.playing, nearby=sample.nearby,
                  owners={int(n): f for n, f in owners.items()}, products=products)


class Watcher:
    """One reader. The parent sets the pace and can interrupt an idle wait."""

    def __init__(self, receive: Callable[[Sample], None], recording: Callable[[], bool],
                 asking: Callable[[], bool], idle: bool) -> None:
        self.receive, self.recording, self.asking = receive, recording, asking
        self.idle = idle
        self.cancel = threading.Event()
        self.wake = threading.Event()
        self.failed = False
        self.child: _Child | None = None
        self.thread = threading.Thread(target=self._listen, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.cancel.set()
        self.wake.set()

    def _listen(self) -> None:
        failures = 0
        while not self.cancel.is_set():
            self.wake.clear()
            if not self.idle and not self.recording():
                self.wake.wait()
                continue
            stop = threading.Event()
            try:
                self.child = _Child({"owner": str(os.getpid())}, stop, command=COMMAND, timeout=6)
                self._poll(self.child)
            except Exception:
                # The exception or frame could contain a program name.
                self.receive(Sample(time.perf_counter(), frozenset(), frozenset(), False))
                if failures == len(RETRY):
                    self.failed = True
                    return
                stop.set()
                if self.cancel.wait(RETRY[failures]):
                    return
                failures += 1
            finally:
                stop.set()
                self.child = None

    def _poll(self, child: _Child) -> None:
        previous = float("-inf")
        while not self.cancel.is_set():
            self.wake.clear()
            recording = self.recording()
            if not recording and not self.idle:
                return
            _send(child.process.stdin, b"P", b"record" if recording else b"idle")
            tag, data = _read(child.process.stdout, (b"S", b"?"))
            now = time.perf_counter()
            sample = (Sample(now, frozenset(), frozenset(), False) if tag == b"?"
                      else read_sample(data, now))
            if sample.at - previous < 0.8:
                raise ValueError
            previous = sample.at
            child.active = time.monotonic()
            child.answered = True
            if recording == self.recording():
                self.receive(sample)
            delay = BUSY if self.recording() or self.asking() else IDLE
            self.wake.wait(max(0, sample.at + delay - time.perf_counter()))
            if self.wake.is_set() and self.recording():
                self.cancel.wait(max(0, sample.at + BUSY - time.perf_counter()))


def _serve() -> None:
    _, data = _read(sys.stdin.buffer, (b"?",))
    from local_call_assistant.capture.windows_sessions import Snapshots
    with closing(Snapshots()) as checks:
        _respond(int(json.loads(data)["owner"]), checks)


def _respond(owner: int, checks: Snapshots) -> None:
    from local_call_assistant.capture.windows_sessions import product
    families = Families(owner, checks.created)
    counts = None
    products: dict[str, str] = {}
    while True:
        try:
            _, mode = _read(sys.stdin.buffer, (b"P",))
        except EOFError:
            return
        at = time.perf_counter()
        try:
            recording = mode == b"record"
            tree, capture, render, devices = checks.snapshot(playback=recording)
            mic, playing, nearby = families.group(tree, capture, render, recording=recording)
            # Idle checks skip playback. Starting or stopping it isn't a hotplug.
            changed = counts is not None and (counts[0] != devices[0] or
                      recording and counts[1] and counts[1] != devices[1])
            counts = devices
            if changed:
                raise ValueError
            names = {n: families.programs.get(n, "") for n in mic}
            for pid, (born, file, number) in families.previous.items():
                if born is not None and number in mic and names[number] == file and file not in products:
                    try:
                        products[file] = product(pid, file)
                    except (OSError, ValueError):
                        products[file] = ""  # optional, never lose a sample over a label
        except (ValueError, OSError):
            checks.close()
            _send(sys.stdout.buffer, b"?", b".")
        else:
            numbers = [at, list(mic), list(playing), list(nearby)]
            labels = {file: products[file] for file in names.values() if file in products}
            _send(sys.stdout.buffer, b"S", json.dumps([numbers, names, labels]).encode())


if __name__ == "__main__":
    try:
        _serve()
    finally:
        os._exit(0)
