"""The draft transcript while recording: it follows the audio, never holds up the recording,
stays on this computer, and its delay can be measured on a file. A stand-in for the model."""

from __future__ import annotations

import logging
import sys
import threading
import time
import wave
from contextlib import contextmanager
from pathlib import Path

import pytest
from conftest import AGREED

np = pytest.importorskip("numpy")
pytest.importorskip("av")

from local_call_assistant import cli  # noqa: E402
from local_call_assistant.config import _from_dict  # noqa: E402
from local_call_assistant.live_help import transcript as transcript_module  # noqa: E402
from local_call_assistant.live_help.replay import ReplayError, read_recording, replay  # noqa: E402
from local_call_assistant.live_help.transcript import (BUSY, MAX_LINES,  # noqa: E402
                                                       MAX_WORKERS, RATE, LiveTranscript,
                                                       WhisperTranscriber)
from test_recorder import Desk  # noqa: E402


def stereo(seconds: float, left: float = 0.5, right: float = 0.0) -> bytes:
    frames = int(seconds * RATE)
    both = np.column_stack([np.full(frames, left), np.full(frames, right)])
    return (both * 32767).astype("<i2").tobytes()


class Model:
    """Says what it was given: one line per pass, for the last second of the samples."""

    def __init__(self) -> None:
        self.calls: list[int] = []

    def __call__(self, samples):
        self.calls.append(len(samples))
        if not np.abs(samples).max() > 0.01:
            return []  # silence: nothing said
        self.spoken = getattr(self, "spoken", 0) + 1
        length = len(samples) / RATE
        return [(length - 1.0, length - 0.2, f"words up to {self.spoken}")]


def test_each_pass_replaces_the_draft_of_its_window_and_keeps_what_came_before() -> None:
    model = Model()
    live = LiveTranscript(model, window_seconds=5, step_seconds=1)
    live.feed(stereo(4))
    live.step()
    first = live.lines()
    assert [(line.side, line.text) for line in first] == [("microphone", "words up to 1")]
    assert first[0].end == pytest.approx(3.8)
    live.feed(stereo(10))  # the first line is now outside the window and is kept
    live.step()
    texts = [line.text for line in live.lines()]
    assert texts == ["words up to 1", "words up to 2"]
    live.feed(stereo(1))  # inside the same window: the newest pass replaces it
    live.step()
    assert [line.text for line in live.lines()] == ["words up to 1", "words up to 3"]


def test_only_the_window_is_kept_in_memory_and_odd_pieces_are_fine() -> None:
    model = Model()
    live = LiveTranscript(model, window_seconds=5, step_seconds=1)
    for _ in range(30):
        live.feed(stereo(1) + b"\x01")  # a stray byte must not shift the channels
    live.step()
    assert model.calls == [5 * RATE, 5 * RATE]  # both sides, each only its last five seconds
    assert live.snapshot()["behind"] == 0.0


def test_the_page_gets_at_most_the_newest_lines_and_how_far_behind() -> None:
    live = LiveTranscript(lambda s: [(i * 0.01, i * 0.01 + 0.005, f"w{i}") for i in range(99)],
                          window_seconds=5, step_seconds=1)
    live.feed(stereo(5, left=0.5, right=0.5))
    assert live.snapshot()["pass_seconds"] is None and live.snapshot()["behind"] == 5.0
    live.step()
    shown = live.snapshot()
    assert len(shown["lines"]) == MAX_LINES and shown["behind"] == 0.0
    assert set(shown["lines"][0]) == {"side", "start", "text"}


def test_a_model_that_fails_stops_the_draft_with_a_message() -> None:
    def broken(samples):
        raise RuntimeError("CUDA out of memory")

    live = LiveTranscript(broken, window_seconds=5, step_seconds=1)
    live._step = 0.01
    live.feed(stereo(2))
    live.start()
    deadline = time.monotonic() + 5
    while not live.snapshot()["problem"]:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert "recording goes on" in live.snapshot()["problem"]
    live.close()


