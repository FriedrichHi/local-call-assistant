"""Where sound comes from. One backend per platform behind one small interface.

A backend only delivers audio. Consent, storage, timing and everything else is
the same for all of them (see recording/recorder.py).
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from threading import Event
from typing import Protocol


# Longer than the writer's look-ahead is not a credible device delay.
MAX_ADC_AGE = 2.0


@dataclass(frozen=True)
class CaptureTime:
    """Half-open sample interval on perf_counter, shared by both processes."""
    first: float
    end: float
    measured: bool

    @classmethod
    def from_callback(cls, times: dict[str, float], now: float, duration: float) -> CaptureTime:
        try:
            adc, current = times["input_buffer_adc_time"], times["current_time"]
            age = current - adc
            # Subtracting two large clock readings can lose a fraction of a microsecond.
            if adc > 0 and math.isfinite(age) and duration - 1e-6 <= age <= MAX_ADC_AGE:
                end = min(now, now - age + duration)
                return cls(end - duration, end, True)
        except (KeyError, TypeError):
            pass
        return cls(now - duration, now, False)


class OnAudio(Protocol):
    """16-bit PCM. The capture interval is stamped before any queue or pipe."""

    def __call__(self, side: str, rate: int, channels: int, data: bytes,
                 stamp: CaptureTime | None = None, /) -> None: ...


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
