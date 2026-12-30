"""One disposable reader per document. Only bytes and a fixed format go in."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from enum import Enum

FORMATS = {".docx", ".xlsx", ".pdf"}
MAX_BYTES = 25 * 1024 * 1024
MAX_CHARS = 2_000_000
MAX_ENTRIES = 2000
MEMORY = 512 * 1024 * 1024
TIMEOUT = 20
_MAX_REPLY = 6 * MAX_CHARS + 65536  # UTF-8 JSON, including escaped controls
_COMMAND = (sys.executable, "-B", "-P", "-m", "local_call_assistant.live_help.document_worker")
_ONE_READER = threading.Lock()


class Reason(Enum):
    WORD = "old Word format (.doc)"
    EXCEL = "old Excel format (.xls)"
    SLIDES = "slides are not supported"
    LOCKED = "password-protected"
    SCAN = "This PDF has no text, probably a scan."
    LAYERS = "This PDF has hidden layers."
    NO_PDF = "not a supported format in this installation"
    LARGE = "too large"
    DAMAGED = "could not be read"


UNSUPPORTED = {".doc": Reason.WORD, ".xls": Reason.EXCEL,
               **dict.fromkeys((".ppt", ".pptx", ".pptm", ".pps", ".ppsx", ".odp"), Reason.SLIDES)}


class Refused(Exception):
    def __init__(self, reason: Reason = Reason.DAMAGED) -> None:
        self.reason = reason


@dataclass(repr=False)
class Text:
    visible: list[str] = field(default_factory=list)
    private: list[str] = field(default_factory=list)
    joined: list[str] = field(default_factory=list)
    missing: int = 0
    missing_results: int = 0
    size: int = 0

    def add(self, text: str, *, visible: bool = False, joined: bool = False) -> None:
        if not text:
            return
        target = self.joined if joined else self.visible if visible else self.private
        self.size += len(text) + (2 if target else 0)
        if self.size > MAX_CHARS:
            raise Refused(Reason.LARGE)
        target.append(text)


def _run(data: bytes, suffix: str) -> bytes:
    windows = sys.platform == "win32"
    environment = {k: os.environ[k] for k in ("SystemRoot", "PYTHONPATH") if k in os.environ}
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS) if windows else 0
    with _ONE_READER, subprocess.Popen(
            (*_COMMAND, suffix), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, env=environment, creationflags=flags) as process:
        # Cover the write too. A stalled Windows pipe can block communicate(input=...).
        def stop() -> None:
            if job is not None:
                import ctypes
                from ctypes import wintypes as win
                ctypes.windll.kernel32.TerminateJobObject(win.HANDLE(job), 1)
            process.kill()

        timer = threading.Timer(TIMEOUT, stop)
        job = None
        try:
            if windows:
                from local_call_assistant.capture import windows_job
                job = windows_job.contain(int(process._handle))
            timer.start()
            with process.stdin as pipe:
                pipe.write(data)
            reply = process.stdout.read(_MAX_REPLY + 1)
            if len(reply) > _MAX_REPLY or process.wait():
                raise Refused()
            return reply
        finally:
            timer.cancel()
            if timer.is_alive():
                timer.join()
            process.kill()
            if job is not None:
                windows_job.close(job)


def extract(data: bytes, suffix: str) -> Text:
    if suffix not in FORMATS or len(data) > MAX_BYTES:
        raise Refused(Reason.LARGE)
    try:
        reply = json.loads(_run(data, suffix))
        if isinstance(reply, str):
            raise Refused(Reason[reply])
        visible, private, joined, missing, missing_results = reply
        if (type(visible) is not list or type(private) is not str
                or type(joined) is not str or len(visible) > MAX_ENTRIES
                or type(missing) is not int or not 0 <= missing <= MAX_CHARS
                or type(missing_results) is not int or not 0 <= missing_results <= MAX_CHARS):
            raise Refused()
        result = Text(missing=missing, missing_results=missing_results)
        for part in visible:
            if type(part) is not str:
                raise Refused()
            result.add(part, visible=True)
        result.add(private)
        result.add(joined, joined=True)
        return result
    except Refused:
        raise
    except Exception:
        raise Refused() from None
