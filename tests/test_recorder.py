"""Recording with simulated devices: consent, saving in every case, and being seen."""

import errno
import math
import sys
import threading
import time
import types
import wave
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import AGREED

np = pytest.importorskip("numpy")
pytest.importorskip("av")

from local_call_assistant.capture import Capture, CaptureError, Device, OnAudio, RecorderError  # noqa: E402
from local_call_assistant.consent import Consent, ConsentError, ConsentState  # noqa: E402
from local_call_assistant.models import JobStatus  # noqa: E402
from local_call_assistant.recording import recorder as recorder_module  # noqa: E402
from local_call_assistant.recording.recorder import Recorder  # noqa: E402
from local_call_assistant.recording.resample import ToMono  # noqa: E402
from local_call_assistant.recording.timeline import RATE  # noqa: E402
from local_call_assistant.storage.spool import RecordingSpool  # noqa: E402

TONE = {"microphone": (440, 48_000, 1), "computer": (1_000, 44_100, 2)}


class FakeCapture(Capture):
    """Two devices playing a tone each in real time, at different rates."""

    def __init__(self, on_audio: OnAudio) -> None:
        self.selected = {side: Device(side, side, True) for side in TONE}
        self.on_audio = on_audio
        self.gone: set[str] = set()
        self.closed = threading.Event()
        self.closed_at: float | None = None
        self.threads = [threading.Thread(target=self._play, args=(side,), daemon=True) for side in TONE]
        for thread in self.threads:
            thread.start()

    def _play(self, side: str) -> None:
        frequency, rate, channels = TONE[side]
        frames, sent, begun = rate // 50, 0, time.perf_counter()
        while not self.closed.wait(max(0, begun + (sent + frames) / rate - time.perf_counter())):
            if side in self.gone:
                return
            times = (np.arange(frames) + sent) / rate
            samples = (8_000 * np.sin(2 * math.pi * frequency * times)).astype("<i2")
            self.on_audio(side, rate, channels, np.repeat(samples, channels).tobytes())
            sent += frames

    def lost(self) -> set[str]:
        return set(self.gone)

    def overflows(self) -> int:
        return 3

    def close_side(self, side: str) -> None:
        self.gone.add(side)

    def close(self) -> None:
        # Same clock as Recorder. The WAV ends here, before finalizing the file.
        self.closed_at = time.perf_counter()
        self.closed.set()


class FakeBackend:
    def __init__(self) -> None:
        self.captures: list[FakeCapture] = []
        self.problem: Exception | None = None

    def devices(self) -> dict[str, list[Device]]:
        return {side: [Device(side, side, True)] for side in TONE}

    def open(self, chosen: dict[str, str], on_audio: OnAudio) -> FakeCapture:
        if self.problem:
            raise self.problem
        self.captures.append(FakeCapture(on_audio))
        return self.captures[-1]


class Desk:
    """A recorder with a page open in front of it."""

    def __init__(self, root: Path) -> None:
        self.spool = RecordingSpool(root)
        self.backend = FakeBackend()
        self.saved: list[str] = []
        self.shown: list[int] = []
        self.ended: list[str] = []
        self.recorder = Recorder(self.spool, self.backend, self.saved.append,
                                 lambda: self.shown.append(1), on_ended=self.ended.append)
        self.page = self.recorder.visible()
        self.page.__enter__()

    def close_page(self) -> None:
        self.page.__exit__(None, None, None)

    def wait(self, state: str, seconds: float = 10) -> dict:
        deadline = time.monotonic() + seconds
        while (status := self.recorder.status())["state"] != state:
            assert time.monotonic() < deadline, status
            time.sleep(0.02)
        return status

    def audio(self, job_id: str):
        with wave.open(str(self.spool.path_of(self.spool.load(job_id))), "rb") as file:
            assert (file.getframerate(), file.getnchannels()) == (RATE, 2)
            return np.frombuffer(file.readframes(file.getnframes()), "<i2").reshape(-1, 2)


@pytest.fixture
def desk(tmp_path: Path) -> Iterator[Desk]:
    desk = Desk(tmp_path)
    yield desk
    desk.recorder.close()
    for capture in desk.backend.captures:
        capture.close()


