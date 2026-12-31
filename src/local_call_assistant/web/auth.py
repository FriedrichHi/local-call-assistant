"""Who may use the page.

The page shows private transcripts, and every program and user on this machine
can reach a loopback port, so each request needs a session cookie. A session is
started with the page key (a file only this user can read) or with a code that
works once and for a minute, sent through a pipe to the app window
or in the address when the user asks to open a browser.

Session cookies are signed with the key, not stored. They survive a restart,
and replacing the key signs every device out.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

KEY_FILE_NAME = "page-key"
KEY_BYTES = 32
KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
SESSION_SECONDS = 30 * 24 * 3600
CODE_SECONDS = 60.0
MAX_WRONG_KEYS = 5
LOCKED_SECONDS = 60.0
SESSION_PATTERN = re.compile(r"(?P<issued>[0-9]{1,12})\.(?P<nonce>[0-9a-f]{32})\.(?P<mac>[0-9a-f]{64})")


class KeyFileError(RuntimeError):
    pass


def load_or_create_key(root: Path) -> str:
    path = root / KEY_FILE_NAME
    try:
        create_key(path)
    except FileExistsError:
        pass
    _require_private(path)
    key = path.read_text(encoding="ascii", errors="replace").strip()
    if not KEY_PATTERN.fullmatch(key):
        raise KeyFileError(f"{path} does not hold a page key; delete it to get a new one")
    return key


def replace_key(root: Path) -> None:
    path = root / KEY_FILE_NAME
    path.unlink(missing_ok=True)
    create_key(path)


def create_key(path: Path) -> None:
    """Create the key file, readable by its owner only, or raise FileExistsError.

    On Windows the mode has no effect; the file inherits the access rules of the
    user's own application data folder.
    """
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as stream:
        stream.write(secrets.token_urlsafe(KEY_BYTES) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def _require_private(path: Path) -> None:
    if os.name == "nt":
        return
    status = os.lstat(path)
    if status.st_uid != os.getuid() or status.st_mode & 0o077:
        raise KeyFileError(f"{path} can be read by other users; delete it to get a new one")


def _bytes(text: str) -> bytes:
    return text.encode("utf-8", errors="replace")


class SignInLocked(RuntimeError):
    pass


class Gate:
    def __init__(self, key: str, now: Callable[[], float] = time.time) -> None:
        self._key = key.encode("ascii")
        self._now = now
        self._lock = threading.Lock()
        self._wrong = 0
        self._locked_until = 0.0
        self._codes: dict[str, float] = {}

    # ----- starting a session -------------------------------------------
    def new_code(self) -> str:
        """A code that starts one session within the next minute."""
        code = secrets.token_urlsafe(KEY_BYTES)
        with self._lock:
            self._codes[code] = self._now() + CODE_SECONDS
        return code

    def sign_in(self, key: str) -> str | None:
        """A session cookie value for the page key, else None."""
        with self._lock:
            if self._now() < self._locked_until:
                raise SignInLocked
            if not hmac.compare_digest(_bytes(key), self._key):
                self._wrong += 1
                if self._wrong >= MAX_WRONG_KEYS:
                    self._wrong, self._locked_until = 0, self._now() + LOCKED_SECONDS
                return None
            self._wrong = 0
        return self._new_session()

    def sign_in_with_code(self, code: str) -> str | None:
        """The same for a code from new_code.

        Wrong codes are not counted: they cannot be guessed, and any website could
        send the browser to a link with a wrong one and so lock the user out.
        """
        with self._lock:
            self._codes = {c: end for c, end in self._codes.items() if self._now() < end}
            matching = [c for c in self._codes if hmac.compare_digest(_bytes(code), _bytes(c))]
            for used in matching:
                del self._codes[used]
        return self._new_session() if matching else None

    def _new_session(self) -> str:
        issued, nonce = str(int(self._now())), secrets.token_hex(16)
        return f"{issued}.{nonce}.{self._mac(issued, nonce)}"

    # ----- checking a session -------------------------------------------
    def is_session(self, cookie: str | None) -> bool:
        match = SESSION_PATTERN.fullmatch(cookie or "")
        if match is None:
            return False
        expected = self._mac(match["issued"], match["nonce"])
        age = self._now() - int(match["issued"])
        return hmac.compare_digest(expected, match["mac"]) and -60 <= age < SESSION_SECONDS

    def _mac(self, issued: str, nonce: str) -> str:
        return hmac.new(self._key, f"session:{issued}:{nonce}".encode("ascii"),
                        hashlib.sha256).hexdigest()
