"""Exercise both notice windows without a desktop or a real input device."""

import ctypes
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from local_call_assistant.desktop import recording_notice as notice


@pytest.mark.parametrize("kind", ["start", "quiet"])
def test_notice_uses_monitor_work_area_message_font_and_releases_objects(monkeypatch, kind):
    user, gdi = Mock(), Mock()
    monkeypatch.setattr(ctypes, "WinDLL", lambda name: user if name == "user32" else gdi, raising=False)
    monkeypatch.setattr(ctypes, "WINFUNCTYPE", lambda *args: lambda callback: callback, raising=False)
    monkeypatch.setattr(notice, "sys", SimpleNamespace(stdout=SimpleNamespace(buffer=None)))
    monkeypatch.setattr(notice, "_send", lambda *args: None)
    monkeypatch.setattr(notice.notice_style, "_dark", lambda: kind == "start")
    gdi.DwmSetWindowAttribute.side_effect = OSError  # older Windows, still show the notice
    user.SetThreadDpiAwarenessContext.return_value = 1
    user.MonitorFromPoint.return_value = 1
    user.GetDpiForWindow.return_value = 144
    user.CreateWindowExW.side_effect = iter(range(1, 20))
    user.SetWindowLongPtrW.return_value = 42
    user.SetWindowLongW.return_value = 42
    def client(parent, rect):
        rect._obj.right = 602
        return True

    user.GetClientRect.side_effect = client
    user.IsWindow.side_effect = [True, False, True, True]
    user.PeekMessageW.return_value = False
    gdi.CreateFontIndirectW.return_value = 99
    gdi.CreateSolidBrush.return_value = 100
    gdi.GetStockObject.return_value = 101

    def monitor(handle, info):
        work = info._obj.rcWork
        work.left, work.top, work.right, work.bottom = -1600, 80, -80, 980
        return True

    def metrics(action, size, data, flags, dpi):
        assert action == 0x29 and dpi == 144 and data._obj.cbSize == size
        data._obj.lfMessageFont.lfHeight = -18
        return True

    def shown(parent, mode):
        replace = user.SetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else user.SetWindowLongW
        callback = replace.call_args.args[2]
        assert callback(1, 0x21, 0, 0) == 3  # WM_MOUSEACTIVATE → MA_NOACTIVATE
        assert callback(1, 0x138, 12, 2) == 100
        assert gdi.SetBkColor.call_args.args[1] == (0x202020 if kind == "start" else 0xFFFFFF)
        if kind == "start":
            # A command outside the matching mouse dispatch must not give consent.
            button = next(i for i, call in enumerate(user.CreateWindowExW.call_args_list, 1)
                          if call.args[1] == "BUTTON")
            callback(1, 0x111, 1, button)
            item = notice.notice_style.DrawItem(hwnd=button, dc=12)
            for state in (0, 1, 4):
                item.state = state
                assert callback(1, 0x2B, 1, ctypes.addressof(item)) == 1
                assert user.DrawTextW.call_args.args[1] == next(iter(notice.YES.values()))
            assert gdi.RestoreDC.call_count == 3
            faces = [c.args[1] for c in gdi.SetDCBrushColor.call_args_list[::2]]
            assert len(set(faces)) == 3 and max(faces) < 0x808080

    user.ShowWindow.side_effect = shown
    user.GetMonitorInfoW.side_effect = monitor
    user.SystemParametersInfoForDpi.side_effect = metrics
    request = {"program": "Mint" * 50, "microphone": "Pear" * 50, "computer": "Lime" * 50}
    notice._window(time.perf_counter() + 60, kind, request)
    windows = [c.args for c in user.CreateWindowExW.call_args_list]
    assert windows[0][0] & 0x08000000  # WS_EX_NOACTIVATE
    assert user.ShowWindow.call_args.args[1] == 4
    _, x, y, width, height, _ = user.MoveWindow.call_args.args
    assert -1600 <= x and x + width <= -80 and 80 <= y and y + height <= 980
    assert width == 624 and height == (573 if kind == "start" else 192)
    if kind == "start":
        assert all(w[4] == 602 - w[4] - w[6] == 16 for w in windows[1:])
        attr = gdi.DwmSetWindowAttribute.call_args.args
        assert attr[1] == 20 and attr[2]._obj.value and attr[3] == ctypes.sizeof(attr[2]._obj)
        assert all(w[3] & 15 == 11 for w in windows if w[1] == "BUTTON")
    else:
        gdi.DwmSetWindowAttribute.assert_not_called()
        assert all(w[4] >= 24 and w[4] + w[6] <= width for w in windows[1:])
    assert all(w[7] == 60 for w in windows if w[1] == "BUTTON")
    if kind == "start":
        for name in request.values():
            label, = (w for w in windows if name in w[2])
            assert label[3] & 0x4000  # SS_ENDELLIPSIS
    assert gdi.CreateFontIndirectW.call_args.args[0]._obj.lfHeight == -18
    assert len([c for c in user.SendMessageW.call_args_list if c.args[1] == 0x30]) == len(windows) - 1
    user.DestroyWindow.assert_called_once()
    assert {c.args[0].value for c in gdi.DeleteObject.call_args_list} == {99, 100}


