"""Private staging and the Windows handover. No paths come from a release or page."""
from __future__ import annotations

import ctypes
import hashlib
import os
import re
import secrets
import shutil
import stat
import subprocess
import threading
from collections.abc import Iterable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any, BinaryIO

MARGIN = 1024**3
OWN_FILE = re.compile(r"lca-[0-9a-f]{32}\.(?:part|exe)")
LOG = "install.log"


class LowSpace(Exception):
    pass


def local_folder() -> Path:
    from ctypes import wintypes as w

    get_folder = ctypes.windll.shell32.SHGetFolderPathW
    get_folder.argtypes = [w.HWND, ctypes.c_int, w.HANDLE, w.DWORD, w.LPWSTR]
    get_folder.restype = ctypes.c_long
    path = ctypes.create_unicode_buffer(260)
    if get_folder(None, 0x1C, None, 0, path) != 0:
        raise OSError
    return Path(path.value)


def ordinary(path: Path, *, directory: bool = False) -> None:
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (not kind(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not directory and info.st_nlink != 1):
        raise OSError


def folder(program: Path, data: Path, local: Path | None = None) -> Path:
    base = local or local_folder()
    target = base / "LocalCallAssistant-Updates"
    if (not base.is_absolute() or ".." in base.parts or str(base).startswith("\\\\")
            or any(target.is_relative_to(root.absolute()) for root in (program, data))):
        raise OSError
    for parent in reversed(target.parents):
        ordinary(parent, directory=True)
    try:
        ordinary(target, directory=True)
    except FileNotFoundError:
        target.mkdir(mode=0o700)
        ordinary(target, directory=True)
    if any(target.resolve().is_relative_to(root.resolve()) for root in (program, data)):
        raise OSError
    return target


def clean(directory: Path, keep: Path | None = None) -> None:
    ordinary(directory, directory=True)
    for path in directory.iterdir():
        if path != keep and OWN_FILE.fullmatch(path.name):
            try:
                ordinary(path)
                path.unlink()
            except OSError:
                continue  # still in use by the installer, or not our file


def verify(blocks: Iterable[bytes], offer: dict[str, Any], stop: threading.Event,
           output: BinaryIO | None = None, progress: list[int] | None = None) -> None:
    digest = hashlib.sha256()
    size = 0
    for block in blocks:
        if stop.is_set():
            raise InterruptedError
        size += len(block)
        if size > offer["size"]:
            raise ValueError
        digest.update(block)
        if output is not None and output.write(block) != len(block):
            raise OSError
        if progress is not None:
            progress[0] = size
    if size != offer["size"] or digest.hexdigest() != offer["sha256"]:
        raise ValueError


def download(directory: Path, blocks: Iterable[bytes], offer: dict[str, Any],
             stop: threading.Event, progress: list[int]) -> Path:
    if shutil.disk_usage(directory).free < MARGIN + offer["size"]:
        raise LowSpace
    partial = directory / f"lca-{secrets.token_hex(16)}.part"
    ready = partial.with_suffix(".exe")
    output = partial.open("xb")
    try:
        with output:
            verify(blocks, offer, stop, output, progress)
            output.flush()
            os.fsync(output.fileno())
        if stop.is_set():
            raise InterruptedError
        ordinary(partial)
        if os.name == "nt":
            # Keep the Internet zone across the rename. Fail closed without ADS.
            with open(str(partial) + ":Zone.Identifier", "xb") as zone:
                zone.write(b"[ZoneTransfer]\r\nZoneId=3\r\n")
        partial.rename(ready)  # Windows refuses to replace an existing destination
        clean(directory, ready)
        return ready
    finally:
        partial.unlink(missing_ok=True)


def _open(path: Path, directory: bool) -> tuple[Any, int]:
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    create.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.CloseHandle.restype = w.BOOL
    # GENERIC_READ, FILE_SHARE_READ only, OPEN_EXISTING, OPEN_REPARSE_POINT.
    flags = 0x00200000  # FILE_FLAG_OPEN_REPARSE_POINT
    if directory:
        flags |= 0x02000000  # FILE_FLAG_BACKUP_SEMANTICS
    handle = create(str(path), 0 if directory else 0x80000000, 3 if directory else 1,
                    None, 3, flags, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return kernel, handle


@contextmanager
def pin(directory: Path) -> Iterator[None]:
    # The executable handle alone does not prevent an ancestor being renamed.
    with ExitStack() as stack:
        if os.name == "nt":
            for place in (*reversed(directory.parents), directory):
                if place == place.parent:
                    continue
                kernel, handle = _open(place, True)
                stack.callback(kernel.CloseHandle, handle)
                ordinary(place, directory=True)
        yield


def hold(path: Path) -> BinaryIO:
    import msvcrt

    kernel, handle = _open(path, False)
    try:
        ordinary(path)
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY | os.O_NOINHERIT)
    except BaseException:
        kernel.CloseHandle(handle)
        raise
    return os.fdopen(fd, "rb")


def launch(path: Path) -> subprocess.Popen[bytes]:
    log = path.parent / LOG
    try:
        ordinary(log)
    except FileNotFoundError:
        pass
    def start(flags: int) -> subprocess.Popen[bytes]:
        return subprocess.Popen(
            [str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={log}"],
            executable=str(path), cwd=path.parent, shell=False, close_fds=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=flags)

    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        return start(flags | subprocess.CREATE_BREAKAWAY_FROM_JOB)
    except PermissionError:
        # Started from something that keeps its children together (a job that allows no
        # leaving), Windows refuses that flag. The installer then stays in the same group.
        return start(flags)
