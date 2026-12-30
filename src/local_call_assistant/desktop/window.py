"""The page in a window of its own.

Edge (or Chrome) can show one page without tabs and address bar. It gets a browser
profile of its own in the runtime folder. That is not a wall: where Windows is signed in
with a Microsoft account, Edge signs this profile in too, and brings the user's extensions
and history sync with it. Without either browser the page opens as a tab
in the default browser.

That profile is also how the window is found again: the browser that runs with it keeps
a hidden window named after the profile folder, and the windows of that browser are the
ones of this page. A window of another copy of the program, with another runtime folder,
is never touched, whatever its title.
"""

from __future__ import annotations

import os
import subprocess
import webbrowser
from pathlib import Path

PROFILE_DIR = "window"
BROWSER_WINDOW_CLASS = "Chrome_WidgetWin_1"
# The hidden window by which a second start of the browser finds the first one.
PROFILE_WINDOW_CLASS = "Chrome_MessageWindow"
HWND_MESSAGE = -3
WINDOW_SIZE = "1040,900"
SW_RESTORE = 9
WM_CLOSE = 0x0010
# The browsers this program started, to end them with it (see close).
_started: list[subprocess.Popen[bytes]] = []


def browser() -> Path | None:
    """Edge, which every Windows has, or else Chrome."""
    if os.name != "nt":
        return None
    roots = [os.environ.get(name) for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for relative in (r"Microsoft\Edge\Application\msedge.exe",
                     r"Google\Chrome\Application\chrome.exe"):
        for root in filter(None, roots):
            candidate = Path(root) / relative
            if candidate.is_file():
                return candidate
    return None


def profile(runtime_root: Path) -> Path:
    return runtime_root / PROFILE_DIR


def open_page(address: str, runtime_root: Path) -> None:
    """Open the page in its own window, in front."""
    program = browser()
    if program is None:
        webbrowser.open(address)
        return
    _started.append(subprocess.Popen(
        [str(program), f"--app={address}", f"--user-data-dir={profile(runtime_root)}",
         f"--window-size={WINDOW_SIZE}", "--no-first-run", "--no-default-browser-check",
         "--hide-crash-restore-bubble"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))


def bring_to_front(runtime_root: Path) -> bool:
    """Put an open window of the page in front. False if there is none."""
    windows = _page_windows(runtime_root)
    if not windows:
        return False
    user32 = _user32()
    if user32.IsIconic(windows[0]):
        user32.ShowWindow(windows[0], SW_RESTORE)
    user32.SetForegroundWindow(windows[0])
    return True


def close(runtime_root: Path) -> None:
    """Close the page's windows and end the browser that showed them, when the program ends.

    Edge keeps running in the background after its last window is closed, so the one
    this program started is ended here. If the window was taken over by a browser that
    ran with this profile already (left over from a crash), its windows are asked to
    close instead.
    """
    if not _started:
        return  # this program opened no window
    running = [process for process in _started if process.poll() is None]
    _started.clear()
    for process in running:
        process.terminate()
    if not running:
        for window in _page_windows(runtime_root):
            _user32().PostMessageW(window, WM_CLOSE, 0, 0)


def _user32():  # noqa: ANN202 - a ctypes library, Windows only
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowExW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR,
                                     wintypes.LPCWSTR]
    return user32


def _page_windows(runtime_root: Path) -> list[int]:
    """The visible windows of the browser that runs with this program's profile."""
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = _user32()
    owner = _browser_process(user32, profile(runtime_root))
    if owner is None:
        return []
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look_at(window: int, _: int) -> bool:
        # Only our profile’s browser. Its untitled helper windows are not the page.
        if (user32.IsWindowVisible(window) and _class_of(user32, window) == BROWSER_WINDOW_CLASS
                and _process_of(user32, window) == owner
                and user32.GetWindowTextLengthW(window) > 0):
            found.append(window)
        return True

    user32.EnumWindows(look_at, 0)
    return found


def _browser_process(user32: object, profile_folder: Path) -> int | None:
    """The process of the browser that has this profile open, if one has."""
    from ctypes import wintypes

    marker = user32.FindWindowExW(wintypes.HWND(HWND_MESSAGE), None, PROFILE_WINDOW_CLASS,
                                  str(profile_folder))
    return _process_of(user32, marker) if marker else None


def _process_of(user32: object, window: int) -> int:
    import ctypes
    from ctypes import wintypes

    process = wintypes.DWORD()
    user32.GetWindowThreadProcessId(window, ctypes.byref(process))
    return process.value


def _class_of(user32: object, window: int) -> str:
    import ctypes

    text = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(window, text, len(text))
    return text.value
