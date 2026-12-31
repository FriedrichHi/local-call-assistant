"""Records microphone and computer sound into the spool, one recording at a time.

Three kinds of threads meet here. The sound system's thread only puts audio into
a queue. One writer thread per recording places it on the clock and writes it to
the spool. Request threads start, pause and stop. All state is guarded by one
lock, which the sound thread never takes.

A recording runs only while a page shows it. An open page is a ``Viewer``, and has
to answer now and then: a browser can freeze a page and keep its connection open.
Without such a page the recording is stopped and saved after a short while.
"""

from __future__ import annotations

import logging
import math
import queue
import secrets
import shutil
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from local_call_assistant.capture import Backend, CaptureError, Device, RecorderError
from local_call_assistant.call_programs import Choices
from local_call_assistant.desktop import recording_notice
from local_call_assistant.consent import Consent, ConsentError
from local_call_assistant.recording.call_end import CallEnd, Notice
from local_call_assistant.recording.devices import Devices, Piece
from local_call_assistant.recording.resample import ToMono
from local_call_assistant.recording.session import RecordingSession
from local_call_assistant.recording.timeline import RATE, Timeline
from local_call_assistant.storage.spool import RecordingSpool

if TYPE_CHECKING:
    from local_call_assistant.web.calls import Feed

CHANNELS = 2
TICK_SECONDS = 0.1
# When capture times are unavailable, allow 200 ms of unseen driver delay.
RESUME_MARGIN_SECONDS = 0.2
REOPEN_PAGE_SECONDS = 5.0
ALONE_SECONDS = 30.0
# The page answers every few seconds. One that has not for this long is frozen.
ANSWER_SECONDS = 20.0
# The writer wakes up ten times a second. Much longer means the computer slept.
SLEPT_SECONDS = 10.0
DEVICE_WAIT_SECONDS = 60.0
SILENT_SECONDS = 20.0
SILENT_LEVEL = 0.001
# A WAV file cannot hold 4 GiB. Sealing copies the audio once more.
MAX_AUDIO_BYTES = 2**32 - 2**24
DISK_RESERVE_BYTES = 256 * 1024**2
DISK_CHECK_SECONDS = 5.0
STOP_WAIT_SECONDS = 120.0

logger = logging.getLogger(__name__)


class Viewer:
    """One open page."""

    def __init__(self, now: float) -> None:
        self.answered = now


@dataclass
class _Track:
    """One stereo cut, always applied to raw input before either filter."""
    timeline: Timeline
    cut: float = 0.0
    fallback: float = 0.0
    converters: dict[tuple[str, int, int], ToMono] = field(default_factory=dict)

    @classmethod
    def after(cls, devices: Devices, now: float, boundary: float, *, wake: bool = False) -> _Track:
        timing = devices.timing()
        # A callback-only backend already ends its sleep gap at the first
        # callback. PortAudio reports explicitly when its ADC time is unusable.
        fallback = now if wake and timing is None else now + RESUME_MARGIN_SECONDS
        cut = now if timing else fallback
        timeline = Timeline(boundary)
        for side in Timeline.SIDES:
            timeline.change(side, boundary)  # preserve even short gaps at the cut
        return cls(timeline, cut, fallback)

    def place(self, piece: Piece, omitted: float) -> float:
        side, rate, channels, data, stamp, arrived = piece
        if data is None:
            self.timeline.change(side, max(arrived, self.cut) - omitted)
            self.converters = {key: value for key, value in self.converters.items() if key[0] != side}
            return 0.0
        cut = self.cut if stamp.measured else self.fallback
        if stamp.end <= cut:
            return 0.0
        if stamp.first < cut:
            skip = math.ceil((cut - stamp.first) * rate)
            data = data[skip * channels * 2:]
            if not data:
                return 0.0
        key = (side, rate, channels)
        if key not in self.converters:
            self.converters[key] = ToMono(rate, channels)
        samples = self.converters[key].convert(data)
        self.timeline.add(side, samples, stamp.end - omitted)
        return float(np.abs(samples.astype(np.int32)).max()) / 2**15 if len(samples) else 0.0


