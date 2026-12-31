"""A single, pinned speaker model. Only the Settings download calls install()."""

from __future__ import annotations

import hashlib
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

from local_call_assistant.desktop.update_transport import Transport

RELEASE = "sherpa-onnx-nemotron-3-diarization-int8-2026-12-21"
URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/"
       f"speaker-segmentation-models/{RELEASE}.tar.bz2")
FILE = "nemotron-3-diarization.int8.onnx"
ARCHIVE_SIZE = 67_813_246
ARCHIVE_SHA = "cbc655c4bead88b20d4b229b84db6084631a1699170d3c8c5ea38bfa3e5ccf53"
SIZE = 104_148_546
SHA = "f8080df07a3d4f9410cca87d2af09f07d0d71eb293665a7913ae13a262af3040"
TIMEOUT = 900


def path(root: Path) -> Path:
    return root / "models" / FILE


def valid(model: Path) -> bool:
    try:
        if model.is_symlink() or not model.is_file() or model.stat().st_size != SIZE:
            return False
        with model.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == SHA
    except OSError:
        return False


def install(root: Path, stop: threading.Event, progress: Callable[[int], None]) -> None:
    target = path(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        archive, model = Path(folder) / "download", Path(folder) / FILE
        digest = hashlib.sha256()
        with archive.open("xb") as out:
            for block in Transport().stream(URL, ARCHIVE_SIZE, time.monotonic() + TIMEOUT, stop):
                if out.tell() + len(block) > ARCHIVE_SIZE:
                    raise ValueError
                out.write(block)
                digest.update(block)
                progress(out.tell())
            if out.tell() != ARCHIVE_SIZE or digest.hexdigest() != ARCHIVE_SHA:
                raise ValueError
        with tarfile.open(archive, "r|bz2") as package:
            for member in package:
                if stop.is_set():
                    raise InterruptedError
                if member.name != f"{RELEASE}/{FILE}":
                    continue
                if not member.isfile() or member.size != SIZE:
                    raise ValueError
                source = package.extractfile(member)
                if source is None:
                    raise ValueError
                with source, model.open("xb") as out:
                    while block := source.read(256 * 1024):
                        if stop.is_set():
                            raise InterruptedError
                        out.write(block)
        if not valid(model) or stop.is_set():
            raise ValueError
        model.replace(target)
