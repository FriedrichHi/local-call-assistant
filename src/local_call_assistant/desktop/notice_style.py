"""Win32 layout and drawing for the two short-lived recording windows."""

from __future__ import annotations

import ctypes
from contextlib import ExitStack
from ctypes import wintypes as win

BASE_DPI = 96
SPI_GETNONCLIENTMETRICS = 0x29
WM_SETFONT = 0x30
WM_CTLCOLORSTATIC = 0x138
WM_PAINT = 0x0F
SS_ENDELLIPSIS = 0x4000


class LogFont(ctypes.Structure):
    _fields_ = [("lfHeight", win.LONG), ("lfWidth", win.LONG), ("lfEscapement", win.LONG),
                ("lfOrientation", win.LONG), ("lfWeight", win.LONG),
                ("attributes", ctypes.c_ubyte * 8), ("lfFaceName", win.WCHAR * 32)]


class NonClientMetrics(ctypes.Structure):
    _fields_ = [("cbSize", win.UINT), ("borderScrollCaption", ctypes.c_int * 5),
                ("lfCaptionFont", LogFont), ("smallCaption", ctypes.c_int * 2),
                ("lfSmCaptionFont", LogFont), ("menu", ctypes.c_int * 2),
                ("lfMenuFont", LogFont), ("lfStatusFont", LogFont),
                ("lfMessageFont", LogFont), ("paddedBorderWidth", ctypes.c_int)]


class MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", win.DWORD), ("rcMonitor", win.RECT),
                ("rcWork", win.RECT), ("flags", win.DWORD)]


class Paint(ctypes.Structure):
    _fields_ = [("hdc", win.HDC), ("erase", win.BOOL), ("rect", win.RECT),
                ("restore", win.BOOL), ("update", win.BOOL), ("reserved", ctypes.c_ubyte * 32)]


def work_area(user: ctypes.CDLL, cleanup: ExitStack) -> win.RECT:
    # Select the monitor under the pointer without inspecting another application's window.
    aware = getattr(user, "SetThreadDpiAwarenessContext", None)
    if aware:
        aware.restype = win.HANDLE
        previous = aware(win.HANDLE(-4))  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        if previous:
            cleanup.callback(aware, win.HANDLE(previous))
    point = win.POINT()
    user.GetCursorPos(ctypes.byref(point))
    user.MonitorFromPoint.restype = win.HMONITOR
    monitor = user.MonitorFromPoint(point, 2)  # MONITOR_DEFAULTTONEAREST
    info = MonitorInfo(ctypes.sizeof(MonitorInfo))
    if not user.GetMonitorInfoW(win.HMONITOR(monitor), ctypes.byref(info)):
        raise OSError("No monitor work area")
    return info.rcWork


def _message_font(user: ctypes.CDLL, dpi: int) -> LogFont:
    size = ctypes.sizeof(NonClientMetrics)
    metrics = NonClientMetrics(size)
    args = (SPI_GETNONCLIENTMETRICS, size, ctypes.byref(metrics), 0)
    query = getattr(user, "SystemParametersInfoForDpi", None)
    if query and query(*args, dpi):
        return metrics.lfMessageFont
    if not user.SystemParametersInfoW(*args):
        raise OSError("No message font")
    system = getattr(user, "GetDpiForSystem", lambda: BASE_DPI)() or BASE_DPI
    font = metrics.lfMessageFont
    font.lfHeight = round(font.lfHeight * dpi / system)
    font.lfWidth = round(font.lfWidth * dpi / system)
    return font


def _dark() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme") == (0, winreg.REG_DWORD)
    except OSError:
        return False


class Style:
    def __init__(self, user: ctypes.CDLL, parent: win.HWND, work: win.RECT,
                 start: bool, cleanup: ExitStack) -> None:
        self.user = user
        self.gdi = gdi = ctypes.WinDLL("gdi32")
        height = 382 if start else 128
        dpi = getattr(user, "GetDpiForWindow", lambda hwnd: BASE_DPI)(parent) or BASE_DPI
        self.dpi = min(dpi, (work.right - work.left) * BASE_DPI // 416,
                       (work.bottom - work.top) * BASE_DPI // height)
        width, height = self.px(416), self.px(height)
        x = max(work.left, work.right - self.px(24) - width)
        y = min(work.top + self.px(40), work.bottom - height)
        if not user.MoveWindow(parent, x, y, width, height, False):
            raise OSError("Could not place notice")

        gdi.CreateFontIndirectW.restype = win.HFONT
        self.font = gdi.CreateFontIndirectW(ctypes.byref(_message_font(user, self.dpi)))
        if not self.font:
            raise OSError("Could not create message font")
        cleanup.callback(gdi.DeleteObject, win.HFONT(self.font))
        self.background, self.text = (0x202020, 0xF5F5F5) if _dark() else (0xFFFFFF, 0x151515)
        gdi.CreateSolidBrush.restype = win.HBRUSH
        self.brush = gdi.CreateSolidBrush(self.background)
        if not self.brush:
            raise OSError("Could not create notice brush")
        cleanup.callback(gdi.DeleteObject, win.HBRUSH(self.brush))
        user.BeginPaint.restype = win.HDC

    def px(self, value: int) -> int:
        return round(value * self.dpi / BASE_DPI)

    def control(self, parent: win.HWND, kind: str, words: str, style: int,
                x: int, y: int, width: int, height: int, number: int | None = None) -> int:
        child = 0x50000000  # WS_CHILD | WS_VISIBLE
        handle = self.user.CreateWindowExW(0, kind, words, child | style, self.px(x), self.px(y),
                                           self.px(width), self.px(height), parent, number, None, None)
        if not handle:
            raise OSError("Could not create notice control")
        self.user.SendMessageW(win.HWND(handle), WM_SETFONT, win.WPARAM(self.font), 0)
        return handle

    def paint(self, window: int, message: int, word: int) -> int:
        if message == WM_CTLCOLORSTATIC:
            self.gdi.SetTextColor(win.HDC(word), self.text)
            self.gdi.SetBkColor(win.HDC(word), self.background)
            return self.brush
        paint = Paint()
        hwnd = win.HWND(window)
        dc = self.user.BeginPaint(hwnd, ctypes.byref(paint))
        try:
            self.user.FillRect(win.HDC(dc), ctypes.byref(paint.rect), win.HBRUSH(self.brush))
        finally:
            self.user.EndPaint(hwnd, ctypes.byref(paint))
        return 0
