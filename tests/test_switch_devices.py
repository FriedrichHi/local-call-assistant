"""Drive the actual writer with a clock and devices we can stop independently."""

import threading
import time
import wave
from types import SimpleNamespace

import pytest
from conftest import AGREED

np = pytest.importorskip("numpy")
pytest.importorskip("av")

from local_call_assistant.capture import CaptureError, Device, RecorderError
from local_call_assistant.recording import recorder
from local_call_assistant.recording.timeline import RATE
from local_call_assistant.storage.spool import RecordingSpool

MIC, OUT = "microphone", "computer"


def until(check):
    end = time.monotonic() + 20  # GitHub's Windows machine can take seconds to save
    while not check():
        assert time.monotonic() < end
        time.sleep(0.005)


class Stream:
    def __init__(self, deliver, **selected):
        self.selected = {side: Device(key, f"Blue {key}", False) for side, key in selected.items()}
        self.deliver = deliver
        self.gone = set()
        self.closed = set()

    def lost(self):
        return set(self.gone)

    def overflows(self):
        return 0

    def close_side(self, side):
        self.closed.add(side)

    def close(self):
        self.closed.update(self.selected)

    def send(self, side, value, rate=RATE, channels=1, click=False):
        samples = np.full(rate // 10, value, "<i2")
        if click:
            samples[rate // 20] = 30000
        self.deliver(side, rate, channels, np.repeat(samples, channels).tobytes())


class Call:
    def __init__(self, root, **options):
        self.now = 10.0
        self.live = []
        self.saved = []
        self.streams = {}
        self.release = threading.Event()
        self.spool = RecordingSpool(root)
        self.rec = recorder.Recorder(self.spool, self, self.saved.append, lambda: None,
                                     clock=lambda: self.now, **options,
                                     live=lambda: SimpleNamespace(start=lambda: None, close=lambda: None,
                                                                  feed=self.live.append, snapshot=dict))
        self.page = self.rec.visible()
        self.page.__enter__()
        self.job = self.rec.start(AGREED, {})

    def open(self, chosen, deliver):
        self.initial = Stream(deliver, microphone="left", computer="right")
        return self.initial

    def open_side(self, side, key, deliver, cancel):
        if key == "missing":
            raise CaptureError("The device is disconnected.")
        stream = Stream(deliver, **{side: key})
        stream.cancel = cancel
        self.streams[key] = stream
        if key == "slow":
            self.release.wait(5)
        if key != "empty":
            stream.send(side, -20000)  # proof must never be in the recording
        return stream

    def change(self, key, side=MIC):
        self.rec.change_device(self.job, side, key)

    def device(self, side=MIC):
        return self.rec.status()["devices"][side]

    def use(self, key, side=MIC):
        self.change(key, side)
        until(lambda: self.device(side)["id"] == key and not self.device(side)["changing"])
        return self.streams[key]

    def finish(self):
        self.rec.stop()
        assert self.saved == [self.job]
        with wave.open(str(self.spool.path_of(self.spool.load(self.job))), "rb") as file:
            data = file.readframes(file.getnframes())
        assert data == b"".join(self.live)
        return np.frombuffer(data, "<i2").reshape(-1, 2)


@pytest.fixture
def call(tmp_path, monkeypatch):
    monkeypatch.setattr(recorder, "TICK_SECONDS", 0.005)
    call = Call(tmp_path)
    yield call
    call.release.set()
    call.rec.close()


def test_switches_keep_both_clocks_and_live_text(call):
    stream = call.initial
    for i, (rate, channels) in enumerate([(48000, 1), (8000, 2), (44100, 6), (44100, 6)]):
        if i:
            old, stream = stream, call.use(str(i))
            old.send(MIC, -30000)  # callback after a close
        for j in range(10):
            with call.rec._lock:
                call.now += 0.1
                call.initial.send(OUT, 1200, click=j == 4)
                if j or not i:
                    stream.send(MIC, 1000 * (i+1), rate, channels, click=j == 4)
    audio = call.finish()
    assert len(audio) == 4 * RATE
    untouched = np.full(4 * RATE, 1200)
    for i in range(4):
        beginning = i * RATE
        mark = beginning + round(0.45 * RATE)
        untouched[mark] = 30000
        mic = audio[beginning:beginning + RATE, 0]
        assert abs(mic.argmax() + beginning - mark) < RATE // 100
        assert abs(int(mic[RATE // 3]) - 1000 * (i+1)) <= 2
        if i:
            assert not mic[:RATE // 10].any()
        assert mic.min() > -10000
    np.testing.assert_array_equal(audio[:, 1], untouched)


def test_same_format_does_not_inherit_the_old_filter_tail(call):
    call.now += 0.1
    call.initial.send(MIC, 16000, 44100, 2)
    replacement = call.use("quiet")
    call.now += 0.1
    replacement.send(MIC, 0, 44100, 2)
    assert not call.finish()[RATE // 10:, 0].any()


def test_switch_while_paused_and_sleep(call):
    call.now += 0.1
    call.initial.send(MIC, 1000)
    call.rec.pause()
    call.now += 5
    new = call.use("green")
    new.send(MIC, 30000)
    assert call.rec.status()["state"] == "paused"
    call.rec.resume(call.job, pause_id=call.rec.status()["pause_id"])
    with call.rec._lock:
        call.now += 3600
        call.rec.answered()
    until(lambda: "asleep" in call.rec.status()["message"])
    call.now += 0.1
    new.send(MIC, 5000)
    assert np.array_equal(call.finish()[:, 0], np.repeat([1000, 5000], RATE // 10))


def test_empty_output_is_usable_but_empty_mic_is_not(call):
    call.change("empty")
    until(lambda: "empty" in call.streams)
    call.now += 2.99
    assert call.device()["changing"]
    call.now += 0.02
    until(lambda: "3 seconds" in call.device()["failure"])
    assert call.device()["id"] == "left" and not call.initial.closed
    until(lambda: call.streams["empty"].closed)
    output = call.use("empty", OUT)
    assert call.device(OUT)["waiting"]
    call.now += 0.1
    output.send(OUT, 6000)
    assert not call.device(OUT)["waiting"]
    assert call.finish()[-100, 1] == 6000


def test_failed_change_keeps_old_device_and_other_side(call):
    call.change("missing")
    until(lambda: "disconnected" in call.device()["failure"])
    assert not call.initial.closed
    call.now += 0.1
    call.initial.send(MIC, 8000)
    call.initial.send(OUT, 7000)
    assert (call.finish() == [8000, 7000]).all()


def test_newest_request_wins_and_same_device_is_left_alone(call):
    call.change("left")
    assert not call.device()["changing"] and not call.streams
    call.change("slow")
    until(lambda: "slow" in call.streams)
    call.use("fast")
    assert call.streams["slow"].cancel.is_set()
    call.release.set()
    until(lambda: call.streams["slow"].closed and call.initial.closed)
    assert call.device()["name"] == "Blue fast" and call.initial.closed == {MIC}
    call.change("fast")
    assert not call.device()["changing"]


@pytest.mark.parametrize("end", ["stop", "withdraw", "page", "frozen", "close"])
def test_open_never_blocks_the_writer_or_survives_cancellation(call, end):
    call.change("slow")
    until(lambda: "slow" in call.streams)
    call.now += 3 - 0.1
    until(lambda: call.live)
    if end == "withdraw":
        call.spool.consent.withdraw(call.job)
    elif end == "page":
        call.page.__exit__(None, None, None)
    elif end == "frozen":
        call.now += recorder.ANSWER_SECONDS
    else:
        getattr(call.rec, end)()
    assert call.streams["slow"].cancel.wait(1)
    if end in ("page", "frozen"):
        assert not call.device()["changing"]
    else:
        until(lambda: call.rec.status()["state"] == "idle")
    call.release.set()
    until(lambda: call.streams["slow"].closed)


@pytest.mark.parametrize("recover", [True, False])
def test_both_lost_wait_one_minute(call, recover):
    new = call.use("green")
    new.gone.add(MIC)
    until(lambda: call.rec.status()["lost"] == [MIC])
    call.initial.gone.add(OUT)
    until(lambda: call.rec.status()["waiting_seconds"] == 60)
    for step in [9]*6 + [5]:
        with call.rec._lock:
            call.now += step
            call.rec.answered()
        until(lambda: call.rec._running.last_tick == call.now)
    assert call.rec.status()["waiting_seconds"] == 1
    if recover:
        call.use("green")  # even the same ID can be reconnected
        assert call.rec.status()["waiting_seconds"] is None
        call.now += 2
        call.streams["green"].send(MIC, 8000)
        assert call.finish()[-1, 0] == 8000
    else:
        # At second 60 the writer must decide to stop without another tick
        # of the device clock. Allow the same save time as Recorder.stop().
        writer = call.rec._thread
        call.now += 1
        writer.join(recorder.STOP_WAIT_SECONDS)
        assert not writer.is_alive()
        assert call.saved == [call.job] and "Both sound devices" in call.rec.status()["message"]


def test_stale_and_invalid_changes_refused(call):
    for args in (("earlier", MIC, "x"), ("", MIC, "x"), (call.job, "other", "x"), (call.job, OUT, "")):
        with pytest.raises(RecorderError):
            call.rec.change_device(*args)
    assert not call.streams


def test_change_route_checks_origin_local_address_session_and_job(call):
    from email.message import Message
    from local_call_assistant.web.server import Handler, addresses
    from local_call_assistant.web.service import RequestError, Service

    local, _, remote = addresses(8377, "https://calls.example")
    service = object.__new__(Service)
    service.recorder = call.rec
    handler = object.__new__(Handler)
    handler.server = SimpleNamespace(service=service, addresses={a.host: a for a in (local, remote)},
                                     gate=SimpleNamespace(is_session=lambda value: value == "good"))
    handler.path = "/api/recorder/change"
    body = {"side": MIC, "job_id": call.job, "device_id": "purple"}
    handler._body = lambda: body
    handler._json = lambda answer: None

    def request(address, origin, cookie="good"):
        handler.headers = Message()
        handler.headers["Host"] = address.host
        handler.headers["Origin"] = origin
        handler._cookie = lambda: cookie
        handler._checked("POST")

    for args, code in [((remote, remote.origin), 403), ((local, remote.origin), 403),
                       ((local, local.origin, ""), 401)]:
        with pytest.raises(RequestError) as error:
            request(*args)
        assert error.value.status == code
    body["job_id"] = "previous"
    with pytest.raises(RecorderError):
        request(local, local.origin)
    assert not call.streams
    body["job_id"] = call.job
    request(local, local.origin)
    until(lambda: call.device()["id"] == "purple")


def test_quiet_mic_and_cancellation_by_selecting_current_device(call):
    call.change("empty")
    until(lambda: "empty" in call.streams)
    attempted = call.streams["empty"]
    call.change("left")
    until(lambda: attempted.closed)
    assert not call.device()["changing"] and not call.initial.closed
    call.change("empty")
    until(lambda: call.streams["empty"] is not attempted)
    call.streams["empty"].send(MIC, 0)
    until(lambda: call.device()["id"] == "empty")
    assert not call.device()["failure"]


@pytest.mark.parametrize("reason", ["disk", "size", "page", "withdraw"])
def test_other_stops_still_apply_while_both_devices_are_missing(call, monkeypatch, reason):
    call.initial.gone.update((MIC, OUT))
    until(lambda: call.rec.status()["waiting_seconds"] == 60)
    if reason == "page":
        call.page.__exit__(None, None, None)
        monkeypatch.setattr(recorder, "ALONE_SECONDS", 0.1)
        until(lambda: call.rec._alone_since is not None)
    if reason == "withdraw":
        call.spool.consent.withdraw(call.job)
    if reason == "size":
        monkeypatch.setattr(recorder, "MAX_AUDIO_BYTES", 1)
    if reason == "disk":
        monkeypatch.setattr(recorder, "DISK_RESERVE_BYTES", 1 << 62)
    call.now += 6
    until(lambda: call.rec.status()["state"] == "idle")
    assert {"disk": "almost full", "size": "largest possible", "page": "page was closed",
            "withdraw": "withdrawn"}[reason] in call.rec.status()["message"]


def test_a_device_that_opens_slowly_still_gets_its_time_to_send(call):
    call.change("slow")
    until(lambda: "slow" in call.streams)
    call.now += 6  # a fresh helper on a busy computer
    until(lambda: call.rec._running.last_tick == call.now)
    assert call.device()["changing"]
    call.release.set()
    until(lambda: call.device()["id"] == "slow")
    assert not call.device()["failure"]


def test_a_device_that_never_opens_is_given_up(call):
    call.change("slow")
    until(lambda: "slow" in call.streams)
    call.now += 9.9
    call.rec.answered()
    until(lambda: call.rec._running.last_tick == call.now)
    assert call.device()["changing"]
    call.now += 0.2
    until(lambda: "too long" in call.device()["failure"])
    call.release.set()
    assert call.device()["id"] == "left" and not call.initial.closed


def test_a_pause_without_devices_does_not_end_the_recording(call):
    call.rec.pause(call.job)
    call.initial.gone.update((MIC, OUT))
    for _ in range(12):  # two minutes, with the page open
        with call.rec._lock:
            call.now += 10
            call.rec.answered()
        until(lambda: call.rec._running.last_tick == call.now)
    assert call.rec.status()["state"] == "paused" and call.rec.status()["waiting_seconds"] is None
    call.rec.resume(call.job, pause_id=call.rec.status()["pause_id"])
    until(lambda: call.rec.status()["waiting_seconds"] == 60)


@pytest.mark.parametrize(("opens_after", "sends_after", "failure"), [
    (9.9, 2.9, None), (9.9, 3.1, "sent no sound"), (10.1, 0, "too long")])
def test_opening_and_sending_each_have_their_own_time(call, opens_after, sends_after, failure):
    from local_call_assistant.recording.devices import Source

    source = Source("x", 0.0)
    source.opened_at, source.first = opens_after, opens_after + sends_after
    source.capture = Stream(lambda *a: None, microphone="x")
    devices = call.rec._running.devices
    with call.rec._lock:
        devices.pending[MIC] = source
        if failure != "too long":  # past the ten seconds, and nothing sent yet
            first, source.first = source.first, None
            devices.check(10.05)
            assert devices.pending[MIC] is source
            source.first = first
        devices.check(opens_after + 0.05 if failure == "too long" else opens_after + sends_after)
    assert (failure or "") in call.device()["failure"]
    assert call.device()["id"] == ("left" if failure else "x")


def test_a_pause_stops_the_minute_but_does_not_give_a_new_one(call):
    call.initial.gone.update((MIC, OUT))
    until(lambda: call.rec.status()["waiting_seconds"] == 60)
    for _ in range(5):
        with call.rec._lock:
            call.now += 9
            call.rec.answered()
        until(lambda: call.rec._running.last_tick == call.now)
    assert call.rec.status()["waiting_seconds"] == 15
    call.rec.pause(call.job)
    assert call.rec.status()["waiting_seconds"] is None  # at once, not with the next look
    for _ in range(12):
        with call.rec._lock:
            call.now += 9
            call.rec.answered()
        until(lambda: call.rec._running.last_tick == call.now)
    call.rec.resume(call.job, pause_id=call.rec.status()["pause_id"])
    assert call.rec.status()["waiting_seconds"] == 15
    call.now += 8
    call.rec.answered()
    until(lambda: call.rec._running.last_tick == call.now)
    call.now += 7
    until(lambda: call.saved)


@pytest.mark.parametrize("change", [False, True])
def test_continue_discards_crossing_and_delayed_sound_on_both_sides(call, change):
    call.now += 0.1
    call.initial.send(MIC, 1000)
    call.rec.pause()
    call.now += 1
    mic = call.use("replacement") if change else call.initial
    with call.rec._lock:
        call.rec.resume(call.job, pause_id=call.rec.status()["pause_id"])
        resumed = call.now
        for elapsed in (0.01, 0.18):
            call.now = resumed + elapsed
            mic.send(MIC, -30000)
            call.initial.send(OUT, -30000)
        # 100 ms of sound, the first half still inside the driver allowance.
        call.now = resumed + 0.25
        for side, stream in [(MIC, mic), (OUT, call.initial)]:
            data = np.repeat([-30000, 2000], RATE // 20).astype("<i2")
            stream.deliver(side, RATE, 1, data.tobytes())
        call.now += 0.1
        mic.send(MIC, 3000)
        call.initial.send(OUT, 3000)
    audio = call.finish()  # also checks byte-for-byte equality with live input
    assert audio.min() >= 0
    assert abs(len(audio) - RATE // 4) <= 1
    assert np.all(audio[round(.12 * RATE)] == 2000)
    assert np.all(audio[round(.22 * RATE)] == 3000)


def test_late_helper_audio_after_a_second_pause(call):
    call.rec.pause()
    new = call.use("replacement")
    call.rec.resume(call.job, pause_id=call.rec.status()["pause_id"])
    call.now += 0.05
    call.rec.pause()
    stamp = call.now
    call.now += 1
    call.rec.resume(call.job, pause_id=call.rec.status()["pause_id"])
    call.now += 0.4
    new.deliver(MIC, RATE, 1, np.full(RATE // 10, -30000, "<i2").tobytes(), stamp)
    new.send(MIC, 2000)
    audio = call.finish()
    assert len(audio) == RATE // 5
    assert not audio[:RATE // 10].any()
    assert np.all(audio[-100:, 0] == 2000)


def test_continue_only_for_displayed_pause(call):
    from local_call_assistant.web.server import Handler
    from local_call_assistant.web.service import Service

    service = object.__new__(Service)
    service.recorder = call.rec
    handler = object.__new__(Handler)
    handler.server = SimpleNamespace(service=service)
    body = {"job_id": call.job}
    handler._body = lambda: body
    handler._json = lambda data: None
    handler.post_pause()
    body["pause_id"] = call.rec.status()["pause_id"]
    handler.post_resume()
    assert not call.rec.status()["pause_id"]
    handler.post_pause()
    with pytest.raises(RecorderError):
        handler.post_resume()
    del body["pause_id"]
    with pytest.raises(RecorderError):
        handler.post_resume()
    assert call.rec.status()["state"] == "paused"


def test_sleep_uses_capture_time_even_when_one_queue_crosses_wake(call):
    with call.rec._lock:
        running = call.rec._running
        start = call.now
        for i in range(10):
            call.now = start + (i+1)/10
            call.initial.send(OUT, 1000)
            if i < 6:
                call.initial.send(MIC, 1000)
        running.last_tick = call.now
        call.now += 60
        for i in range(6, 10):
            data = np.full(RATE//10, 1000, "<i2").tobytes()
            call.initial.deliver(MIC, RATE, 1, data, start + (i+1)/10)
        call.rec._tick(running, call.now)
        call.now += .1
        call.initial.deliver(MIC, RATE, 1, data, start + .9)  # too late even for the partition
        for side in (MIC, OUT):
            call.initial.send(side, 30000)
        call.rec.answered()
    audio = call.finish()
    assert len(audio) == round(1.1 * RATE)
    assert np.all(audio[:RATE] == 1000)
    assert np.all(audio[RATE:] == 30000)


@pytest.mark.parametrize("rate", [16000, 48000])
def test_yes_cuts_draft_before_resampling_without_cutting_file(call, rate):
    from local_call_assistant.live_help.transcript import LiveTranscript

    live = LiveTranscript(lambda _: [])
    with call.rec._lock:
        running = call.rec._running
        running.live = live
        call.now += 1
        yes = call.now
        call.rec.reset_help(call.job, True)
        call.now += .35
        for side in (MIC, OUT):
            call.initial.deliver(side, rate, 1, np.full(rate//10, -30000, "<i2").tobytes(), yes)
        for i in range(4):
            call.now = yes + .35 + i/10
            for side in (MIC, OUT):
                call.initial.send(side, 3000, rate)
        call.rec.pause()
        for samples in live._audio.values():
            assert len(samples) and samples.min() >= 0 and samples.max() > .05
    call.rec.stop()
    with wave.open(str(call.spool.path_of(call.spool.load(call.job))), "rb") as file:
        frames = np.frombuffer(file.readframes(file.getnframes()), "<i2")
        assert frames.min() < -25000 and file.getnframes() == round(1.65 * RATE)


@pytest.mark.parametrize("cut", ["continue", "help", "wake"])
@pytest.mark.parametrize("fallback", [False, True])
def test_both_channels_use_one_capture_cut(call, cut, fallback):
    from local_call_assistant.capture import CaptureTime
    from local_call_assistant.live_help.transcript import LiveTranscript

    def send(first, samples, lag):
        duration = len(samples) / RATE
        now = first + duration + lag
        stamp = CaptureTime.from_callback(
            {"input_buffer_adc_time": 0 if fallback else first, "current_time": now},
            now, duration)
        for side in (MIC, OUT):
            call.initial.deliver(side, RATE, 1, samples.astype("<i2").tobytes(), stamp)

    live = LiveTranscript(lambda _: [])
    with call.rec._lock:
        running = call.rec._running
        running.live = live
        send(call.now, np.full(RATE//10, 1000), 0)
        call.now += .1
        call.rec._tick(running, call.now)
        if cut == "continue":
            call.rec.pause()
            call.now += 1
            call.rec.resume(pause_id=running.pause_id)
        elif cut == "help":
            call.rec.reset_help(call.job, True)
        else:
            call.now += 60
            call.rec.answered()
            call.rec._tick(running, call.now)
        mark = call.now
        call.now += .6
        # The first block ended ten milliseconds before the cut and arrived late.
        lag = .15 if fallback else .25
        send(mark - .05, np.full(RATE//25, -30000), lag)
        # One block straddles the cut. In fallback mode account for the guard.
        send(mark - .01, np.repeat([-30000, 2000], RATE//100), lag)
        send(mark + .25, np.full(RATE//10, 5000), 0)
        call.rec.pause()
        assert call.rec.status()["seconds"] == pytest.approx(
            .5 if fallback and cut != "help" else .7)
        for samples in live._audio.values():
            assert samples.min() >= 0 and samples.max() > .1
        np.testing.assert_array_equal(*live._audio.values())
    call.rec.stop()
    with wave.open(str(call.spool.path_of(call.spool.load(call.job))), "rb") as file:
        frames = np.frombuffer(file.readframes(file.getnframes()), "<i2").reshape(-1, 2)
    assert len(frames) == round((.5 if fallback and cut != "help" else .7) * RATE)
    assert (frames.min() < 0) == (cut == "help")
    if not fallback and cut != "help":
        assert np.all(frames[RATE//10 + 3] == 2000)


def test_service_delete_while_recording_and_repeat(call):
    from local_call_assistant.cli import build_pipeline
    from local_call_assistant.config import Config
    from local_call_assistant.web.service import Service
    from local_call_assistant.web.worker import Worker

    cfg = Config(call.spool.root)
    service = Service(cfg, build_pipeline(cfg), Worker(call.spool.root))
    service.recorder = call.rec
    call.now += .1
    call.initial.send(MIC, 1200)
    assert service.delete(call.job)["finished"]
    first = call.spool.consent.get(call.job)
    assert first.audio_sha256 and not call.spool.manifest_path(call.job).exists()
    assert service.delete(call.job)["finished"]
    assert call.spool.consent.get(call.job).audio_sha256 == first.audio_sha256
