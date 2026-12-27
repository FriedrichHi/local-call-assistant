"""``lca replay-live``: play a recording through the live transcript and measure the delay.

The file goes in at the speed it was spoken, in tenths of a second, as the recorder hands it
over. The delay of a line is the time from when its last word went in to when the line first
showed, on the same clock, so the passes still running after the end of the file count too.
A line that only corrects an earlier one is counted as a revision, not as a new line.
Nothing is stored and nothing leaves the computer; the file is read piece by piece.
"""

from __future__ import annotations

import statistics
import time
import wave
from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from local_call_assistant.live_help.transcript import RATE, LiveTranscript

CHUNK_SECONDS = 0.1
CHUNK_FRAMES = int(CHUNK_SECONDS * RATE)
FRAME_BYTES = 4  # two channels of two bytes
# How long to wait after the end of the file for a pass that covers all of it.
SETTLE_SECONDS = 120.0
# Feeding times and spans kept: a line can only end inside the window (60 s at most).
KEEP_SECONDS = 180.0


class ReplayError(ValueError):
    """The file cannot be played through the live transcript."""


@dataclass(frozen=True)
class ReplayResult:
    seconds: float  # of audio played
    lines: int  # stretches of speech, each counted once
    revisions: int  # later passes that changed a line already shown
    delays: tuple[float, ...]  # one per line: its last word went in, until it showed
    passes: tuple[float, ...]  # how long the transcription passes took that were seen
    pass_count: int
    skipped: float  # seconds of speech no pass saw
    problem: str = ""  # the draft stopped, or the end was never covered

    def report(self, hold_seconds: float = 0.0, ask_seconds: float = 0.0) -> str:
        """hold_seconds: how long the recorder holds new audio back before it hands it over;
        ask_seconds: how often the page asks for the draft. Both add to what is seen."""
        played = f"{self.seconds:.0f} s played"
        if not self.delays:
            text = f"{played}, no text appeared."
        else:
            passes = (f" {self.pass_count} passes; a pass took "
                      f"{statistics.median(self.passes):.1f} s in the median, "
                      f"{max(self.passes):.1f} s at most." if self.passes else "")
            text = (f"{played}, {self.lines} lines, {self.revisions} revisions. Text appeared "
                    f"{statistics.median(self.delays):.1f} s after the words in the median, "
                    f"{max(self.delays):.1f} s at most.{passes}")
        if hold_seconds or ask_seconds:
            text += (f" On the page, an estimate: add {hold_seconds:.1f} s, which the recorder "
                     f"holds back, and up to {ask_seconds:.1f} s until the page asks again; "
                     "held audio can also miss a pass and wait for the next.")
        if self.skipped:
            text += f" {self.skipped:.0f} s of speech were never transcribed: passes were too slow."
        if self.problem:
            text += f" Problem: {self.problem}"
        return text


def read_recording(path: Path) -> Iterator[bytes]:
    """Stereo, 16-bit, 16 kHz, as the recorder writes it. Checked at once, then read in pieces."""
    try:
        audio = wave.open(str(path), "rb")
    except (wave.Error, EOFError) as error:
        raise ReplayError(f"not a WAV file the recorder could have written: {error}") from None
    if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (2, 2, RATE):
        audio.close()
        raise ReplayError("the file must be stereo, 16-bit, 16 kHz, as the recorder saves it")
    return _pieces(audio)


def _pieces(audio: wave.Wave_read) -> Iterator[bytes]:
    with audio:
        while piece := audio.readframes(CHUNK_FRAMES):
            yield piece