@dataclass
class _Running:
    session: RecordingSession
    job_id: str
    devices: Devices
    file: _Track
    started: float
    last_tick: float
    last_disk_check: float
    end: CallEnd
    watcher: Feed | None = None
    window: threading.Event | None = None
    held: bytearray = field(default_factory=bytearray)
    trimmed: bool = False
    automatic: str = ""
    pause_id: str = ""
    paused_at: float | None = None
    draft: _Track | None = None
    fed: int = 0
    not_recorded: float = 0.0  # seconds of pause and sleep, left out of the file
    written: int = 0
    low_space: bool = False
    overflows: int = 0
    level: dict[str, float] = field(default_factory=lambda: dict.fromkeys(Timeline.SIDES, 0.0))
    heard_at: dict[str, float] = field(default_factory=dict)
    lost_since: float | None = None
    stop_reason: str | None = None  # set: the writer saves and ends
    live: Any = None  # a LiveTranscript, when the draft transcript is switched on


class Recorder:
    def __init__(self, spool: RecordingSpool, backend: Backend,
                 on_saved: Callable[[str], None], show_page: Callable[[], None],
                 clock: Callable[[], float] = time.perf_counter,
                 live: Callable[[], Any] | None = None,
                 on_ended: Callable[[str], None] | None = None,
                 call_end: str = "auto",
                 watcher: Callable[[], Feed] | None = None, choices: Choices | None = None) -> None:
        self._call_end = call_end
        self._watcher = watcher
        self._choices = choices
        self._automatic = False
        self._spool = spool
        self._backend = backend
        self._on_saved = on_saved
        self._on_ended = on_ended  # after every recording, saved or not
        self._show_page = show_page
        self._clock = clock
        self._lock = threading.RLock()
        self._running: _Running | None = None
        self._thread: threading.Thread | None = None
        self._message = ""
        self._viewers: set[Viewer] = set()
        self._alone_since: float | None = None
        self._reopened = False
        self._closed = False
        self._sequence = secrets.token_hex(16)
        self._live = live  # makes a LiveTranscript for each recording, or None

    # ----- commands ------------------------------------------------------
    def devices(self) -> dict[str, list[Device]]:
        return self._backend.devices()

    def start(self, consent: Consent, chosen: dict[str, str], sequence: str | None = None,
              *, question: Callable[[], bool] | None = None) -> str:
        if not isinstance(consent, Consent) or not consent.confirmed:
            raise ConsentError("a recording cannot start before consent is confirmed")
        with self._lock:
            if sequence is not None and sequence != self._sequence:
                raise RecorderError("the recording changed; answer again")
            self._sequence = secrets.token_hex(16)
            if self._closed:
                raise RecorderError("the program is stopping")
            if self._running is not None:
                raise RecorderError("a recording is already running")
            if question is None and not self._is_shown(self._clock()):
                raise RecorderError("keep the page open while recording")
            self._require_space(0)
            if question is not None and not question():
                raise RecorderError("That question is no longer open.")
            running = self._open(consent, chosen)
            self._running, self._message, self._reopened = running, "", False
            self._alone_since = None
            self._automatic = False
            self._start_watch(running)
            running.live = self._start_live(consent.live_help_allowed)
            self._thread = threading.Thread(target=self._write, args=(running,),
                                            name="lca-recorder")
            self._thread.start()
            return running.job_id

    def _start_live(self, allowed: bool) -> Any:
        """The draft transcript, if switched on. If it cannot start, the recording still does."""
        if self._live is None:
            return None
        try:
            live = self._live()  # cheap: the model loads on the draft's own thread
            if allowed:
                live.reset_help(True, 0.0)
            live.start()
            return live
        except Exception as error:  # noqa: BLE001 - the recording must not depend on it
            # The class only, as everywhere the draft is logged: a message could carry words.
            logger.warning("live transcript not started: %s", type(error).__name__)
            self._message = "The live text could not start. The recording runs without it."
            return None

    def _open(self, consent: Consent, chosen: dict[str, str]) -> _Running:
        started = self._clock()
        devices = Devices(self._backend, chosen, self._clock)
        try:
            session = RecordingSession(self._spool)
            job_id = session.start(sample_rate=RATE, channels=CHANNELS, consent=consent)
        except BaseException:
            devices.close()
            raise
        return _Running(session=session, job_id=job_id, devices=devices,
                        file=_Track(Timeline(started), started, started),
                        end=CallEnd(self._call_end, started, self._choices),
                        started=started, last_tick=started,
                        last_disk_check=started, heard_at=dict.fromkeys(Timeline.SIDES, started))

    def change_device(self, job_id: str, side: str, device_id: str) -> None:
        with self._lock:
            running = self._require_running(job_id)
            if not job_id or side not in Timeline.SIDES or not device_id or len(device_id) > 512:
                raise RecorderError("Choose a microphone or sound output.")
            if not self._is_shown(self._clock()):
                raise RecorderError("Keep the page open to change devices.")
            running.devices.change(side, device_id)
            self._reset_end(running, self._clock())

    def pause(self, job_id: str | None = None) -> None:
        with self._lock:
            running = self._require_running(job_id)
            if running.paused_at is not None:
                return
            now = self._clock()
            self._reset_end(running, now)
            if not self._choices:
                self._stop_watch(running)
            self._check_sleep(running, now)
            self._write_settled(running, now, everything=True)
            running.session.pause()
            running.paused_at = now
            running.pause_id = secrets.token_hex(16)

    def resume(self, job_id: str | None = None, *, pause_id: str = "") -> None:
        with self._lock:
            running = self._require_running(job_id)
            if running.paused_at is None or running.pause_id != pause_id:
                raise RecorderError("The pause changed. Check the recording again.")
            running.pause_id = ""
            now = self._clock()
            self._drop_waiting(running)
            boundary = self._recorded_time(running, running.paused_at)
            self._restart(running, now, boundary)
            if running.lost_since is not None:  # the minute goes on where the pause stopped it
                running.lost_since += now - running.paused_at
            running.paused_at, running.last_tick = None, now
            running.session.resume()
            self._reset_end(running, now)
            self._start_watch(running)

    def answer_notice(self, job_id: str, token: str, choice: str) -> None:
        """Both the signed-in local page and the private window come through here."""
        with self._lock:
            running = self._require_running(job_id)
            notice = running.end.notice
            if (not job_id or not notice or token != notice.token or choice not in ("keep", "stop")
                    or not self._is_shown(self._clock())):
                raise RecorderError("That question is no longer open.")
            self._dismiss(running)
            if choice == "keep":
                running.end.keep(self._clock())
            else:
                running.trimmed = running.end.cut is not None and bool(running.held)
                running.stop_reason = ""
                running.devices.stop()

    def stop(self, reason: str = "", *, job_id: str | None = None) -> None:
        """Stop and save. Returns when the recording is saved (or has failed to)."""
        with self._lock:
            running, thread = self._running, self._thread
            if job_id is not None and (running is None or running.job_id != job_id):
                raise RecorderError("this recording is no longer running")
            if running is None:
                return
            if running.stop_reason is None:
                running.stop_reason = reason
                running.devices.stop()
        if thread is not None:
            thread.join(STOP_WAIT_SECONDS)
            if thread.is_alive():
                logger.warning("the recording is still being saved; please wait")

    def stop_job(self, job_id: str) -> None:
        """Stop if this is the recording that is running: its consent was withdrawn."""
        try:
            self.stop("Recording stopped: consent was withdrawn.", job_id=job_id)
        except RecorderError:
            return  # already ended

    def close(self) -> None:
        with self._lock:
            self._closed = True
        self.stop("The program was closed. The recording was saved.")

    # ----- who is watching -------------------------------------------------
    @contextmanager
    def visible(self) -> Iterator[Viewer]:
        """Held by every open page for as long as it is open."""
        viewer = Viewer(self._clock())
        with self._lock:
            self._viewers.add(viewer)
        try:
            yield viewer
        finally:
            with self._lock:
                self._viewers.discard(viewer)
                if self._running and not self._is_shown(self._clock()):
                    self._running.devices.cancel_changes("The page closed before the change finished.")

    def answered(self) -> None:
        """A page has just handled a status line, so it is running and not frozen.

        Which page does not matter: one that answers is enough.
        """
        with self._lock:
            for viewer in self._viewers:
                viewer.answered = self._clock()

    def _is_shown(self, now: float) -> bool:
        return any(now - viewer.answered < ANSWER_SECONDS for viewer in self._viewers)

    def status(self) -> dict[str, Any]:
        with self._lock:
            running = self._running
            if running is None:
                return {"state": "idle", "message": self._message, "sequence": self._sequence,
                        "automatic": self._automatic}
            self._check_consent(running)
            now = self._clock()
            state = ("saving" if running.stop_reason is not None
                     else "paused" if running.paused_at is not None else "recording")
            until = now if running.paused_at is None else running.paused_at
            return {
                "notice": (running.end.notice.status(now) if running.end.notice and
                           running.stop_reason is None else None),
                "low_space": running.low_space,
                "pause_id": running.pause_id, "state": state, "sequence": self._sequence,
                "job_id": running.job_id, "message": self._message,
                "seconds": round(self._recorded_time(running, until) - running.started, 1),
                "level": {side: round(level, 4) for side, level in running.level.items()},
                "silent": [side for side in Timeline.SIDES if side not in running.devices.lost
                           and state == "recording"
                           and now - running.heard_at[side] > SILENT_SECONDS],
                "lost": sorted(running.devices.lost), "overflows": running.overflows,
                "devices": running.devices.status(),
                "waiting_seconds": (None if running.lost_since is None or state == "paused" else
                                    max(0, math.ceil(DEVICE_WAIT_SECONDS - (now - running.lost_since)))),
                "live": _live_status(running.live),
            }

    def reset_help(self, job_id: str, allowed: bool) -> float:
        """A new draft has its own cut and clean filters. The file stays continuous."""
        with self._lock:
            running = self._require_running(job_id)
            now = self._clock()
            self._check_sleep(running, now)
            until = running.paused_at if running.paused_at is not None else now
            boundary = self._recorded_time(running, until)
            running.draft = None
            if running.live is not None:
                if allowed and running.paused_at is None:
                    # Nothing waiting in the file timeline or held tail may leak
                    # into the new draft, even if placed late to preserve speech.
                    start = running.started + running.written / (RATE * CHANNELS * 2)
                    running.draft = _Track.after(running.devices, now, start)
                    running.draft.cut = max(running.draft.cut, running.file.cut)
                    running.draft.fallback = max(running.draft.fallback, running.file.fallback)
                    boundary = self._recorded_time(running, running.draft.cut)
                running.fed = running.written
                try:
                    running.live.reset_help(allowed, boundary - running.started)
                except Exception as error:
                    logger.warning("live transcript reset failed: %s", type(error).__name__)
                    _drop_live(running)
            return boundary - running.started

    def recent_lines(self, job_id: str, seconds: float) -> tuple[list[Any], float]:
        """The live draft's lines of the last seconds of audio of this recording, if it is
        running, and how far its audio has come (seconds since the start)."""
        with self._lock:
            running = self._running
            live = (running.live if running and running.job_id == job_id
                    and self._check_consent(running) else None)
        if live is None:
            return [], 0.0
        return live.recent(seconds)

    # ----- the writer thread -------------------------------------------------
    def _write(self, running: _Running) -> None:
        try:
            while True:
                with self._lock:
                    if running.stop_reason is None:
                        self._tick(running, self._clock())
                    if running.stop_reason is not None:
                        break
                time.sleep(TICK_SECONDS)
        except Exception as error:
            logger.warning("recording stopped: %s: %s", type(error).__name__, error)
            with self._lock:
                running.stop_reason = _explain(error)
        with self._lock:
            running.devices.stop()
            self._stop_watch(running)
            self._dismiss(running)
        self._save(running)

    def _check_consent(self, running: _Running) -> bool:
        if self._spool.consent.is_confirmed(running.job_id):
            return True
        running.stop_reason = "Recording stopped: consent was withdrawn or cannot be read."
        running.devices.stop()
        _drop_live(running)
        return False

    def _tick(self, running: _Running, now: float) -> None:
        if not self._check_consent(running):
            return
        self._check_sleep(running, now)
        running.last_tick = now
        self._check_alone(running, now)
        if not self._is_shown(now):
            running.devices.cancel_changes("The page stopped responding before the change finished.")
        if (running.lost_since is not None and running.paused_at is None
                and now - running.lost_since >= DEVICE_WAIT_SECONDS):
            running.stop_reason = "Both sound devices stopped. The recording was saved."
        if running.stop_reason is not None:
            return
        changing = bool(running.devices.pending)
        running.devices.check(now)
        if running.paused_at is None and (changing or running.devices.lost):
            self._reset_end(running, now)
        running.overflows = running.devices.overflows()
        if running.devices.lost != set(Timeline.SIDES):
            running.lost_since = None
        elif running.lost_since is None and running.paused_at is None:
            running.lost_since = now  # nothing is missed in a pause
        if running.paused_at is None:
            self._write_settled(running, now, everything=False)
        else:
            self._drop_waiting(running)
        self._check_limits(running, now)
        if running.stop_reason is None:
            self._check_end(running, now)

    # ----- end of call --------------------------------------------------------

    def _start_watch(self, running: _Running) -> None:
        if self._watcher and not running.watcher and (self._choices or running.end.mode != "off"):
            try:
                running.watcher = self._watcher()
            except Exception:
                running.watcher = None  # the independent silence rule still works

    @staticmethod
    def _stop_watch(running: _Running) -> None:
        watcher, running.watcher = running.watcher, None
        if watcher:
            try:
                watcher.close()
            except Exception:
                return  # the writer must always reach save

    @staticmethod
    def _dismiss(running: _Running) -> None:
        if running.window:
            running.window.set()
            running.window = None

    def _reset_end(self, running: _Running, now: float) -> None:
        self._dismiss(running)
        running.end.reset(now)

    def _check_end(self, running: _Running, now: float) -> None:
        end = running.end
        if end.mode == "off" and not self._choices:
            return
        before = end.notice
        try:
            watcher = running.watcher
            sample = watcher.poll() if watcher else None
            if watcher and watcher.cancel.is_set():
                end.unknown()
                running.watcher = None
                sample = None
            if running.paused_at is None and (running.devices.pending or running.devices.lost):
                return
            end.tick(now, sample, heard=max(running.heard_at.values()),
                     paused=running.paused_at is not None)
        except Exception:
            self._reset_end(running, now)
            self._stop_watch(running)
            return
        if end.notice is not before:
            self._dismiss(running)
            if end.notice and sys.platform == "win32":
                self._show_notice(running, end.notice)
        if end.due and end.notice and end.cut is not None:
            running.trimmed = True
            at = time.strftime("%H:%M", time.localtime(time.time() - (now - end.cut)))
            why = "when the call ended" if end.notice.kind == "call" else "after a long silence"
            running.automatic = f"Stopped by itself at {at}, {why}. Saved."
            # Include unsettled frames still on the timeline as well as the held tail.
            elapsed = self._recorded_time(running, now) - running.started
            omitted = round(elapsed - running.written / (RATE * CHANNELS * 2))
            if omitted > 0:
                duration = "second was" if omitted == 1 else "seconds were"
                running.automatic += f" The last {omitted} {duration} left out."
            running.stop_reason = ""

    def _show_notice(self, running: _Running, notice: Notice) -> None:
        job_id = running.job_id

        def answer(choice: str) -> None:
            self.answer_notice(job_id, notice.token, choice)

        running.window = threading.Event()
        try:
            recording_notice.show(running.window, notice.deadline, notice.kind, answer)
        except Exception:
            self._dismiss(running)  # the page still asks

    def _write_settled(self, running: _Running, now: float, everything: bool) -> None:
        self._place(running, _drain(running))
        moment = self._recorded_time(running, now)
        self._flush(running, moment, everything)

    def _flush(self, running: _Running, moment: float, everything: bool) -> None:
        data = running.file.timeline.read(moment, everything)
        if data or running.held:
            self._keep(running, data, moment, everything)

    def _keep(self, running: _Running, data: bytes, moment: float, everything: bool) -> None:
        """Every piece of audio goes to disk here, and from here to the draft text."""
        # Do not put the tentative tail in crash recovery, the live draft or the WAV.
        # A reversal releases it in order, through the usual consent check.
        if running.end.cut is not None:
            seconds = self._recorded_time(running, running.end.cut) - running.started
            limit = round(seconds * RATE) * CHANNELS * 2
            remaining = max(0, limit - running.written)
            if remaining and running.held:  # switching from silence to a later call boundary
                data = bytes(running.held) + data
                running.held.clear()
            running.held.extend(data[remaining:])
            data = data[:remaining]
        elif running.held:
            data = bytes(running.held) + data
            running.held.clear()
        if not data:
            return
        running.session.write(data)
        running.written += len(data)
        if running.live is None:
            return
        try:  # a copy into memory, never written anywhere
            if running.draft:
                limit = (running.written - running.fed) // (CHANNELS * 2)
                data = running.draft.timeline.read(moment, everything, limit)
            running.live.feed(data)
            running.fed += len(data)
        except Exception as error:  # noqa: BLE001 - the recording must not depend on it
            logger.warning("live transcript dropped: %s", type(error).__name__)
            _drop_live(running)

    def _place(self, running: _Running, pieces: list[Piece]) -> None:
        loudest = dict.fromkeys(Timeline.SIDES, 0.0)
        for piece in pieces:
            side, _, _, data, _, arrived = piece
            level = running.file.place(piece, running.not_recorded)
            if running.draft:
                running.draft.place(piece, running.not_recorded)
            if data is None:
                running.level[side] = loudest[side] = 0.0
            loudest[side] = max(loudest[side], level)
            if data is None or level > SILENT_LEVEL:
                running.heard_at[side] = arrived
        for side, level in loudest.items():  # falls slowly, so that it can be read
            running.level[side] = max(level, running.level[side] * 0.7)

    def _drop_waiting(self, running: _Running) -> None:
        """Sound that arrived during a pause is thrown away unread."""
        _drain(running)
        running.level = dict.fromkeys(Timeline.SIDES, 0.0)

    def _check_sleep(self, running: _Running, now: float) -> None:
        if running.paused_at is None and now - running.last_tick > SLEPT_SECONDS:
            self._reset_end(running, now)
            self._skip_sleep(running, now)
            running.last_tick = now

    def _skip_sleep(self, running: _Running, now: float) -> None:
        """If the computer slept, leave that time out, like a pause.

        This thread can also have been held up by a slow disk. Sound then kept
        arriving all the time, and nothing is left out.
        """
        pieces = _drain(running)
        # Find the largest uncovered interval across BOTH sources, regardless
        # of when the helper pipe happened to deliver its queue.
        previous = running.last_tick
        gap = (0.0, previous, previous)
        for stamp in sorted((p[4] for p in pieces), key=lambda t: t.first):
            gap = max(gap, (stamp.first - previous, previous, stamp.first))
            previous = max(previous, stamp.end)
        slept, fell_asleep, woke_up = max(gap, (now - previous, previous, now))
        if slept < SLEPT_SECONDS:
            self._place(running, pieces)
            return
        self._message = "The computer was asleep for a while. That time is missing in the recording."
        self._place(running, [p for p in pieces if p[4].end <= fell_asleep])
        boundary = self._recorded_time(running, fell_asleep)
        self._flush(running, boundary, everything=True)
        self._restart(running, woke_up, boundary, wake=True)
        self._place(running, [p for p in pieces if p[4].first >= woke_up])

    @staticmethod
    def _restart(running: _Running, now: float, boundary: float, *, wake: bool = False) -> None:
        running.file = _Track.after(running.devices, now, boundary, wake=wake)
        running.not_recorded = running.file.cut - boundary
        running.draft = None  # a fresh file cut is also safe for the draft
        running.heard_at = dict.fromkeys(Timeline.SIDES, now)

    def _check_limits(self, running: _Running, now: float) -> None:
        total = running.written + len(running.held)
        if total > MAX_AUDIO_BYTES:
            running.stop_reason = "The recording reached the largest possible size and was saved."
        elif now - running.last_disk_check > DISK_CHECK_SECONDS:
            running.last_disk_check = now
            try:
                running.low_space = self._require_space(total) < DISK_RESERVE_BYTES
            except RecorderError:
                running.stop_reason = "The disk is almost full. The recording was stopped and saved."

    def _require_space(self, written: int) -> int:
        remaining = shutil.disk_usage(self._spool.root).free - written - DISK_RESERVE_BYTES
        if remaining < 0:
            raise RecorderError("there is not enough free disk space to record")
        return remaining

    def _check_alone(self, running: _Running, now: float) -> None:
        if self._is_shown(now):
            self._alone_since, self._reopened = None, False
            return
        self._alone_since = now if self._alone_since is None else self._alone_since
        alone = now - self._alone_since
        if alone > ALONE_SECONDS:
            running.stop_reason = ("The page was closed, so the recording was stopped and saved. "
                                   "It only runs while the page is open.")
        elif alone > REOPEN_PAGE_SECONDS and not self._reopened:
            self._reopened = True
            # On its own thread: starting a browser can take seconds.
            threading.Thread(target=self._show_page, daemon=True).start()

    def _save(self, running: _Running) -> None:
        """Runs without the lock: sealing a long recording takes a while."""
        saved = False
        try:
            running.devices.close()
        except Exception as error:
            logger.warning("the sound device did not close: %s", type(error).__name__)
        # The recording ends here: nothing after this moment may add to it, not even silence.
        cutoff = self._clock()
        try:
            with self._lock:
                if running.trimmed:
                    running.held.clear()
                else:
                    running.end.reset(cutoff)
                if running.paused_at is None and self._check_consent(running) and not running.trimmed:
                    self._check_sleep(running, cutoff)
                    self._write_settled(running, cutoff, everything=True)
        except Exception as error:
            logger.warning("the last seconds could not be written: %s", type(error).__name__)
        with self._lock:
            _drop_live(running)  # its draft goes with it; never waits for a pass
        try:
            running.session.stop()
            saved = True
        except Exception as error:
            logger.warning("the recording could not be finished: %s: %s", type(error).__name__, error)
        with self._lock:
            self._automatic = bool(saved and running.automatic and not running.stop_reason
                                   and self._check_consent(running))
            self._message = running.automatic if self._automatic else running.stop_reason or ""
            if not saved:
                self._message = ("The recording could not be finished. What was recorded is kept, and "
                                 "is finished when the program starts again. " + self._message)
            self._running = self._thread = None
        if self._on_ended is not None:
            try:
                self._on_ended(running.job_id)
            except Exception as error:  # noqa: BLE001 - must never stop the saving
                logger.warning("the end of a recording could not be handled: %s",
                               type(error).__name__)
        if saved:
            self._on_saved(running.job_id)

    # ----- small things ---------------------------------------------------------
    def _require_running(self, job_id: str | None) -> _Running:
        if self._running is None or self._running.stop_reason is not None:
            raise RecorderError("no recording is running")
        if job_id is not None and self._running.job_id != job_id:
            raise RecorderError("this recording is no longer running")
        if not self._check_consent(self._running):
            raise ConsentError("consent is not confirmed")
        return self._running

    @staticmethod
    def _recorded_time(running: _Running, moment: float) -> float:
        """The clock without pauses and sleep."""
        return max(moment, running.file.cut) - running.not_recorded


