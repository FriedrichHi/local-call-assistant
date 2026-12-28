"""Windows equivalent of exclusive creation with mode 0600, even outside AppData."""

from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from pathlib import Path


class _Attributes(c.Structure):
    _fields_ = [("length", w.DWORD), ("descriptor", w.LPVOID), ("inherit", w.BOOL)]


def _check(ok: int) -> None:
    if not ok:
        raise c.WinError()


def _user_sid() -> str:
    api, kernel = c.windll.advapi32, c.windll.kernel32
    token, size = w.HANDLE(), w.DWORD()
    _check(api.OpenProcessToken(kernel.GetCurrentProcess(), 8, c.byref(token)))  # TOKEN_QUERY
    try:
        api.GetTokenInformation(token, 1, None, 0, c.byref(size))  # TokenUser
        user = c.create_string_buffer(size.value)
        _check(api.GetTokenInformation(token, 1, user, size, c.byref(size)))
        sid = w.LPWSTR()
        _check(api.ConvertSidToStringSidW(c.c_void_p.from_buffer(user), c.byref(sid)))
        try:
            return sid.value
        finally:
            kernel.LocalFree(sid)
    finally:
        kernel.CloseHandle(token)


def create(path: Path) -> int:
    import msvcrt
    import os

    api, kernel = c.windll.advapi32, c.windll.kernel32
    flags = w.DWORD()
    _check(kernel.GetVolumeInformationW(path.anchor, None, 0, None, None, c.byref(flags), None, 0))
    if not flags.value & 8:  # FILE_PERSISTENT_ACLS
        raise OSError("Private files need file permissions.")
    # Protected DACL, full access to the current user only. Apply at creation so there is
    # never a window in which another user can open the temporary file for reading.
    descriptor = w.LPVOID()
    _check(api.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        f"D:P(A;;FA;;;{_user_sid()})", 1, c.byref(descriptor), None))
    try:
        attributes = _Attributes(c.sizeof(_Attributes), descriptor, False)
        kernel.CreateFileW.restype = w.HANDLE
        handle = kernel.CreateFileW(str(path), 0x40000000, 0, c.byref(attributes), 1, 0x80, None)
        if handle == w.HANDLE(-1).value:
            raise c.WinError()
        try:
            return msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)
        except OSError:
            kernel.CloseHandle(w.HANDLE(handle))
            path.unlink()
            raise
    finally:
        kernel.LocalFree(descriptor)
