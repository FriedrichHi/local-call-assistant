"""The server owns the page process and both ends of its lifetime."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from local_call_assistant.desktop import installed, update_files, window_engine

TITLE = "Local Call Assistant"
APP_ID = "FriedrichHi.LocalCallAssistant"
START_SECONDS = 40
_lock = threading.RLock()
_children: dict[Path, subprocess.Popen[bytes]] = {}
_pending: dict[Path, threading.Event] = {}


def _icon() -> Path:
    if sys.platform == "linux":
        return Path(__file__).resolve().parents[1] / "web/static/icon.svg"
    base = installed.program_folder()
    folder = base / "program" if base else installed.app_folder() / installed.LAUNCHER
    return folder / "call-assistant.ico"


def interactive() -> bool:
    return bool(sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty())


class Address(Protocol):
    def __call__(self, *, sign_in: bool = True) -> str: ...


def terminal(address: str, fresh: Callable[[], str]) -> None:
    if not interactive():
        return
    try:
        print(f"{address}\nPress Enter to open the page in your browser ", end="", flush=True)
        # input() holds the C stdin lock while waiting, hanging process exit
        # on Ctrl+C even in a daemon thread. Read the terminal line directly.
        if os.read(sys.stdin.fileno(), 4096) in (b"\n", b"\r\n"):
            webbrowser.open(fresh())
    except (EOFError, OSError):
        return


def _send(child: subprocess.Popen[bytes], message: str) -> bool:
    if child.poll() is not None or not child.stdin:
        return False
    try:
        child.stdin.write((message + "\n").encode())
        child.stdin.flush()
        return True
    except (OSError, ValueError):
        return False


def _stop(child: subprocess.Popen[bytes]) -> None:
    _send(child, "close")
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
    if child.stdin:
        child.stdin.close()
    if child.stdout:
        child.stdout.close()


def _start(address: str, root: Path, cancelled: threading.Event) -> bool:
    data = root.absolute() / "page-window"
    data.mkdir(mode=0o700, exist_ok=True)
    update_files.ordinary(data, directory=True)
    command = [sys.executable, "-I", "-B", str(Path(__file__).with_name("page_window.py"))]
    request = dict(address=address, title=TITLE, icon=str(_icon()), data_folder=str(data),
                   app_id=APP_ID)
    answers: queue.Queue[bytes] = queue.Queue()
    with _lock:
        if cancelled.is_set():
            return False
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        _children[root] = child

    def read() -> None:
        try:
            answers.put(child.stdout.readline(32).strip())
        except (ValueError, OSError):
            answers.put(b"failed")

    if _send(child, json.dumps(request)):
        threading.Thread(target=read, daemon=True).start()
        try:
            if answers.get(timeout=START_SECONDS) == b"started" and not cancelled.is_set():
                return True
        except queue.Empty:
            pass
    with _lock:
        if _children.get(root) is child:
            del _children[root]
            _stop(child)
    return False


def is_open(root: Path) -> bool:
    with _lock:
        return root not in _pending and root in _children and _children[root].poll() is None


def opening(root: Path) -> bool:
    with _lock:
        return root in _pending


def bring_to_front(root: Path) -> bool:
    with _lock:
        return is_open(root) and _send(_children[root], "front")


def _show(address: Address, root: Path, cancelled: threading.Event) -> None:
    try:
        windows = sys.platform == "win32"
        linux = sys.platform == "linux" and os.getenv("LCA_PAGE_WINDOW") == "1"
        try:
            if linux or (windows and window_engine.ready(_icon())):
                if _start(address(), root, cancelled):
                    return
        except (OSError, ValueError, subprocess.SubprocessError):
            pass  # the only fallback is the explicit question below
        if cancelled.is_set():
            return
        if windows:
            if window_engine.ask(window_engine.BROWSER, "Open in browser", _icon()):
                if not cancelled.is_set():
                    webbrowser.open(address())
        else:
            terminal(address(sign_in=False), address)
    finally:
        with _lock:
            if _pending.get(root) is cancelled:
                del _pending[root]


def open_page(address: Address, runtime_root: Path) -> None:
    # Serve requests while the engine starts and the page signs in.
    if sys.platform != "win32" and not interactive():
        return
    with _lock:
        if opening(runtime_root) or bring_to_front(runtime_root):
            return
        if runtime_root in _children:
            _stop(_children.pop(runtime_root))
        cancel = _pending[runtime_root] = threading.Event()
        threading.Thread(target=_show, args=(address, runtime_root, cancel), daemon=True).start()


def close(root: Path) -> None:
    with _lock:
        if root in _pending:
            _pending.pop(root).set()
        if root in _children:
            _stop(_children.pop(root))
