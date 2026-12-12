"""Windows: the microphone, and what the computer plays (WASAPI loopback).

Uses PyAudioWPatch, a PyAudio build that also offers every output device as a
"loopback" input. While nothing is playing, Windows delivers nothing on it; the
timeline fills that with silence. Reading would wait forever then, so both
streams use callbacks.

Nothing is changed on the computer: no device setting, no default device.
"""

from __future__ import annotations

from typing import Any

import pyaudiowpatch as pyaudio

from local_call_assistant.capture import Capture, CaptureError, Device, OnAudio

FRAMES_PER_PIECE_SECONDS = 0.04
MICROPHONE, COMPUTER = "microphone", "computer"


class WasapiBackend:
    def devices(self) -> dict[str, list[Device]]:
        with _library() as library:
            return {side: [Device(id, _plain_name(d["name"]), d["index"] == _default(library, side))
                           for id, d in devices.items()]
                    for side, devices in _inputs(library).items()}

    def open(self, chosen: dict[str, str], on_audio: OnAudio) -> Capture:
        # A new library object each time: it lists the devices once, when created.
        library = _library()
        try:
            return _WasapiCapture(library, chosen, on_audio)
        except BaseException:
            library.terminate()
            raise


class _WasapiCapture:
    def __init__(self, library: pyaudio.PyAudio, chosen: dict[str, str],
                 on_audio: OnAudio) -> None:
        self._library = library
        self._streams: dict[str, Any] = {}
        self._overflows = 0
        try:
            for side, devices in _inputs(library).items():
                default = _default(library, side)
                device = (devices.get(chosen[side]) if chosen.get(side) else
                          next((d for d in devices.values() if d["index"] == default), None))
                if device is None:
                    raise CaptureError(f"{_WORDS[side]} was not found; choose another one")
                self._streams[side] = self._start(side, device, on_audio)
        except BaseException:
            self._stop_streams()
            raise

    def _start(self, side: str, device: dict[str, Any], on_audio: OnAudio) -> Any:
        rate, channels = int(device["defaultSampleRate"]), int(device["maxInputChannels"])

        def deliver(data: bytes, frames: int, times: Any, status: int) -> tuple[None, int]:
            if status & pyaudio.paInputOverflow:
                self._overflows += 1
            on_audio(side, rate, channels, data)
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
        return {side for side, stream in self._streams.items() if not _is_running(stream)}

    def overflows(self) -> int:
        return self._overflows

    def close(self) -> None:
        self._stop_streams()
        self._library.terminate()

    def _stop_streams(self) -> None:
        for stream in self._streams.values():
            try:
                stream.close()
            except OSError:
                pass  # the device is already gone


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
    ID is the name and a running number; the library's index changes when devices do."""
    try:
        wasapi = library.get_host_api_info_by_type(pyaudio.paWASAPI)
    except OSError as error:
        raise CaptureError("Windows sound (WASAPI) is not available") from error
    found: dict[str, dict[str, dict[str, Any]]] = {MICROPHONE: {}, COMPUTER: {}}
    for device in library.get_device_info_generator_by_host_api(host_api_index=wasapi["index"]):
        if device["maxInputChannels"] > 0:
            devices = found[COMPUTER if device.get("isLoopbackDevice") else MICROPHONE]
            number = 1 + sum(d["name"] == device["name"] for d in devices.values())
            devices[f"{device['name']}#{number}"] = device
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