def test_feeding_never_waits_for_a_slow_model() -> None:
    release = threading.Event()

    def slow(samples):
        release.wait(5)
        return []

    live = LiveTranscript(slow, window_seconds=5, step_seconds=1)
    live.feed(stereo(2))
    worker = threading.Thread(target=live.step)
    worker.start()
    started = time.perf_counter()
    for _ in range(50):
        live.feed(stereo(0.1))
    assert time.perf_counter() - started < 0.5
    release.set()
    worker.join()


# ----- inside the recorder ------------------------------------------------------

class Spy:
    def __init__(self) -> None:
        self.fed = bytearray()
        self.started = self.closed = False

    def start(self) -> None:
        self.started = True

    def feed(self, data: bytes) -> None:
        self.fed += data

    def snapshot(self) -> dict:
        return {"lines": [], "behind": 0.0, "skipped": 0.0, "passes": 0, "pass_seconds": None,
                "problem": ""}

    def close(self, wait_seconds: float = 0.0) -> None:
        self.closed = True


def _desk(tmp_path: Path, live) -> Desk:
    desk = Desk(tmp_path)
    desk.recorder._live = live
    return desk


def test_the_recorder_hands_over_exactly_what_it_writes(tmp_path: Path) -> None:
    spy = Spy()
    desk = _desk(tmp_path, lambda: spy)
    try:
        job_id = desk.recorder.start(AGREED, {})
        time.sleep(1.5)
        assert desk.recorder.status()["live"]["lines"] == []
        desk.recorder.stop()
        assert spy.started and spy.closed
        written = desk.audio(job_id).astype("<i2").tobytes()
        assert bytes(spy.fed) == written
        assert desk.recorder.status().get("live") is None  # idle: nothing left to show
    finally:
        desk.recorder.close()


def test_a_draft_that_fails_never_stops_the_recording(tmp_path: Path) -> None:
    class Broken(Spy):
        def feed(self, data: bytes) -> None:
            raise MemoryError

    broken = Broken()
    desk = _desk(tmp_path, lambda: broken)
    try:
        job_id = desk.recorder.start(AGREED, {})
        deadline = time.monotonic() + 10
        while not broken.closed:  # the first audio written reaches it
            assert time.monotonic() < deadline
            time.sleep(0.05)
        status = desk.recorder.status()
        assert status["state"] == "recording" and status["live"] is None
        desk.recorder.stop()
        assert desk.saved == [job_id] and len(desk.audio(job_id)) > RATE // 2
    finally:
        desk.recorder.close()


def test_a_draft_that_cannot_start_leaves_the_recording_running(tmp_path: Path) -> None:
    def no_model():
        raise RuntimeError("no model")

    desk = _desk(tmp_path, no_model)
    try:
        job_id = desk.recorder.start(AGREED, {})
        status = desk.recorder.status()
        assert status["state"] == "recording" and status["live"] is None
        assert "live text could not start" in status["message"]
        desk.recorder.stop()
        assert desk.saved == [job_id]
    finally:
        desk.recorder.close()


