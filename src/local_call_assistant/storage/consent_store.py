"""The consent files: ``consent/<job id>.json``, one per job (see consent.py)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from local_call_assistant.consent import (Consent, ConsentError, ConsentState, LiveHelp,
                                          clean_remark)
from local_call_assistant.models import JOB_ID, utc_now
from local_call_assistant.storage.atomic import atomic_write_text, read_shared_text
from local_call_assistant.storage.filelock import JobLock, acquire_within

ConsentCheck = Callable[[Consent | None], None]
LOCK_WAIT_SECONDS = 5.0

logger = logging.getLogger(__name__)


class ConsentStore:
    def __init__(self, directory: Path, locks: Path) -> None:
        self.directory = directory
        self.locks = locks
        directory.mkdir(parents=True, exist_ok=True)

    def path(self, job_id: str) -> Path:
        if not JOB_ID.fullmatch(job_id):
            raise KeyError(f"unknown job: {job_id}")
        return self.directory / f"{job_id}.json"

    def get(self, job_id: str) -> Consent | None:
        path = self.path(job_id)
        try:
            return Consent.from_dict(json.loads(read_shared_text(path)))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            # Fails closed: unreadable consent is no consent.
            logger.warning("consent file of job %s cannot be read (%s); treated as not confirmed",
                           job_id, type(error).__name__)
            return None

    def is_confirmed(self, job_id: str) -> bool:
        consent = self.get(job_id)
        return consent is not None and consent.confirmed

    def job_ids(self) -> list[str]:
        return [p.stem for p in sorted(self.directory.glob("*.json")) if JOB_ID.fullmatch(p.stem)]

    def confirm(self, job_id: str, consent: Consent, *,
                replacing: Consent | None = None, check: ConsentCheck | None = None) -> None:
        """Record a confirmation.

        A withdrawal is replaced only if it is ``replacing``, the one the caller has
        finished cleaning up after (RecordingSpool.confirm_consent). One that
        arrived since then stays.
        """
        if not consent.confirmed:
            raise ConsentError(f"{consent.state} is not a confirmation")
        with self.locked(job_id):
            current = self.get(job_id)
            if check:
                check(current)
            if current is not None and current.state is ConsentState.DELETED:
                raise ConsentError(f"job {job_id} was deleted")
            if (current is not None and current.state is ConsentState.WITHDRAWN
                    and current != replacing):
                raise ConsentError(f"consent for job {job_id} was just withdrawn")
            if current and current.call_remove_names:
                consent = replace(consent, call_remove_names=True, summary_remove_names=True)
            self._write(job_id, consent)

    def confirm_destinations(self, job_id: str, answer: Consent, *, check: ConsentCheck) -> None:
        """Allow the second computer and the notes folder for a confirmed recording.

        The summary, live help and the choices about names keep their own answers.
        """
        if not answer.confirmed:
            raise ConsentError(f"{answer.state} is not a confirmation")
        with self.locked(job_id):
            current = self.get(job_id)
            check(current)
            if current is None or not current.confirmed:
                raise ConsentError("consent is not confirmed")
            self._write(job_id, replace(current, state=answer.state, at=answer.at,
                                        remark=answer.remark or current.remark,
                                        audio_destination=answer.audio_destination,
                                        note_destination=answer.note_destination))

    def withdraw(self, job_id: str, remark: str = "") -> None:
        with self.locked(job_id):
            current = self.get(job_id)
            if current is not None and current.state is ConsentState.DELETED:
                return  # the stronger mark stays
            self._write(job_id, Consent(ConsentState.WITHDRAWN, utc_now(), clean_remark(remark)))

    def tighten_names(self, job_id: str, *, call: bool = False, live: bool = False,
                      web: bool = False, summary: bool = False, follows_default: bool = False) -> None:
        """A stricter setting cannot be undone by closing a package or retrying."""
        with self.locked(job_id):
            current = self.get(job_id)
            if current is None or not current.confirmed:
                return
            changed = replace(current, call_remove_names=current.call_remove_names or call,
                              call_follows_default=current.call_follows_default or follows_default,
                              summary_remove_names=current.summary_remove_names or call or summary,
                              live_help_remove_names=current.live_help_remove_names or live,
                              web_remove_names=current.web_remove_names or web)
            if changed != current:
                self._write(job_id, changed)

    def set_summary(self, job_id: str, allowed: bool, destination: str = "", *,
                    remove_names: bool = True, default: bool = True,
                    check: ConsentCheck | None = None) -> None:
        """Change only whether this recording may be summarised."""
        with self.locked(job_id):
            current = self.get(job_id)
            if check:
                check(current)
            if current is None or not current.confirmed:
                raise ConsentError("consent is not confirmed")
            remove = not allowed or remove_names is not False or current.call_filter(default)
            self._write(job_id, replace(current, summary=allowed,
                                        summary_remove_names=remove,
                                        summary_destination=destination if allowed else ""))

    def set_live_help(self, job_id: str, choice: LiveHelp, note: str = "", *,
                      remove_names: bool = True, web_remove_names: bool = True) -> Consent:
        """Change only the live-help answer of this recording, with the time and a note."""
        with self.locked(job_id):
            current = self.get(job_id)
            if current is None or not current.confirmed:
                raise ConsentError("consent is not confirmed")
            changed = replace(current, live_help=LiveHelp(choice),
                              live_help_remove_names=choice == LiveHelp.OFF or remove_names,
                              web_remove_names=choice == LiveHelp.OFF or web_remove_names,
                              live_help_note=clean_remark(note) if choice != LiveHelp.OFF else "",
                              live_help_at=utc_now())
            self._write(job_id, changed)
            return changed

    def mark_deleted(self, job_id: str, audio_sha256: tuple[str, ...]) -> None:
        with self.locked(job_id):
            current = self.get(job_id)
            if current is not None and current.state is ConsentState.DELETED:
                audio_sha256 = tuple(dict.fromkeys(current.audio_sha256 + audio_sha256))
            self._write(job_id, Consent(ConsentState.DELETED, utc_now(), audio_sha256=audio_sha256))

    def find_deleted(self, sha256: str) -> str | None:
        """The job whose deleted audio had this checksum, if any."""
        for job_id in self.job_ids():
            consent = self.get(job_id)
            if (consent is not None and consent.state is ConsentState.DELETED
                    and sha256 in consent.audio_sha256):
                return job_id
        return None

    def _write(self, job_id: str, consent: Consent) -> None:
        atomic_write_text(self.path(job_id), json.dumps(consent.to_dict(), indent=2) + "\n")

    @contextmanager
    def locked(self, job_id: str) -> Iterator[None]:
        """Serialises changes to one job's consent, so a deletion cannot be overwritten.

        Separate from the job lock, which a worker may hold for an hour.
        """
        self.path(job_id)  # validates the ID before it becomes a file name
        lock = JobLock(self.locks / f"{job_id}.consent.lock")
        if not acquire_within(lock, LOCK_WAIT_SECONDS):
            raise ConsentError(f"the consent of job {job_id} is being changed; try again")
        try:
            yield
        finally:
            lock.release()
