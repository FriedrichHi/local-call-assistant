"""Crash-safe local spool for recordings.

Ordering rules that keep audio safe across a crash at any point:

1. The manifest is written before the first audio byte.
2. Raw PCM is appended and flushed on every write, and fsynced at least once a
   second, while the job lock is held.
3. On stop, still holding the lock, the WAV is built from the raw file into a
   temp name, fsynced and renamed into place; the manifest is then marked
   complete; only after both are durable is the raw file removed. A crash
   between any two steps leaves the raw file, so recovery can rebuild the WAV.
4. Recovery takes the job lock first, never replaces an existing WAV with an
   empty one, and also finishes seals interrupted after the manifest update.

Consent: no recording starts without it, and whoever holds a job lock applies a
withdrawal or deletion before letting go (see consent.py and cleanup.py).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
import uuid
import wave
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import IO

from local_call_assistant.consent import Consent, ConsentError, ConsentState
from local_call_assistant.models import (
    JOB_ID, JobStatus, LIVE_STATUSES, Manifest, StageStatus, utc_now,
)
from local_call_assistant.storage.atomic import atomic_write_text, fsync_directory, read_shared_text
from local_call_assistant.storage.cleanup import adopt_stray_audio, apply_marks, is_clean
from local_call_assistant.storage.consent_store import LOCK_WAIT_SECONDS, ConsentCheck, ConsentStore
from local_call_assistant.storage.filelock import JobLock, acquire_within

SAMPLE_WIDTH_BYTES = 2
FSYNC_INTERVAL_SECONDS = 1.0
COPY_CHUNK_BYTES = 1024 * 1024
AUDIO_NAME = re.compile(r"(?P<job>[0-9a-f]{32})\.[a-z0-9]{1,5}")

logger = logging.getLogger(__name__)


# What reading a damaged or foreign manifest can raise.
MANIFEST_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError)


class SpoolError(RuntimeError):
    pass


def _known_shape(job_id: str) -> str:
    """Refuse anything but a job ID before it becomes part of a path."""
    if JOB_ID.fullmatch(job_id) is None:
        raise KeyError(f"unknown job: {job_id}")
    return job_id


def _read_manifest(path: Path) -> Manifest:
    return Manifest.from_dict(json.loads(read_shared_text(path)))


class RecordingSpool:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.pending = root / "recordings" / "pending"
        self.completed = root / "recordings" / "completed"
        self.manifests = root / "manifests"
        self.locks = root / "locks"
        for directory in (self.pending, self.completed, self.manifests, self.locks):
            directory.mkdir(parents=True, exist_ok=True)
        self.consent = ConsentStore(root / "consent", self.locks)
        for directory in (root / "recordings", root, root.parent):
            fsync_directory(directory)
        self._open: dict[str, _OpenRecording] = {}

    # ----- paths -------------------------------------------------------
    def path_of(self, manifest: Manifest) -> Path:
        """The job's audio file, which must be a plain file in recordings/completed.

        A manifest edited or restored from elsewhere cannot point the pipeline
        (and anything it sends) at a file outside the spool. This guards
        against stale or foreign manifests, not against a process that can
        write to the runtime folder while we run: such a process could equally
        edit config.toml there (for example the homeserver host), so the
        runtime folder must be writable only by its user.
        """
        # The name is the job ID plus an extension, so it can be no other job's
        # file, no Windows device name and no NTFS alternate data stream.
        parts = PurePosixPath(manifest.audio_file).parts
        name = AUDIO_NAME.fullmatch(parts[-1]) if parts else None
        if (len(parts) != 3 or parts[:2] != ("recordings", "completed")
                or name is None or name.group("job") != manifest.job_id):
            raise SpoolError(f"job {manifest.job_id}: audio file is not inside the spool")
        path = self.completed / parts[2]
        # Anchored to the resolved runtime root: the root itself may sit behind
        # a junction, mapped drive or 8.3 name, but recordings/ and completed/
        # below it must be real folders, and the file must not be a link.
        expected = self.root.resolve(strict=False) / "recordings" / "completed"
        actual = path.resolve(strict=False).parent
        if (os.path.normcase(str(actual)) != os.path.normcase(str(expected))
                or path.is_symlink()):
            raise SpoolError(f"job {manifest.job_id}: audio file is not inside the spool")
        return path

    @staticmethod
    def is_job_id(text: str) -> bool:
        return JOB_ID.fullmatch(text) is not None

    def raw_path(self, job_id: str) -> Path:
        return self.pending / f"{_known_shape(job_id)}.raw"

    def manifest_path(self, job_id: str) -> Path:
        return self.manifests / f"{_known_shape(job_id)}.json"

    def lock_path(self, job_id: str) -> Path:
        return self.locks / f"{_known_shape(job_id)}.lock"

    # ----- job lock ----------------------------------------------------
    @contextmanager
    def job(self, job_id: str, wait_seconds: float = 0.0) -> Iterator[bool]:
        """Hold the job lock (yields False if another process has it).

        On the way out, after everything the holder wrote, a withdrawal or
        deletion is applied. Every change to a job goes through here or through
        a recording, which does the same.
        """
        lock = JobLock(self.lock_path(job_id))
        if not acquire_within(lock, wait_seconds):
            yield False
            return
        try:
            yield True
        finally:
            self._apply_marks_and_release(job_id, lock)

    def _apply_marks_and_release(self, job_id: str, lock: JobLock) -> None:
        try:
            apply_marks(self, job_id)
        except Exception as error:
            # A file that is open elsewhere on Windows, or a damaged manifest.
            # Never raised from here: it would hide the caller's own result or
            # stop the recovery of other jobs. The mark stays, processing stays
            # blocked, callers check is_clean, and the next start tries again.
            logger.warning("job %s: clean-up is not finished (%s); it continues on the next start",
                           job_id, type(error).__name__)
        finally:
            lock.release()

    # ----- consent -----------------------------------------------------
    def confirm_consent(self, job_id: str, consent: Consent, *, check: ConsentCheck) -> None:
        """Record a fresh confirmation for a finished or imported recording."""
        self.load(job_id)
        previous = self.consent.get(job_id)
        if previous is None or previous.state is not ConsentState.WITHDRAWN:
            self.consent.confirm(job_id, consent, check=check)
            if not consent.summary:
                self._clean_up(job_id)
            return
        check(previous)  # refuse a stale page before starting cleanup
        # After a withdrawal: only once nothing works on the job any more and
        # its results are gone. Otherwise a worker that is still running could
        # see the new consent and keep a result from before the withdrawal.
        lock = JobLock(self.lock_path(job_id))
        if not acquire_within(lock, LOCK_WAIT_SECONDS):
            raise ConsentError(f"job {job_id} is still busy; try again when it has stopped")
        try:
            try:
                apply_marks(self, job_id)
            except OSError:
                raise ConsentError(f"clean-up after the withdrawal of job {job_id} is not "
                                   "finished; close the file if it is open elsewhere") from None
            self.consent.confirm(job_id, consent, replacing=previous, check=check)
        finally:
            lock.release()

    def withdraw_consent(self, job_id: str, remark: str = "") -> bool:
        """Stop all use of a recording.

        Returns whether its transcript and analysis are gone. If not, a worker or
        another program still has them; the next recovery removes them.
        """
        self._require_job(job_id)
        self.consent.withdraw(job_id, remark)
        return self._clean_up(job_id)

    def set_summary(self, job_id: str, allowed: bool, destination: str = "", *,
                    remove_names: bool = True, default: bool = True,
                    check: ConsentCheck | None = None) -> bool:
        """Allow or forbid a summary of one recording.

        Returns whether nothing of a forbidden one is left and none is being written.
        """
        self._require_job(job_id)
        self.consent.set_summary(job_id, allowed, destination, remove_names=remove_names,
                                 default=default, check=check)
        if allowed:
            self._summary_again(job_id)
            return True
        # A recorder or a transcription may hold the job for long; there is then
        # nothing to wait for, since every summary is preceded by a look at the mark.
        writing = self._analysis_status(job_id) is StageStatus.RUNNING
        wait = LOCK_WAIT_SECONDS if writing or not is_clean(self, job_id) else 0.0
        with self.job(job_id, wait) as owned:
            pass  # leaving applies the mark
        return is_clean(self, job_id) and (owned or not writing)

    def _summary_again(self, job_id: str) -> None:
        """Let a summary that was skipped, or that failed too often, run after all."""
        stopped = {StageStatus.SKIPPED, StageStatus.FAILED}
        if self._analysis_status(job_id) not in stopped:
            return  # its turn comes by itself
        with self.job(job_id, LOCK_WAIT_SECONDS) as owned:
            if not owned:
                raise ConsentError(f"job {job_id} is still busy; try again when it has stopped")
            manifest = self.load(job_id)
            stage = manifest.stage("analysis")
            if stage.status in stopped:
                stage.status, stage.reason = StageStatus.PENDING, "switched on for this recording"
                self.save(manifest)

    def _analysis_status(self, job_id: str) -> StageStatus | None:
        stage = self.load(job_id).stages.get("analysis")
        return stage.status if stage is not None else None

    def _clean_up(self, job_id: str) -> bool:
        with self.job(job_id, LOCK_WAIT_SECONDS) as owned:
            pass  # leaving applies the mark
        return owned and is_clean(self, job_id)

    def delete(self, job_id: str) -> bool:
        """Delete a recording and everything made from it. Returns whether all of it is gone."""
        self.mark_deleted(job_id)
        return self._clean_up(job_id)

    def mark_deleted(self, job_id: str) -> None:
        """Only the mark: nothing may use the job from now on. delete() does the rest."""
        try:
            checksums = self._audio_checksums(job_id)
        except (KeyError, FileNotFoundError):
            current = self.consent.get(job_id)
            if current and current.state is ConsentState.DELETED:
                return
            raise
        self.consent.mark_deleted(job_id, checksums)

    def _audio_checksums(self, job_id: str) -> tuple[str, ...]:
        self._require_job(job_id)
        try:
            manifest = self.load(job_id)
        except MANIFEST_ERRORS:  # damaged: it must still be possible to delete it
            return tuple(sha256_of(p) for p in self.completed.glob(f"{job_id}.*"))
        found = (manifest.sha256, manifest.source.get("original_sha256"))
        return tuple(dict.fromkeys(str(s) for s in found if s))

    # ----- recording ---------------------------------------------------
    def start(self, *, sample_rate: int, channels: int, consent: Consent) -> Manifest:
        if not isinstance(consent, Consent) or not consent.confirmed:
            raise ConsentError("a recording cannot start before consent is confirmed")
        if sample_rate <= 0 or channels <= 0:
            raise ValueError("sample_rate and channels must be positive")
        job_id = uuid.uuid4().hex
        lock = JobLock(self.lock_path(job_id))
        if not lock.acquire():
            raise SpoolError(f"could not lock new job {job_id}")
        try:
            manifest = Manifest(
                job_id=job_id, status=JobStatus.RECORDING, source_kind="session",
                started_at=utc_now(), sample_rate=sample_rate, channels=channels,
                audio_file=f"recordings/completed/{job_id}.wav",
            )
            self.consent.confirm(job_id, consent)  # durable before anything is recorded
            self.save(manifest)
            handle = self.raw_path(job_id).open("ab")
            fsync_directory(self.pending)  # the raw file's name must survive a power cut
        except BaseException:
            lock.release()
            raise
        self._open[job_id] = _OpenRecording(handle=handle, lock=lock)
        return manifest

    def append(self, job_id: str, data: bytes) -> None:
        recording = self._open.get(job_id)
        if recording is None:
            raise ValueError("recording is not recording")
        if not self.consent.is_confirmed(job_id):
            raise ConsentError("consent was withdrawn; the recording has to stop")
        if data:
            recording.write(data)

    def finalize(self, job_id: str) -> Manifest:
        manifest = self.load(job_id)
        recording = self._open.pop(job_id, None)
        if manifest.status not in LIVE_STATUSES or recording is None:
            raise ValueError("recording is not recording")
        try:
            recording.close_file()  # the lock stays held until sealing is done
            return self._seal(manifest, JobStatus.COMPLETE)
        finally:
            self._apply_marks_and_release(job_id, recording.lock)

    # ----- recovery ----------------------------------------------------
    def recover_incomplete(self) -> list[Manifest]:
        """Seal recordings whose owning process is gone; finish interrupted seals.

        Each job is handled only while holding its lock, so a live recorder,
        a finalizer or another recoverer is never raced. A job that cannot be
        recovered is reported and does not stop the others.
        """
        self._finish_marked_jobs()
        adopt_stray_audio(self, sha256_of)
        recovered = []
        for candidate in self.iter_manifests():
            if candidate.job_id in self._open or not self._may_need_recovery(candidate):
                continue
            try:
                manifest = self._recover(candidate.job_id)
            except Exception as error:  # one bad recording must not hide the others
                logger.warning("job %s cannot be recovered: %s: %s", candidate.job_id,
                               type(error).__name__, error)
            else:
                if manifest is not None:
                    recovered.append(manifest)
        return recovered

    def _recover(self, job_id: str) -> Manifest | None:
        with self.job(job_id) as owned:
            if not owned or not self.manifest_path(job_id).exists():
                return None  # owned by a live process, or deleted by one just now
            manifest = self.load(job_id)  # re-read under the lock
            if manifest.status in LIVE_STATUSES:
                return self._seal(manifest, JobStatus.INTERRUPTED)
            self._reconcile_sealed(manifest)
            return None

    def unfinished_clean_ups(self) -> list[str]:
        """Withdrawn or deleted jobs of which something is still there."""
        return [job_id for job_id in self.consent.job_ids() if not is_clean(self, job_id)]

    def _finish_marked_jobs(self) -> None:
        for job_id in self.consent.job_ids():
            consent = self.consent.get(job_id)
            unmarked = consent is None or (consent.confirmed and consent.summary)
            if not unmarked and job_id not in self._open:
                with self.job(job_id):
                    pass  # taking and releasing the lock applies the mark

    def _may_need_recovery(self, manifest: Manifest) -> bool:
        return manifest.status in LIVE_STATUSES or self.raw_path(manifest.job_id).exists()

    def _reconcile_sealed(self, manifest: Manifest) -> None:
        """A crash after the manifest was sealed but before the raw file was removed."""
        raw, target = self.raw_path(manifest.job_id), self.path_of(manifest)
        if target.exists() and sha256_of(target) == manifest.sha256:
            raw.unlink(missing_ok=True)
            fsync_directory(raw.parent)
            return
        manifest.audio_bytes = _build_wav(raw, target, manifest)
        manifest.sha256 = sha256_of(target)
        manifest.notes.append("audio rebuilt from the retained raw file during recovery")
        self.save(manifest)
        raw.unlink(missing_ok=True)
        fsync_directory(raw.parent)

    def _seal(self, manifest: Manifest, status: JobStatus) -> Manifest:
        raw = self.raw_path(manifest.job_id)
        target = self.path_of(manifest)
        if raw.exists():
            manifest.audio_bytes = _build_wav(raw, target, manifest)
        elif not target.exists():
            manifest.notes.append("no audio was captured before the recording ended")
            manifest.audio_bytes = _build_wav(None, target, manifest)
        else:
            manifest.audio_bytes = _wav_data_bytes(target)
        manifest.status = status
        manifest.ended_at = manifest.ended_at or utc_now()
        manifest.sha256 = sha256_of(target)
        self.save(manifest)  # durable (file and directory) before the raw backup goes
        raw.unlink(missing_ok=True)
        fsync_directory(raw.parent)
        # Lock files are kept: deleting one another process may hold breaks POSIX locking.
        return manifest

    # ----- manifests ---------------------------------------------------
    def save(self, manifest: Manifest) -> None:
        text = json.dumps(manifest.to_dict(), indent=2) + "\n"
        atomic_write_text(self.manifest_path(manifest.job_id), text)

    def _require_job(self, job_id: str) -> Path:
        path = self.manifest_path(job_id)
        if not path.exists():
            consent = self.consent.get(job_id)
            deleted = consent is not None and consent.state is ConsentState.DELETED
            raise KeyError(f"job {job_id} was deleted" if deleted else f"unknown job: {job_id}")
        return path

    def load(self, job_id: str) -> Manifest:
        path = self._require_job(job_id)
        return _read_manifest(path)

    def iter_manifests(self, *, damaged: list[str] | None = None) -> Iterator[Manifest]:
        """Yield readable manifests, optionally collecting damaged IDs on the same pass."""
        for path in sorted(self.manifests.glob("*.json")):
            try:
                manifest = _read_manifest(path)
            except FileNotFoundError:
                continue  # deleted while listing
            except MANIFEST_ERRORS as error:
                logger.warning("manifest %s cannot be read: %s", path.name, type(error).__name__)
                if damaged is not None:
                    damaged.append(path.stem)
            else:
                yield manifest

    def damaged_jobs(self) -> list[str]:
        damaged = []
        for path in sorted(self.manifests.glob("*.json")):
            try:
                _read_manifest(path)
            except FileNotFoundError:
                continue
            except MANIFEST_ERRORS:
                damaged.append(path.stem)
        return damaged

    def _close(self, job_id: str) -> None:
        recording = self._open.pop(job_id, None)
        if recording is not None:
            try:
                recording.close_file()
            finally:
                recording.lock.release()


class _OpenRecording:
    def __init__(self, handle: IO[bytes], lock: JobLock) -> None:
        self.handle = handle
        self.lock = lock
        self._last_sync = time.monotonic()

    def sync_is_due(self) -> bool:
        return time.monotonic() - self._last_sync >= FSYNC_INTERVAL_SECONDS

    def write(self, data: bytes) -> None:
        self.handle.write(data)
        self.handle.flush()
        if self.sync_is_due():
            os.fsync(self.handle.fileno())
            self._last_sync = time.monotonic()

    def close_file(self) -> None:
        try:
            self.handle.flush()
            os.fsync(self.handle.fileno())
        finally:
            self.handle.close()


def _build_wav(raw: Path | None, target: Path, manifest: Manifest) -> int:
    if manifest.sample_rate is None or manifest.channels is None:
        raise SpoolError(f"job {manifest.job_id} has no audio format")
    temporary = target.with_name(target.name + ".part")
    frame_bytes = SAMPLE_WIDTH_BYTES * manifest.channels
    written = 0
    with wave.open(str(temporary), "wb") as wav_file:
        wav_file.setnchannels(manifest.channels)
        wav_file.setsampwidth(SAMPLE_WIDTH_BYTES)
        wav_file.setframerate(manifest.sample_rate)
        for chunk in _whole_frames(raw, frame_bytes):
            wav_file.writeframes(chunk)
            written += len(chunk)
    with temporary.open("rb+") as stream:
        os.fsync(stream.fileno())
    os.replace(temporary, target)
    fsync_directory(target.parent)
    return written


def _whole_frames(raw: Path | None, frame_bytes: int) -> Iterator[bytes]:
    """Yield raw PCM, dropping a trailing partial frame left by a crash mid-write."""
    if raw is None:
        return
    usable = raw.stat().st_size // frame_bytes * frame_bytes
    remaining = usable
    with raw.open("rb") as stream:
        while remaining > 0:
            chunk = stream.read(min(COPY_CHUNK_BYTES, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _wav_data_bytes(path: Path) -> int:
    with wave.open(str(path), "rb") as wav_file:
        return wav_file.getnframes() * wav_file.getnchannels() * wav_file.getsampwidth()


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(COPY_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()
