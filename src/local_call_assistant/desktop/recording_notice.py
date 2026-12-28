"""Non-activating Windows reminder. Start consent travels only on a private pair of pipes."""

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

from local_call_assistant.recording.call_start import Question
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


CONSENT = "Has everyone agreed to be recorded?"
YES = {"everyone-agreed": "Yes, everyone who can be heard agreed",
       "only-me": "Only my own voice can be heard"}


def ask(question: Question, names: dict[str, str], answer: Callable[[str, str], str]) -> None:
    request = {"kind": "start", "deadline": str(question.deadline), "token": question.token,
               "program": question.program, **names}
    child = _Child(request, question.closed, command=COMMAND, timeout=15)
    question.alive = lambda: child.process.poll() is None
    try:
        while not question.closed.is_set():
            tag, data = _read(child.process.stdout, (b"H", b"B"))
            if question.closed.is_set() or child.process.poll() is not None:
                return
            child.active = time.monotonic()
            child.answered = True
            if tag == b"B":
                token, state = data.decode("ascii").split("|")
                if state not in YES:
                    return
                error = answer(token, state)
                if error and not question.closed.is_set():
                    _send(child.process.stdin, b"E", error.encode("utf-8"))
                    question.closed.wait(10)
                return
            if data != b".":
                return
    finally:
        question.closed.set()


def _window(deadline: float, kind: str, request: dict[str, str] | None = None) -> None:
    paused = kind == "pause"
    start = kind == "start" and request is not None
    user = ctypes.WinDLL("user32")
    create = user.CreateWindowExW
    create.restype = win.HWND
    create.argtypes = [win.DWORD, win.LPCWSTR, win.LPCWSTR, win.DWORD, ctypes.c_int,
                       ctypes.c_int, ctypes.c_int, ctypes.c_int, win.HWND, win.HMENU,
                       win.HINSTANCE, win.LPVOID]
    # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST, WS_POPUP | WS_BORDER
    x = max(0, user.GetSystemMetrics(0) - 440)
    style = 0x80C80000 if start else 0x80800000  # caption and close button for consent
    hwnd = create(0x08000088, "STATIC", "Call Assistant" if start else "", style,
                  x, 40, 416, 382 if start else 128,
                  None, None, None, None)
    if not hwnd:
        raise OSError
    parent = win.HWND(hwnd)
    child = 0x50000000  # WS_CHILD | WS_VISIBLE
    label = create(0, "STATIC", "", child | 0x80, 16, 12, 380, 58, parent, None, None, None)
    if start:
        for index, words in enumerate((f"Microphone: {request['microphone']}",
                                       f"Speakers: {request['computer']}", CONSENT)):
            if not create(0, "STATIC", words, child | 0x4080, 16, 74 + index * 36,
                          380, 34, parent, None, None, None):
                raise OSError
    buttons = {}
    labels = (*YES.values(), "Not this call") if start else ("Stay paused" if paused else "Keep recording", "Stop now")
    for index, text in enumerate(labels):
        x, y, width = (16, 180 + index * 50, 380) if start else (16 + index * 196, 70, 180)
        handle = create(0, "BUTTON", text, child | 0x2000, x, y, width, 40,
                        parent, index + 1, None, None)
        if not label or not handle:
            raise OSError
        buttons[handle] = ((*YES, "no")[index].encode() if start else (b"keep", b"stop")[index])

    proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, win.HWND, win.UINT, win.WPARAM, win.LPARAM)
    selected = None
    click = None

    @proc_type
    def receive(window: int, message: int, word: int, source: int) -> int:
        nonlocal selected
        if message == 0x84:  # keep the native close button but never pass clicks through
            hit = user.DefWindowProcW(win.HWND(window), message, win.WPARAM(word), win.LPARAM(source))
            return hit if start else 1
        if message == 0x21:  # WM_MOUSEACTIVATE
            return 3  # MA_NOACTIVATE
        if message == 0x111 and word >> 16 == 0 and source in buttons:  # BN_CLICKED
            # For consent, only handle a button notification inside the
            # dispatch of that button's click, never a stand-alone command.
            if selected is None and (not start or source == click):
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
            if start:
                if time.perf_counter() >= deadline:
                    return
                text = f"{request['program']} is using the microphone. Record this call?"
            elif kind == "playback":
                text = "No program has used the microphone for 3 minutes. Is the call still on?"
            elif deadline:
                seconds = max(0, math.ceil(deadline - time.perf_counter()))
                text = (f"Recording stops and is saved in {seconds} seconds."
                        if seconds else "Checking again…")
            user.SetWindowTextW(win.HWND(label), text)
            _send(sys.stdout.buffer, b"H", b".")
            next_update = time.monotonic() + 0.25
        while user.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            click = msg.hWnd if msg.message == 0x202 else None  # WM_LBUTTONUP
            user.DispatchMessageW(ctypes.byref(msg))
            click = None
        time.sleep(0.02)
    if start and selected and selected != b"no" and user.IsWindow(parent):
        for handle in buttons:
            user.EnableWindow(win.HWND(handle), False)
        _send(sys.stdout.buffer, b"B", request["token"].encode("ascii") + b"|" + selected)
        # Success closes the child. Only a failure comes back on this pipe.
        _, reason = _read(sys.stdin.buffer, (b"E",))
        user.SetWindowTextW(win.HWND(label), reason.decode("utf-8"))
        while user.IsWindow(parent):
            while user.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.05)
    elif not start and selected:
        _send(sys.stdout.buffer, b"B", selected)


if __name__ == "__main__":
    try:
        _, data = _read(sys.stdin.buffer, (b"?",))
        request = json.loads(data)
        if request["kind"] != "start":
            threading.Thread(target=_lifeline, daemon=True).start()
        _window(float(request["deadline"]), request["kind"], request)
    finally:
        os._exit(0)
