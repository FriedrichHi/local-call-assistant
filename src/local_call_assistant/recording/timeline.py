"""Puts two sound sources on one clock: the microphone and what the computer plays.

Capture times use the callback clock when the driver has no usable timestamps, and

- pieces arrive late and in bursts when the computer is busy,
- Windows delivers nothing at all while nothing is playing,
- two devices never run at exactly the same speed (a difference of 200 parts per
  million is 0.7 seconds in an hour).

So each side is placed by the clock. A piece cannot have ended later than it
arrived, nor later than any following piece allows. Looking a little ahead
(``HOLD_SECONDS``) therefore tells a late burst, which needs nothing, from a real
gap, which is filled with silence. What remains is drift, corrected by leaving
out or repeating single samples, too few to hear.

After a wrong guess a side is late. It catches up by leaving out quiet pieces, and
otherwise through the drift correction. Sound is never dropped to catch up.

With callback times alone a device's own constant delay remains unknown.

Times are seconds on any steady clock. Samples are 16-bit mono at ``RATE``.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

RATE = 16_000
HOLD_SECONDS = 2.0
GAP_SECONDS = 0.1
# One sample in 500 at most: 2000 parts per million, ten times any real device.
CORRECTION_SPACING = 500
# Smaller differences are measuring noise.
DRIFT_TOLERANCE_SECONDS = 0.01
# Below this peak (about -44 dB) a piece holds no speech.
QUIET_PEAK = 200

Samples = np.ndarray


@dataclass
class _Piece:
    arrived: float
    samples: Samples


@dataclass
class _Side:
    started: float
    waiting: deque[_Piece] = field(default_factory=deque)
    ready: list[Samples] = field(default_factory=list)
    ready_count: int = 0
    placed: int = 0  # samples since the start, including those already taken
    new_device: bool = False
    correction_credit: float = 0.0  # how many samples may be corrected by now

    @property
    def until(self) -> float:
        return self.started + self.placed / RATE

    def place(self, now: float, everything: bool) -> None:
        horizon = now if everything else now - HOLD_SECONDS
        ends = self._latest_possible_ends()
        while self.waiting and self.waiting[0].arrived <= horizon:
            self._append(self.waiting.popleft().samples, ends.popleft())
        # Nothing more can belong before the horizon, or before the next piece.
        quiet_until = horizon
        if self.waiting:
            quiet_until = min(horizon, ends[0] - len(self.waiting[0].samples) / RATE)
        if quiet_until - self.until > GAP_SECONDS or (everything and quiet_until > self.until):
            self._silence(quiet_until - self.until)

    def _latest_possible_ends(self) -> deque[float]:
        ends: deque[float] = deque()
        latest = float("inf")
        for piece in reversed(self.waiting):
            latest = min(latest, piece.arrived)
            ends.appendleft(latest)
            latest -= len(piece.samples) / RATE
        return ends

    def _append(self, samples: Samples, end: float) -> None:
        late = end - len(samples) / RATE - self.until
        if self.new_device:
            # Even a short gap is real across devices. A first buffer can
            # straddle the cut, so only keep the part after it.
            if late > 0:
                self._silence(late)
            else:
                samples = samples[round(-late * RATE):]
            if not len(samples):
                return
            self.new_device = False
        elif late > GAP_SECONDS:
            self._silence(late)
        elif late < -GAP_SECONDS and np.abs(samples.astype(np.int32)).max() < QUIET_PEAK:
            return
        elif abs(late) > DRIFT_TOLERANCE_SECONDS:
            samples = self._corrected(samples, round(late * RATE))
        self._add(samples)

    def _corrected(self, samples: Samples, wanted: int) -> Samples:
        """Repeat (or leave out) up to ``wanted`` samples, no more than one in
        CORRECTION_SPACING and spread evenly."""
        self.correction_credit += len(samples) / CORRECTION_SPACING
        count = min(abs(wanted), int(self.correction_credit))
        self.correction_credit -= int(self.correction_credit)
        if count == 0:
            return samples
        places = (2 * np.arange(count) + 1) * len(samples) // (2 * count)
        if wanted > 0:
            return np.insert(samples, places, samples[places])
        return np.delete(samples, places)

    def _silence(self, seconds: float) -> None:
        self._add(np.zeros(round(seconds * RATE), dtype=np.int16))

    def _add(self, samples: Samples) -> None:
        self.ready.append(samples)
        self.ready_count += len(samples)
        self.placed += len(samples)

    def take(self, count: int) -> Samples:
        joined = np.concatenate(self.ready) if self.ready else np.zeros(0, dtype=np.int16)
        self.ready = [joined[count:]]
        self.ready_count = len(joined) - count
        return joined[:count]


class Timeline:
    """Two mono sources in, one stereo stream out (left: microphone, right: computer)."""

    SIDES = ("microphone", "computer")

    def __init__(self, started: float) -> None:
        self._sides = {name: _Side(started) for name in self.SIDES}

    def add(self, side: str, samples: Samples, arrived: float) -> None:
        if len(samples):
            self._sides[side].waiting.append(_Piece(arrived, samples))

    def change(self, side: str, now: float) -> None:
        """End just this source. Its successor must not pull old audio earlier."""
        source = self._sides[side]
        source.place(now, everything=True)
        source.correction_credit = 0
        source.new_device = True

    def take(self, now: float) -> bytes:
        """The stereo audio that is settled by now."""
        return self.read(now, everything=False)

    def finish(self, now: float) -> bytes:
        """All that is left, up to now. The timeline must not be used afterwards."""
        return self.read(now, everything=True)

    def read(self, now: float, everything: bool, limit: int | None = None) -> bytes:
        sides = [self._sides[name] for name in self.SIDES]
        for side in sides:
            side.place(now, everything)
        if everything:  # pad the shorter side, so that nothing is cut off
            longest = max(side.placed for side in sides)
            for side in sides:
                side._add(np.zeros(longest - side.placed, dtype=np.int16))
        count = min(side.ready_count for side in sides)
        if limit is not None:
            count = min(count, limit)
        return np.column_stack([side.take(count) for side in sides]).astype("<i2").tobytes()
