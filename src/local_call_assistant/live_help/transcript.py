"""A draft transcript while a call is recorded, shown only on this computer's page.

The recorder hands over a copy of each piece of stereo audio it has just written. This keeps
the last few seconds of each side and, on its own thread, transcribes them again every few
seconds. The newest pass replaces the draft for its stretch of time; a line that began before
that stretch is kept as it was. Nothing here is stored: the recording itself is transcribed
properly afterwards, as before.

The recording never waits for this. Handing over audio only copies it into memory, the model
is loaded on the draft's own thread, and closing never waits for a pass. If the transcriber
fails, the draft stops with a message while the recording goes on.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from typing import Any

import numpy as np

RATE = 16_000  # the recorder's sample rate (recording/timeline.py)
SIDES = ("microphone", "computer")  # left and right, in the recorder's order
MAX_LINES = 40  # what the page shows, even with live help on
# Drafts still busy with a pass after their recording ended count too. A model that hangs
# can then hold at most this many threads and windows of audio, never one per recording.
MAX_WORKERS = 2
STOPPED = "The live text stopped. The recording goes on."
BUSY = "The live text is still busy with an earlier recording. This one runs without it."
logger = logging.getLogger(__name__)
_workers = threading.BoundedSemaphore(MAX_WORKERS)


@dataclass(frozen=True)
class Line:
    side: str
    start: float  # seconds into the recording
    end: float
    text: str


# Mono float32 samples at RATE in; (start, end, text) per segment out, times within the samples.
Transcribe = Callable[[np.ndarray], list[tuple[float, float, str]]]


class LiveTranscript:
    def __init__(self, transcribe: Transcribe, window_seconds: float = 20.0,
                 step_seconds: float = 3.0, clock: Callable[[], float] = time.perf_counter) -> None:
        if window_seconds <= 0 or step_seconds <= 0:
            raise ValueError("window and step must be positive")
        self._transcribe = transcribe
        self._window = int(window_seconds * RATE)
        self._step = step_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._audio = {side: np.zeros(0, dtype=np.float32) for side in SIDES}
        self._retain = False
        self._revision = 0
        self._first_sample = 0
        self._received = 0  # samples per side since the start
        self._lines: list[Line] = []
        self._done_until = 0.0  # seconds of audio the last pass covered
        self._done_samples = 0  # the same, exactly
        self._skipped = 0.0  # seconds no pass saw, because passes were too slow
        self._passes = 0
        self._last_pass_seconds: float | None = None
        self._problem = ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ----- the recorder's side --------------------------------------------------
    def reset_help(self, allowed: bool, since: float) -> None:
        """Forget the old draft, including overlapping audio and passes still decoding."""
        with self._lock:
            self._revision += 1
            self._retain = allowed
            self._first_sample = int(since * RATE)
            self._lines.clear()
            self._audio = {side: np.zeros(0, dtype=np.float32) for side in SIDES}

    def feed(self, stereo: bytes) -> None:
        """A copy of audio just written: little-endian int16, two channels. Never blocks long."""
        usable = len(stereo) - len(stereo) % 4  # whole frames only: two channels of two bytes
        frames = np.frombuffer(stereo[:usable], dtype="<i2")
        frames = frames.reshape(-1, 2).astype(np.float32) / 32768.0
        with self._lock:
            if self._stop.is_set():
                return
            # Audio still settling in the recorder at the yes predates permission.
            skip = max(0, self._first_sample - self._received)
            self._received += len(frames)
            frames = frames[skip:]
            for index, side in enumerate(SIDES):
                joined = np.concatenate([self._audio[side], frames[:, index]])
                self._audio[side] = joined[-self._window:]

    def start(self) -> None:
        if not _workers.acquire(blocking=False):
            with self._lock:
                self._problem = BUSY
            return
        try:
            self._thread = threading.Thread(target=self._run, name="lca-live-transcript",
                                            daemon=True)
            self._thread.start()
        except BaseException:
            _workers.release()
            raise

    def close(self, wait_seconds: float = 0.0) -> None:
        """Stops the draft and drops its audio and lines. A pass still running is left to end
        on its own, and publishes nothing; wait_seconds waits for it (replay, tests)."""
        self._stop.set()
        with self._lock:
            self._audio = {side: np.zeros(0, dtype=np.float32) for side in SIDES}
            self._lines = []
        thread = self._thread
        if wait_seconds > 0 and thread is not None and thread is not threading.current_thread():
            thread.join(timeout=wait_seconds)

    def lines(self) -> list[Line]:
        with self._lock:
            return list(self._lines)

    def recent(self, seconds: float) -> tuple[list[Line], float]:
        """The lines of the last seconds of audio heard (not of the last line), and how far the
        audio has come, in seconds since the start."""
        with self._lock:
            heard = self._received / RATE
            return [line for line in self._lines if line.start >= heard - seconds], heard

    def snapshot(self) -> dict[str, object]:
        """What the page shows: the draft lines, and how far behind the audio they are."""
        with self._lock:
            return self._snapshot()

    def state(self) -> tuple[list[Line], dict[str, object]]:
        """The lines and the snapshot of one moment, for measuring (replay)."""
        with self._lock:
            return list(self._lines), self._snapshot()

    def _snapshot(self) -> dict[str, object]:
        heard = self._received / RATE
        return {
            "lines": [{"side": line.side, "start": round(line.start, 1),
                       "text": line.text} for line in self._lines[-MAX_LINES:]],
            "behind": round(max(0.0, heard - self._done_until), 1),
            "caught_up": self._done_samples >= self._received,
            "skipped": round(self._skipped, 1),
            "passes": self._passes,
            "pass_seconds": (None if self._last_pass_seconds is None
                             else round(self._last_pass_seconds, 2)),
            "problem": self._problem,
        }

    # ----- the transcriber's side -------------------------------------------------
    def _run(self) -> None:
        try:
            due = self._clock() + self._step
            while not self._stop.wait(max(0.0, due - self._clock())):
                self.step()
                # Passes start on a fixed beat. One that took longer than the beat is
                # followed at once; the speech no pass saw is counted in step().
                due = max(due + self._step, self._clock())
        except Exception as error:  # noqa: BLE001 - the recording must go on
            # The class only: a message could carry recognised words into the log.
            logger.warning("live transcript stopped: %s", type(error).__name__)
            with self._lock:
                self._problem = STOPPED
        finally:
            _workers.release()

    def step(self) -> None:
        """One pass over the newest stretch of each side. Called by the thread, or a test."""
        with self._lock:
            audio = {side: samples.copy() for side, samples in self._audio.items()}
            revision = self._revision
            received = self._received
            until = received / RATE
        if not any(len(samples) for samples in audio.values()):
            return  # no audio yet: nothing to say, and no pass to count
        started = self._clock()
        fresh: list[Line] = []
        for side, samples in audio.items():
            if self._stop.is_set():
                return  # closed during the pass: its recording is over
            if not len(samples):
                continue
            offset = until - len(samples) / RATE
            for start, end, text in self._transcribe(samples):
                if text.strip():
                    fresh.append(Line(side, offset + start, offset + end, text.strip()))
        window_start = until - max(len(s) for s in audio.values()) / RATE
        with self._lock:
            if self._stop.is_set() or revision != self._revision:
                return
            kept = [line for line in self._lines if line.start < window_start]
            fresh = [line for line in fresh if not _already_kept(line, kept)]
            self._lines = sorted(kept + fresh, key=lambda line: (line.start, line.side))
            if not self._retain:
                self._lines = self._lines[-MAX_LINES:]
            self._skipped += max(0.0, window_start - self._done_until)
            self._done_until, self._done_samples = until, received
            self._passes += 1
            self._last_pass_seconds = self._clock() - started


def _already_kept(line: Line, kept: list[Line]) -> bool:
    """A new line that mostly repeats a kept one, whose start has left the window.

    The kept line was heard whole; the new pass saw only its tail, so the new line is that
    tail, or the tail and what followed. The second is kept: more of it is new than old.
    """
    boundary = max((k.end for k in kept if k.side == line.side), default=float("-inf"))
    return line.start < boundary and boundary - line.start >= line.end - boundary


# ----- the model ---------------------------------------------------------------------

Load = Callable[[str, str], Any]  # (device, compute type) -> a WhisperModel


class WhisperTranscriber:
    """A faster-whisper model, loaded at the first pass (on the draft's thread), then kept.

    With device "auto" it uses the graphics card if it can, and falls back to the processor
    when the card fails at loading or later, while decoding: on Windows the card can start
    and then miss cuBLAS at the first decode.
    """

    def __init__(self, load: Load, device: str, compute_type: str, cpu_compute_type: str,
                 language: str | None,
                 libraries: Callable[[], AbstractContextManager[None]] = nullcontext) -> None:
        self._load = load
        self._device = device
        self._compute_type = compute_type if device != "cpu" else cpu_compute_type
        self._cpu_compute_type = cpu_compute_type
        self._language = language
        self._libraries = libraries
        self._lock = threading.Lock()
        self._model: Any = None
        self._on = ""

    def prepare(self) -> None:
        self._ready()

    @property
    def device_used(self) -> str:
        """"cuda" or "cpu" once the model is loaded, "" before. "auto" may fall back later."""
        with self._lock:
            return self._on

    def __call__(self, samples: np.ndarray) -> list[tuple[float, float, str]]:
        model, on = self._ready()
        try:
            return self._decode(model, on, samples)
        except (RuntimeError, OSError, ValueError):
            if self._device != "auto" or on == "cpu":
                raise
            model, on = self._to_cpu(model)
            return self._decode(model, on, samples)

    def _ready(self) -> tuple[Any, str]:
        with self._lock:
            if self._model is None:
                if self._device == "auto":
                    try:
                        self._model, self._on = self._load_on("cuda", self._compute_type), "cuda"
                    except (RuntimeError, OSError, ValueError):
                        self._model, self._on = self._load_on("cpu", self._cpu_compute_type), "cpu"
                else:
                    self._model = self._load_on(self._device, self._compute_type)
                    self._on = self._device
            return self._model, self._on

    def _to_cpu(self, failed: Any) -> tuple[Any, str]:
        with self._lock:
            if self._model is failed:  # another pass may have switched already
                self._model, self._on = self._load_on("cpu", self._cpu_compute_type), "cpu"
            return self._model, self._on

    def _load_on(self, device: str, compute_type: str) -> Any:
        with self._context(device):
            return self._load(device, compute_type)

    def _context(self, device: str) -> AbstractContextManager[None]:
        return nullcontext() if device == "cpu" else self._libraries()

    def _decode(self, model: Any, on: str, samples: np.ndarray) -> list[tuple[float, float, str]]:
        with self._context(on):  # faster-whisper decodes the segments while they are read
            # No carrying over of earlier text: on short pieces it can make the model repeat
            # itself for a minute (measured in the practice kit, 23 December).
            segments, _ = model.transcribe(samples, language=self._language, vad_filter=True,
                                           beam_size=1, condition_on_previous_text=False)
            return [(s.start, s.end, s.text) for s in segments]


def whisper_transcriber(model_name: str, device: str, compute_type: str,
                        cpu_compute_type: str, language: str | None) -> WhisperTranscriber:
    """Checks that faster-whisper is installed (ImportError if not); loads nothing yet."""
    from faster_whisper import WhisperModel  # optional dependency

    from local_call_assistant.transcription import nvidia_libraries_on_path

    def load(device_name: str, kind: str) -> Any:
        return WhisperModel(model_name, device=device_name, compute_type=kind)

    return WhisperTranscriber(load, device, compute_type, cpu_compute_type, language,
                              libraries=nvidia_libraries_on_path)
