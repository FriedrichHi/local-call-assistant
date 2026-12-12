"""Turns whatever a sound device delivers into 16-bit mono at the recording's rate."""

from __future__ import annotations

import av
import numpy as np

from local_call_assistant.recording.timeline import RATE


class ToMono:
    """For one device. Keeps the filter's state, so pieces join without clicks."""

    def __init__(self, rate: int, channels: int) -> None:
        self._rate = rate
        self._channels = channels
        self._resampler = None if rate == RATE else av.AudioResampler("s16", "mono", RATE)

    def convert(self, data: bytes) -> np.ndarray:
        samples = np.frombuffer(data, dtype="<i2")
        if self._channels > 1:
            # The mean of all channels cannot clip, whatever their number.
            samples = samples.reshape(-1, self._channels).mean(axis=1).astype(np.int16)
        if self._resampler is None or not len(samples):
            return samples
        frame = av.AudioFrame.from_ndarray(samples.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = self._rate
        parts = [part.to_ndarray().reshape(-1) for part in self._resampler.resample(frame)]
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.int16)
