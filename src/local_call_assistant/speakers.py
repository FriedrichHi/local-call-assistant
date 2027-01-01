"""Local speaker turns for 16 kHz mono audio, using the 30.4 s Nemotron profile."""

# Modified Python port of sherpa-onnx/csrc/nemotron-diarization{,-model}.cc
# Copyright (c) 2026 Xiaomi Corporation
# Copyright (c) 2026 Pingfeng Luo
# SPDX-License-Identifier: Apache-2.0
# See docs/third-party.md and licenses/sherpa-onnx-LICENSE.txt.

from __future__ import annotations

from collections.abc import Iterable, Iterator
from math import isclose
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import numpy as np

if TYPE_CHECKING:
    import onnxruntime

    from local_call_assistant.transcription import Segment

_HOP, _FFT, _WIN = 160, 512, 400
_SPEAKERS, _HIDDEN, _FACTOR = 8, 512, 8
_CHUNK, _LOOKAHEAD, _CACHE, _FIFO, _UPDATE = 340, 40, 264, 40, 300
_FRAMES = (_CHUNK + _LOOKAHEAD) * _FACTOR
_SAMPLES = (_FRAMES - 1) * _HOP + _WIN // 2
_PROFILE = dict(
    model_type="nemotron_3_diarization", version=1, sample_rate=16000,
    n_fft=_FFT, win_length=_WIN, hop_length=_HOP, num_mel_bins=128,
    num_speakers=_SPEAKERS, hidden_size=_HIDDEN, subsampling_factor=_FACTOR,
    chunk_length=_CHUNK, chunk_right_context=_LOOKAHEAD, fifo_length=_FIFO,
    speaker_cache_length=_CACHE, speaker_cache_update_period=_UPDATE,
    preemphasis=0.97, activity_threshold=0.5,
)


class Turn(NamedTuple):
    start: float
    end: float
    speaker: int


def _session(path: str | Path, threads: int) -> onnxruntime.InferenceSession:
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
    metadata = session.get_modelmeta().custom_metadata_map
    for key, value in _PROFILE.items():
        if metadata.get(key) != str(value):
            raise ValueError(f"Unsupported Nemotron model. Expected {key} = {value}")
    return session


def _window(x: np.ndarray, offset: int, frames: int) -> np.ndarray:
    start = offset - _FFT // 2
    window = np.zeros((frames - 1) * _HOP + _FFT, np.float32)
    left = max(0, start)
    right = min(len(x), offset + _SAMPLES, start + len(window))
    data = window[left - start : right - start]
    data[:] = x[left:right]
    # Pre-emphasis is continuous across packets, but never extends into padding.
    first = max(1, left)
    data[first - left :] -= np.float32(0.97) * x[first - 1 : right - 1]
    return window[None]


