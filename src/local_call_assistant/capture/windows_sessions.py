"""Read Core Audio session state and ownership in the watcher process only."""

from __future__ import annotations

import ctypes
from contextlib import ExitStack
from ctypes import POINTER, byref, c_int, c_long, c_uint, c_void_p, wintypes as win
from typing import Any
from uuid import UUID

ole = ctypes.WinDLL("ole32")
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
RENDER, CAPTURE = 0, 1
ACTIVE, CLSCTX_ALL = 1, 23
TH32CS_SNAPPROCESS, ERROR_NO_MORE_FILES = 2, 18
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("size", win.DWORD), ("usage", win.DWORD), ("pid", win.DWORD),
        ("heap", ctypes.c_size_t), ("module", win.DWORD), ("threads", win.DWORD),
        ("parent", win.DWORD), ("priority", c_long), ("flags", win.DWORD),
        ("name", ctypes.c_wchar * 260),
    ]


def _processes() -> dict[int, tuple[int, str]]:
    kernel.CreateToolhelp32Snapshot.restype = win.HANDLE
    handle = kernel.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if handle == win.HANDLE(-1).value:
        raise OSError
    try:
        table = {}
        entry = ProcessEntry()
        entry.size = ctypes.sizeof(entry)
        more = kernel.Process32FirstW(win.HANDLE(handle), byref(entry))
        while more:
            table[entry.pid] = entry.parent, entry.name
            more = kernel.Process32NextW(win.HANDLE(handle), byref(entry))
        if ctypes.get_last_error() != ERROR_NO_MORE_FILES:
            raise OSError
        return table
    finally:
        kernel.CloseHandle(win.HANDLE(handle))


def created(pid: int) -> int:
    """Windows creation time in 100 ns units. Only queried along relevant chains."""
    kernel.OpenProcess.restype = win.HANDLE
    kernel.OpenProcess.argtypes = [win.DWORD, win.BOOL, win.DWORD]
    handle = kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        raise OSError
    try:
        start, exit_time, system, user = (win.FILETIME * 4)()
        if not kernel.GetProcessTimes(win.HANDLE(handle), byref(start), byref(exit_time),
                                      byref(system), byref(user)):
            raise OSError
        return (start.dwHighDateTime << 32) | start.dwLowDateTime
    finally:
        kernel.CloseHandle(win.HANDLE(handle))


def _guid(text: str) -> ctypes.Array:
    return (ctypes.c_byte * 16).from_buffer_copy(UUID(text).bytes_le)


ENUMERATOR = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_ENUMERATOR = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_MANAGER = _guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
IID_CONTROL = _guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")


def _call(ptr: c_void_p, slot: int, *args: Any) -> int:
    table = ctypes.cast(ptr, POINTER(POINTER(c_void_p)))[0]
    types = [c_int if isinstance(arg, int) else c_void_p for arg in args]
    method = ctypes.WINFUNCTYPE(c_long, c_void_p, *types)(table[slot])
    result = method(ptr, *args)
    if result < 0:
        raise OSError
    return result


def _interface(stack: ExitStack, ptr: c_void_p, slot: int, *args: Any) -> c_void_p:
    result = c_void_p()
    if _call(ptr, slot, *args, byref(result)) or not result:
        raise OSError
    stack.callback(_call, result, 2)  # IUnknown.Release
    return result


def _sessions(device: c_void_p) -> set[int]:
    active = set()
    with ExitStack() as stack:
        manager = _interface(stack, device, 3, byref(IID_MANAGER), CLSCTX_ALL, None)
        sessions = _interface(stack, manager, 5)
        count = c_int()
        if _call(sessions, 3, byref(count)) or count.value < 0:
            raise OSError
        for position in range(count.value):
            with ExitStack() as item:
                control = _interface(item, sessions, 4, position)
                state = c_int(-1)
                if _call(control, 3, byref(state)) or state.value not in (0, 1, 2):
                    raise OSError
                if state.value != ACTIVE:
                    continue
                owner = _interface(item, control, 0, byref(IID_CONTROL))
                if _call(owner, 15) == 0:  # system sounds have no single owner
                    continue
                pid = win.DWORD()
                if _call(owner, 14, byref(pid)) or not pid.value:
                    raise OSError
                active.add(pid.value)
    return active


def _active(enumerator: c_void_p, flow: int) -> tuple[set[int], int]:
    active = set()
    with ExitStack() as stack:
        devices = _interface(stack, enumerator, 3, flow, ACTIVE)
        count = c_uint()
        if _call(devices, 3, byref(count)) or not count.value:
            raise OSError
        for index in range(count.value):
            with ExitStack() as item:
                active.update(_sessions(_interface(item, devices, 4, index)))
    return active, count.value


def snapshot() -> tuple[dict[int, tuple[int, str]], set[int], set[int], tuple[int, int]]:
    if ole.CoInitializeEx(None, 0) < 0:
        raise OSError
    with ExitStack() as stack:
        stack.callback(ole.CoUninitialize)
        enumerator = c_void_p()
        if ole.CoCreateInstance(byref(ENUMERATOR), None, CLSCTX_ALL,
                                byref(IID_ENUMERATOR), byref(enumerator)) or not enumerator:
            raise OSError
        stack.callback(_call, enumerator, 2)
        mic, inputs = _active(enumerator, CAPTURE)
        playing, outputs = _active(enumerator, RENDER)
        return _processes(), mic, playing, (inputs, outputs)
