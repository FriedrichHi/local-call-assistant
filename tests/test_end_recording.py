"""Drive the writer, spool, live draft and notice buttons on the same simulated clock."""

import json
import threading

import pytest
from conftest import AGREED

np = pytest.importorskip("numpy")
pytest.importorskip("av")

from test_switch_devices import Call, MIC, OUT, RATE, until
from local_call_assistant.capture import RecorderError
from local_call_assistant.capture.session_watch import Sample
from local_call_assistant.consent import ConsentError
from local_call_assistant.recording import recorder


class FakeWatcher:
    def __init__(self):
        self.sample = None
        self.cancel = threading.Event()

    def poll(self):
        sample, self.sample = self.sample, None
        return sample

    def close(self):
        self.cancel.set()


@pytest.fixture
def call(tmp_path, monkeypatch):
    monkeypatch.setattr(recorder, "TICK_SECONDS", 0.005)
    watcher = FakeWatcher()
    call = Call(tmp_path, watcher=lambda: watcher)
    call.watcher = watcher
    yield call
    call.release.set()
    call.rec.close()


def advance(call, start, through, *, back=False, silent=False, playback=False):
    rec = call.rec
    with rec._lock:
        running = rec._running
        for second in range(start, through + 1):
            assert running.stop_reason is None
            if second and not silent:
                for part in range(1, 11):
                    call.now = 10 + second - 1 + part / 10
                    call.initial.send(MIC, 1200 if second <= 16 else 6100)
                    call.initial.send(OUT, 2200 if second <= 16 else 7200)
            call.now = 10 + second
            rec.answered()
            if not silent:
                active = (9876543,) if second <= 10 or back else ()
                call.watcher.sample = Sample(call.now, frozenset(active), frozenset({9876543} if playback else ()))
            rec._tick(running, call.now)
        return rec.status().get("notice")


def test_call_end_discards_tail_on_both_channels_and_in_draft(call, caplog):
    notice = advance(call, 0, 33)
    assert notice["seconds"] == 28 and set(notice) == {"seconds", "kind", "token"}
    assert "9876543" not in json.dumps(call.rec.status()) + caplog.text
    assert call.spool.raw_path(call.job).stat().st_size == 16 * RATE * 4
    advance(call, 34, 61)
    until(lambda: call.saved)
    assert call.watcher.cancel.is_set()
    status = call.rec.status()
    assert status["automatic"] and status["message"].endswith(
        ", when the call ended. Saved. The last 45 seconds were left out.")
    data = call.finish()
    assert len(data) == 16 * RATE
    assert np.all(data == [1200, 2200])


@pytest.mark.parametrize("action", ["keep", "back", "pause", "device", "dead", "nonsense"])
def test_cancellation_restores_tail_and_invalidates_click(call, action, caplog):
    notice = advance(call, 0, 37)
    token = notice["token"]
    rec = call.rec
    with rec._lock:
        if action == "keep":
            rec.answer_notice(call.job, token, "keep")
        elif action == "pause":
            rec.pause()
            assert call.watcher.cancel.is_set()
        elif action == "device":
            call.change("slow")
        elif action == "dead":
            call.watcher.close()
            rec._tick(rec._running, call.now)
        elif action == "nonsense":
            call.watcher.sample = "Mist.exe"
            rec._tick(rec._running, call.now)
            assert "Mist.exe" not in caplog.text
        else:
            advance(call, 38, 38, back=True)
        assert not rec.status()["notice"]
        with pytest.raises(RecorderError):
            rec.answer_notice(call.job, token, "stop")
    data = call.finish()
    assert np.all(data[16 * RATE:37 * RATE] == [6100, 7200])
    assert len(data) >= 37 * RATE


def test_stop_now_only_for_this_question_and_recording(call):
    notice = advance(call, 0, 40)
    rec = call.rec
    with pytest.raises(RecorderError):
        rec.answer_notice(call.job, "wrong", "stop")
    with pytest.raises(RecorderError):
        rec.answer_notice(call.job, notice["token"], "other")
    rec.answer_notice(call.job, notice["token"], "stop")
    until(lambda: call.saved)
    assert not rec.status()["automatic"]
    assert len(call.finish()) == 16 * RATE
    job = rec.start(AGREED, {})
    with pytest.raises(RecorderError):
        rec.answer_notice(call.job, notice["token"], "stop")
    assert rec.status()["job_id"] == job


