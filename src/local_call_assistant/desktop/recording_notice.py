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
from contextlib import ExitStack
from ctypes import wintypes as win

from local_call_assistant.capture.side_process import _Child, _lifeline, _read, _send
from local_call_assistant.desktop import notice_style
from local_call_assistant.recording.call_start import Question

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
    start = kind == "start" and request is not None
    user = ctypes.WinDLL("user32")
    create = user.CreateWindowExW
    create.restype = win.HWND
    create.argtypes = [win.DWORD, win.LPCWSTR, win.LPCWSTR, win.DWORD, ctypes.c_int,
                       ctypes.c_int, ctypes.c_int, ctypes.c_int, win.HWND, win.HMENU,
                       win.HINSTANCE, win.LPVOID]
    with ExitStack() as cleanup:
        work = notice_style.work_area(user, cleanup)
        # Create hidden on the target monitor so GetDpiForWindow sees its scale.
        # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST, WS_CLIPCHILDREN
        style = 0x82C80000 if start else 0x82800000
        hwnd = create(0x08000088, "STATIC", "Call Assistant" if start else "", style,
                      work.left, work.top, 1, 1, None, None, None, None)
        if not hwnd:
            raise OSError
        parent = win.HWND(hwnd)
        try:
            theme = notice_style.Style(user, parent, work, start, cleanup)
            _display(user, parent, theme, deadline, kind, request)
        finally:
            if user.IsWindow(parent):
                user.DestroyWindow(parent)


def _display(user: ctypes.CDLL, parent: win.HWND, theme: notice_style.Style,
             deadline: float, kind: str, request: dict[str, str] | None) -> None:
    paused = kind == "pause"
    start = kind == "start" and request is not None
    plain = 0x80  # SS_NOPREFIX: a device name can contain an ampersand
    if start:
        names = plain | notice_style.SS_ENDELLIPSIS
        theme.control(parent, "STATIC", request["program"], names, 16, 8, 380, 22)
        label = theme.control(parent, "STATIC", "", plain, 16, 30, 380, 44)
        for index, words in enumerate((f"Microphone: {request['microphone']}",
                                       f"Speakers: {request['computer']}")):
            theme.control(parent, "STATIC", words, names, 16, 74 + index * 36, 380, 34)
        theme.control(parent, "STATIC", CONSENT, plain, 16, 146, 380, 34)
    else:
        label = theme.control(parent, "STATIC", "", plain, 16, 12, 380, 58)
    buttons = {}
    labels = (*YES.values(), "Not this call") if start else ("Stay paused" if paused else "Keep recording", "Stop now")
    for index, text in enumerate(labels):
        x, y, width = (16, 180 + index * 50, 380) if start else (16 + index * 196, 70, 180)
        handle = theme.control(parent, "BUTTON", text, 0x2000, x, y, width, 40, index + 1)
        buttons[handle] = ((*YES, "no")[index].encode() if start else (b"keep", b"stop")[index])

    proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, win.HWND, win.UINT, win.WPARAM, win.LPARAM)
    selected = None
    click = None

    @proc_type
    def receive(window: int, message: int, word: int, source: int) -> int:
        nonlocal selected
        if message == notice_style.WM_DRAWITEM and source and 1 <= word <= len(buttons):
            return theme.draw_button(source)
        if message in (notice_style.WM_CTLCOLORSTATIC, notice_style.WM_PAINT):
            return theme.paint(window, message, word)
        if message == 0x84:  # keep the native close button but never pass clicks through
            hit = user.DefWindowProcW(win.HWND(window), message, win.WPARAM(word), win.LPARAM(source))
            return hit if start else 1
        if message == 0x21:  # WM_MOUSEACTIVATE
            return 3  # MA_NOACTIVATE
        if message == 0x111 and word >> 16 == 0 and source in buttons:  # BN_CLICKED
            # Both windows require a notification inside that button's mouse dispatch.
            if selected is None and source == click:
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
    try:
        user.ShowWindow(parent, 4)  # SW_SHOWNOACTIVATE
        msg = win.MSG()
        next_update = 0.0
        previous = None
        while selected is None and user.IsWindow(parent):
            if time.monotonic() >= next_update:
                text = "Save the paused recording?" if paused else "Stop and save the recording?"
                if start:
                    if time.perf_counter() >= deadline:
                        return
                    text = "Using the microphone. Record this call?"
                elif kind == "playback":
                    text = "No program has used the microphone for 3 minutes. Is the call still on?"
                elif deadline:
                    seconds = max(0, math.ceil(deadline - time.perf_counter()))
                    text = (f"Recording stops and is saved in {seconds} seconds."
                            if seconds else "Checking again…")
                if text != previous:
                    user.SetWindowTextW(win.HWND(label), text)
                    previous = text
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
            _wait_for_reply(user, parent, label)
        elif not start and selected:
            _send(sys.stdout.buffer, b"B", selected)
    finally:
        if user.IsWindow(parent):
            replace(parent, -4, ctypes.c_void_p(old))


def _wait_for_reply(user: ctypes.CDLL, parent: win.HWND, label: int) -> None:
    # Success closes the child. Only a failure comes back on this pipe.
    ready = threading.Event()
    error = None

    def read_reply() -> None:
        nonlocal error
        try:
            _, reason = _read(sys.stdin.buffer, (b"E",))
            error = reason.decode("utf-8")
        except (EOFError, OSError, ValueError):
            return
        finally:
            ready.set()

    threading.Thread(target=read_reply, daemon=True).start()
    msg = win.MSG()
    while user.IsWindow(parent):
        if ready.is_set():
            if not error:
                return
            user.SetWindowTextW(win.HWND(label), error)
            ready.clear()
        while user.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            user.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.02)


if __name__ == "__main__":
    try:
        _, data = _read(sys.stdin.buffer, (b"?",))
        request = json.loads(data)
        if request["kind"] != "start":
            threading.Thread(target=_lifeline, daemon=True).start()
        _window(float(request["deadline"]), request["kind"], request)
    finally:
        os._exit(0)