def test_older_windows_scales_the_system_message_font():
    user = Mock(spec=["SystemParametersInfoW", "GetDpiForSystem"])
    user.GetDpiForSystem.return_value = 120

    def metrics(action, size, data, flags):
        assert action == 0x29 and data._obj.cbSize == size
        data._obj.lfMessageFont.lfHeight = -15
        return True

    user.SystemParametersInfoW.side_effect = metrics
    assert notice.notice_style._message_font(user, 160).lfHeight == -20


@pytest.fixture
def display(monkeypatch):
    user, theme = Mock(), Mock()
    theme.control.side_effect = iter(range(10, 20))
    monkeypatch.setattr(ctypes, "WINFUNCTYPE", lambda *args: lambda callback: callback, raising=False)
    monkeypatch.setattr(notice, "sys", SimpleNamespace(stdout=SimpleNamespace(buffer=None),
                                                       stdin=SimpleNamespace(buffer=None)))
    sent = []
    monkeypatch.setattr(notice, "_send", lambda pipe, tag, data: sent.append((tag, data)))
    user.SetWindowLongPtrW.return_value = user.SetWindowLongW.return_value = 42
    user.IsWindow.return_value = True
    user.PeekMessageW.return_value = False

    def shown(*args):
        replace = user.SetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else user.SetWindowLongW
        user.callback = replace.call_args.args[2]

    def run(kind="quiet"):
        request = dict(program="Mint", microphone="Pear", computer="Lime", token="bud")
        notice._display(user, ctypes.c_void_p(1), theme, time.perf_counter() + 60, kind, request)
        return sent

    user.ShowWindow.side_effect = shown
    return user, run


@pytest.mark.parametrize("message, target, expected", [
    (0x111, 1, []), (0xF5, 12, []), (0x101, 12, []), (0x202, 11, []),
    (0x202, 12, [b"stop"]),
])
def test_end_accepts_only_matching_button_mouse_dispatch(display, message, target, expected):
    user, run = display
    user.IsWindow.side_effect = [True, False, True]
    pending = [message]

    def peek(msg, *args):
        if not pending:
            return False
        msg._obj.hWnd, msg._obj.message = target, pending.pop()
        return True

    user.PeekMessageW.side_effect = peek
    user.DispatchMessageW.side_effect = lambda msg: user.callback(1, 0x111, 2, 12)
    assert [data for tag, data in run() if tag == b"B"] == expected


def test_heartbeat_does_not_repaint_unchanged_question(display, monkeypatch):
    user, run = display
    user.IsWindow.side_effect = [True, True, False, True]
    monkeypatch.setattr(notice, "time", SimpleNamespace(monotonic=iter(range(4)).__next__,
                                                       perf_counter=time.perf_counter, sleep=lambda _: None))
    assert run("start") == [(b"H", b".")]*2
    user.SetWindowTextW.assert_called_once()


def test_start_still_dispatches_while_waiting_for_reply(display, monkeypatch):
    user, run = display
    ui = threading.current_thread()
    reading, painted = threading.Event(), threading.Event()
    messages = [0x202, None, 0xF]
    deadline = time.monotonic() + 5
    readers = []

    def read(*args):
        readers.append(threading.current_thread())
        reading.set()
        if readers[-1] is not ui:
            painted.wait(2)
        return b"E", b"Try again"

    def peek(msg, *args):
        assert time.monotonic() < deadline
        if not messages:
            return False
        message = messages.pop(0)
        if message is None:
            return False
        msg._obj.hWnd, msg._obj.message = 15, message
        return True

    def dispatch(msg):
        if msg._obj.message == 0x202:
            user.callback(1, 0x111, 1, 15)
        else:
            assert reading.wait(2)
            painted.set()

    def update(label, text):
        if text == "Try again":
            user.IsWindow.return_value = False

    monkeypatch.setattr(notice, "_read", read)
    user.SetWindowTextW.side_effect = update
    user.PeekMessageW.side_effect = peek
    user.DispatchMessageW.side_effect = dispatch
    assert (b"B", b"bud|" + next(iter(notice.YES)).encode()) in run("start")
    assert readers and readers[0] is not ui and painted.is_set()
    assert user.EnableWindow.call_count == 3
    assert user.SetWindowTextW.call_args.args[1] == "Try again"


def test_the_drawing_order_is_laid_out_as_windows_sends_it():
    # DRAWITEMSTRUCT: CtlType, CtlID, itemID, itemAction, itemState, then the handles.
    item = notice.notice_style.DrawItem
    assert [name for name, _ in item._fields_] == [
        "kind", "id", "item", "action", "state", "hwnd", "dc", "rect", "data"]
    assert item.state.offset == 16
    pointer = ctypes.sizeof(ctypes.c_void_p)
    assert item.hwnd.offset == (24 if pointer == 8 else 20)
    assert item.rect.offset == item.hwnd.offset + 2 * pointer
