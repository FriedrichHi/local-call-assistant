"""Names and playback choices for one recording. Exports keep the numbers."""

from __future__ import annotations

import json
import os
from collections import defaultdict
from pathlib import Path
from typing import Any

from local_call_assistant.models import Manifest, StageStatus
from local_call_assistant.storage.atomic import atomic_write_text, read_shared_text
from local_call_assistant.storage.spool import RecordingSpool
from local_call_assistant.transcription import segments_from_document, speaker_names_path


Interval = tuple[float, float, int]


def _choices(turns: list[Interval], microphone: list[Interval],
             names: dict[str, str]) -> list[dict[str, Any]]:
    # Sweep all boundaries once. Overlap counts towards each person's total,
    # but a sample must play them alone, even on a two-channel recording.
    totals: dict[int, float] = defaultdict(float)
    events = []
    for start, end, speaker in turns + microphone:
        if end > start:
            events.extend(((start, 1, speaker), (end, -1, speaker)))
            if speaker >= 0:
                totals[speaker] += end - start
    active: list[int] = []
    best: dict[int, tuple[float, float]] = {}
    previous = 0.0
    for at, change, speaker in sorted(events):
        if len(active) == 1 and active[0] >= 0:
            a, b = best.get(active[0], (0, 0))
            if at - previous > b - a:
                best[active[0]] = (previous, at)
        if change > 0:
            active.append(speaker)
        else:
            active.remove(speaker)
        previous = at
    return [{"speaker": n, "name": names.get(str(n), ""), "seconds": round(totals[n], 2),
             "sample": best.get(n)} for n in sorted(totals)]


def _names(path: Path) -> dict[str, str]:
    try:
        return json.loads(read_shared_text(path))
    except FileNotFoundError:
        return {}


def _document(path: Path) -> tuple[dict[str, Any], str]:
    with path.open(encoding="utf-8") as file:
        stat = os.fstat(file.fileno())
        return json.load(file), f"{stat.st_ino}-{stat.st_mtime_ns}"


def transcript(root: Path, manifest: Manifest) -> dict[str, Any]:
    outputs = manifest.stage("transcription").outputs
    data, revision = _document(root / outputs["transcript_json"])
    lines = segments_from_document(data)
    result: dict[str, Any] = {"segments": [
        {"start": s.start, "end": s.end, "text": s.display,
         **({"speaker": s.speaker} if s.speaker is not None else {})} for s in lines]}
    if outputs.get("speaker_notice"):
        result["speaker_notice"] = outputs["speaker_notice"]
    if data.get("turns"):
        names = _names(speaker_names_path(root, manifest.job_id))
        mic = [(s.start, s.end, -1) for s in lines if s.side == "You"]
        result.update(voices=_choices(data["turns"], mic, names), transcript_revision=revision)
    return result


def rename(spool: RecordingSpool, job_id: str, revision: str, speaker: int, name: str) -> None:
    if type(speaker) is not int or not 0 <= speaker < 8 or len(name) > 60 or not name.isprintable():
        raise ValueError("Use a single line of up to 60 printable characters.")
    with spool.job(job_id) as owned:
        if not owned or not spool.consent.is_confirmed(job_id):
            raise ValueError("This recording is busy or no longer available.")
        stage = spool.load(job_id).stage("transcription")
        if stage.status is not StageStatus.DONE:
            raise ValueError("There is no finished transcript.")
        data, current = _document(spool.root / stage.outputs["transcript_json"])
        if current != revision or not any(t[2] == speaker for t in data.get("turns", [])):
            raise ValueError("The transcript changed. Open the recording again.")
        path = speaker_names_path(spool.root, job_id)
        names = _names(path)
        if name.strip():
            names[str(speaker)] = name.strip()
        else:
            names.pop(str(speaker), None)
        if names:
            atomic_write_text(path, json.dumps(names))
        else:
            path.unlink(missing_ok=True)
