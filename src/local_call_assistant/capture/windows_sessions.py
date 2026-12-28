"""Read Core Audio session state and ownership in the watcher process only."""

from __future__ import annotations

import ctypes
from contextlib import ExitStack, closing
from ctypes import POINTER, byref, c_int, c_long, c_uint, c_void_p, wintypes as win
from typing import Any
from uuid import UUID

ole = ctypes.WinDLL("ole32")
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
RENDER, CAPTURE = 0, 1
ACTIVE, CLSCTX_ALL = 1, 23
TH32CS_SNAPPROCESS, ERROR_NO_MORE_FILES = 2, 18
ERROR_ACCESS_DENIED = 5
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
        if ctypes.get_last_error() == ERROR_ACCESS_DENIED:
            raise PermissionError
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


REFRESH_LOOKS = 10
Snapshot = tuple[dict[int, tuple[int, str]], set[int], set[int], tuple[int, int]]


class Snapshots:
    """One watcher thread. Retain the enumerator, never devices or sessions."""

    def __init__(self) -> None:
        self.stack = ExitStack()
        self.enumerator = c_void_p()
        self.tree: dict[int, tuple[int, str]] = {}
        self.pids: set[int] = set()
        self.looks = 0
        self.births: dict[int, int | None] = {}

    def close(self) -> None:
        self.stack.close()
        self.enumerator = c_void_p()
        self.tree = {}
        self.pids.clear()
        self.looks = 0
        self.births.clear()

    def _open(self) -> None:
        if ole.CoInitializeEx(None, 0) < 0:
            raise OSError
        self.stack.callback(ole.CoUninitialize)
        if ole.CoCreateInstance(byref(ENUMERATOR), None, CLSCTX_ALL,
                                byref(IID_ENUMERATOR), byref(self.enumerator)) or not self.enumerator:
            raise OSError
        self.stack.callback(_call, self.enumerator, 2)

    def created(self, pid: int) -> int:
        # A recycled PID must not inherit a cached executable or parent.
        try:
            born = created(pid)
        except PermissionError:
            if self.births.setdefault(pid, None) is not None:
                raise ValueError from None
            raise
        except OSError as error:
            # Lost the process mid-check, or failed to read a time on an open handle.
            raise ValueError from error
        if self.births.setdefault(pid, born) != born:
            raise ValueError
        return born

    def snapshot(self, *, playback: bool) -> Snapshot:
        if not self.enumerator:
            self._open()
        mic, inputs = _active(self.enumerator, CAPTURE)
        playing, outputs = _active(self.enumerator, RENDER) if playback else (set(), 0)
        pids = mic | playing
        if not mic:
            self.tree = {}
            self.pids.clear()
            self.births.clear()
        elif not playback or pids != self.pids or self.looks >= REFRESH_LOOKS:
            self.tree = _processes()
            self.pids = pids if playback else set()
            self.births.clear()
            self.looks = 0
        self.looks += 1
        return self.tree, mic, playing, (inputs, outputs)


def snapshot(*, playback: bool = True) -> Snapshot:
    """Single check for standalone probes."""
    with closing(Snapshots()) as checks:
        return checks.snapshot(playback=playback)


def product(pid: int, file: str) -> str:
    """Optional ProductName resource of a microphone owner. Never execute the file."""
    path = ctypes.create_unicode_buffer(32768)
    length = win.DWORD(len(path))
    handle = kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        if not kernel.QueryFullProcessImageNameW(win.HANDLE(handle), 0, path, byref(length)):
            return ""
    finally:
        kernel.CloseHandle(win.HANDLE(handle))
    if path.value[1:3] != ":\\" or path.value.split("\\")[-1].casefold() != file:
        return ""
    version = ctypes.WinDLL("version")
    size = version.GetFileVersionInfoSizeW(path, None)
    if not 0 < size <= 1024 * 1024:
        return ""
    data = ctypes.create_string_buffer(size)
    if not version.GetFileVersionInfoW(path, 0, size, data):
        return ""
    ptr = c_void_p()
    if not version.VerQueryValueW(data, r"\VarFileInfo\Translation", byref(ptr), byref(length)) or length.value < 4:
        return ""
    lang, code = (win.WORD * 2).from_address(ptr.value)
    key = rf"\StringFileInfo\{lang:04x}{code:04x}\ProductName"
    if version.VerQueryValueW(data, key, byref(ptr), byref(length)) and 0 < length.value <= 256:
        return ctypes.wstring_at(ptr, length.value).rstrip("\0")
    return ""


def found_programs() -> set[str]:
    """On opening local Settings only. Check known locations, never walk a disk."""
    import os
    import winreg
    from pathlib import Path
    from local_call_assistant.call_programs import PROGRAMS

    try:
        found = {name.casefold() for _, name in _processes().values()}
    except OSError:
        found = set()
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA", "APPDATA"):
        base = os.environ.get(variable)
        if not base:
            continue
        for program in PROGRAMS:
            for place in program.places:
                directory = Path(base) / place
                for file in program.files:
                    try:
                        if ((directory / file).is_file() or program.name in ("Slack", "Discord", "WhatsApp")
                                and (directory / "Update.exe").is_file()):
                            found.add(file)
                    except OSError:
                        continue
    packages = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, packages) as key:
            for index in range(winreg.QueryInfoKey(key)[0]):
                name = winreg.EnumKey(key, index).casefold()
                if name.startswith("msteams_"):
                    found.add("ms-teams.exe")
                elif name.startswith("5319275a.whatsappdesktop_"):
                    found.add("whatsapp.root.exe")
    except OSError:
        pass  # package inventory isn't always accessible
    return found
