"""Non-activating Windows reminder. The child knows only the notice type and timing."""

from __future__ import annotations

import ctypes
import json
import math
import os
import sys
import threading
import time
from collections.abc import Callable
from ctypes import wintypes as win

from local_call_assistant.capture.side_process import _Child, _lifeline, _read, _send

COMMAND = (sys.executable, "-B", "-m", "local_call_assistant.desktop.recording_notice")


def show(cancel: threading.Event, deadline: float | None, kind: str,
         answer: Callable[[str], None]) -> None:
    def listen() -> None:
        request = {"deadline": str(deadline or 0), "kind": kind}
        try:
            child = _Child(request, cancel, command=COMMAND)
            while not cancel.is_set():
                tag, data = _read(child.process.stdout, (b"H", b"B"))
                if cancel.is_set():
                    break
                if tag == b"B":
                    if data in (b"keep", b"stop"):
                        answer(data.decode("ascii"))
                    break
                if data != b".":
                    break
                child.active = time.monotonic()
                child.answered = True
        except Exception:
            return  # the page and its title remain available
        finally:
            cancel.set()

    threading.Thread(target=listen, daemon=True).start()


def _window(deadline: float, kind: str) -> None:
    paused = kind == "pause"
    user = ctypes.WinDLL("user32")
    create = user.CreateWindowExW
    create.restype = win.HWND
    create.argtypes = [win.DWORD, win.LPCWSTR, win.LPCWSTR, win.DWORD, ctypes.c_int,
                       ctypes.c_int, ctypes.c_int, ctypes.c_int, win.HWND, win.HMENU,
                       win.HINSTANCE, win.LPVOID]
    # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST, WS_POPUP | WS_BORDER
    x = max(0, user.GetSystemMetrics(0) - 440)
    hwnd = create(0x08000088, "STATIC", "", 0x80800000, x, 40, 416, 128,
                  None, None, None, None)
    if not hwnd:
        raise OSError
    parent = win.HWND(hwnd)
    child = 0x50000000  # WS_CHILD | WS_VISIBLE
    label = create(0, "STATIC", "", child, 16, 12, 380, 50, parent, None, None, None)
    buttons = {}
    for index, text in enumerate(("Stay paused" if paused else "Keep recording", "Stop now")):
        handle = create(0, "BUTTON", text, child, 16 + index * 196, 70, 180, 40,
                        parent, index + 1, None, None)
        if not label or not handle:
            raise OSError
        buttons[handle] = (b"keep", b"stop")[index]

    proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, win.HWND, win.UINT, win.WPARAM, win.LPARAM)
    selected = None

    @proc_type
    def receive(window: int, message: int, word: int, source: int) -> int:
        nonlocal selected
        if message == 0x84:  # WM_NCHITTEST: don't let the static control pass clicks through
            return 1  # HTCLIENT
        if message == 0x21:  # WM_MOUSEACTIVATE
            return 3  # MA_NOACTIVATE
        if message == 0x111 and word >> 16 == 0 and source in buttons:  # BN_CLICKED
            selected = buttons[source]
            return 0
        return user.CallWindowProcW(old, window, message, word, source)

    replace = user.SetWindowLongPtrW if ctypes.sizeof(win.HWND) == 8 else user.SetWindowLongW
    replace.restype = ctypes.c_void_p
    old = replace(parent, -4, receive)
    if not old:
        raise OSError
    # The previous procedure can be a special value only CallWindowProc understands.
    user.CallWindowProcW.argtypes = [ctypes.c_void_p, win.HWND, win.UINT, win.WPARAM, win.LPARAM]
    user.CallWindowProcW.restype = ctypes.c_ssize_t
    user.ShowWindow(parent, 4)  # SW_SHOWNOACTIVATE
    msg = win.MSG()
    next_update = 0.0
    while selected is None and user.IsWindow(parent):
        if time.monotonic() >= next_update:
            text = "Save the paused recording?" if paused else "Stop and save the recording?"
            if kind == "playback":
                text = "No program has used the microphone for 3 minutes. Is the call still on?"
            elif deadline:
                seconds = max(0, math.ceil(deadline - time.perf_counter()))
                text = (f"Recording stops and is saved in {seconds} seconds."
                        if seconds else "Checking again…")
            user.SetWindowTextW(win.HWND(label), text)
            _send(sys.stdout.buffer, b"H", b".")
            next_update = time.monotonic() + 0.25
        while user.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            user.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.02)
    if selected:
        _send(sys.stdout.buffer, b"B", selected)


if __name__ == "__main__":
    try:
        _, data = _read(sys.stdin.buffer, (b"?",))
        threading.Thread(target=_lifeline, daemon=True).start()
        request = json.loads(data)
        _window(float(request["deadline"]), request["kind"])
    finally:
        os._exit(0)
