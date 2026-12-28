"""Contain a sound helper even if a driver hangs with Python's GIL held.

The parent alone owns the job handle. Windows closes it on parent death.
Attach before sending the request that lets the helper open a device.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes as win

KILL_ON_JOB_CLOSE = 0x2000
EXTENDED_LIMIT_INFORMATION = 9


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
        ("flags", win.DWORD), ("minimum", ctypes.c_size_t), ("maximum", ctypes.c_size_t),
        ("processes", win.DWORD), ("affinity", ctypes.c_size_t),
        ("priority", win.DWORD), ("scheduling", win.DWORD),
    ]


class _Limits(ctypes.Structure):
    _fields_ = [
        ("basic", _BasicLimits), ("io_counters", ctypes.c_ulonglong * 6),
        ("memory_limits_and_peaks", ctypes.c_size_t * 4),
    ]


def contain(process: int) -> int:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = win.HANDLE
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        limits = _Limits()
        limits.basic.flags = KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(win.HANDLE(job), EXTENDED_LIMIT_INFORMATION,
                                              ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not kernel.AssignProcessToJobObject(win.HANDLE(job), win.HANDLE(process)):
            raise ctypes.WinError(ctypes.get_last_error())
        return job
    except BaseException:
        close(job)
        raise


def close(job: int) -> None:
    ctypes.windll.kernel32.CloseHandle(win.HANDLE(job))
