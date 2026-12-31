"""Optional local transcription with faster-whisper.

faster-whisper is an optional dependency (``pip install .[transcription]``);
recording, ingest and replay never import it. With ``device = "auto"`` the
backend tries CUDA and falls back to the CPU configuration if CUDA cannot be
used (no GPU, or the CUDA runtime libraries are missing).

On Windows, NVIDIA's runtime libraries can come from pip (``.[gpu]``). They
install into site-packages/nvidia/cublas/bin, which Windows does not search,
and CTranslate2 loads them by name, so that folder is appended to this
process's PATH for the duration of each GPU attempt and removed again
afterwards. Nothing outside the attempt sees it.
"""

from __future__ import annotations

import importlib.metadata
import json
import math
import os
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, BinaryIO, Protocol

from local_call_assistant import speaker_model
from local_call_assistant.config import TranscriptionConfig
from local_call_assistant.processing import StageContext, StageSkipped
from local_call_assistant.storage.atomic import atomic_write_text

TRANSCRIPTS_DIR = "transcripts"
CUBLAS_DISTRIBUTION = "nvidia-cublas-cu12"
CUBLAS_DLL = "nvidia/cublas/bin/cublas64_12.dll"


@dataclass(frozen=True)
class Segment:
    start: float
    end: float
    text: str
    side: str | None = None
    speaker: int | None = None
    words: tuple[Segment, ...] = field(default=(), repr=False, compare=False)
    continued: bool = False  # join before filtering the original line for a summary

    def __post_init__(self) -> None:
        if self.speaker is not None and (type(self.speaker) is not int or not 0 <= self.speaker < 8):
            raise ValueError("unknown speaker in transcript")
        if self.side not in (None, "You", "Them"):
            raise ValueError("unknown side in transcript")

    @property
    def display(self) -> str:
        if self.speaker is not None:
            return f"Speaker {self.speaker + 1}: {self.text.strip()}"
        return (f"{self.side}: " if self.side else "") + self.text.strip()


@dataclass(frozen=True)
class Transcript:
    language: str | None
    duration: float | None
    segments: list[Segment]
    model: str
    device: str
    compute_type: str
    used_terms: bool = False

    @property
    def text(self) -> str:
        return "\n".join(segment.display for segment in self.segments)


class TranscriptionBackend(Protocol):
    def transcribe(self, audio_path: Path) -> Transcript: ...


def for_recording(config: TranscriptionConfig, context: StageContext | None) -> TranscriptionConfig:
    job = context.manifest if context else None
    if job and job.source_kind == "session" and job.channels == 2:
        return config
    return replace(config, mark_speakers=False)


MAX_ECHO_DELAY = 0.35
MIN_ECHO_OVERLAP = 0.7


def merge_sides(mic: list[Segment], computer: list[Segment]) -> list[Segment]:
    # Only match complete lines, at most once, in playback-to-mic order.
    previous: dict[tuple[str, ...], Segment] = {}
    merged = []
    for line in sorted(computer + mic, key=lambda s: s.start):
        words = tuple(line.text.lower().strip().rstrip(".!?").split())
        if line.side == "Them":
            previous[words] = line
        elif len(words) >= 2 and (source := previous.get(words)):
            overlap = min(source.end, line.end) - line.start
            longer = max(source.end - source.start, line.end - line.start)
            if (line.start - source.start <= MAX_ECHO_DELAY and longer > 0
                    and overlap >= MIN_ECHO_OVERLAP * longer):
                del previous[words]
                continue
        merged.append(line)
    return merged


