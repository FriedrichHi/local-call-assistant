"""Windows: the microphone, and what the computer plays (WASAPI loopback).

Uses PyAudioWPatch, a PyAudio build that also offers every output device as a
"loopback" input. While nothing is playing, Windows delivers nothing on it; the
timeline fills that with silence. Reading would wait forever then, so both
streams use callbacks.

Nothing is changed on the computer: no device setting, no default device.
"""

from __future__ import annotations

import hashlib
import threading
import time
from typing import Any

import pyaudiowpatch as pyaudio

from local_call_assistant.capture import Capture, CaptureError, CaptureTime, Device, OnAudio, side_process

FRAMES_PER_PIECE_SECONDS = 0.04
MICROPHONE, COMPUTER = "microphone", "computer"


class WasapiBackend:
    def __init__(self) -> None:
        self._closed = threading.Event()
        self._closed.set()

    def devices(self) -> dict[str, list[Device]]:
        # PortAudio caches its list until the last library user goes away.
        closed = self._closed
        if not closed.is_set():
            return side_process.devices(closed)
        return _devices()

    def open(self, chosen: dict[str, str], on_audio: OnAudio) -> Capture:
        capture = _WasapiCapture(chosen, on_audio)
        self._closed = capture.closed
        return capture

    def open_side(self, side: str, device_id: str, on_audio: OnAudio,
                  cancel: threading.Event) -> Capture:
        return side_process.open_side(side, device_id, on_audio, cancel)


def _devices() -> dict[str, list[Device]]:
    with _library() as library:
        return {side: [Device(id, _plain_name(d["name"]), d["index"] == _default(library, side))
                       for id, d in devices.items()]
                for side, devices in _inputs(library).items()}


class _WasapiCapture:
    def __init__(self, chosen: dict[str, str], on_audio: OnAudio,
                 only: str | None = None) -> None:
        library = self._library = _library()
        self._streams: dict[str, Any] = {}
        self.selected: dict[str, Device] = {}
        self.formats: dict[str, tuple[int, int]] = {}
        self.closed = threading.Event()
        self._closing = threading.Lock()
        self._checking = threading.Lock()
        self._overflows = 0
        try:
            for side, devices in _inputs(library).items():
                if only and side != only:
                    continue
                default = _default(library, side)
                device = (devices.get(chosen[side]) if chosen.get(side) else
                          next((d for d in devices.values() if d["index"] == default), None))
                if device is None:
                    raise CaptureError(f"{_WORDS[side]} was not found; check the list and choose again")
                key = next(key for key, entry in devices.items() if entry is device)
                self.selected[side] = Device(key, _plain_name(device["name"]), device["index"] == default)
                self._streams[side] = self._start(side, device, on_audio)
        except BaseException:
            self.close()
            raise

    def _start(self, side: str, device: dict[str, Any], on_audio: OnAudio) -> Any:
        rate, channels = int(device["defaultSampleRate"]), int(device["maxInputChannels"])

        self.formats[side] = rate, channels

        def deliver(data: bytes, frames: int, times: Any, status: int) -> tuple[None, int]:
            stamp = CaptureTime.from_callback(times, time.perf_counter(), frames / rate)
            if status & pyaudio.paInputOverflow:
                self._overflows += 1
            on_audio(side, rate, channels, data, stamp)
            return None, pyaudio.paContinue

        try:
            return self._library.open(
                format=pyaudio.paInt16, channels=channels, rate=rate, input=True,
                input_device_index=device["index"], stream_callback=deliver,
                frames_per_buffer=int(rate * FRAMES_PER_PIECE_SECONDS))
        except (OSError, ValueError) as error:
            raise CaptureError(
                f"{_WORDS[side]} cannot be opened. Is it in use by another program, or is "
                "microphone access switched off in the Windows privacy settings?") from error

    def lost(self) -> set[str]:
        with self._checking:
            return {side for side, stream in self._streams.items() if not _is_running(stream)}

    def overflows(self) -> int:
        return self._overflows

    def close_side(self, side: str) -> None:
        with self._closing:
            with self._checking:
                stream = self._streams.pop(side, None)
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass  # the device is already gone

    def close(self) -> None:
        self.closed.set()
        for side in self.selected:
            self.close_side(side)
        self._library.terminate()


_WORDS = {MICROPHONE: "The microphone", COMPUTER: "The sound output"}


def _library() -> pyaudio.PyAudio:
    try:
        return pyaudio.PyAudio()
    except OSError as error:
        raise CaptureError("Windows sound is not available") from error


def _is_running(stream: Any) -> bool:
    try:
        return bool(stream.is_active())
    except OSError:
        return False


def _inputs(library: pyaudio.PyAudio) -> dict[str, dict[str, dict[str, Any]]]:
    """Devices by side and ID. Two headsets of the same model have the same name, so the
    ID hashes the name and a running number; the library's index changes when devices do."""
    try:
        wasapi = library.get_host_api_info_by_type(pyaudio.paWASAPI)
    except OSError as error:
        raise CaptureError("Windows sound (WASAPI) is not available") from error
    found: dict[str, dict[str, dict[str, Any]]] = {MICROPHONE: {}, COMPUTER: {}}
    inputs = list(library.get_device_info_generator_by_host_api(host_api_index=wasapi["index"]))
    # PortAudio offers no persistent endpoint identity here. Bind ambiguous
    # selections to the whole enumeration, including order and stream format.
    listing = repr([(d["index"], d["name"], d["maxInputChannels"], d["defaultSampleRate"],
                     d.get("isLoopbackDevice")) for d in inputs])
    for device in inputs:
        if device["maxInputChannels"] > 0:
            devices = found[COMPUTER if device.get("isLoopbackDevice") else MICROPHONE]
            number = 1 + sum(d["name"] == device["name"] for d in devices.values())
            identity = f"{device['name']}#{number}".encode("utf-8")
            if sum(d["maxInputChannels"] > 0 and d["name"] == device["name"] for d in inputs) > 1:
                identity += listing.encode()
            devices[hashlib.sha256(identity).hexdigest()] = device
    return found


def _default(library: pyaudio.PyAudio, side: str) -> int | None:
    try:
        if side == COMPUTER:
            return int(library.get_default_wasapi_loopback()["index"])
        return int(library.get_default_wasapi_device(d_in=True)["index"])
    except (OSError, LookupError):
        return None


def _plain_name(name: str) -> str:
    return name.removesuffix(" [Loopback]")
