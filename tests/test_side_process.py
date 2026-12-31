"""Private pipes only. No sound devices or Windows installation needed."""

import json
import subprocess
import sys
import threading
import time

import pytest

from local_call_assistant.capture import CaptureError
from local_call_assistant.capture import side_process as child

PROGRAM = r"""
import json, os, struct, sys, time
from local_call_assistant.capture.side_process import _send, _read, HEADER, MAX_BYTES, COUNT
_, data = _read(sys.stdin.buffer, (b"?",))
mode = json.loads(data).get("id", "list")
out = sys.stdout.buffer
def send(tag, value):
    _send(out, tag, json.dumps(value).encode())
device = {"id": mode, "name": "Mint", "default": True}
if mode == "list":
    send(b"L", {"computer": [device], "microphone": []})
elif mode == "oversize":
    out.write(HEADER.pack(b"F", MAX_BYTES+1))
    out.flush()
elif mode == "wrong":
    send(b"L", [])
elif mode == "truncated":
    out.write(HEADER.pack(b"F", 100) + b"x")
    sys.exit(0)
elif mode == "blocked":
    pass
else:
    send(b"F", [device, 48000, 0 if mode == "bad-format" else 2])
    if mode == "died":
        os._exit(5)
    if mode == "partial":
        out.write(HEADER.pack(b"A", 1000) + b"x")
        out.flush()
    if mode == "bad":
        _send(out, b"A", b"x"*999)
    if mode == "audio":
        end = time.perf_counter() - 3
        _send(out, b"A", struct.pack("!dd?", end - .04, end, True) + b"x"*7680)
    if mode in ("audio", "idle"):
        while True:
            _send(out, b"H", COUNT.pack(3))
            time.sleep(.02)
time.sleep(20)
"""


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(child, "COMMAND", (sys.executable, "-B", "-c", PROGRAM))
    monkeypatch.setattr(child, "TIMEOUT", 0.8)
    monkeypatch.setattr(child, "START_TIMEOUT", 0.8)


@pytest.mark.parametrize("mode", ["oversize", "wrong", "truncated", "blocked", "bad-format"])
def test_bad_start_is_refused(fake, mode):
    with pytest.raises(CaptureError):
        child.open_side("computer", mode, pytest.fail, threading.Event())


@pytest.mark.parametrize("mode", ["bad", "partial", "died", "hang"])
def test_bad_stream_is_lost(fake, mode):
    capture = child.open_side("computer", mode, pytest.fail, threading.Event())
    assert capture.child.closed.wait(2)
    assert capture.lost() == {"computer"}
    capture.child.process.wait(2)


@pytest.mark.parametrize("mode", ["audio", "idle"])
def test_listing_format_heartbeat_and_stop(fake, mode):
    cancel = threading.Event()
    assert child.devices(cancel)["computer"][0].name == "Mint"
    heard = []
    capture = child.open_side("computer", mode, lambda *piece: heard.append(piece), cancel)
    try:
        time.sleep(1)
        assert capture.overflows() == 3 and not capture.lost()
        assert [piece[:4] for piece in heard] == ([("computer", 48000, 2, b"x"*7680)] if mode == "audio" else [])
        if heard:
            assert heard[0][4].end <= time.perf_counter() - 3
        cancel.set()
        capture.child.process.wait(2)
    finally:
        capture.close()


def test_windows_no_console_and_no_device_in_command(monkeypatch):
    called = []

    def spawn(command, **options):
        called.append((command, options))
        raise OSError

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 123, raising=False)
    monkeypatch.setattr(subprocess, "Popen", spawn)
    with pytest.raises(CaptureError):
        child.open_side("microphone", "mint-private", pytest.fail, threading.Event())
    [(command, options)] = called
    assert command[0] == sys.executable and "-B" in command
    assert "mint-private" not in str(command)
    assert options["creationflags"] == 123 and options["stderr"] == subprocess.DEVNULL


def test_real_child_exits_on_input_eof_even_when_output_is_idle():
    program = """
import sys, types
from local_call_assistant.capture.side_process import _serve, Device
class StandIn:
    def __init__(self, chosen, deliver, only):
        self.selected = {only: Device(chosen[only], "Mint", True)}
        self.formats = {only: (44100, 6)}
        from local_call_assistant.capture import CaptureTime
        deliver(only, 44100, 6, b"x"*1200, CaptureTime(1, 1 + 100/44100, True))
    def overflows(self):
        return 0
    def lost(self):
        return set()
sys.modules["local_call_assistant.capture.windows_wasapi"] = types.SimpleNamespace(
    _devices=None, _WasapiCapture=StandIn)
_serve()
"""
    with subprocess.Popen([sys.executable, "-B", "-c", program], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            child._send(process.stdin, b"?", b'{"side":"computer","id":"abc"}')
            _, data = child._read(process.stdout, (b"F",))
            assert json.loads(data)[1:] == [44100, 6]
            child._read(process.stdout, (b"H",))
            _, block = child._read(process.stdout, (b"A",))
            assert child.STAMP.unpack_from(block) == (1, 1 + 100/44100, True)
            assert block[child.STAMP.size:] == b"x"*1200
            process.stdin.close()
            assert process.wait(2) == 0
            assert process.stderr.read() == b""
        finally:
            process.kill()


def test_cancellation_interrupts_a_blocked_handshake(fake, monkeypatch):
    monkeypatch.setattr(child, "TIMEOUT", 30.0)
    monkeypatch.setattr(child, "START_TIMEOUT", 30.0)
    cancel = threading.Event()
    ready = threading.Event()
    processes = []
    spawn = subprocess.Popen

    def start(*args, **kwargs):
        process = spawn(*args, **kwargs)
        processes.append(process)
        ready.set()
        return process

    monkeypatch.setattr(subprocess, "Popen", start)
    errors = []

    def attempt():
        try:
            child.open_side("computer", "blocked", pytest.fail, cancel)
        except CaptureError as error:
            errors.append(error)

    thread = threading.Thread(target=attempt, daemon=True)
    thread.start()
    assert ready.wait(2)
    cancel.set()
    thread.join(2)
    assert errors and not thread.is_alive()
    processes[0].wait(2)