class FasterWhisperBackend:
    def __init__(self, config: TranscriptionConfig) -> None:
        self.config = config

    def transcribe(self, audio_path: Path | BinaryIO) -> Transcript:
        if self.config.device != "auto":
            return self._run(audio_path, self.config.device, self.config.compute_type)
        try:
            return self._run(audio_path, "cuda", self.config.compute_type)
        except (RuntimeError, OSError, ValueError):
            # CUDA unavailable or its libraries missing: use the CPU profile,
            # from the start of the audio if it is a file object.
            if not isinstance(audio_path, Path):
                audio_path.seek(0)
            return self._run(audio_path, "cpu", self.config.cpu_compute_type)

    def _run(self, audio: Path | BinaryIO, device: str, compute_type: str) -> Transcript:
        from faster_whisper import WhisperModel  # optional dependency

        libraries = nullcontext() if device == "cpu" else nvidia_libraries_on_path()
        with libraries:  # covers model creation and decoding, where CUDA loads cuBLAS
            model = WhisperModel(self.config.model, device=device, compute_type=compute_type)
            source = str(audio) if isinstance(audio, Path) else audio
            if self.config.mark_speakers:
                return self._sides(model, source, device, compute_type)
            collected, info = self._decode(model, source)
        return Transcript(language=info.language, duration=info.duration, segments=collected,
                          model=self.config.model, device=device, compute_type=compute_type,
                          used_terms=bool(self.config.terms))

    def _decode(self, model: Any, source: Any, side: str | None = None) -> tuple[list[Segment], Any]:
        options: dict[str, Any] = {}
        if self.config.terms:
            # 1.2.1 budgets hints and previous text separately. Together they
            # can fill the whole prompt before the next words can be decoded.
            options.update(hotwords=", ".join(self.config.terms), condition_on_previous_text=False)

        def decode() -> tuple[list[Segment], Any]:
            segments, info = model.transcribe(source, language=self.config.language, vad_filter=True,
                                              **options)
            lines = []
            for s in segments:
                words = tuple(Segment(w.start, w.end, w.word) for w in (getattr(s, "words", None) or ()))
                lines.append(Segment(s.start, s.end, s.text, side, words=words))
            return lines, info

        if self.config.speakers and side != "You":
            options["word_timestamps"] = True
            try:
                return decode()
            except Exception:  # alignment is optional, retry the ordinary transcription
                del options["word_timestamps"]
                if hasattr(source, "seek"):
                    source.seek(0)
        return decode()

    def _sides(self, model: Any, source: str | BinaryIO, device: str, compute_type: str) -> Transcript:
        from faster_whisper.audio import decode_audio

        rate = 16000
        left, right = decode_audio(source, sampling_rate=rate, split_stereo=True)
        languages = set()
        used_terms = False

        def read(samples: Any, side: str) -> list[Segment]:
            nonlocal used_terms
            if not samples.any():  # a missing channel is padded with zeros
                return []
            used_terms = bool(self.config.terms)
            lines, info = self._decode(model, samples, side)
            if lines:
                languages.add(info.language)
            return lines

        lines = merge_sides(read(left, "You"), read(right, "Them"))
        language = languages.pop() if len(languages) == 1 else self.config.language
        return Transcript(language, len(left) / rate, lines, self.config.model, device,
                          compute_type, used_terms)


