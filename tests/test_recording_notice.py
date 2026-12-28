"""Exercise both notice windows without a desktop or a real input device."""

import ctypes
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
    user.SetThreadDpiAwarenessContext.return_value = 1
    user.MonitorFromPoint.return_value = 1
    user.GetDpiForWindow.return_value = 144
    user.CreateWindowExW.side_effect = iter(range(1, 20))
    user.SetWindowLongPtrW.return_value = 42
    user.SetWindowLongW.return_value = 42
    user.IsWindow.side_effect = [True, False, True, True]
    user.PeekMessageW.return_value = False
    gdi.CreateFontIndirectW.return_value = 99
    gdi.CreateSolidBrush.return_value = 100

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
