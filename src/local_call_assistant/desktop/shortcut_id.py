"""Stamp System.AppUserModel.ID on a .lnk just saved by the source launcher."""
from __future__ import annotations

import ctypes as c
import sys
import uuid
from pathlib import Path

from local_call_assistant.desktop.window import APP_ID


def stamp(path: Path) -> None:
    # IPropertyStore on the shortcut itself. WScript.Shell has no AppID setter.
    ptr = c.c_void_p
    store = ptr()
    ole = c.oledll.ole32
    ole.CoInitialize(None)
    try:
        iid = uuid.UUID("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99").bytes_le
        c.oledll.shell32.SHGetPropertyStoreFromParsingName(
            str(path), None, 2, iid, c.byref(store))  # GPS_READWRITE
        table = c.cast(store, c.POINTER(c.POINTER(ptr))).contents
        release = c.WINFUNCTYPE(c.c_ulong, ptr)(table[2])
        try:
            # PKEY_AppUserModel_ID, VT_LPWSTR. SetValue copies the string.
            key = uuid.UUID("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3").bytes_le + (5).to_bytes(4, "little")
            value = c.create_string_buffer(24)
            text = c.c_wchar_p(APP_ID)
            value[0] = 31
            c.memmove(c.byref(value, 8), c.byref(text), c.sizeof(text))
            c.WINFUNCTYPE(c.HRESULT, ptr, ptr, ptr)(table[6])(store, key, value)
            c.WINFUNCTYPE(c.HRESULT, ptr)(table[7])(store)
        finally:
            release(store)
    finally:
        ole.CoUninitialize()


if __name__ == "__main__":
    stamp(Path(sys.argv[1]))
