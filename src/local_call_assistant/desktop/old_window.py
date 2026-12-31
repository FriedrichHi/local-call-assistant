"""Remove only the retired Windows browser profile after a successful load."""
from __future__ import annotations

import ctypes
import os
import stat
from contextlib import ExitStack
from ctypes import wintypes as win
from pathlib import Path

from local_call_assistant.desktop import update_files

WORKED = "page-window-started"


def _in_use(profile: Path) -> bool:
    # Chrome's per-profile message window can outlive all visible windows.
    find = ctypes.windll.user32.FindWindowExW
    find.restype = win.HWND
    return bool(find(win.HWND(-3), None, "Chrome_MessageWindow", str(profile)))


def _remove(profile: Path) -> None:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [win.LPCWSTR, win.DWORD, win.DWORD, win.LPVOID, win.DWORD, win.DWORD, win.HANDLE]
    create.restype = win.HANDLE
    handles = []

    class FileInfo(ctypes.Structure):
        _fields_ = [("attributes", win.DWORD), ("times", win.FILETIME * 3),
                    ("volume", win.DWORD), ("size", win.DWORD * 2), ("links", win.DWORD),
                    ("high", win.DWORD), ("low", win.DWORD)]

    def lock(path: Path) -> None:
        # DELETE | GENERIC_READ, exclusive, OPEN_EXISTING, OPEN_REPARSE_POINT |
        # BACKUP_SEMANTICS. Refuse a busy file before deleting even one.
        before = path.lstat()
        directory = stat.S_ISDIR(before.st_mode)
        update_files.ordinary(path, directory=directory)
        children = list(path.iterdir()) if directory else []
        # Deleted in reverse order. Keep the ownership marker for retries.
        children.sort(key=lambda child: child.name != "Local State")
        raw = create(str(path), 0x80010000, 0, None, 3, 0x02200000, None)
        if raw == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        handle = win.HANDLE(raw)
        release = ExitStack()
        release.callback(kernel.CloseHandle, handle)
        stack.callback(release.close)
        handles.append((handle, release))
        # No path lookup of a locked directory itself. A replacement
        # between enumeration and locking must abort the whole pass.
        info = FileInfo()
        if (not kernel.GetFileInformationByHandle(handle, ctypes.byref(info))
                or info.attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or (info.high << 32 | info.low) != before.st_ino
                or (not directory and info.links != 1)):
            raise OSError
        for child in children:
            lock(child)

    with ExitStack() as stack:
        lock(profile)
        if _in_use(profile):
            return
        delete = win.BOOL(True)
        for handle, release in reversed(handles):
            # FileDispositionInfo addresses the exact object checked above.
            if not kernel.SetFileInformationByHandle(handle, 4, ctypes.byref(delete),
                                                      ctypes.sizeof(delete)):
                raise ctypes.WinError(ctypes.get_last_error())
            release.close()


def retry(root: Path, *, started: bool = False) -> None:
    if os.name != "nt":
        return
    clean(root, started=started)


def clean(root: Path, *, started: bool) -> None:
    try:
        with update_files.pin(root.absolute()):
            root = root.resolve(strict=True)
            marker = root / WORKED
            if started and not marker.exists():
                marker.open("xb").close()
            update_files.ordinary(marker)
            profile = root / "window"
            update_files.ordinary(profile, directory=True)
            if profile.resolve(strict=True) != profile or _in_use(profile):
                return
            # A directory called "window" alone is not proof of ownership.
            if any((profile / name).exists() for name in ("config.toml", "recordings", "consent", "manifests")):
                return
            update_files.ordinary(profile / "Local State")
            _remove(profile)
    except (OSError, RecursionError):
        return  # a locked file or a link leaves cleanup for another start