def loudest_frequency(samples) -> float:
    return float(np.abs(np.fft.rfft(samples)).argmax() * RATE / len(samples))


# ----- the normal case ---------------------------------------------------------

def test_both_sides_are_recorded_and_kept_apart(desk: Desk) -> None:
    job_id = desk.recorder.start(AGREED, {})
    begun = desk.recorder._running.started
    time.sleep(3.0)
    with desk.recorder._lock:
        status, so_far = desk.recorder.status(), desk.recorder._clock() - begun
    assert so_far >= 3 and status["state"] == "recording" and status["job_id"] == job_id
    assert abs(status["seconds"] - so_far) < 0.3 and status["level"]["microphone"] > 0.1
    desk.recorder.stop()
    lasted = desk.backend.captures[0].closed_at - begun  # the file is sealed after that
    assert desk.saved == [job_id] and desk.recorder.status()["state"] == "idle"
    manifest = desk.spool.load(job_id)
    assert manifest.status is JobStatus.COMPLETE and desk.spool.consent.get(job_id) == AGREED
    audio = desk.audio(job_id)
    assert abs(len(audio) / RATE - lasted) < 0.3
    middle = audio[RATE // 2:-RATE // 2]
    assert abs(loudest_frequency(middle[:, 0]) - 440) < 5
    assert abs(loudest_frequency(middle[:, 1]) - 1_000) < 5


def test_a_pause_is_not_in_the_file(desk: Desk) -> None:
    job_id = desk.recorder.start(AGREED, {})
    running = desk.recorder._running
    time.sleep(1.0)
    desk.recorder.pause()
    before = running.paused_at - running.started
    paused = desk.recorder.status()
    assert abs(paused["seconds"] - before) < 0.1
    time.sleep(1.5)
    assert desk.recorder.status()["state"] == "paused"
    assert desk.recorder.status()["seconds"] == paused["seconds"]
    with desk.recorder._lock:
        desk.recorder.resume(pause_id=paused["pause_id"])
        resumed = running.last_tick
    time.sleep(1.0)
    with desk.recorder._lock:
        seconds = desk.recorder.status()["seconds"]
        assert abs(seconds - before - (desk.recorder._clock() - resumed)) < 0.3
    desk.recorder.stop()
    after = desk.backend.captures[0].closed_at - resumed
    assert before >= 1 and after >= 1
    assert abs(len(desk.audio(job_id)) / RATE - (before + after)) < 0.3


def test_stopping_while_paused_saves(desk: Desk) -> None:
    job_id = desk.recorder.start(AGREED, {})
    running = desk.recorder._running
    time.sleep(0.5)
    desk.recorder.pause()
    before = running.paused_at - running.started
    desk.recorder.stop()
    assert desk.saved == [job_id] and before >= 0.5
    assert abs(len(desk.audio(job_id)) / RATE - before) < 0.3


# ----- refusals ------------------------------------------------------------------

@pytest.mark.parametrize("consent", [None, True, Consent(ConsentState.WITHDRAWN, "x")])
def test_no_sound_device_is_opened_without_consent(desk: Desk, consent: object) -> None:
    with pytest.raises(ConsentError):
        desk.recorder.start(consent, {})
    assert desk.backend.captures == [] and list(desk.spool.iter_manifests()) == []


def test_only_one_recording_and_only_with_a_page(desk: Desk) -> None:
    job_id = desk.recorder.start(AGREED, {})
    with pytest.raises(RecorderError, match="already running"):
        desk.recorder.start(AGREED, {})
    desk.recorder.stop()
    desk.close_page()
    with pytest.raises(RecorderError, match="page open"):
        desk.recorder.start(AGREED, {})
    with desk.recorder.visible():
        assert desk.recorder.start(AGREED, {}) != job_id
    for command in (desk.recorder.pause, desk.recorder.resume):
        desk.recorder.stop()
        with pytest.raises(RecorderError, match="no recording"):
            command()


def test_a_device_that_cannot_be_opened_leaves_nothing_behind(desk: Desk) -> None:
    desk.backend.problem = CaptureError("The microphone cannot be opened.")
    with pytest.raises(CaptureError):
        desk.recorder.start(AGREED, {})
    assert list(desk.spool.iter_manifests()) == [] and desk.recorder.status()["state"] == "idle"
    desk.backend.problem = None
    desk.recorder.start(AGREED, {})


def test_devices_are_closed_when_the_recording_cannot_be_created(
        desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(**options: object) -> None:
        raise OSError("no")

    monkeypatch.setattr(desk.spool, "start", refuse)
    with pytest.raises(OSError):
        desk.recorder.start(AGREED, {})
    assert desk.backend.captures[0].closed.is_set()
    assert desk.recorder.status()["state"] == "idle"


def test_a_full_disk_refuses_to_start(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recorder_module, "DISK_RESERVE_BYTES", 1 << 62)
    with pytest.raises(RecorderError, match="disk space"):
        desk.recorder.start(AGREED, {})
    assert desk.backend.captures == []


# ----- every way a recording can end saves what there is ------------------------------

def test_losing_one_device_continues_and_says_so(desk: Desk) -> None:
    job_id = desk.recorder.start(AGREED, {})
    time.sleep(0.8)
    desk.backend.captures[0].gone.add("computer")
    time.sleep(1.2)
    status = desk.recorder.status()
    assert status["state"] == "recording" and status["lost"] == ["computer"]
    desk.recorder.stop()
    audio = desk.audio(job_id)
    assert np.abs(audio[-RATE // 2:-RATE // 4, 0]).max() > 5_000
    assert np.abs(audio[-RATE // 2:, 1]).max() == 0


def test_losing_both_devices_saves(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recorder_module, "DEVICE_WAIT_SECONDS", 0.5)
    job_id = desk.recorder.start(AGREED, {})
    time.sleep(0.5)
    desk.backend.captures[0].gone.update(TONE)
    assert "Both sound devices" in desk.wait("idle")["message"]
    assert desk.saved == [job_id]


@pytest.mark.parametrize("limit, value, words", [
    ("MAX_AUDIO_BYTES", 1, "largest possible size"), ("DISK_RESERVE_BYTES", 1 << 62, "almost full")])
def test_limits_stop_and_save(desk: Desk, monkeypatch: pytest.MonkeyPatch,
                              limit: str, value: int, words: str) -> None:
    monkeypatch.setattr(recorder_module, "DISK_CHECK_SECONDS", 0)
    job_id = desk.recorder.start(AGREED, {})
    time.sleep(0.3)
    monkeypatch.setattr(recorder_module, limit, value)
    assert words in desk.wait("idle")["message"]
    assert desk.saved == [job_id] and desk.spool.load(job_id).status is JobStatus.COMPLETE


def test_a_disk_error_keeps_the_recording_for_recovery(
        desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    job_id = desk.recorder.start(AGREED, {})
    time.sleep(2.6)  # past the timeline's look-ahead, so that something is on disk

    def full(*args: object) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(desk.spool, "append", full)
    monkeypatch.setattr(desk.spool, "_seal", full)
    message = desk.wait("idle")["message"]
    assert "could not be finished" in message and "No space left" in message
    assert desk.saved == []
    assert desk.ended == [job_id]  # the end of the call is handled even when saving fails
    monkeypatch.undo()
    [recovered] = RecordingSpool(desk.spool.root).recover_incomplete()
    assert recovered.job_id == job_id and recovered.audio_bytes > 0


@pytest.mark.parametrize("action", ["withdraw", "delete"])
def test_withdrawing_elsewhere_stops_the_recording(desk: Desk, action: str) -> None:
    job_id = desk.recorder.start(AGREED, {})
    time.sleep(0.3)
    other = RecordingSpool(desk.spool.root)
    other.consent.withdraw(job_id) if action == "withdraw" else other.mark_deleted(job_id)
    assert "consent was withdrawn" in desk.wait("idle", seconds=5)["message"]
    if action == "delete":
        assert not [p for p in desk.spool.root.rglob(f"{job_id}*")
                    if p.parent.name not in {"locks", "consent"}]
    else:
        assert not desk.spool.consent.is_confirmed(job_id)


def test_closing_the_program_saves(desk: Desk) -> None:
    job_id = desk.recorder.start(AGREED, {})
    time.sleep(0.3)
    desk.recorder.close()
    assert desk.spool.load(job_id).status is JobStatus.COMPLETE
    with pytest.raises(RecorderError, match="stopping"):
        desk.recorder.start(AGREED, {})


# ----- a recording is never invisible ----------------------------------------------------

def test_without_a_page_it_is_opened_again_and_then_the_recording_stops(
        desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recorder_module, "REOPEN_PAGE_SECONDS", 0.3)
    monkeypatch.setattr(recorder_module, "ALONE_SECONDS", 1.0)
    job_id = desk.recorder.start(AGREED, {})
    time.sleep(0.8)
    assert desk.shown == []  # the page is open
    desk.close_page()
    time.sleep(0.6)
    assert desk.shown == [1] and desk.recorder.status()["state"] == "recording"
    with desk.recorder.visible():  # it came back: nothing happens
        time.sleep(1.2)
        assert desk.recorder.status()["state"] == "recording"
    assert "page was closed" in desk.wait("idle", seconds=5)["message"]
    assert desk.saved == [job_id]


def test_a_paused_recording_is_not_left_alone_either(
        desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recorder_module, "ALONE_SECONDS", 0.5)
    job_id = desk.recorder.start(AGREED, {})
    desk.recorder.pause()
    desk.close_page()
    desk.wait("idle", seconds=5)
    assert desk.saved == [job_id]


def test_time_asleep_is_left_out(tmp_path: Path) -> None:
    skipped = [0.0]
    desk = Desk(tmp_path)
    desk.recorder._clock = lambda: time.perf_counter() + skipped[0]
    job_id = desk.recorder.start(AGREED, {})
    time.sleep(0.5)
    with desk.recorder._lock:  # nothing runs while a computer sleeps
        skipped[0] = 3_600.0
    desk.recorder.answered()
    time.sleep(0.5)
    status = desk.recorder.status()
    assert status["seconds"] < 2 and "asleep" in status["message"]
    desk.recorder.stop()
    assert len(desk.audio(job_id)) / RATE < 2


def test_a_slow_disk_is_not_mistaken_for_sleep(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recorder_module, "SLEPT_SECONDS", 1.0)
    real_append, held_up = desk.spool.append, []

    def append(job_id: str, data: bytes) -> None:
        if not held_up:
            held_up.append(1)
            time.sleep(2.0)
        real_append(job_id, data)

    job_id = desk.recorder.start(AGREED, {})
    monkeypatch.setattr(desk.spool, "append", append)
    begun = desk.recorder._running.started
    time.sleep(5.0)
    assert desk.recorder.status()["message"] == ""
    desk.recorder.stop()
    audio = desk.audio(job_id)
    lasted = desk.backend.captures[0].closed_at - begun
    assert held_up and lasted >= 5 and abs(len(audio) / RATE - lasted) < 0.4
    windows = audio[RATE // 2:-RATE // 2, 0]
    windows = windows[:len(windows) // 800 * 800].reshape(-1, 800)
    assert (np.abs(windows).max(axis=1) > 5_000).all()  # the tone never stops


def test_a_frozen_page_does_not_count(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recorder_module, "ANSWER_SECONDS", 0.6)
    monkeypatch.setattr(recorder_module, "ALONE_SECONDS", 0.6)
    desk.recorder.answered()
    job_id = desk.recorder.start(AGREED, {})
    for _ in range(8):  # it answers: the recording goes on
        time.sleep(0.25)
        desk.recorder.answered()
    assert desk.recorder.status()["state"] == "recording"
    assert "page was closed" in desk.wait("idle", seconds=5)["message"]  # connected, but silent
    assert desk.saved == [job_id]
    with pytest.raises(RecorderError, match="page open"):
        desk.recorder.start(AGREED, {})


def test_a_page_that_was_open_for_long_can_start(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recorder_module, "ANSWER_SECONDS", 0.3)
    time.sleep(0.5)
    with pytest.raises(RecorderError, match="page open"):
        desk.recorder.start(AGREED, {})
    desk.recorder.answered()  # the page does this all the time, not only while recording
    assert desk.recorder.start(AGREED, {})


def test_sound_lost_by_the_system_is_reported(desk: Desk) -> None:
    desk.recorder.start(AGREED, {})
    time.sleep(0.4)
    assert desk.recorder.status()["overflows"] == 3


def test_silent_side_is_named(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recorder_module, "SILENT_SECONDS", 0.5)
    monkeypatch.setitem(TONE, "computer", (0, 44_100, 2))
    desk.recorder.start(AGREED, {})
    time.sleep(1.0)
    assert desk.recorder.status()["silent"] == ["computer"]


# ----- many hands at once ------------------------------------------------------------------

def test_commands_from_many_requests_lose_nothing(desk: Desk) -> None:
    job_id = desk.recorder.start(AGREED, {})
    problems: list[Exception] = []

    def press() -> None:
        for _ in range(20):
            for command in (desk.recorder.pause, desk.recorder.resume, desk.recorder.status):
                try:
                    command()
                except RecorderError:
                    pass
                except Exception as error:
                    problems.append(error)

    threads = [threading.Thread(target=press) for _ in range(4)]
    for thread in threads:
        thread.start()
    stoppers = [threading.Thread(target=desk.recorder.stop) for _ in range(3)]
    time.sleep(0.5)
    for thread in stoppers:
        thread.start()
    for thread in (*threads, *stoppers):
        thread.join(10)
        assert not thread.is_alive()
    assert problems == [] and desk.saved == [job_id]
    assert desk.spool.load(job_id).status is JobStatus.COMPLETE


# ----- turning device sound into ours ----------------------------------------------------------

@pytest.mark.parametrize("rate, channels", [(48_000, 2), (44_100, 2), (16_000, 1), (48_000, 8), (8_000, 1)])
def test_any_format_becomes_mono_without_clicks(rate: int, channels: int) -> None:
    times = np.arange(rate * 2) / rate
    tone = (10_000 * np.sin(2 * math.pi * 400 * times)).astype("<i2")
    data = np.repeat(tone, channels).tobytes()
    size = rate // 50 * channels * 2
    converter = ToMono(rate, channels)
    out = np.concatenate([converter.convert(data[i:i + size]) for i in range(0, len(data), size)])
    assert abs(len(out) - 2 * RATE) < 100
    assert abs(loudest_frequency(out) - 400) < 2
    inner = out[200:-200].astype(float)
    assert 9_000 < np.abs(inner).max() < 11_000
    assert np.abs(np.diff(inner)).max() < 2_000  # a click would be a jump


# ----- the Windows layer, against a stand-in for its library --------------------------------------

class FakeLibrary:
    instances: list["FakeLibrary"] = []
    refuse = False
    DEVICES = [
        {"index": 1, "name": "Mic", "maxInputChannels": 1, "defaultSampleRate": 48000.0, "isLoopbackDevice": False},
        {"index": 2, "name": "Headset", "maxInputChannels": 2, "defaultSampleRate": 16000.0, "isLoopbackDevice": False},
        {"index": 3, "name": "Speakers", "maxInputChannels": 0, "defaultSampleRate": 48000.0, "isLoopbackDevice": False},
        {"index": 5, "name": "Headset", "maxInputChannels": 1, "defaultSampleRate": 8000.0, "isLoopbackDevice": False},
        {"index": 4, "name": "Speakers [Loopback]", "maxInputChannels": 2, "defaultSampleRate": 44100.0, "isLoopbackDevice": True},
    ]

    def __init__(self) -> None:
        self.ended, self.streams = False, []
        FakeLibrary.instances.append(self)

    def __enter__(self): return self
    def __exit__(self, *args: object) -> None: self.terminate()
    def terminate(self) -> None: self.ended = True
    def get_host_api_info_by_type(self, kind: int) -> dict: return {"index": 7}
    def get_device_info_generator_by_host_api(self, *, host_api_index: int): return iter(self.DEVICES)
    def get_default_wasapi_loopback(self) -> dict: return self.DEVICES[4]
    def get_default_wasapi_device(self, *, d_in: bool) -> dict: return self.DEVICES[0]

    def open(self, **options: object):
        if self.refuse and options["input_device_index"] == 4:
            raise OSError(-9985, "Device unavailable")
        stream = types.SimpleNamespace(options=options, active=True, closed=False)
        stream.is_active = lambda: stream.active
        stream.close = lambda: setattr(stream, "closed", True)
        self.streams.append(stream)
        return stream


@pytest.fixture
def wasapi(monkeypatch: pytest.MonkeyPatch):
    FakeLibrary.instances, FakeLibrary.refuse = [], False
    fake = types.SimpleNamespace(PyAudio=FakeLibrary, paWASAPI=13, paInt16=8, paContinue=0,
                                 paInputOverflow=2)
    monkeypatch.setitem(sys.modules, "pyaudiowpatch", fake)
    monkeypatch.delitem(sys.modules, "local_call_assistant.capture.windows_wasapi", raising=False)
    from local_call_assistant.capture import windows_wasapi
    yield windows_wasapi.WasapiBackend()
    sys.modules.pop("local_call_assistant.capture.windows_wasapi", None)


def test_windows_devices_and_streams(wasapi) -> None:
    found = wasapi.devices()
    assert [(d.name, d.default) for d in found["microphone"]] == [
        ("Mic", True), ("Headset", False), ("Headset", False)]
    assert [(d.name, d.default) for d in found["computer"]] == [("Speakers", True)]
    heard: list[tuple] = []
    first, second = (d.id for d in found["microphone"][1:])
    assert first != second  # two of the same model
    for chosen, index in ((first, 2), (second, 5), ("", 1)):
        wasapi.open({"microphone": chosen}, print).close()
        assert FakeLibrary.instances[-1].streams[0].options["input_device_index"] == index
    capture = wasapi.open({"microphone": first}, lambda *audio: heard.append(audio))
    library = FakeLibrary.instances[-1]
    assert [s.options["input_device_index"] for s in library.streams] == [2, 4]
    for stream in library.streams:
        assert stream.options["stream_callback"](b"ab", 1, {}, 0) == (None, 0)
    assert capture.overflows() == 0
    library.streams[0].options["stream_callback"](b"", 0, {}, 2)
    assert capture.overflows() == 1 and heard.pop()[3] == b""
    assert [h[:4] for h in heard] == [("microphone", 16000, 2, b"ab"), ("computer", 44100, 2, b"ab")]
    assert capture.lost() == set()
    library.streams[1].active = False
    assert capture.lost() == {"computer"}
    capture.close()
    assert library.ended and all(s.closed for s in library.streams)


def test_windows_problems_close_everything_and_are_explained(wasapi) -> None:
    with pytest.raises(CaptureError, match="microphone was not found"):
        wasapi.open({"microphone": "Unplugged"}, print)
    FakeLibrary.refuse = True
    with pytest.raises(CaptureError, match="sound output cannot be opened"):
        wasapi.open({}, print)
    assert all(library.ended for library in FakeLibrary.instances)
    assert all(s.closed for library in FakeLibrary.instances for s in library.streams)


def test_a_failing_end_of_call_handler_never_stops_the_saving(tmp_path: Path) -> None:
    desk = Desk(tmp_path)

    def broken(job_id: str) -> None:
        raise RuntimeError("broken")

    desk.recorder._on_ended = broken
    try:
        job_id = desk.recorder.start(AGREED, {})
        time.sleep(0.3)
        desk.recorder.stop()
        desk.wait("idle")
        assert desk.saved == [job_id]
    finally:
        desk.recorder.close()
        for capture in desk.backend.captures:
            capture.close()


def test_stale_tab_cannot_start_or_control_a_later_recording(desk):
    recorder = desk.recorder
    first = recorder.status()["sequence"]
    a = recorder.start(AGREED, {}, first)
    recorder.stop(job_id=a)
    with pytest.raises(RecorderError):
        recorder.start(AGREED, {}, first)
    b = recorder.start(AGREED, {}, recorder.status()["sequence"])
    for command in [recorder.pause, recorder.stop]:
        with pytest.raises(RecorderError):
            command(job_id=a)
    recorder.pause(job_id=b)
    with pytest.raises(RecorderError):
        recorder.resume(job_id=a)
    assert recorder.status()["state"] == "paused"


@pytest.mark.parametrize("missing", [False, True])
def test_paused_recording_loses_consent(desk, missing):
    from types import SimpleNamespace
    closed = []
    recorder = desk.recorder
    recorder._live = lambda: SimpleNamespace(start=lambda: None, close=lambda: closed.append(True),
                                              feed=lambda data: None, snapshot=lambda: {"text": "old"})
    job = recorder.start(AGREED, {})
    recorder.pause()
    with recorder._lock:
        if missing:
            desk.spool.consent.path(job).write_text("{")
        else:
            desk.spool.consent.withdraw(job)
        assert recorder.status()["live"] is None
        with pytest.raises((ConsentError, RecorderError)):
            recorder.resume()
    desk.wait("idle")
    assert closed == [True]


def test_windows_lists_and_replaces_out_of_process_only_during_capture(wasapi, monkeypatch):
    from local_call_assistant.capture import side_process

    original = wasapi.devices()
    mic = original["microphone"][0]
    assert mic.name not in mic.id and mic.id == wasapi.devices()["microphone"][0].id
    first = wasapi.open({}, lambda *args: None)
    library = FakeLibrary.instances[-1]
    unplugged = Device("new", "Sky", True)
    calls = []

    def listing(cancel):
        calls.append(cancel)
        return {"computer": [], "microphone": [unplugged]}

    monkeypatch.setattr(side_process, "devices", listing)
    monkeypatch.setattr(side_process, "open_side", lambda *args: calls.append(args))
    assert wasapi.devices()["microphone"] == [unplugged]
    cancel = threading.Event()
    wasapi.open_side("microphone", "new", print, cancel)
    assert calls[1] == ("microphone", "new", print, cancel)
    assert not calls[0].is_set()
    first.close_side("microphone")
    assert library.streams[0].closed and not library.streams[1].closed
    assert not library.ended
    first.close()
    assert calls[0].is_set() and wasapi.devices() == original


def test_disk_warning_before_the_existing_stop_limit(desk: Desk, monkeypatch: pytest.MonkeyPatch):
    from types import SimpleNamespace

    monkeypatch.setattr(recorder_module, "DISK_CHECK_SECONDS", 0)
    free = SimpleNamespace(free=recorder_module.DISK_RESERVE_BYTES * 1.5)
    monkeypatch.setattr(recorder_module.shutil, "disk_usage", lambda _: free)
    desk.recorder.start(AGREED, {})
    deadline = time.monotonic() + 3
    while not desk.recorder.status()["low_space"]:
        assert time.monotonic() < deadline
        time.sleep(.02)
    assert desk.recorder.status()["state"] == "recording"


def test_changed_list_invalidates_ambiguous_device(wasapi, monkeypatch):
    first = wasapi.devices()["microphone"][1].id
    devices = [dict(d) for d in FakeLibrary.DEVICES]
    devices[1]["maxInputChannels"] = 0  # one headset gone, same name on its successor
    monkeypatch.setattr(FakeLibrary, "DEVICES", devices)
    with pytest.raises(CaptureError, match="choose"):
        wasapi.open({"microphone": first}, print).close()


@pytest.mark.parametrize("adc, current, expected", [
    (9.71, 10, 4.71), (0, 10, None), (1, 0, None), (11, 10, None),
    (9.99, 10, None), (1, 10, None), (float("nan"), 10, None)])
def test_callback_maps_adc_to_shared_clock(wasapi, monkeypatch, adc, current, expected):
    heard = []
    capture = wasapi.open({}, lambda *args: heard.append(args))
    callback = FakeLibrary.instances[-1].streams[0].options["stream_callback"]
    monkeypatch.setattr(time, "perf_counter", lambda: 5)
    callback(b"\0\0" * 1920, 1920, {"input_buffer_adc_time": adc, "current_time": current}, 0)
    capture.close()
    stamp = heard[0][4]
    assert stamp.first == pytest.approx(expected if expected else 4.96)
    assert stamp.end == pytest.approx(expected + .04 if expected else 5)
    assert stamp.measured == bool(expected)
