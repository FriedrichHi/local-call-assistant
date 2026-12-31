"""One independent choice per side. Only the writer accepts a replacement."""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from local_call_assistant.capture import Backend, Capture, CaptureError, CaptureTime, Device
from local_call_assistant.recording.timeline import Timeline

logger = logging.getLogger(__name__)
# Starting the helper and opening the device: Windows can take seconds for each.
OPEN_SECONDS = 10.0
# From then on, how long a microphone may take to send anything.
SAMPLE_SECONDS = 3.0
# A None payload marks a change of device on this side.
Piece = tuple[str, int, int, bytes | None, CaptureTime, float]


@dataclass
class Source:
    requested: str
    started: float
    cancel: threading.Event = field(default_factory=threading.Event)
    capture: Capture | None = None
    opened_at: float | None = None
    first: float | None = None
    failure: str = ""

    def opened_late(self, now: float) -> bool:
        return (now if self.opened_at is None else self.opened_at) - self.started >= OPEN_SECONDS

    def missed_samples(self, now: float, first: float | None) -> bool:
        if self.opened_at is None:
            return False
        if first is None:
            return now - self.opened_at >= SAMPLE_SECONDS
        return first - self.opened_at > SAMPLE_SECONDS

    @property
    def opened(self) -> Capture:
        assert self.capture is not None
        return self.capture


def _release(capture: Capture, side: str | None = None) -> None:
    def close() -> None:
        try:
            if side is None:
                capture.close()
            else:
                capture.close_side(side)
        except Exception as error:
            logger.warning("sound device did not close: %s", type(error).__name__)

    threading.Thread(target=close, daemon=True).start()


class Devices:
    def __init__(self, backend: Backend, chosen: dict[str, str], clock: Callable[[], float]) -> None:
        self.backend = backend
        self.clock = clock
        self.audio: queue.SimpleQueue[Piece] = queue.SimpleQueue()
        self.current: dict[str, Source] = {}
        self.pending: dict[str, Source] = {}
        self.failures: dict[str, str] = {}
        self.lost: set[str] = set()
        self.previous_overflows = 0
        # The sound callback never takes the recorder lock. This lock only
        # orders queue inserts and changes of ownership, never device I/O.
        self._delivery = threading.Lock()
        self._timing: dict[str, bool] = {}
        self._stopped = False
        self.initial = backend.open(chosen, self._deliver)
        self.selected = dict(self.initial.selected)

    def _deliver(self, side: str, rate: int, channels: int, data: bytes,
                 stamp: CaptureTime | float | None = None, source: Source | None = None) -> None:
        if not data:
            return
        measured = stamp.measured if isinstance(stamp, CaptureTime) else None
        if not isinstance(stamp, CaptureTime):
            # Backends without driver timing report the end of each block.
            end = self.clock() if stamp is None else stamp
            stamp = CaptureTime(end - len(data) / (rate * channels * 2), end, False)
        with self._delivery:
            now = self.clock()
            if source and source.first is None:
                source.first = now
            if not self._stopped and self.current.get(side) is source:
                if measured is not None:
                    self._timing[side] = measured
                self.audio.put((side, rate, channels, data, stamp, now))

    def timing(self) -> bool | None:
        """None for a backend that only supplies callback times."""
        with self._delivery:
            if not self._timing:
                return None
            return len(self._timing) == len(Timeline.SIDES) and all(self._timing.values())

    def change(self, side: str, device_id: str) -> None:
        self._cancel(side)
        self.failures.pop(side, None)
        if side not in self.lost and self.selected[side].id == device_id:
            return
        source = self.pending[side] = Source(device_id, self.clock())
        threading.Thread(target=self._open, args=(side, source), daemon=True).start()

    def _open(self, side: str, source: Source) -> None:
        def deliver(which: str, rate: int, channels: int, data: bytes,
                    stamp: CaptureTime | float | None = None) -> None:
            if which == side:
                self._deliver(side, rate, channels, data, stamp, source)

        if source.cancel.is_set():
            return
        try:
            capture = self.backend.open_side(side, source.requested, deliver, source.cancel)
        except CaptureError as error:
            source.failure = str(error) or "The device could not be opened."
            return
        except Exception:
            source.failure = "The device could not be opened."
            return
        with self._delivery:
            if not source.cancel.is_set():
                source.opened_at = self.clock()
                source.capture = capture
                return
        _release(capture)

    def _cancel(self, side: str, reason: str = "") -> None:
        source = self.pending.pop(side, None)
        if source:
            with self._delivery:
                source.cancel.set()
            if source.capture:
                _release(source.capture)
            if reason:
                self.failures[side] = reason

    def cancel_changes(self, reason: str = "") -> None:
        for side in tuple(self.pending):
            self._cancel(side, reason)

    def stop(self) -> None:
        self.cancel_changes()
        with self._delivery:
            self._stopped = True
        for source in self.current.values():
            source.cancel.set()

    def check(self, now: float) -> None:
        self.lost = self.initial.lost().difference(self.current)
        for side, source in self.current.items():
            if side in source.opened.lost():
                self.lost.add(side)

        for side, source in list(self.pending.items()):
            capture, first = source.capture, source.first  # read once: sound can arrive meanwhile
            if source.failure:
                self._cancel(side, source.failure)
            elif source.opened_late(now):
                self._cancel(side, "The new device took too long to open.")
            elif capture and side == "microphone" and source.missed_samples(now, first):
                self._cancel(side, "The new microphone sent no sound in 3 seconds.")
            elif capture and side in capture.lost():
                self._cancel(side, "The new device stopped before it could be used.")
            elif capture and (side == "computer" or first is not None):
                self._accept(side, source, capture)

    def _accept(self, side: str, source: Source, capture: Capture) -> None:
        previous = self.current.get(side)
        self.selected[side] = capture.selected[side]
        del self.pending[side]
        self.lost.discard(side)
        with self._delivery:
            self.current[side] = source
            now = self.clock()
            self._timing.pop(side, None)
            self.audio.put((side, 0, 0, None, CaptureTime(now, now, True), now))
        if previous:
            self.previous_overflows += previous.opened.overflows()
            previous.cancel.set()
            _release(previous.opened)
        else:
            _release(self.initial, side)

    def overflows(self) -> int:
        return (self.previous_overflows + self.initial.overflows()
                + sum(source.opened.overflows() for source in self.current.values()))

    def status(self) -> dict[str, dict[str, object]]:
        return {side: {"id": self.selected[side].id, "name": self.selected[side].name,
                       "changing": side in self.pending, "failure": self.failures.get(side, ""),
                       "waiting": side == "computer" and side in self.current
                       and self.current[side].first is None}
                for side in Timeline.SIDES}

    def close(self) -> None:
        for source in self.current.values():
            source.cancel.set()
            _release(source.opened)
        self.initial.close()
