"""A fresh PortAudio device list or one replacement stream in a private child.

Frames are a tag, a big-endian byte count and that many bytes. One JSON
request, then stdin stays open solely as a lifeline. Replies are a list, or
a format followed by timestamped interleaved little-endian s16 and active heartbeats.
"""

from __future__ import annotations

import json
import os
import queue
import struct
import subprocess
import sys
import threading
import time
from dataclasses import asdict
from typing import BinaryIO

from local_call_assistant.capture import CaptureError, CaptureTime, Device, OnAudio

COMMAND = (sys.executable, "-B", "-m", "local_call_assistant.capture.side_process")
HEADER = struct.Struct("!cI")
COUNT = struct.Struct("!I")
STAMP = struct.Struct("!dd?")
MAX_BYTES = 512 * 1024
HEARTBEAT = 0.25
TIMEOUT = 3.0
# Until its first answer: a fresh interpreter, the sound library and the device.
START_TIMEOUT = 10.0
# Allow clock drift indefinitely and at most one second of audio in advance.
MAX_SPEED = 1.01
SIDES = ("microphone", "computer")


def _send(pipe: BinaryIO, tag: bytes, data: bytes) -> None:
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError
    pipe.write(HEADER.pack(tag, len(data)) + data)
    pipe.flush()


def _read(pipe: BinaryIO, tags: tuple[bytes, ...]) -> tuple[bytes, bytes]:
    header = pipe.read(HEADER.size)
    if len(header) != HEADER.size:
        raise EOFError
    tag, count = HEADER.unpack(header)
    if tag not in tags or not 0 < count <= MAX_BYTES:
        raise ValueError
    data = pipe.read(count)
    if len(data) != count:
        raise EOFError
    return tag, data


def _device(value: dict) -> Device:
    device = Device(**value)
    if (not isinstance(device.name, str) or not 0 < len(device.name) <= 1024
            or not isinstance(device.id, str) or not 0 < len(device.id) <= 512
            or type(device.default) is not bool):
        raise ValueError
    return device


