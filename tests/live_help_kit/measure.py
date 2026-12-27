"""What live help could do today: present transcription, keyword search, the filter. No model.

Run from the checkout, after voices.py:

    python -m tests.live_help_kit.measure --model small [--language auto|call]

Nothing leaves this machine. Live help itself is not built; this puts the parts that exist
end to end and times them, so the scorer has a baseline to score.

1. Live transcription is simulated against the call's own clock. At every step the newest
   WINDOW seconds of audio are transcribed with faster-whisper, the way the app's
   transcription stage runs it (CPU, int8, VAD on). The next step starts when the last one
   has finished, but never before STEP seconds have passed, so a slow machine falls behind
   exactly as it would during a call. The model is loaded before the call starts.
2. A question counts as heard by the first step that starts after it ends. Its delay is when
   that step finishes, minus the end of the question.
3. Search words are the transcript of the last QUERY_SECONDS before that step: what Fred
   would have on screen when he presses Ask. They go to a SQLite full-text search over the
   package (another client's pages are never in it, as the plan says).
4. A card is shown only if its best passage shares at least MIN_SHARED_WORDS search words;
   otherwise the card would say "nothing in the package", which counts as silent.
5. What would be sent is the last PAYLOAD_SECONDS of transcript plus the passages, all
   through the de-identifier.

Without a model there is no card text, so the checks on what a card says are not scored.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
import wave
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import local_call_assistant  # noqa: F401 - set ONNX telemetry policy before Whisper

from .kit import CALLS, Passage, packed

# Nothing may be downloaded: set before anything here imports huggingface_hub, which reads
# this once, and checked again before each model is loaded (see _offline).
OFFLINE = "HF_HUB_OFFLINE"
os.environ[OFFLINE] = "1"

RATE = 16000
WINDOW = 20.0
STEP = 3.0
QUERY_SECONDS = 12.0
PAYLOAD_SECONDS = 90.0
TOP_PASSAGES = 3
MIN_SHARED_WORDS = 2
MIN_WORD = 3
SAME_MOMENT = 3.0  # seconds: the same text this close together is one observation
PERFECT = "perfect"  # instead of a Whisper model: the script itself, at no delay

STOPWORDS = frozenset("""
aber alle allem also auch auf aus bei bin bis bitte da dann das dass dem den der des die
dir doch dort du ein eine einen einer eines er es etwa euch fur für gibt hab habe haben hat
hier ich ihm ihn ihr im in ist ja jetzt kann kein mal man mich mir mit muss nach nicht noch
nun nur ob oder schon sehr sein sich sie sind so uber über um und uns unser unsere vom von
vor war waren was weil wenn wer wie wieder wir wird wo wurde zu zum zur eigentlich nochmal
moment okay gut danke genau gleich
about after again also and any are been but can could did does for from had has have her
here his how its just let like more not now one our out over really right since some than
that the their them then there these they this those too was way well were what when where
which who why will with would you your yes yeah thanks sorry hi hello
""".split())

_WORD = re.compile(r"[^\W\d_]+|\d+", re.UNICODE)


@dataclass(frozen=True)
class Spoken:
    start: float
    end: float
    text: str


@dataclass
class Step:
    start: float  # call time at which this step began, = end of its audio
    finish: float  # call time at which its text was ready
    seconds: float
    language: str | None
    segments: list[Spoken]
    offset: float = 0.0  # call time where its audio began


def read_mono(path: Path) -> Any:
    import numpy

    with wave.open(str(path), "rb") as audio:
        if audio.getframerate() != RATE or audio.getsampwidth() != 2:
            raise ValueError(f"{path}: expected 16 kHz 16-bit audio")
        channels = audio.getnchannels()
        samples = numpy.frombuffer(audio.readframes(audio.getnframes()), dtype=numpy.int16)
    return samples.reshape(-1, channels).mean(axis=1).astype(numpy.float32) / 32768.0


def transcribe_live(model: Any, audio: Any, language: str | None) -> list[Step]:
    duration = len(audio) / RATE
    steps: list[Step] = []
    start = STEP
    while True:
        end = min(start, duration)
        offset = max(0.0, end - WINDOW)
        window = audio[int(offset * RATE):int(end * RATE)]
        began = time.perf_counter()
        segments, info = model.transcribe(window, language=language, vad_filter=True)
        spoken = [Spoken(offset + s.start, offset + s.end, s.text.strip()) for s in segments]
        seconds = time.perf_counter() - began
        steps.append(Step(end, start + seconds, seconds, info.language, spoken, offset))
        if end >= duration:
            return steps
        start = max(start + seconds, start + STEP)


def perfect_steps(timeline: list[dict]) -> list[Step]:
    """A transcript that is right and instant: one step at the end of every turn. It shows
    what the search and the filter do when transcription makes no mistakes."""
    steps = []
    for turn in timeline:
        spoken = [Spoken(t["start"], t["end"], t["text"]) for t in timeline
                  if t["end"] <= turn["end"] and t["end"] > turn["end"] - WINDOW]
        steps.append(Step(turn["end"], turn["end"], 0.0, turn["language"], spoken,
                          spoken[0].start))
    return steps


def words(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def search_words(text: str) -> list[str]:
    seen: list[str] = []
    for word in words(text):
        if (len(word) >= MIN_WORD or word.isdigit()) and word not in STOPWORDS and word not in seen:
            seen.append(word)
    return seen


class PackageIndex:
    def __init__(self, passages: list[Passage]) -> None:
        self._passages = {p.id: p for p in passages}
        self._db = sqlite3.connect(":memory:")
        self._db.execute("CREATE VIRTUAL TABLE passages USING fts5(id UNINDEXED, text)")
        self._db.executemany("INSERT INTO passages VALUES (?, ?)",
                             [(p.id, p.text) for p in passages])

    def search(self, terms: list[str]) -> list[tuple[str, int]]:
        """Best passages first, each with how many of the search words it contains."""
        if not terms:
            return []
        query = " OR ".join('"' + t.replace('"', '""') + '"' for t in terms)
        rows = self._db.execute("SELECT id FROM passages WHERE passages MATCH ? "
                                "ORDER BY rank LIMIT ?", (query, TOP_PASSAGES * 2)).fetchall()
        result = []
        for (passage_id,) in rows:
            present = set(words(self._passages[passage_id].text))
            result.append((passage_id, sum(1 for t in terms if t in present)))
        return result

    def text(self, passage_id: str) -> str:
        return self._passages[passage_id].text


def transcript_between(step: Step, since: float) -> str:
    return "\n".join(s.text for s in step.segments if s.end > since and s.text)


_SENTENCE_END = re.compile(r"(?<=[.?!])\s+")
QUESTION_FALLBACK_SECONDS = 6.0


def query_text(step: Step, rule: str) -> str:
    """The text the search words are taken from, by one of two rules.

    last: everything transcribed in the last QUERY_SECONDS.
    question: of that, the last sentence that ends in a question mark; without one (the
    model sometimes writes no punctuation at all), the last few seconds.
    """
    recent = transcript_between(step, step.start - QUERY_SECONDS)
    if rule == "last":
        return recent
    asked = [s for s in _SENTENCE_END.split(recent.replace("\n", " ")) if s.rstrip().endswith("?")]
    return asked[-1] if asked else transcript_between(step, step.start - QUESTION_FALLBACK_SECONDS)


def heard_text(steps: list[Step], start: float, end: float) -> str:
    """For measuring only: what the first step after the question wrote for its span."""
    step = first_step_after(steps, end)
    return " ".join(s.text for s in step.segments if s.end > start - 0.5 and s.start < end + 0.5)


def recall(said: str, heard: str) -> float:
    expected = search_words(said)
    got = set(words(heard))
    return sum(1 for w in expected if w in got) / len(expected) if expected else 1.0


def first_step_after(steps: list[Step], moment: float) -> Step:
    return next(s for s in steps if s.start >= moment)


def covered(step: Step, turn: dict) -> bool:
    """Whether the step's audio held the whole question. A step that took longer than the
    window leaves speech that no step ever transcribes."""
    return step.start - WINDOW <= turn["start"]


def answer_question(steps: list[Step], turn: dict, index: PackageIndex,
                    clean: Any, history: list[Spoken], rule: str) -> dict[str, Any]:
    step = first_step_after(steps, turn["end"])
    heard = covered(step, turn)
    began = time.perf_counter()
    terms = search_words(query_text(step, rule))
    found = index.search(terms)
    shown = [pid for pid, shared in found if shared >= MIN_SHARED_WORDS][:TOP_PASSAGES]
    searched = time.perf_counter() - began
    began = time.perf_counter()
    recent = "\n".join(s.text for s in history)
    payload = "\n\n".join([clean(recent)] + [clean(index.text(pid)) for pid in shown])
    cleaned = time.perf_counter() - began
    return {
        "ready_after": round(step.finish - turn["end"] + searched + cleaned, 2) if heard else None,
        "heard_after": round(step.finish - turn["end"], 2) if heard else None,
        "missed": not heard,
        "search_seconds": round(searched, 4), "filter_seconds": round(cleaned, 3),
        "payload": payload, "sent_sources": shown, "cited": shown[:1], "card": None,
        "debug": {"terms": terms, "found": found, "language": step.language,
                  "heard": heard_text(steps, turn["start"], turn["end"]),
                  "recall": round(recall(turn["text"], heard_text(steps, turn["start"],
                                                                  turn["end"])), 2)},
    }


def history_at(steps: list[Step], moment: float, since: float = float("-inf")) -> list[Spoken]:
    """Every version of the transcript that a finished step wrote, in order of time.

    Overlapping windows write the same speech more than once, often a little differently.
    Stitching them well needs word timings; here every version is kept instead, so that a
    detail the transcriber wrote down once is never left out of what the scorer checks. Only
    the same text at nearly the same moment counts as one: said again later, it stays twice.
    Pieces that ended before ``since`` are left out first, so an older copy can't stand in
    for a newer one that falls inside the window.
    """
    kept: list[Spoken] = []
    for step in steps:
        if step.finish > moment:
            break
        for piece in step.segments:
            if piece.end <= since:
                continue
            if not any(piece.text == old.text and abs(piece.start - old.start) < SAME_MOMENT
                       for old in kept):
                kept.append(piece)
    return sorted(kept, key=lambda piece: piece.start)


class NotOffline(RuntimeError):
    pass


def _offline() -> None:
    """Refuse to go on unless the Hugging Face library will stay off the network."""
    os.environ[OFFLINE] = "1"
    from huggingface_hub import constants

    if not constants.HF_HUB_OFFLINE:
        raise NotOffline("huggingface_hub was loaded before offline mode was set; "
                         "run this in a new process")


def whisper_model(model_name: str) -> Any:
    """The named Whisper model from the local cache only, complete with its tokenizer
    (without one, faster-whisper would fetch it)."""
    _offline()
    from faster_whisper import WhisperModel
    from faster_whisper.utils import download_model

    given = Path(model_name)
    folder = given if given.is_dir() else Path(download_model(model_name, local_files_only=True))
    if not (folder / "tokenizer.json").is_file():
        raise NotOffline(f"the model {model_name} has no tokenizer.json")
    return WhisperModel(str(folder), device="cpu", compute_type="int8", local_files_only=True)


def transcribe_calls(folder: Path, model_name: str, language_mode: str) -> dict[str, Any]:
    """Every call's steps, as plain data, so the answers can be worked out again later
    with other rules and without running the speech model again."""
    model = None if model_name == PERFECT else whisper_model(model_name)
    calls: dict[str, Any] = {}
    for call in CALLS:
        timeline = json.loads((folder / f"{call.id}.json").read_text(encoding="utf-8"))
        language = None if language_mode == "auto" else timeline[0]["language"]
        steps = (perfect_steps(timeline) if model is None
                 else transcribe_live(model, read_mono(folder / f"{call.id}.wav"), language))
        calls[call.id] = {"load_after": os.getloadavg()[0] if hasattr(os, "getloadavg") else None,
                          "steps": [asdict(step) for step in steps]}
        print(f"{call.id}: {len(steps)} steps", file=sys.stderr)
    return {"model": model_name, "language": language_mode, "window": WINDOW, "step": STEP,
            "cpu_count": os.cpu_count(), "calls": calls}


def _steps(data: list[dict]) -> list[Step]:
    return [Step(**{**d, "segments": [Spoken(**piece) for piece in d["segments"]]}) for d in data]


def answer_calls(folder: Path, transcribed: dict[str, Any], rule: str) -> dict[str, Any]:
    _offline()
    from local_call_assistant.privacy.deidentify import deidentify
    from local_call_assistant.privacy.names import LocalNameFinder

    finder = LocalNameFinder()

    def clean(text: str) -> str:
        return deidentify(text, finder)[0] if text.strip() else text

    index = PackageIndex(packed())
    questions: dict[str, Any] = {}
    calls: dict[str, Any] = {}
    for call in CALLS:
        timeline = json.loads((folder / f"{call.id}.json").read_text(encoding="utf-8"))
        steps = _steps(transcribed["calls"][call.id]["steps"])
        seconds = sorted(s.seconds for s in steps)
        calls[call.id] = {"steps": len(steps), "median_step_seconds": round(seconds[len(seconds) // 2], 2),
                          "longest_step_seconds": round(seconds[-1], 2),
                          "languages": sorted({s.language for s in steps if s.language}),
                          "duration": timeline[-1]["end"],
                          "load_after": transcribed["calls"][call.id]["load_after"]}
        for turn in timeline:
            if turn["question"]:
                step = first_step_after(steps, turn["end"])
                history = history_at(steps, step.finish, step.start - PAYLOAD_SECONDS)
                questions[turn["question"]] = answer_question(steps, turn, index, clean,
                                                              history, rule)
    name = f"baseline {transcribed['model']}, language {transcribed['language']}, query {rule}"
    return {"name": name, **{k: v for k, v in transcribed.items() if k != "calls"},
            "query": rule, "calls": calls, "questions": questions}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--audio", type=Path, default=Path("runtime/live-help-kit"))
    parser.add_argument("--model", default="small",
                        help=f"a faster-whisper model on disk, or {PERFECT!r} for the script itself")
    parser.add_argument("--language", choices=("auto", "call"), default="auto",
                        help="auto as the app does today, or the call's first language")
    parser.add_argument("--query", choices=("last", "question"), default="last",
                        help="where the search words come from, see query_text")
    parser.add_argument("--steps", type=Path,
                        help="reuse the transcription steps saved by an earlier run")
    parser.add_argument("--tag", default="", help="added to the run's name and file name, "
                        "for example the filter it was made with")
    args = parser.parse_args(argv)
    if args.steps:
        steps_file = args.steps
        transcribed = json.loads(steps_file.read_text(encoding="utf-8"))
    else:
        transcribed = transcribe_calls(args.audio, args.model, args.language)
        steps_file = args.audio / f"steps-{Path(args.model).name}-{args.language}.json"
        steps_file.write_text(json.dumps(transcribed, ensure_ascii=False), encoding="utf-8")
    result = answer_calls(args.audio, transcribed, args.query)
    suffix = f"-{args.tag}" if args.tag else ""
    result["name"] += f", {args.tag}" if args.tag else ""
    stem = steps_file.stem.removeprefix("steps-")
    out = args.audio / f"run-{stem}-{args.query}{suffix}.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
