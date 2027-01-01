"""Shared pieces of the analysis stage, whichever service performs it.

Contact details and, by default, surnames are taken out first, on
this computer (see privacy/). If that cannot be done reliably, nothing is sent. What
was replaced, and the exact text that was sent, stay here for the user to look at.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from local_call_assistant.config import current_privacy
from local_call_assistant.privacy.deidentify import DeidentifyError, NameFinder, Replacements, deidentify
from local_call_assistant.processing import StageContext, StageSkipped
from local_call_assistant.storage.atomic import atomic_write_text
from local_call_assistant.storage.cleanup import NO_SUMMARY_REASON
from local_call_assistant.storage.spool import RecordingSpool
from local_call_assistant.transcription import load_segments

PAYLOAD_VERSION = 2
ANALYSIS_DIR = "analysis"
_INSTRUCTIONS = (
    "You analyse a call transcript for a draft note. Reply in Markdown with the sections "
    "'Summary', 'Decisions', 'Action items', and 'Open questions'. Use only what the "
    "transcript says; write 'None' for an empty section. "
)
_PLACEHOLDERS = (
    "details are placeholders such as [Email 1]. Keep placeholders exactly as they are. "
    "Do not take any other action."
)
SYSTEM_PROMPT = (_INSTRUCTIONS + "People are called by their first name, or by a placeholder "
                 "such as [Person 1]; contact " + _PLACEHOLDERS)
NAMES_PROMPT = _INSTRUCTIONS + "People's names are left as spoken. Contact " + _PLACEHOLDERS


@dataclass(frozen=True)
class Outgoing:
    """The text as it may leave this computer, and what was taken out of it."""
    text: str
    replacements: Replacements
    remove_names: bool = True


def system_prompt(remove_names: bool) -> str:
    return SYSTEM_PROMPT if remove_names else NAMES_PROMPT


def sent_path(root: Path, job_id: str) -> Path:
    """Where the exact text that was sent is kept."""
    return root / ANALYSIS_DIR / f"{job_id}.sent.txt"


def local_names() -> NameFinder:
    from local_call_assistant.privacy.names import LocalNameFinder  # large; only when needed

    return LocalNameFinder()


def cleaned_transcript(spool: RecordingSpool, outputs: dict[str, Any],
                       names: Callable[[], NameFinder] = local_names, *,
                       remove_names: bool = True) -> Outgoing:
    originals: list[str] = []
    for line in load_segments(spool.root, outputs):
        if line.continued and originals:
            originals[-1] += line.text
        else:
            originals.append(line.text)
    lines = [" ".join(text.split()) for text in originals]
    if not any(lines):
        raise StageSkipped("no speech was found in this recording")
    finder = names() if remove_names else None
    if remove_names and finder is None:
        raise DeidentifyError("The name model did not load.")
    return Outgoing(*deidentify("\n".join(lines), finder), remove_names)


def prepare(context: StageContext, names: Callable[[], NameFinder] = local_names) -> Outgoing:
    """Clean the transcript and keep a copy of what is about to be sent.

    Call it right before sending: it checks once more that this recording may be
    summarised, after the cleaning, which takes a while.
    """
    remove = _require_summary(context)
    outgoing = cleaned_transcript(context.spool, context.manifest.stage("transcription").outputs,
                                  names, remove_names=remove)
    _require_summary(context, outgoing)
    root, job_id = context.spool.root, context.manifest.job_id
    (root / ANALYSIS_DIR).mkdir(parents=True, exist_ok=True)
    atomic_write_text(sent_path(root, job_id), outgoing.text + "\n")
    atomic_write_text(root / ANALYSIS_DIR / f"{job_id}.replaced.json",
                      json.dumps(outgoing.replacements.originals, indent=2, ensure_ascii=False) + "\n")
    outputs = context.manifest.stage("analysis").outputs
    previous = outputs.get("remove_names") is not False
    outputs["remove_names"] = remove
    if previous != remove:
        # While the provider runs, a missing field already means "taken out".
        # Persist only a change now. The stage saves all outputs on return.
        context.spool.save(context.manifest)
    _require_summary(context, outgoing)
    return outgoing


@contextmanager
def summary_start(context: StageContext, outgoing: Outgoing) -> Iterator[None]:
    with context.spool.consent.locked(context.manifest.job_id):
        _require_summary(context, outgoing, locked=True)
        yield


def _require_summary(context: StageContext, outgoing: Outgoing | None = None, *,
                     locked: bool = False) -> bool:
    consent = context.require_consent()
    if not consent.summary:
        raise StageSkipped(NO_SUMMARY_REASON)
    default = context.config is None or current_privacy(context.config).remove_names
    remove = consent.summary_filter(default)
    if remove and not consent.summary_remove_names and not locked:
        context.spool.consent.tighten_names(context.manifest.job_id, summary=True)
    if remove and outgoing and not outgoing.remove_names:
        raise RuntimeError("The name setting changed. Nothing was sent. Try again.")
    return remove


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
            "remove_names": outgoing.remove_names,
            "payload_version": PAYLOAD_VERSION, "replaced": len(outgoing.replacements.originals)}