def _select(probs: np.ndarray) -> np.ndarray:
    """Rank frames per speaker, then globally. Index len(probs) denotes silence."""
    budget = _CACHE // _SPEAKERS - 1
    boost = np.log(np.float32(2))
    other = np.log(np.maximum(0.25, 1 - probs))
    joint = other.cumsum(axis=1)[:, -1:]
    scores = (np.log(np.maximum(probs, 0.5)) - other + joint + boost).T
    scores[probs.T <= 0.5] = -np.inf
    for row in scores:
        if np.count_nonzero(row > 0) >= budget // 2:
            row[row <= 0] = -np.inf
        row[_CACHE:] += 0.05
        order = np.argsort(-row, kind="stable")
        row[order[: budget * 3 // 4]] += 2 * boost
        row[order[: budget * 3 // 2]] += boost

    # One mandatory silence anchor per speaker. Pad unused slots with more silence.
    flat = np.pad(scores, ((0, 0), (0, 1)), constant_values=np.inf).ravel()
    top = np.argsort(-flat, kind="stable")[:_CACHE]
    keep = np.sort(top[flat[top] > -np.inf])
    indices = np.full(_CACHE, len(probs))
    indices[: len(keep)] = keep % (len(probs) + 1)
    return indices


def _update(saved: np.ndarray, logits: np.ndarray, embeds: np.ndarray,
            silence: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    # First update promotes 300 frames. Later updates also promote the old FIFO.
    end = (len(saved) + _FIFO if len(saved) else 0) + _CHUNK
    stop = end - _FIFO
    new = logits[len(saved) * _FACTOR : stop * _FACTOR]
    exp = np.exp(-np.abs(new))
    probs = np.where(new >= 0, 1, exp) / (1 + exp)
    probs = probs.reshape(-1, _FACTOR, _SPEAKERS).mean(axis=1)
    candidates = np.vstack((saved, probs))
    selected = _select(candidates)
    context = np.vstack((np.vstack((embeds[:stop], silence))[selected], embeds[stop:end]))
    return np.pad(candidates, ((0, 1), (0, 0)))[selected], context


def _activity(x: np.ndarray, session: onnxruntime.InferenceSession) -> Iterator[np.ndarray]:
    saved = np.empty((0, _SPEAKERS), np.float32)
    context = np.empty((0, _HIDDEN), np.float32)
    for offset in range(0, len(x) - _HOP + 1, _CHUNK * _FACTOR * _HOP):
        valid = min(_FRAMES, (len(x) - offset) // _HOP)
        frames = min(_FRAMES, valid + 1)  # masked last frame
        commit = min(_CHUNK * _FACTOR, valid)
        logits, embeds, silence = session.run(["logits", "embeds", "silence"], {
            "frontend/preemphasized": _window(x, offset, frames),
            "chunk_mel_length": np.array(valid, np.int64),
            "context_embeds": context[None],
            "context_length": np.array(len(context), np.int64),
        })
        rows = len(context) + (frames + _FACTOR - 1) // _FACTOR
        shapes = ((1, rows * _FACTOR, _SPEAKERS), (1, rows, _HIDDEN), (_HIDDEN,))
        for data, shape in zip((logits, embeds, silence), shapes):
            if data.shape != shape or data.dtype != np.float32 or not np.isfinite(data).all():
                raise ValueError("Invalid Nemotron model output")
        first = len(context) * _FACTOR
        yield logits[0, first : first + commit] > 0
        if valid > commit:
            saved, context = _update(saved, logits[0], embeds[0], silence)


def speaker_turns(samples: np.ndarray, model_path: str | Path, threads: int) -> list[Turn]:
    """Return overlapping turns in seconds. Ignore incomplete final 10 ms frames."""
    if samples.ndim != 1 or samples.dtype != np.float32 or threads < 1:
        raise ValueError("Expected mono float32 samples and a positive thread count")
    for start in range(0, len(samples), _SAMPLES):
        if not np.isfinite(samples[start : start + _SAMPLES]).all():
            raise ValueError("Expected finite audio samples")
    if len(samples) < _HOP:
        return []

    turns: list[Turn] = []
    previous = np.zeros((1, _SPEAKERS), bool)
    starts: dict[int, int] = {}
    ids: dict[int, int] = {}
    frame = 0
    for active in _activity(samples, _session(model_path, threads)):
        changes = np.diff(np.vstack((previous, active)), axis=0)
        for i, slot in zip(*changes.nonzero()):
            if active[i, slot]:
                starts[slot] = frame + int(i)
                ids.setdefault(slot, len(ids))
            else:
                turns.append(Turn(starts.pop(slot) / 100, (frame + int(i)) / 100, ids[slot]))
        previous = active[-1:]
        frame += len(active)
    turns.extend(Turn(start / 100, frame / 100, ids[slot]) for slot, start in starts.items())
    return sorted(turns)


def label_lines(segments: Iterable[Segment], turns: Iterable[Turn]) -> list[int | None]:
    """Choose by total overlap in seconds, breaking ties by earliest turn."""
    ordered = sorted(turns, key=lambda turn: turn.start)
    lines = list(segments)
    labels: list[int | None] = [None] * len(lines)
    first = 0
    for i, line in sorted(enumerate(lines), key=lambda pair: pair[1].start):
        while first < len(ordered) and ordered[first].end <= line.start:
            first += 1
        totals: dict[int, float] = {}
        for j in range(first, len(ordered)):
            start, end, speaker = ordered[j]
            if start >= line.end:
                break
            overlap = min(end, line.end) - max(start, line.start)
            if overlap > 0:
                totals[speaker] = totals.get(speaker, 0.0) + overlap
        if totals:
            best = max(totals.values())
            labels[i] = next(k for k, v in totals.items() if isclose(v, best, abs_tol=1e-12))
    return labels


def _pieces(line: Segment, labels: list[int | None]) -> Iterator[Segment]:
    from local_call_assistant.transcription import Segment

    words = line.words
    if not words or "".join(w.text for w in words) != line.text:
        yield line
        return
    first, start, offset = 0, line.start, 0
    previous = None
    for i, current in enumerate(labels):
        if current is None:
            continue
        if previous is not None and current != previous and first + 2 <= i <= len(words) - 2:
            boundary = (words[i - 1].end + words[i].start) / 2
            piece = "".join(w.text for w in words[first:i])
            if (boundary - start >= 0.6 - 1e-9 and line.end - boundary >= 0.6 - 1e-9
                    and len(piece.split()) >= 2 and len(line.text[offset + len(piece):].split()) >= 2):
                yield Segment(start, boundary, piece, line.side, continued=first > 0)
                offset += len(piece)
                first, start = i, boundary
        previous = current
    yield Segment(start, line.end, line.text[offset:], line.side, continued=first > 0)


def split_lines(lines: list[Segment], turns: list[Turn], *, them_only: bool = False) -> list[Segment]:
    """Use word overlap for cuts, then total overlap for each resulting label."""
    from dataclasses import replace

    labels = label_lines((word for line in lines for word in line.words), turns)
    pieces = []
    offset = 0
    for line in lines:
        end = offset + len(line.words)
        if them_only and line.side != "Them":
            pieces.append(line)
        else:
            pieces.extend(_pieces(line, labels[offset:end]))
        offset = end
    return [line if them_only and line.side != "Them" else replace(line, speaker=label)
            for line, label in zip(pieces, label_lines(pieces, turns))]
