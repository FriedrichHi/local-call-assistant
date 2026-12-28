"""Where sound comes from. One backend per platform behind one small interface.

A backend only delivers audio. Consent, storage, timing and everything else is
the same for all of them (see recording/recorder.py).
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from threading import Event
from typing import Protocol

# side ("microphone" or "computer"), sample rate, channels, 16-bit PCM.
# Called on the sound system's own thread: it must return at once.
OnAudio = Callable[[str, int, int, bytes], None]


class CaptureError(RuntimeError):
    """Sound cannot be recorded; the text is shown to the user."""


class RecorderError(CaptureError):
    """Something that cannot be done right now; the text is shown to the user."""


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    default: bool


class Capture(Protocol):
    selected: dict[str, Device]

    def close_side(self, side: str) -> None:
        """Release one side without interrupting the other."""

    def lost(self) -> set[str]:
        """Sides whose device has stopped, for example because it was unplugged."""

    def overflows(self) -> int:
        """How often the system reported that it had to throw sound away."""

    def close(self) -> None: ...


class Backend(Protocol):
    def devices(self) -> dict[str, list[Device]]:
        """Devices by side. A side without any device cannot be recorded."""

    def open(self, chosen: dict[str, str], on_audio: OnAudio) -> Capture:
        """Start both sides. ``chosen`` maps a side to a device ID; the default otherwise."""

    def open_side(self, side: str, device_id: str, on_audio: OnAudio, cancel: Event) -> Capture:
        """Open just this device. Cancellation also applies while opening."""


def system_backend() -> Backend:
    """The backend for this computer, or CaptureError with the reason why there is none."""
    if sys.platform != "win32":
        raise CaptureError("Recording on this page works on Windows only for now. "
                           "You can add recordings made with another program.")
    try:
        from local_call_assistant.capture.windows_wasapi import WasapiBackend
    except ImportError:
        raise CaptureError("The recording part is not installed. Run: "
                           'pip install -e ".[recording]"') from None
    return WasapiBackend()