def test_without_the_setting_there_is_no_draft(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    try:
        desk.recorder.start(AGREED, {})
        assert desk.recorder.status()["live"] is None
        desk.recorder.stop()
    finally:
        desk.recorder.close()


# ----- settings -------------------------------------------------------------------

def test_the_setting_is_off_by_default_and_checked(tmp_path: Path) -> None:
    assert _from_dict(tmp_path, {}).live.enabled is False
    on = _from_dict(tmp_path, {"live": {"enabled": True, "model": "base", "step_seconds": 2}})
    assert (on.live.enabled, on.live.model, on.live.step_seconds) == (True, "base", 2.0)
    for bad in ({"enabled": "yes"}, {"model": "../model"}, {"window_seconds": 2},
                {"step_seconds": 0}, {"step_seconds": 30, "window_seconds": 20}, {"surprise": 1}):
        with pytest.raises(ValueError):
            _from_dict(tmp_path, {"live": bad})


# ----- replay ---------------------------------------------------------------------

def write_wav(path: Path, frames: bytes, channels: int = 2, rate: int = RATE) -> Path:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(frames)
    return path


def test_replay_measures_how_far_the_text_is_behind(tmp_path: Path) -> None:
    pieces = read_recording(write_wav(tmp_path / "call.wav", stereo(12)))
    clock = FakeClock()
    live = LiveTranscript(Model(), window_seconds=10, step_seconds=3)
    result = replay(pieces, live, threaded=False, sleep=clock.sleep, clock=clock,
                    step_seconds=3)
    assert result.seconds == pytest.approx(12)
    # Each line ends 0.2 s before its pass, and a pass runs every 3 s of audio: at 3, 6, 9
    # and 12 s. The last pass, at the end, says the same stretch again: a revision.
    assert (result.lines, result.revisions) == (4, 1)
    assert result.delays == pytest.approx((0.2,) * 4, abs=1e-6)
    assert result.pass_count == 5 and not result.problem
    assert "s after the words in the median" in result.report()
    assert "add 2.0 s" in result.report(hold_seconds=2.0, ask_seconds=0.5)


def test_replay_takes_only_what_the_recorder_writes(tmp_path: Path) -> None:
    with pytest.raises(ReplayError):
        read_recording(write_wav(tmp_path / "mono.wav", stereo(1)[: RATE * 2], channels=1))
    with pytest.raises(ReplayError):
        read_recording(write_wav(tmp_path / "fast.wav", stereo(1), rate=44_100))
    (tmp_path / "text.wav").write_text("not audio")
    with pytest.raises(ReplayError):
        read_recording(tmp_path / "text.wav")


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_replay_counts_the_passes_that_run_after_the_end_of_the_file(tmp_path: Path) -> None:
    # A real thread and a slow model: the line about the last words shows only when the
    # pass after the end has finished, and its delay is counted on the clock, not as 0.
    def slow(samples):
        time.sleep(0.4)
        return [(len(samples) / RATE - 0.3, len(samples) / RATE, "the last words")]

    pieces = read_recording(write_wav(tmp_path / "call.wav", stereo(1.0)))
    live = LiveTranscript(slow, window_seconds=5, step_seconds=0.5)
    result = replay(pieces, live, step_seconds=0.5)
    assert result.lines >= 1 and not result.problem
    assert max(result.delays) >= 0.4  # at least one pass of two sides after the words
    assert result.pass_count >= 1


def test_replay_reports_a_draft_that_stopped(tmp_path: Path) -> None:
    def broken(samples):
        raise RuntimeError("no card")

    pieces = read_recording(write_wav(tmp_path / "call.wav", stereo(1.5)))
    result = replay(pieces, LiveTranscript(broken, window_seconds=5, step_seconds=0.2),
                    step_seconds=0.2)
    assert "live text stopped" in result.problem and "Problem:" in result.report()


def test_replay_reads_the_file_in_pieces(tmp_path: Path) -> None:
    pieces = read_recording(write_wav(tmp_path / "call.wav", stereo(1.0)))
    assert not isinstance(pieces, (bytes, list))
    assert [len(piece) for piece in pieces] == [int(0.1 * RATE) * 4] * 10


def test_replay_without_the_transcription_part_says_what_to_install(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # import fails
    assert cli.main(["--home", str(tmp_path), "replay-live", str(tmp_path / "x.wav")]) == 2
    assert "pip install" in capsys.readouterr().err


# ----- the window and the beat -------------------------------------------------------

def test_a_line_that_crosses_into_the_next_window_is_kept_whole() -> None:
    said = [[(3.0, 4.6, "begun before the window")], [(0.0, 0.9, "fore the window, and")]]
    live = LiveTranscript(lambda samples: said[0] if len(said) == 2 else said[-1],
                          window_seconds=5, step_seconds=1)
    live.feed(stereo(5, right=0.0))
    live.step()  # the line: 3.0 to 4.6 s of the recording
    said.pop(0)
    live.feed(stereo(4))  # the window now starts at 4.0 s: inside that line
    live.step()
    texts = [line.text for line in live.lines() if line.side == "microphone"]
    assert texts == ["begun before the window"]  # kept, and its tail is not added again


def test_a_new_line_mostly_after_a_kept_one_is_added() -> None:
    calls = []

    def model(samples):
        calls.append(1)
        return [(3.0, 4.6, "first")] if len(calls) <= 2 else [(0.0, 3.0, "mostly new")]

    live = LiveTranscript(model, window_seconds=5, step_seconds=1)
    live.feed(stereo(5, right=0.5))
    live.step()
    live.feed(stereo(4, right=0.5))
    live.step()
    texts = [line.text for line in live.lines() if line.side == "microphone"]
    assert texts == ["first", "mostly new"]


def test_speech_no_pass_saw_is_counted() -> None:
    live = LiveTranscript(lambda samples: [], window_seconds=5, step_seconds=1)
    live.feed(stereo(5))
    live.step()
    live.feed(stereo(12))  # 12 s went in, the window holds only the last 5
    live.step()
    assert live.snapshot()["skipped"] == 7.0


def test_passes_start_on_a_beat_and_a_slow_one_is_followed_at_once() -> None:
    starts: list[float] = []

    def model(samples):
        starts.append(time.monotonic())
        time.sleep(0.15 if len(starts) % 2 else 0.0)  # one side slow, the other fast
        return []

    live = LiveTranscript(model, window_seconds=5, step_seconds=0.25)
    live.feed(stereo(1))
    live.start()
    try:
        deadline = time.monotonic() + 5
        while len(starts) < 12:
            assert time.monotonic() < deadline
            time.sleep(0.01)
    finally:
        live.close(wait_seconds=2)
    beats = [b - a for a, b in zip(starts[::2], starts[2::2])]
    # On a beat, a pass of 0.15 s starts every 0.25 s; with the wait added it would be 0.4.
    assert sum(beats) / len(beats) < 0.33


# ----- closing ---------------------------------------------------------------------

def test_closing_during_a_pass_does_not_wait_and_publishes_nothing() -> None:
    entered, release = threading.Event(), threading.Event()
    sides = []

    def hung(samples):
        sides.append(1)
        entered.set()
        release.wait(5)
        return [(0.0, 0.5, "late words")]

    live = LiveTranscript(hung, window_seconds=5, step_seconds=0.05)
    live.feed(stereo(1))
    live.start()
    try:
        assert entered.wait(5)
        started = time.perf_counter()
        live.close()
        assert time.perf_counter() - started < 0.1
        live.feed(stereo(1))  # after closing, nothing more is kept
    finally:
        release.set()
    live._thread.join(5)
    assert sides == [1]  # the second side is never started after the close
    assert live.lines() == [] and live.snapshot()["passes"] == 0


def test_drafts_that_hang_are_bounded() -> None:
    release = threading.Event()
    hung = []
    try:
        for _ in range(MAX_WORKERS):
            entered = threading.Event()

            def stuck(samples, entered=entered):
                entered.set()
                release.wait(10)
                return []

            live = LiveTranscript(stuck, window_seconds=5, step_seconds=0.01)
            live.feed(stereo(1))
            live.start()
            assert entered.wait(5)
            live.close()  # its recording ended, but the pass goes on
            hung.append(live)
        extra = LiveTranscript(lambda samples: [], window_seconds=5, step_seconds=1)
        extra.start()
        assert extra.snapshot()["problem"] == BUSY and extra._thread is None
    finally:
        release.set()
        for live in hung:
            live._thread.join(5)
    fresh = LiveTranscript(lambda samples: [], window_seconds=5, step_seconds=1)
    fresh.start()  # the slots are free again
    assert fresh._thread is not None and not fresh.snapshot()["problem"]
    fresh.close(wait_seconds=2)


def test_only_the_kind_of_failure_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    def broken(samples):
        raise RuntimeError("the client said their account number")

    live = LiveTranscript(broken, window_seconds=5, step_seconds=0.01)
    live.feed(stereo(1))
    with caplog.at_level(logging.WARNING):
        live.start()
        live._thread.join(5)
    assert "RuntimeError" in caplog.text and "account number" not in caplog.text


# ----- the model ---------------------------------------------------------------------

class FakeModel:
    def __init__(self, device: str, fail_while_reading: bool, inside: list[str]) -> None:
        self.device, self.fail, self.inside = device, fail_while_reading, inside

    def transcribe(self, samples, **options):
        assert options["beam_size"] == 1 and options["condition_on_previous_text"] is False

        def segments():
            if self.fail:  # as faster-whisper: decoding happens while the segments are read
                raise RuntimeError("cublas64_12.dll is not found")
            self.inside.append("read")
            yield type("S", (), {"start": 0.0, "end": 1.0, "text": self.device})()

        return segments(), None


def test_the_model_loads_at_the_first_pass_and_falls_back_while_decoding() -> None:
    loads, inside, depth = [], [], [0]

    @contextmanager
    def libraries():
        depth[0] += 1
        inside.append(f"libraries {depth[0]}")
        try:
            yield
        finally:
            depth[0] -= 1

    def load(device: str, kind: str):
        loads.append((device, kind))
        return FakeModel(device, fail_while_reading=device == "cuda", inside=inside)

    whisper = WhisperTranscriber(load, "auto", "float16", "int8", "de", libraries=libraries)
    assert loads == []  # nothing loaded when the recording starts
    assert whisper(np.zeros(RATE, dtype=np.float32)) == [(0.0, 1.0, "cpu")]
    assert loads == [("cuda", "float16"), ("cpu", "int8")]
    assert inside[:2] == ["libraries 1", "libraries 1"]  # loading and decoding on the card
    assert whisper(np.zeros(RATE, dtype=np.float32)) == [(0.0, 1.0, "cpu")]
    assert len(loads) == 2  # kept on the processor from then on


def test_a_chosen_graphics_card_that_fails_is_not_hidden() -> None:
    whisper = WhisperTranscriber(lambda device, kind: FakeModel(device, True, []), "cuda",
                                 "float16", "int8", None)
    with pytest.raises(RuntimeError):
        whisper(np.zeros(RATE, dtype=np.float32))


# ----- inside the recorder, when things go wrong ---------------------------------------

def test_a_slow_model_never_holds_up_starting_or_stopping(tmp_path: Path, monkeypatch) -> None:
    release, busy, finished = threading.Event(), threading.Event(), threading.Event()

    def loading(samples):
        busy.set()
        release.wait(10)  # as a model still loading, or a pass that hangs
        finished.set()
        return []

    desk = _desk(tmp_path, lambda: LiveTranscript(loading, window_seconds=5, step_seconds=0.1))
    clock = desk.recorder._clock
    disk_seconds = 0.0

    # Keep the latency limits on the recorder and draft. Opening the spool
    # and sealing the WAV can each take seconds on a busy disk.
    def timed(operation):
        def measure(*args, **kwargs):
            nonlocal disk_seconds
            before = clock()
            result = operation(*args, **kwargs)
            disk_seconds += clock() - before
            return result
        return measure

    monkeypatch.setattr(desk.spool, "start", timed(desk.spool.start))
    monkeypatch.setattr(desk.spool, "finalize", timed(desk.spool.finalize))
    try:
        started = clock()
        job_id = desk.recorder.start(AGREED, {})
        assert clock() - started - disk_seconds < 1.0
        recording_start = desk.recorder._running.started
        assert busy.wait(10)  # the first audio reached it, and it is stuck
        time.sleep(0.5)
        assert desk.recorder.status()["live"]["pass_seconds"] is None  # still loading
        disk_seconds = 0.0
        stopping = clock()
        desk.recorder.stop()
        assert clock() - stopping - disk_seconds < 1.5
        assert desk.saved == [job_id] and not finished.is_set()
        lasted = desk.backend.captures[0].closed_at - recording_start
        # Nothing was added while the draft was closed: no silence at the end.
        assert abs(len(desk.audio(job_id)) / RATE - lasted) < 0.3
    finally:
        release.set()
        desk.recorder.close()


def test_a_draft_that_cannot_close_never_breaks_saving(tmp_path: Path) -> None:
    class Stuck(Spy):
        def close(self, wait_seconds: float = 0.0) -> None:
            raise RuntimeError("cannot close")

    desk = _desk(tmp_path, Stuck)
    try:
        job_id = desk.recorder.start(AGREED, {})
        time.sleep(1.0)
        desk.recorder.stop()
        assert desk.saved == [job_id] and desk.recorder.status()["state"] == "idle"
    finally:
        desk.recorder.close()


def test_a_draft_that_fails_and_cannot_close_never_stops_the_recording(tmp_path: Path) -> None:
    class Worse(Spy):
        def feed(self, data: bytes) -> None:
            raise MemoryError

        def close(self, wait_seconds: float = 0.0) -> None:
            self.closed = True
            raise RuntimeError("cannot close either")

    worse = Worse()
    desk = _desk(tmp_path, lambda: worse)
    try:
        job_id = desk.recorder.start(AGREED, {})
        deadline = time.monotonic() + 10
        while not worse.closed:
            assert time.monotonic() < deadline
            time.sleep(0.05)
        time.sleep(0.5)
        assert desk.recorder.status()["state"] == "recording"
        desk.recorder.stop()
        assert desk.saved == [job_id]
    finally:
        desk.recorder.close()


def test_after_the_computer_slept_the_draft_still_has_exactly_the_recording(
        tmp_path: Path) -> None:
    spy = Spy()
    skipped = [0.0]
    desk = _desk(tmp_path, lambda: spy)
    desk.recorder._clock = lambda: time.perf_counter() + skipped[0]
    try:
        job_id = desk.recorder.start(AGREED, {})
        time.sleep(2.5)  # past the timeline's hold, so that some audio is waiting
        with desk.recorder._lock:  # nothing runs while a computer sleeps
            skipped[0] = 3_600.0
        desk.recorder.answered()
        time.sleep(1.0)
        assert "asleep" in desk.recorder.status()["message"]
        desk.recorder.stop()
        assert bytes(spy.fed) == desk.audio(job_id).astype("<i2").tobytes()
    finally:
        desk.recorder.close()


# ----- after the confirmation review ---------------------------------------------------

def test_a_broken_transcription_part_never_keeps_the_recorder_away(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    from local_call_assistant.web.app import _live_factory

    class Broken(types.ModuleType):
        def __getattr__(self, name):
            raise OSError("a native library is missing")

    monkeypatch.setitem(sys.modules, "faster_whisper", Broken("faster_whisper"))
    make = _live_factory(_from_dict(tmp_path, {"live": {"enabled": True}}))
    assert make is not None  # the recorder is built, and says why at the first recording
    with pytest.raises(RuntimeError, match="OSError"):
        make()


def test_caught_up_is_exact_where_behind_is_rounded() -> None:
    live = LiveTranscript(lambda samples: [], window_seconds=5, step_seconds=1)
    live.feed(stereo(1))
    live.step()
    assert live.snapshot()["caught_up"] is True
    live.feed(stereo(0.03))
    assert live.snapshot()["behind"] == 0.0 and live.snapshot()["caught_up"] is False


def test_a_revision_is_a_line_mostly_inside_one_already_shown() -> None:
    from local_call_assistant.live_help.replay import _mostly_seen
    assert _mostly_seen(3.2, 4.6, [(3.0, 4.6)])  # the same words, a shifted start
    assert not _mostly_seen(4.0, 7.0, [(3.0, 4.6)])  # mostly new speech
    assert not _mostly_seen(5.0, 6.0, [(3.0, 4.6)])


def test_a_line_older_than_the_kept_feeding_times_is_timed_as_paced() -> None:
    from local_call_assistant.live_help.replay import KEEP_SECONDS, _Watch
    clock = FakeClock()
    watch = _Watch(clock, begun=0.0)
    for tenth in range(1, int((KEEP_SECONDS + 20) * 10)):
        clock.now = tenth / 10 + 0.05  # each piece went in a little after it was spoken
        watch.fed_until(tenth / 10)
    assert watch.when_fed(5.0) == pytest.approx(5.0)  # not the oldest kept time
    assert watch.when_fed(KEEP_SECONDS) == pytest.approx(KEEP_SECONDS + 0.05)


def test_replay_waits_for_the_last_few_samples_too() -> None:
    from local_call_assistant.live_help.replay import _settle, _Watch

    class Tail:  # 30 ms not yet covered: "behind" rounds to 0.0, but it is not caught up
        def __init__(self) -> None:
            self.looks = 0

        def state(self):
            self.looks += 1
            return [], {"behind": 0.0, "caught_up": self.looks > 3, "problem": "",
                        "passes": self.looks, "pass_seconds": 0.1, "skipped": 0.0}

    clock, tail = FakeClock(), Tail()
    status = _settle(tail, _Watch(clock, 0.0), True, clock.sleep, settle_seconds=10)
    assert status["caught_up"] and tail.looks == 4 and not status["problem"]


@pytest.mark.parametrize("external", [False, True])
def test_replay_checks_consent_before_reading(spool, recorded, external, tmp_path, monkeypatch):
    from local_call_assistant import cli
    from local_call_assistant.live_help import replay, transcript
    path = tmp_path / "outside.wav" if external else spool.path_of(recorded)
    spool.consent.withdraw(recorded.job_id)
    from types import SimpleNamespace
    monkeypatch.setattr(transcript, "whisper_transcriber",
                        lambda *args: SimpleNamespace(prepare=lambda: pytest.fail("loaded before consent")))
    monkeypatch.setattr(replay, "read_recording", lambda path: pytest.fail("read before consent"))
    args = ["--home", str(spool.root), "replay-live", str(path)]
    assert cli.main(args) == 2
    if not external:
        assert cli.main([*args, "--consent-confirmed"]) == 2


def test_history_is_only_for_this_yes_and_page_stays_short():
    model = Model()
    live = LiveTranscript(model, window_seconds=1)
    live.feed(stereo(2))
    live.reset_help(True, 3)
    live.feed(stereo(1))  # still settling when the answer changed
    live.step()
    assert not model.calls
    for _ in range(MAX_LINES+10):
        live.feed(stereo(1))
        live.step()
    assert len(live.recent(float("inf"))[0]) == MAX_LINES + 10
    assert len(live.snapshot()["lines"]) == MAX_LINES
    live.reset_help(False, 53)
    assert not live.lines()
    live.feed(stereo(1))
    live.step()
    live.reset_help(True, 54)
    assert not live.lines()
    live.feed(stereo(1))
    live.step()
    assert len(live.lines()) == 1
    live.close()
    assert not live.lines()


def test_old_pass_cannot_return_after_off_and_on():
    def transcribe(samples):
        live.reset_help(False, 1)
        live.reset_help(True, 1)
        return [(0, 1, "old")]

    live = LiveTranscript(transcribe)
    live.feed(stereo(1))
    live.step()
    assert not live.lines()