def _drop_live(running: _Running) -> None:
    """Detaches the draft first, so nothing reaches it again, then stops it. Its failure to
    stop is logged and never reaches the recording."""
    running.draft = None
    live, running.live = running.live, None
    if live is None:
        return
    try:
        live.close()
    except Exception as error:  # noqa: BLE001 - the recording must not depend on it
        logger.warning("live transcript did not close: %s", type(error).__name__)


def _live_status(live: Any) -> dict[str, object] | None:
    if live is None:
        return None
    try:
        return live.snapshot()
    except Exception as error:  # noqa: BLE001 - the recording's status must not depend on it
        logger.warning("live transcript status failed: %s", type(error).__name__)
        return None


def _drain(running: _Running) -> list[Piece]:
    pieces: list[Piece] = []
    while True:
        try:
            pieces.append(running.devices.audio.get_nowait())
        except queue.Empty:
            return pieces


def _explain(error: Exception) -> str:
    if isinstance(error, ConsentError):
        return "Recording stopped: consent was withdrawn."
    if isinstance(error, CaptureError):
        return f"Recording stopped: {error}"
    if isinstance(error, OSError):
        return f"Recording stopped, the computer reported: {error.strerror or 'a disk problem'}."
    return "Recording stopped because of an unexpected problem."
