"""Clean-up that follows a withdrawn or deleted mark, and adoption of stray audio.

The order is what makes it safe without stopping a running worker: the mark is
written first, and whoever holds the job lock applies the mark again after its
own last write, before letting go of the lock (RecordingSpool.job). Whichever
comes first, no result survives. Nothing here runs without the job lock.
"""

from __future__ import annotations

import logging
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from local_call_assistant.consent import ConsentState
from local_call_assistant.models import JobStatus, Manifest, StageStatus, utc_now
from local_call_assistant.storage.atomic import fsync_directory, wait_out_sharing

if TYPE_CHECKING:
    from local_call_assistant.storage.spool import RecordingSpool

DERIVED_DIRS = ("transcripts", "analysis")
PARTIAL_SUFFIX = ".part"
WITHDRAWN_REASON = "consent was withdrawn"
NO_SUMMARY_REASON = "the summary is switched off for this recording"

logger = logging.getLogger(__name__)


def apply_marks(spool: RecordingSpool, job_id: str) -> None:
    """Remove whatever the job's consent no longer allows. Call with the job lock held."""
    consent = spool.consent.get(job_id)
    if consent is None:
        return
    if consent.confirmed:
        if not consent.summary:
            _drop_summary(spool, job_id)
        return
    _remove(_derived_files(spool, job_id))
    if consent.state is ConsentState.DELETED:
        # Finalization can have sealed the audio since the first deletion mark.
        if spool.manifest_path(job_id).exists():
            checksums = spool._audio_checksums(job_id)
            if not set(checksums).issubset(consent.audio_sha256):
                spool.consent.mark_deleted(job_id, checksums)
        _remove(_own_files(spool, job_id))
    else:
        _reset_stages(spool, job_id)


def is_clean(spool: RecordingSpool, job_id: str) -> bool:
    """Whether everything that a withdrawn or deleted mark forbids is really gone."""
    consent = spool.consent.get(job_id)
    if consent is None:
        return True
    if consent.confirmed:
        return consent.summary or not _summary_files(spool, job_id)
    if consent.state is ConsentState.DELETED:
        return not (_derived_files(spool, job_id) or _own_files(spool, job_id))
    return not _derived_files(spool, job_id)


def _own_files(spool: RecordingSpool, job_id: str) -> list[Path]:
    """The recording itself. The manifest comes last, so that a deletion cut off
    before that point still shows the job."""
    return [*spool.completed.glob(f"{job_id}.*"), *spool.pending.glob(f"{job_id}.*"),
            *spool.manifests.glob(f".{job_id}.*"), *spool.manifests.glob(f"{job_id}.json")]


def _summary_files(spool: RecordingSpool, job_id: str) -> list[Path]:
    folder = spool.root / "analysis"
    return [*folder.glob(f"{job_id}.*"), *folder.glob(f".{job_id}.*")]


def _drop_summary(spool: RecordingSpool, job_id: str) -> None:
    """The user switched the summary off: remove one that was made, and what was sent."""
    _remove(_summary_files(spool, job_id))
    if not spool.manifest_path(job_id).exists():
        return
    manifest = spool.load(job_id)
    stage = manifest.stages.get("analysis")
    # Also a failed one: it would hold back the note.
    if stage is not None and stage.status in {StageStatus.DONE, StageStatus.FAILED}:
        stage.status, stage.outputs, stage.reason = StageStatus.SKIPPED, {}, NO_SUMMARY_REASON
        spool.save(manifest)


def _derived_files(spool: RecordingSpool, job_id: str) -> list[Path]:
    # The dotted names are temporary files of a process killed while writing.
    return [path for name in DERIVED_DIRS for pattern in (f"{job_id}.*", f".{job_id}.*")
            for path in (spool.root / name).glob(pattern)]


def _remove(paths: list[Path]) -> None:
    for path in paths:
        wait_out_sharing(partial(path.unlink, missing_ok=True))
    for directory in {path.parent for path in paths}:
        if directory.is_dir():
            fsync_directory(directory)


def _reset_stages(spool: RecordingSpool, job_id: str) -> None:
    """Forget stage results that no longer exist, so a new confirmation starts afresh."""
    if not spool.manifest_path(job_id).exists():
        return
    manifest = spool.load(job_id)
    if not any(stage.attempts or stage.outputs for stage in manifest.stages.values()):
        return
    note = manifest.stage("note").outputs.get("note_path")
    manifest.stages = {}
    manifest.notes.append(f"{utc_now()}: {WITHDRAWN_REASON}; transcript and analysis removed")
    if note:
        manifest.notes.append(f"a note written earlier was left in place: {note}")
    spool.save(manifest)


def adopt_stray_audio(spool: RecordingSpool, sha256_of) -> None:
    """Give audio without a manifest one, so that status and delete can see it.

    An import interrupted between copying the audio and writing the manifest
    leaves such a file. It is complete (it was verified before it got its name).
    It is held like any import unless its consent was already recorded.
    """
    for path in sorted(spool.completed.iterdir()):
        job_id = path.name.split(".", 1)[0]
        if not spool.is_job_id(job_id) or spool.manifest_path(job_id).exists():
            continue
        try:
            _adopt(spool, path, job_id, sha256_of)
        except Exception as error:  # one unreadable file must not stop recovery
            logger.warning("stray audio %s cannot be taken over: %s", path.name,
                           type(error).__name__)


def _adopt(spool: RecordingSpool, path: Path, job_id: str, sha256_of) -> None:
    with spool.job(job_id) as owned:
        if not owned or spool.manifest_path(job_id).exists() or not path.exists():
            return
        if path.name.endswith(PARTIAL_SUFFIX):
            path.unlink()  # an unfinished copy; its source was only read
            return
        digest, stat = sha256_of(path), path.stat()
        spool.save(Manifest(
            job_id=job_id, status=JobStatus.COMPLETE, source_kind="ingest",
            started_at=utc_now(), ended_at=utc_now(),
            audio_file=f"recordings/completed/{path.name}", sha256=digest,
            audio_bytes=stat.st_size, source={"original_sha256": digest},
            notes=["found without a manifest after an interrupted import"]))
        logger.warning("job %s: an interrupted import was completed", job_id)