class _Child:
    def __init__(self, request: dict[str, str], cancel: threading.Event,
                 *, command: tuple[str, ...] | None = None, timeout: float | None = None) -> None:
        if cancel.is_set():
            raise CaptureError("The change was cancelled.")
        self.process = subprocess.Popen(
            command or COMMAND, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        self.timeout = timeout or TIMEOUT
        self.job = None
        self.closed = threading.Event()
        self.active = self.samples = time.monotonic()
        self.answered = False
        self.microphone = request.get("side") == "microphone"
        try:
            if sys.platform == "win32":
                from local_call_assistant.capture import windows_job
                # Popen retains this native handle until the object goes away.
                self.job = windows_job.contain(int(self.process._handle))
            threading.Thread(target=self._watch, args=(cancel,), daemon=True).start()
        except BaseException:
            self.close()
            self._reap()
            raise
        try:
            if cancel.is_set():
                raise ValueError
            _send(self.process.stdin, b"?", json.dumps(request).encode())
        except Exception:
            self.close()
            raise

    def _watch(self, cancel: threading.Event) -> None:
        # Interrupt even a read stuck halfway through a frame, or a driver
        # stuck in open. A quiet microphone still sends sample buffers.
        while not cancel.wait(0.02) and not self.closed.is_set():
            now = time.monotonic()
            if not self.answered:
                if now - self.active > START_TIMEOUT:
                    break
                continue
            if now - self.active > self.timeout or (self.microphone and now - self.samples > TIMEOUT):
                break
        self.close()
        self._reap()

    def _reap(self) -> None:
        if self.job is not None:
            from local_call_assistant.capture import windows_job
            windows_job.close(self.job)
        self.process.wait()
        try:
            self.process.stdin.close()
        except OSError:  # a broken pipe; Windows also calls it an invalid argument
            pass  # a killed watcher can leave a buffered poll request
        finally:
            self.process.stdout.close()

    def close(self) -> None:
        self.closed.set()
        try:
            self.process.kill()
        except OSError:
            pass  # already gone


def devices(cancel: threading.Event) -> dict[str, list[Device]]:
    try:
        child = _Child({}, cancel)
        try:
            _, data = _read(child.process.stdout, (b"L",))
            found = json.loads(data)
            return {side: [_device(item) for item in found[side]] for side in SIDES}
        finally:
            child.close()
    except Exception:
        raise CaptureError("The sound devices could not be listed. Try again.") from None


def open_side(side: str, device_id: str, on_audio: OnAudio,
              cancel: threading.Event) -> SideCapture:
    try:
        child = _Child({"side": side, "id": device_id}, cancel)
        try:
            return SideCapture(child, side, device_id, on_audio)
        except Exception:
            child.close()
            raise
    except Exception:
        raise CaptureError("The new device could not be opened. Check that it is connected "
                           "and available, then choose again.") from None


class SideCapture:
    def __init__(self, child: _Child, side: str, device_id: str, on_audio: OnAudio) -> None:
        self.child, self.side = child, side
        self._overflows = 0
        _, data = _read(child.process.stdout, (b"F",))
        info, rate, channels = json.loads(data)
        device = _device(info)
        if (device.id != device_id or type(rate) is not int or not 8000 <= rate <= 384000
                or type(channels) is not int or not 1 <= channels <= 32):
            raise ValueError
        self.selected = {side: device}
        child.active = child.samples = time.monotonic()
        child.answered = True
        threading.Thread(target=self._listen, args=(on_audio, rate, channels), daemon=True).start()

    def _listen(self, on_audio: OnAudio, rate: int, channels: int) -> None:
        child = self.child
        # Allow a burst after a stall, but never queue arbitrary amounts of
        # future audio, even if a broken child floods the pipe.
        until = time.monotonic()
        try:
            while not child.closed.is_set():
                tag, data = _read(child.process.stdout, (b"A", b"H"))
                now = time.monotonic()
                if tag == b"H":
                    self._overflows, = COUNT.unpack(data)
                    child.active = now
                    continue
                stamp = CaptureTime(*STAMP.unpack_from(data))
                if not 0 < stamp.first < stamp.end <= time.perf_counter():
                    break
                data = data[STAMP.size:]
                frames, extra = divmod(len(data), channels * 2)
                until = max(until, now - TIMEOUT) + frames / (rate * MAX_SPEED)
                if extra or not rate // 1000 <= frames <= rate // 4 or until > now + 1:
                    break
                if abs(stamp.end - stamp.first - frames / rate) > 1e-6:
                    break
                child.samples = now
                on_audio(self.side, rate, channels, data, stamp)
        except (EOFError, OSError, ValueError, struct.error):
            pass  # a broken stream is a lost side
        finally:
            self.close()

    def lost(self) -> set[str]:
        return {self.side} if self.child.closed.is_set() else set()

    def overflows(self) -> int:
        return self._overflows

    def close_side(self, side: str) -> None:
        if side == self.side:
            self.close()

    def close(self) -> None:
        self.child.close()


# Everything below runs in the child.

def _lifeline() -> None:
    try:
        sys.stdin.buffer.read(1)
    finally:
        os._exit(0)  # even if the driver or the output pipe is blocking


def _serve() -> None:
    _, data = _read(sys.stdin.buffer, (b"?",))
    threading.Thread(target=_lifeline, daemon=True).start()
    request = json.loads(data)
    from local_call_assistant.capture.windows_wasapi import _devices, _WasapiCapture

    pipe = sys.stdout.buffer
    if not request:
        found = {side: [asdict(d) for d in devices] for side, devices in _devices().items()}
        _send(pipe, b"L", json.dumps(found).encode())
        return
    side = request["side"]
    if side not in SIDES or not request["id"]:
        raise ValueError
    audio: queue.Queue[bytes] = queue.Queue(maxsize=64)
    dropped = 0

    def deliver(which: str, rate: int, channels: int, pcm: bytes, stamp: CaptureTime) -> None:
        nonlocal dropped
        try:
            if pcm:
                # Stamp before either the queue or the pipe can hold up delivery.
                audio.put_nowait(STAMP.pack(stamp.first, stamp.end, stamp.measured) + pcm)
        except queue.Full:
            dropped += 1

    capture = _WasapiCapture({side: request["id"]}, deliver, only=side)
    if capture.lost():
        return
    info = [asdict(capture.selected[side]), *capture.formats[side]]
    _send(pipe, b"F", json.dumps(info).encode())
    while not capture.lost():
        _send(pipe, b"H", COUNT.pack(capture.overflows() + dropped))
        deadline = time.monotonic() + HEARTBEAT
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                block = audio.get(timeout=remaining)
            except queue.Empty:
                break
            _send(pipe, b"A", block)


if __name__ == "__main__":
    try:
        _serve()
    finally:
        os._exit(0)  # no driver cleanup wait or traceback with device details
