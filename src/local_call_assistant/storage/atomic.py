"""Durable file writes: unique temp file, fsync, rename, then sync the directory.

Windows refuses to replace a file that someone has open, and to open one that is
being replaced. Both last only moments, so readers and writers of files that are
polled while they change wait for each other briefly.
"""

from __future__ import annotations

import errno
import os
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

_UNSUPPORTED_DIRECTORY_FSYNC = frozenset({errno.EINVAL, errno.ENOTSUP, errno.EBADF})
SHARING_WAIT_SECONDS = 2.0
SHARING_POLL_SECONDS = 0.01

T = TypeVar("T")


def _is_windows() -> bool:
    return os.name == "nt"


def wait_out_sharing(operation: Callable[[], T]) -> T:
    """Run a file operation, retrying briefly while Windows says the file is in use."""
    deadline = time.monotonic() + SHARING_WAIT_SECONDS
    while True:
        try:
            return operation()
        except PermissionError:
            if not _is_windows() or time.monotonic() >= deadline:
                raise
            time.sleep(SHARING_POLL_SECONDS)


def read_shared_text(path: Path) -> str:
    return wait_out_sharing(lambda: path.read_text(encoding="utf-8"))


def fsync_directory(directory: Path) -> None:
    """Persist renames and deletions in ``directory`` (POSIX; Windows has no equivalent)."""
    if os.name == "nt":
        return
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    except OSError as error:
        # Some filesystems (certain network or FUSE mounts) cannot fsync a
        # directory; there is nothing stronger to do there.
        if error.errno not in _UNSUPPORTED_DIRECTORY_FSYNC:
            raise
    finally:
        os.close(descriptor)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    temporary = _stage(path, data)
    try:
        wait_out_sharing(lambda: os.replace(temporary, path))
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    fsync_directory(path.parent)


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def create_new_text(path: Path, text: str) -> bool:
    """Write ``text`` to ``path`` only if nothing exists there. Never overwrites.

    Returns False when the target already exists. Content is staged in a temp
    file unique to this call, so neither a crash nor a concurrent caller can
    truncate a published file.
    """
    temporary = _stage(path, text.encode("utf-8"))
    try:
        _publish_without_overwrite(temporary, path)
    except FileExistsError:
        temporary.unlink(missing_ok=True)
        return False
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    fsync_directory(path.parent)
    return True


def _stage(path: Path, data: bytes) -> Path:
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return Path(name)


def _publish_without_overwrite(source: Path, target: Path) -> None:
    # Windows rename refuses an existing target; POSIX rename would replace it,
    # so POSIX uses link (which refuses) and then drops the unique temp name.
    if os.name == "nt":
        os.rename(source, target)
        return
    os.link(source, target)
    source.unlink()
