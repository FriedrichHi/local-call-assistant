"""The files of the pinned graphics card packages, as uv listed them in RECORD."""

from __future__ import annotations

import base64
import csv
import hashlib
import os
import re
import shutil
import stat
from collections.abc import Callable
from pathlib import Path, PureWindowsPath

from local_call_assistant.transcription import CUBLAS_DLL, CUBLAS_DISTRIBUTION


def ordinary(path: Path, *, folder: bool = False) -> int:
    info = path.lstat()
    kind = stat.S_ISDIR if folder else stat.S_ISREG
    if not kind(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError
    return info.st_size


def _relative(name: str) -> Path:
    path = PureWindowsPath(name)
    if (path.anchor or not path.parts or ":" in name or ".." in path.parts
            or any(part.endswith((" ", ".")) for part in path.parts)):
        raise ValueError
    return Path(*path.parts)


def _file(root: Path, relative: Path, *, new: bool = False) -> Path:
    folder = root
    ordinary(folder, folder=True)
    for part in relative.parts[:-1]:
        folder /= part
        if new:
            folder.mkdir(exist_ok=True)
        ordinary(folder, folder=True)
    file = folder / relative.name
    if new and os.path.lexists(file):
        raise ValueError
    if not new:
        ordinary(file)
    if not file.resolve().is_relative_to(root.resolve()):
        raise ValueError
    return file


def files(parts: Path, requirements: Path) -> dict[Path, tuple[int, str]]:
    """Check names and sizes for the summary, without reading the large files."""
    found: dict[Path, tuple[int, str]] = {}
    for line in requirements.read_text(encoding="ascii").splitlines():
        if not line.strip() or line.lstrip().startswith(("#", "--hash=")):
            continue
        pin = re.fullmatch(r"([\w.-]+)==([\w.+]+)", line.split()[0])
        if not pin:
            raise ValueError
        name = re.sub(r"[-_.]+", "_", pin[1]).lower()
        record = Path(f"{name}-{pin[2]}.dist-info/RECORD")
        manifest = _file(parts, record)
        with manifest.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream, strict=True))
        if len(rows) < 2:
            raise ValueError
        for path, digest, size in rows:
            relative = _relative(path)
            length = _file(parts, relative).stat().st_size
            if (size and int(size) != length) or (relative != record and not (size and digest)):
                raise ValueError
            if found.setdefault(relative, (length, digest)) != (length, digest):
                raise ValueError
        if record not in found:
            raise ValueError
        # A truncated RECORD must not silently leave out either library.
        if pin[1] == CUBLAS_DISTRIBUTION:
            dll = Path(CUBLAS_DLL)
            if dll not in found or dll.with_name("cublasLt64_12.dll") not in found:
                raise ValueError
    if not found:
        raise ValueError
    return found


def verify(file: Path, size: int, digest: str) -> None:
    if ordinary(file) != size:
        raise ValueError
    if digest:
        with file.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").digest()
        if digest != "sha256=" + base64.urlsafe_b64encode(actual).decode().rstrip("="):
            raise ValueError


def keep(parts: Path, requirements: Path, staging: Path,
         check_room: Callable[[int], None], check_stop: Callable[[], None]) -> list[Path]:
    """Check the new links or copies before even the ordinary download starts."""
    listed = files(parts, requirements)
    for relative, (size, digest) in listed.items():
        check_stop()
        source = _file(parts, relative)
        target = _file(staging, relative, new=True)
        try:
            os.link(source, target)
        except OSError:
            check_room(size)
            with source.open("rb") as old, target.open("xb") as new:
                shutil.copyfileobj(old, new)
        verify(target, size, digest)
    return list(listed)


def put_in_place(staging: Path, target: Path, listed: list[Path]) -> None:
    for relative in listed:
        (staging / relative).rename(_file(target, relative, new=True))