class _Watch:
    """Notes when each stretch of speech first shows. Keeps times, never the text."""

    def __init__(self, clock: Callable[[], float], begun: float) -> None:
        self.clock = clock
        self.begun = begun  # audio second s was spoken at begun + s
        self.played = 0.0
        self.fed: deque[tuple[float, float]] = deque()  # (seconds fed so far, when)
        self.spans: dict[str, list[tuple[float, float]]] = defaultdict(list)
        self.shown: set[tuple[str, float, float, int]] = set()
        self.delays: list[float] = []
        self.revisions = 0
        self.passes: list[float] = []
        self.pass_count = 0

    def fed_until(self, played: float) -> None:
        self.played = played
        self.fed.append((played, self.clock()))
        while self.fed and self.fed[0][0] < played - KEEP_SECONDS:
            self.fed.popleft()
        for side, spans in self.spans.items():
            self.spans[side] = [span for span in spans if span[1] >= played - KEEP_SECONDS]

    def when_fed(self, seconds: float) -> float:
        if not self.fed or seconds < self.fed[0][0]:
            return self.begun + seconds  # older than what is kept: as paced
        for played, at in self.fed:
            if played + 1e-6 >= seconds:
                return at
        return self.fed[-1][1]

    def look(self, live: LiveTranscript) -> dict[str, object]:
        lines, status = live.state()  # one moment: a pass cannot land in between
        now = self.clock()
        shown = set()
        for line in lines:
            key = (line.side, line.start, line.end, hash(line.text))
            shown.add(key)
            if key in self.shown:
                continue
            spans = self.spans[line.side]
            if _mostly_seen(line.start, line.end, spans):
                self.revisions += 1
            else:
                self.delays.append(max(0.0, now - self.when_fed(line.end)))
            spans.append((line.start, line.end))
        self.shown = shown
        count, last = status["passes"], status["pass_seconds"]
        if isinstance(count, int) and count > self.pass_count and isinstance(last, float):
            self.pass_count = count
            self.passes.append(last)
        return status


def replay(pieces: Iterable[bytes], live: LiveTranscript, *, threaded: bool = True,
           sleep: Callable[[float], None] = time.sleep,
           clock: Callable[[], float] = time.monotonic, step_seconds: float = 3.0,
           settle_seconds: float = SETTLE_SECONDS) -> ReplayResult:
    """Feed the audio as if spoken, and note when each line first shows.

    threaded: the transcript runs on its own thread, as during a call. Otherwise each pass
    runs here every step_seconds of audio, which makes the result exact for tests.
    """
    played, next_pass, begun = 0.0, step_seconds, clock()
    watch = _Watch(clock, begun)
    status: dict[str, object] = {}
    if threaded:
        live.start()
    try:
        for piece in pieces:
            played += len(piece) / FRAME_BYTES / RATE
            sleep(max(0.0, begun + played - clock()))  # the words are spoken by now
            live.feed(piece)
            watch.fed_until(played)
            if not threaded and played + 1e-9 >= next_pass:
                live.step()
                next_pass += step_seconds
            status = watch.look(live)
            if status["problem"]:
                break
        status = _settle(live, watch, threaded, sleep, settle_seconds)
    finally:
        live.close(wait_seconds=5.0)
    return ReplayResult(seconds=played, lines=len(watch.delays), revisions=watch.revisions,
                        delays=tuple(watch.delays), passes=tuple(watch.passes),
                        pass_count=watch.pass_count, skipped=float(status.get("skipped", 0.0)),
                        problem=str(status.get("problem", "")))


def _mostly_seen(start: float, end: float, spans: list[tuple[float, float]]) -> bool:
    """A revision: at least half of it lies in one stretch already shown. The same rule as
    the transcript's for a line crossing into the next window."""
    length = max(end - start, 1e-6)
    return any(2 * (min(end, e) - max(start, s)) >= length for s, e in spans)


def _settle(live: LiveTranscript, watch: _Watch, threaded: bool,
            sleep: Callable[[float], None], settle_seconds: float) -> dict[str, object]:
    """After the end of the file: wait for a pass that covers all of it."""
    if not threaded:
        live.step()
        return watch.look(live)
    deadline = watch.clock() + settle_seconds
    while True:
        status = watch.look(live)
        if status["problem"] or status["caught_up"]:
            return status
        if watch.clock() > deadline:
            return {**status, "problem": f"no pass covered the end within {settle_seconds:.0f} s"}
        sleep(CHUNK_SECONDS)