def cublas_dir() -> str | None:
    """The folder holding cublas64_12.dll, taken from the installed package's record.

    Only the nvidia-cublas-cu12 distribution's own listed DLL counts, so no
    other folder that merely looks like an NVIDIA package can be added.
    """
    try:
        distribution = importlib.metadata.distribution(CUBLAS_DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        return None
    for listed in distribution.files or []:
        if listed.as_posix() == CUBLAS_DLL:
            dll = Path(distribution.locate_file(listed)).resolve()
            return str(dll.parent) if dll.is_file() else None
    return None


@contextmanager
def nvidia_libraries_on_path() -> Iterator[None]:
    """Make cuBLAS findable for the duration of one GPU attempt, then restore PATH.

    Windows only. Appended, not prepended, so an existing CUDA installation
    keeps priority; restored afterwards, so later subprocesses (the Claude
    CLI, ssh) never see the extra folder.
    """
    directory = cublas_dir() if _is_windows() else None
    original = os.environ.get("PATH")
    if directory is None or directory in (original or "").split(os.pathsep):
        yield
        return
    os.environ["PATH"] = os.pathsep.join(filter(None, [original, directory]))
    try:
        yield
    finally:
        if original is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = original


def _is_windows() -> bool:
    return os.name == "nt"


def transcription_handler(config: TranscriptionConfig,
                          backend: TranscriptionBackend | None = None):
    def handle(context: StageContext) -> dict[str, Any]:
        if not config.enabled:
            raise StageSkipped("transcription is disabled in the configuration")
        effective = for_recording(config, context)
        chosen = backend or FasterWhisperBackend(effective)
        result = chosen.transcribe(context.audio_path)
        return finish_transcript(context, effective, result, "local")
    return handle


def finish_transcript(context: StageContext, config: TranscriptionConfig, result: Transcript,
                      where: str) -> dict[str, Any]:
    root, job_id = context.spool.root, context.manifest.job_id
    if not config.speakers:
        return write_transcript(root, job_id, result, where)
    model = speaker_model.path(root)
    try:
        if not speaker_model.valid(model):
            problem = "No speaker labels. The speaker model is missing or damaged."
        else:
            from faster_whisper.audio import decode_audio
            from local_call_assistant.speakers import speaker_turns, split_lines

            context.require_consent()
            sides = config.mark_speakers
            audio = decode_audio(str(context.audio_path), sampling_rate=16000, split_stereo=sides)
            context.require_consent()  # decoding a long file can take a while
            turns = speaker_turns(audio[1] if sides else audio, model, threads=2)
            if len({t.speaker for t in turns}) < 2:
                return write_transcript(root, job_id, result, where)
            lines = split_lines(result.segments, turns, them_only=sides)
            return write_transcript(root, job_id, replace(result, segments=lines), where, turns)
    except Exception:  # No model, audio or library detail belongs in a job or log.
        problem = "The speaker check failed. The transcript was kept without speaker labels."
    outputs = write_transcript(root, job_id, result, where)
    outputs["speaker_notice"] = problem
    return outputs


def transcript_to_dict(transcript: Transcript) -> dict[str, Any]:
    return {
        **({"used_terms": True} if transcript.used_terms else {}),
        "language": transcript.language, "duration": transcript.duration,
        "model": transcript.model, "device": transcript.device,
        "compute_type": transcript.compute_type,
        "segments": [{"start": s.start, "end": s.end, "text": s.text,
                      **({"speaker": s.speaker} if s.speaker is not None else {}),
                      **({"continued": True} if s.continued else {}),
                      **({"side": s.side} if s.side else {})} for s in transcript.segments],
    }


def transcript_from_dict(data: Any) -> Transcript:
    """Strictly rebuild a transcript received from elsewhere; ValueError if malformed."""
    if not isinstance(data, dict):
        raise ValueError("transcript is not an object")
    if "speaker" in data or "turns" in data:
        raise ValueError("unexpected speaker data")
    language, duration = data.get("language"), data.get("duration")
    if language is not None and not isinstance(language, str):
        raise ValueError("transcript language is not text")
    if duration is not None:
        _time(duration)
    texts = [data.get(key) for key in ("model", "device", "compute_type")]
    if not all(isinstance(text, str) for text in texts):
        raise ValueError("transcript model, device or compute type is not text")
    raw_segments = data.get("segments")
    if not isinstance(raw_segments, list):
        raise ValueError("transcript segments are not a list")
    segments = []
    for raw in raw_segments:
        if not isinstance(raw, dict) or "speaker" in raw or not isinstance(raw.get("text"), str):
            raise ValueError("transcript segment is malformed")
        start, end = _time(raw.get("start")), _time(raw.get("end"))
        if end < start:
            raise ValueError("transcript segment ends before it starts")
        segments.append(Segment(start, end, raw["text"], raw.get("side")))
    return Transcript(language=language, duration=None if duration is None else float(duration),
                      segments=segments, model=texts[0], device=texts[1], compute_type=texts[2])


def _time(value: Any) -> float:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value < 0):
        raise ValueError("transcript time is not a non-negative number")
    return float(value)


def write_transcript(root: Path, job_id: str, transcript: Transcript,
                     where: str, turns: list[tuple[float, float, int]] | None = None) -> dict[str, Any]:
    directory = root / TRANSCRIPTS_DIR
    directory.mkdir(parents=True, exist_ok=True)
    json_name, text_name = f"{TRANSCRIPTS_DIR}/{job_id}.json", f"{TRANSCRIPTS_DIR}/{job_id}.txt"
    document = {"job_id": job_id, "where": where, **transcript_to_dict(transcript)}
    if turns:
        document["turns"] = turns
    speaker_names_path(root, job_id).unlink(missing_ok=True)
    atomic_write_text(root / json_name, json.dumps(document, indent=2, ensure_ascii=False) + "\n")
    atomic_write_text(root / text_name, transcript.text + "\n")
    return {"transcript_json": json_name, "transcript_text": text_name,
            "language": transcript.language, "model": transcript.model,
            "device": transcript.device, "where": where, "segments": len(transcript.segments)}


def speaker_names_path(root: Path, job_id: str) -> Path:
    return root / TRANSCRIPTS_DIR / f"{job_id}.speakers.json"


def load_segments(root: Path, outputs: dict[str, Any]) -> list[Segment]:
    return segments_from_document(json.loads((root / outputs["transcript_json"]).read_text(encoding="utf-8")))


def segments_from_document(document: dict[str, Any]) -> list[Segment]:
    return [Segment(s["start"], s["end"], s["text"], s.get("side"), s.get("speaker"),
                    continued=s.get("continued", False))
            for s in document["segments"]]
