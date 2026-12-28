"""Shared pieces of the analysis stage, whichever service performs it.

Nothing is sent as it was said: surnames and contact details are taken out first, on
this computer (see privacy/). If that cannot be done reliably, nothing is sent. What
was replaced, and the exact text that was sent, stay here for the user to look at.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from local_call_assistant.privacy.deidentify import NameFinder, Replacements, deidentify
from local_call_assistant.processing import StageContext, StageSkipped
from local_call_assistant.storage.atomic import atomic_write_text
from local_call_assistant.storage.cleanup import NO_SUMMARY_REASON
from local_call_assistant.storage.spool import RecordingSpool
from local_call_assistant.transcription import load_segments

PAYLOAD_VERSION = 2
ANALYSIS_DIR = "analysis"
SYSTEM_PROMPT = (
    "You analyse a call transcript for a draft note. Reply in Markdown with the sections "
    "'Summary', 'Decisions', 'Action items', and 'Open questions'. Use only what the "
    "transcript says; write 'None' for an empty section. People are called by their first "
    "name, or by a placeholder such as [Person 1]; contact details are placeholders such as "
    "[Email 1]. Keep placeholders exactly as they are. Do not take any other action."
)


@dataclass(frozen=True)
class Outgoing:
    """The text as it may leave this computer, and what was taken out of it."""
    text: str
    replacements: Replacements


def sent_path(root: Path, job_id: str) -> Path:
    """Where the exact text that was sent is kept."""
    return root / ANALYSIS_DIR / f"{job_id}.sent.txt"


def local_names() -> NameFinder:
    from local_call_assistant.privacy.names import LocalNameFinder  # large; only when needed

    return LocalNameFinder()


def cleaned_transcript(spool: RecordingSpool, outputs: dict[str, Any],
                       names: Callable[[], NameFinder] = local_names) -> Outgoing:
    lines = [" ".join(s.text.split()) for s in load_segments(spool.root, outputs)]
    if not any(lines):
        raise StageSkipped("no speech was found in this recording")
    return Outgoing(*deidentify("\n".join(lines), names()))


def prepare(context: StageContext, names: Callable[[], NameFinder] = local_names) -> Outgoing:
    """Clean the transcript and keep a copy of what is about to be sent.

    Call it right before sending: it checks once more that this recording may be
    summarised, after the cleaning, which takes a while.
    """
    _require_summary(context)
    outgoing = cleaned_transcript(context.spool, context.manifest.stage("transcription").outputs, names)
    _require_summary(context)
    root, job_id = context.spool.root, context.manifest.job_id
    (root / ANALYSIS_DIR).mkdir(parents=True, exist_ok=True)
    atomic_write_text(sent_path(root, job_id), outgoing.text + "\n")
    atomic_write_text(root / ANALYSIS_DIR / f"{job_id}.replaced.json",
                      json.dumps(outgoing.replacements.originals, indent=2, ensure_ascii=False) + "\n")
    _require_summary(context)
    return outgoing


def _require_summary(context: StageContext) -> None:
    if not context.require_consent().summary:
        raise StageSkipped(NO_SUMMARY_REASON)


def user_message(job_id: str, text: str) -> str:
    return f"Transcript (payload v{PAYLOAD_VERSION}, job {job_id}):\n\n{text}"


def write_analysis(context: StageContext, markdown: str, outgoing: Outgoing, provider: str,
                   model: str | None) -> dict[str, Any]:
    """Store the answer. Contact details are put back, since this file stays here."""
    name = f"{ANALYSIS_DIR}/{context.manifest.job_id}.md"
    (context.spool.root / ANALYSIS_DIR).mkdir(parents=True, exist_ok=True)
    atomic_write_text(context.spool.root / name,
                      outgoing.replacements.restore(markdown.strip()) + "\n")
    return {"analysis_markdown": name, "provider": provider, "model": model,
            "payload_version": PAYLOAD_VERSION, "replaced": len(outgoing.replacements.originals)}