def test_withdrawal_wins_and_no_tail_reaches_the_draft(call):
    with call.rec._lock:
        notice = advance(call, 0, 60)
        call.spool.consent.withdraw(call.job)
        with pytest.raises(ConsentError):
            call.rec.answer_notice(call.job, notice["token"], "keep")
    until(lambda: call.rec.status()["state"] == "idle")
    assert "withdrawn" in call.rec.status()["message"]
    assert not call.rec.status()["automatic"]
    assert not call.spool.consent.is_confirmed(call.job)
    assert len(b"".join(call.live)) == 16 * RATE * 4


def test_closed_page_is_not_kept_alive_by_a_notice(call):
    rec = call.rec
    with rec._lock:
        notice = advance(call, 0, 37)
        call.page.__exit__(None, None, None)
        with pytest.raises(RecorderError):
            rec.answer_notice(call.job, notice["token"], "keep")
        call.watcher.close()
        advance(call, 38, 69, silent=True)
    until(lambda: call.saved)
    assert "page was closed" in rec.status()["message"]


def test_silence_with_failed_watcher(tmp_path, monkeypatch, caplog):
    def failed():
        raise RuntimeError("Mist.exe")

    call = Call(tmp_path, watcher=failed)
    try:
        assert not advance(call, 0, 599, silent=True)
        assert advance(call, 600, 600, silent=True)["kind"] == "quiet"
        advance(call, 601, 720, silent=True)
        until(lambda: call.saved)
        assert call.rec.status()["message"].endswith(
            "after a long silence. Saved. The last 115 seconds were left out.")
        assert len(call.finish()) == 605 * RATE
        assert "Mist.exe" not in caplog.text
    finally:
        call.rec.close()


def test_off_never_launches(tmp_path):
    started = []
    call = Call(tmp_path, watcher=lambda: started.append(True), call_end="off")
    try:
        assert not started
        assert not advance(call, 0, 720, silent=True)
        assert call.rec.status()["state"] == "recording"
    finally:
        call.rec.close()


def test_desktop_callback_is_bound_to_one_notice_even_after_reconnect(call, monkeypatch):
    from types import SimpleNamespace
    windows = []
    monkeypatch.setattr(recorder, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(recorder.recording_notice, "show", lambda *args: windows.append(args))
    advance(call, 0, 35)
    cancel, deadline, kind, first = windows[0]
    assert kind == "call" and deadline == 71 and not cancel.is_set()
    advance(call, 36, 36, back=True)
    assert cancel.is_set()
    advance(call, 37, 57)
    with pytest.raises(RecorderError):
        first("stop")
    windows[1][-1]("keep")
    assert windows[1][0].is_set() and call.rec.status()["notice"] is None
    assert call.rec.status()["state"] == "recording"


def test_window_failing_to_open_leaves_page_notice(call, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(recorder, "sys", SimpleNamespace(platform="win32"))

    def fail(*args):
        raise OSError

    monkeypatch.setattr(recorder.recording_notice, "show", fail)
    question = advance(call, 0, 31)
    assert question["kind"] == "call"
    call.rec.answer_notice(call.job, question["token"], "keep")
    assert call.rec.status()["state"] == "recording"


def test_pause_question_never_auto_saves(call):
    advance(call, 0, 33)
    rec = call.rec
    rec.pause()
    with rec._lock:
        call.now += 1800
        rec.answered()
        rec._tick(rec._running, call.now)
        question = rec.status()["notice"]
        assert question["kind"] == "pause" and question["seconds"] is None
        call.now += 3600
        rec.answered()
        rec._tick(rec._running, call.now)
        assert rec.status()["state"] == "paused"
        rec.answer_notice(call.job, question["token"], "keep")
        assert rec.status()["notice"] is None
    assert len(call.finish()) == 33 * RATE


def test_playback_question_keeps_every_frame_in_file_and_draft(call):
    notice = advance(call, 0, 200, playback=True)
    assert notice["kind"] == "playback" and notice["seconds"] is None
    assert not call.rec._running.held
    assert len(b"".join(call.live)) >= 197 * RATE * 4
    call.rec.answer_notice(call.job, notice["token"], "stop")
    until(lambda: call.saved)
    assert not call.rec.status()["automatic"]
    assert len(call.finish()) == 200 * RATE
