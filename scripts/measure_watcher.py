"""Measure the real idle watcher. CPU seconds, percent of one core, mean and peak MiB."""

from __future__ import annotations

import argparse
import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes as win
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from local_call_assistant.capture.session_watch import Sample, Watcher


def read(handle: win.HANDLE) -> tuple[float, int, int]:
    times = (win.FILETIME * 4)()
    if not ctypes.windll.kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
        raise ctypes.WinError()
    cpu = sum((t.dwHighDateTime << 32) + t.dwLowDateTime for t in times[2:]) / 10_000_000
    # PROCESS_MEMORY_COUNTERS has two DWORDs followed by eight SIZE_Ts.
    counters = (ctypes.c_size_t * (8 + 8 // ctypes.sizeof(ctypes.c_size_t)))()
    if not ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), ctypes.sizeof(counters)):
        raise ctypes.WinError()
    return cpu, counters[-7], counters[-8]


def measure(minutes: int) -> None:
    ready = threading.Event()
    broken = threading.Event()

    def sample(value: Sample) -> None:
        if value.complete:
            ready.set()
        else:
            broken.set()

    watcher = Watcher(sample, lambda: False, lambda: False, True)
    try:
        if not ready.wait(12) or not watcher.child:
            raise SystemExit("No complete check.")
        process = watcher.child.process
        handle = win.HANDLE(int(process._handle))
        cpu, memory, peak = read(handle)
        start = time.perf_counter()
        total, count = memory, 1
        while time.perf_counter() - start < 60 * minutes:
            time.sleep(1)
            if process.poll() is not None or broken.is_set():
                raise SystemExit("Incomplete check. Try again.")
            used, memory, peak = read(handle)
            total += memory
            count += 1
        elapsed = time.perf_counter() - start
        print(f"{used - cpu:.3f} {100 * (used - cpu) / elapsed:.3f} "
              f"{total / count / 2**20:.2f} {peak / 2**20:.2f}")
    finally:
        watcher.close()
        watcher.thread.join(7)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("minutes", type=int)
    args = parser.parse_args()
    if os.name != "nt" or args.minutes <= 0:
        parser.error("Use Windows and a positive number of minutes.")
    os.environ["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    measure(args.minutes)
