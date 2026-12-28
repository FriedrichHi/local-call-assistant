"""Per-user Windows startup and the icon for a running call watcher."""

from __future__ import annotations

import ctypes
import os
import threading
from collections.abc import Callable
from ctypes import wintypes as win

from local_call_assistant.desktop import installed

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "LocalCallAssistant"
BACKGROUND = " --background"


def command() -> str | None:
    root = installed.program_folder()
    if not root:
        return None
    python = root / "program" / "python" / "pythonw.exe"
    return f'"{python}" -B -m local_call_assistant.desktop{BACKGROUND}'


def registration() -> tuple[bool | None, bool]:
    """Whether startup is enabled (None if unavailable), and whether it needs upgrading."""
    expected = command()
    if not expected:
        return None, False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as key:
            value = winreg.QueryValueEx(key, VALUE)
            legacy = value == (expected.removesuffix(BACKGROUND), winreg.REG_SZ)
            return legacy or value == (expected, winreg.REG_SZ), legacy
    except FileNotFoundError:
        return False, False
    except OSError:
        return None, False


def enabled() -> bool | None:
    return registration()[0]


def change(wanted: bool, *, legacy: bool = False) -> None:
    expected = command()
    if not expected or type(wanted) is not bool:
        raise ValueError
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as key:
        if wanted:
            # Restore the original command if saving the settings failed.
            value = expected.removesuffix(BACKGROUND) if legacy else expected
            winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, value)
        else:
            try:
                winreg.DeleteValue(key, VALUE)
            except FileNotFoundError:
                pass  # already off
    if registration() != (wanted, legacy):
        raise OSError


class Icon(ctypes.Structure):
    # NOTIFYICONDATAW v1, through the tooltip.
    _fields_ = [("size", win.DWORD), ("window", win.HWND), ("id", win.UINT),
                ("flags", win.UINT), ("message", win.UINT), ("icon", win.HICON),
                ("tip", ctypes.c_wchar * 64)]


def tray(show: Callable[[], None], stop: threading.Event) -> None:
    if os.name == "nt":
        threading.Thread(target=_icon, args=(show, stop), daemon=True).start()


def _icon(show: Callable[[], None], stop: threading.Event) -> None:
    user = ctypes.WinDLL("user32")
    notify = ctypes.WinDLL("shell32").Shell_NotifyIconW
    user.CreateWindowExW.restype = win.HWND
    handle = user.CreateWindowExW(0, "STATIC", "", 0, 0, 0, 0, 0, None, None, None, None)
    if not handle:
        return
    window = win.HWND(handle)
    user.LoadImageW.restype = win.HICON
    root = installed.program_folder()
    folder = root / "program" if root else installed.app_folder() / installed.LAUNCHER
    image = user.LoadImageW(None, str(folder / "call-assistant.ico"), 1, 16, 16, 0x10)
    event = 0x8001
    item = Icon(ctypes.sizeof(Icon), window, 1, 7, event, image, "Local Call Assistant")
    try:
        if not image or not notify(0, ctypes.byref(item)):
            return
        msg = win.MSG()
        restart = user.RegisterWindowMessageW("TaskbarCreated")
        while not stop.wait(0.15):
            while user.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                if msg.message == event and msg.lParam == 0x202:  # WM_LBUTTONUP
                    threading.Thread(target=show, daemon=True).start()
                elif msg.message == restart:
                    notify(0, ctypes.byref(item))
                else:
                    user.DispatchMessageW(ctypes.byref(msg))
    finally:
        notify(2, ctypes.byref(item))
        if image:
            user.DestroyIcon(win.HICON(image))
        user.DestroyWindow(window)
