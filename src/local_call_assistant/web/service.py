"""What the page can do, without any HTTP. One instance per running ``lca serve``."""

from __future__ import annotations

import logging
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO

from local_call_assistant.config import Config
from local_call_assistant.consent import Consent, ConsentState, confirmed_now
from local_call_assistant.integrations.analysis import sent_path
from local_call_assistant.integrations.obsidian import existing_note
from local_call_assistant.models import Manifest, PROCESSABLE_STATUSES, StageStatus
from local_call_assistant.processing import STAGE_ORDER, Pipeline
from local_call_assistant.storage.ingest import AUDIO_EXTENSIONS, ingest_file
from local_call_assistant.storage.spool import RecordingSpool
from local_call_assistant.transcription import load_segments
from local_call_assistant.web.worker import Worker

from local_call_assistant.live_help.desk import Desk, DeskError, plane_tickets

if TYPE_CHECKING:  # it needs numpy and PyAV, which only recording installs
    from local_call_assistant.recording.recorder import Recorder

logger = logging.getLogger(__name__)
INCOMING_DIR = "incoming"
MAX_UPLOAD_BYTES = 4 * 1024**3
DISK_RESERVE_BYTES = 512 * 1024**2
COPY_CHUNK_BYTES = 1024 * 1024
MAX_NAME_CHARS = 120
EARLIEST_RECORDING = 946_684_800.0  # 2000-01-01; older file times are clock errors


class RequestError(ValueError):
    """A request that cannot be carried out; the text is shown to the user."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


class Service:
    def __init__(self, config: Config, pipeline: Pipeline, worker: Worker) -> None:
        self.config = config
        self.pipeline = pipeline
        self.spool: RecordingSpool = pipeline.spool
        self.worker = worker
        self.incoming = config.runtime_root / INCOMING_DIR
        self.recorder: Recorder | None = None
        self.no_recorder_reason = ""
        self.live_help: Desk | None = _desk(config)

    def prepare(self) -> None:
        """What ``lca process`` does first, plus clearing uploads that were cut off."""
        shutil.rmtree(self.incoming, ignore_errors=True)
        self.incoming.mkdir(parents=True, exist_ok=True)
        self.spool.recover_incomplete()
        self.pipeline.recover_stages()
        for manifest in self.spool.iter_manifests():
            self._process_if_allowed(manifest.job_id)

    # ----- reading -------------------------------------------------------
    def jobs(self) -> dict[str, Any]:
        working_on, waiting = self.worker.busy_with()
        jobs = [self._summary(m, working_on, waiting) for m in self.spool.iter_manifests()]
        jobs.sort(key=lambda job: job["started_at"], reverse=True)
        return {"jobs": jobs, "damaged": self.spool.damaged_jobs(),
                "transcription_enabled": self.config.transcription.enabled,
                "summaries_by": self.config.summaries_by}

    def job(self, job_id: str) -> dict[str, Any]:
        manifest = self.spool.load(job_id)
        working_on, waiting = self.worker.busy_with()
        consent = self.spool.consent.get(job_id)
        result = self._summary(manifest, working_on, waiting)
        result["remark"] = consent.remark if consent else ""
        result["consent_at"] = consent.at if consent else None
        result["messages"] = manifest.notes
        result["summaries_by"] = self.config.summaries_by
        result["summary_allowed"] = consent is not None and consent.summary
        result["segments"], result["analysis"], result["sent"] = [], None, None
        if consent is not None and consent.confirmed:
            result["segments"], result["analysis"] = self._results(manifest)
            if consent.summary:
                result["sent"] = self._sent(job_id)
            else:  # a clean-up that is not finished yet
                result["analysis"] = None
        return result

    def _results(self, manifest: Manifest) -> tuple[list[dict[str, Any]], str | None]:
        root, segments, analysis = self.spool.root, [], None
        transcription, analysed = manifest.stage("transcription"), manifest.stage("analysis")
        try:
            if transcription.status is StageStatus.DONE:
                segments = [{"start": s.start, "text": s.text.strip()}
                            for s in load_segments(root, transcription.outputs)]
            if analysed.status is StageStatus.DONE:
                analysis = (root / analysed.outputs["analysis_markdown"]).read_text(encoding="utf-8")
        except FileNotFoundError:
            pass  # withdrawn or deleted while we were reading
        return segments, analysis

    def _sent(self, job_id: str) -> str | None:
        """Exactly what the service that writes summaries was given."""
        try:
            return sent_path(self.spool.root, job_id).read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def audio(self, job_id: str) -> Path:
        path = self.spool.path_of(self.spool.load(job_id))
        if not path.is_file():
            raise KeyError(f"unknown job: {job_id}")
        return path

    def _summary(self, manifest: Manifest, working_on: str | None,
                 waiting: list[str]) -> dict[str, Any]:
        consent = self.spool.consent.get(manifest.job_id)
        activity = ("working" if manifest.job_id == working_on
                    else "waiting" if manifest.job_id in waiting else None)
        stages = {}
        for name in STAGE_ORDER:
            stage = manifest.stage(name)
            failed = stage.status is StageStatus.FAILED and stage.attempts
            stages[name] = {"status": str(stage.status), "reason": stage.reason,
                            "error": stage.attempts[-1].error if failed else None}
        return {
            "job_id": manifest.job_id, "status": str(manifest.status),
            "started_at": manifest.started_at,
            "name": manifest.source.get("original_name"), "audio_bytes": manifest.audio_bytes,
            "consent": str(consent.state) if consent else None,
            "confirmed": consent is not None and consent.confirmed,
            "activity": activity, "stages": stages,
            "problem": self.worker.problem(manifest.job_id),
        }

    # ----- recording -----------------------------------------------------
    def recorder_status(self) -> dict[str, Any]:
        if self.recorder is None:
            return {"state": "unavailable", "message": self.no_recorder_reason}
        return self.recorder.status()

    def devices(self) -> dict[str, Any]:
        return {side: [{"id": d.id, "name": d.name, "default": d.default} for d in found]
                for side, found in self._recorder().devices().items()}

    def start_recording(self, state: str, remark: str, summary: bool,
                        chosen: dict[str, str]) -> str:
        return self._recorder().start(self._confirmation(state, remark, summary), chosen)

    def _recorder(self) -> Recorder:
        if self.recorder is None:
            raise RequestError(self.no_recorder_reason, 409)
        return self.recorder

    def pause_recording(self) -> None:
        self._recorder().pause()

    def resume_recording(self) -> None:
        self._recorder().resume()

    def stop_recording(self) -> None:
        self._recorder().stop()

    def recording_saved(self, job_id: str) -> None:
        if self.live_help is not None:  # the package is for one call; it ends with it
            try:
                self.live_help.dispose("The package ended with the recording. Nothing of it is kept.")
            except Exception:  # noqa: BLE001 - live help must never stop a recording's processing
                logger.exception("the live-help package could not be ended")
        try:
            self._process_if_allowed(job_id)
        except KeyError:
            pass  # deleted while it was being recorded

    # ----- changing ------------------------------------------------------
    def import_upload(self, stream: BinaryIO, length: int, name: str, state: str, remark: str,
                      summary: bool, modified_ms: float | None) -> dict[str, Any]:
        """Store an uploaded recording. ``state`` may be empty: it is then held."""
        suffix = Path(name).suffix.lower()
        if suffix not in AUDIO_EXTENSIONS:
            raise RequestError("this is not a recording the program can read "
                               f"({', '.join(sorted(AUDIO_EXTENSIONS))})", 415)
        consent = self._confirmation(state, remark, summary) if state else None
        self._check_size(length)
        # The name on disk is ours; the user's file name is only ever displayed.
        target = self.incoming / f"{uuid.uuid4().hex}{suffix}"
        try:
            _receive(stream, length, target)
            if modified_ms is not None:
                _set_recorded_time(target, modified_ms / 1000)
            result = ingest_file(self.spool, target, min_age_seconds=0, consent=consent,
                                 original_name=clean_name(name))
        finally:
            target.unlink(missing_ok=True)
        if result.outcome == "busy":
            raise RequestError("another import is running; try again in a moment", 409)
        if result.outcome not in {"ingested", "duplicate", "deleted"}:
            raise RequestError("the recording could not be stored", 500)
        if result.outcome == "ingested":
            self._process_if_allowed(str(result.job_id))
        return {"outcome": result.outcome, "job_id": result.job_id}

    def _check_size(self, length: int) -> None:
        if length <= 0:
            raise RequestError("the file is empty")
        if length > MAX_UPLOAD_BYTES:
            raise RequestError("the file is larger than 4 GB", 413)
        # Twice: once as it arrives and once as the checked copy in the store.
        if shutil.disk_usage(self.incoming).free < 2 * length + DISK_RESERVE_BYTES:
            raise RequestError("there is not enough free disk space for this file", 507)

    def confirm(self, job_id: str, state: str, remark: str, summary: bool) -> None:
        self.spool.confirm_consent(job_id, self._confirmation(state, remark, summary))
        self._process_if_allowed(job_id)

    def set_summary(self, job_id: str, allowed: bool) -> dict[str, Any]:
        """Switch the summary of one recording on, or off and remove it."""
        if allowed and self.config.summaries_by is None:
            raise RequestError("summaries are switched off in the configuration file", 409)
        if not allowed:
            self.spool.load(job_id)
            self.spool.consent.set_summary(job_id, False)  # the mark first, then stop the work
            analysis = self.spool.load(job_id).stages.get("analysis")
            if analysis is not None and analysis.status is StageStatus.RUNNING:
                self.worker.stop_job(job_id)
                self.pipeline.recover_stages()
        finished = self.spool.set_summary(job_id, allowed)
        self._process_if_allowed(job_id)
        return {"finished": finished}

    def withdraw(self, job_id: str, remark: str) -> dict[str, Any]:
        self.spool.load(job_id)
        self.spool.consent.withdraw(job_id, remark)  # the mark first, then stop the work
        self._stop_all_work(job_id)
        finished = self.spool.withdraw_consent(job_id, remark)
        return {"finished": finished, "kept_note": self._kept_note(job_id)}

    def delete(self, job_id: str) -> dict[str, Any]:
        kept_note = self._kept_note(job_id)
        self.spool.mark_deleted(job_id)
        self._stop_all_work(job_id)
        return {"finished": self.spool.delete(job_id), "kept_note": kept_note}

    def _stop_all_work(self, job_id: str) -> None:
        if self.recorder is not None:
            self.recorder.stop_job(job_id)
        self.worker.stop_job(job_id)

    def retry(self, job_id: str, stage: str) -> None:
        self.pipeline.retry(job_id, stage)
        self._process_if_allowed(job_id)

    def _confirmation(self, state: str, remark: str, summary: bool) -> Consent:
        try:
            return confirmed_now(ConsentState(state), remark, summary=summary)
        except ValueError:
            raise RequestError("say whether everyone agreed, or only you can be heard") from None

    def _process_if_allowed(self, job_id: str) -> None:
        manifest = self.spool.load(job_id)
        if (manifest.status in PROCESSABLE_STATUSES and self.spool.consent.is_confirmed(job_id)
                and self.pipeline.has_work(manifest)):
            self.worker.add(job_id)

    def _kept_note(self, job_id: str) -> str | None:
        inbox = self.config.obsidian.inbox
        note = existing_note(inbox, job_id) if inbox is not None and inbox.is_dir() else None
        return str(note) if note else None


def clean_name(name: str) -> str:
    """A file name for display: one line, no folders, no control characters."""
    last = name.replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(c for c in last if c.isprintable()).strip()[:MAX_NAME_CHARS]


def _receive(stream: BinaryIO, length: int, target: Path) -> None:
    remaining = length
    with target.open("xb") as output:
        while remaining > 0:
            chunk = stream.read(min(COPY_CHUNK_BYTES, remaining))
            if not chunk:
                raise RequestError("the upload was cut off; nothing was stored")
            output.write(chunk)
            remaining -= len(chunk)


def _set_recorded_time(path: Path, seconds: float) -> None:
    """Take over the file's own time, which is when the phone finished recording."""
    if EARLIEST_RECORDING <= seconds <= datetime.now(timezone.utc).timestamp():
        os.utime(path, (seconds, seconds))


# ----- live help: the package for a call ---------------------------------------------

LIVE_HELP_OFF = "live help is switched off; see [live_help] in config.toml"


def _desk(config: Config) -> Desk | None:
    settings = config.live_help
    if not settings.enabled or settings.rule_file is None:
        return None
    tickets = None
    if settings.plane_origin and settings.plane_workspace:
        tickets = plane_tickets(settings.plane_origin, settings.plane_workspace,
                                settings.plane_key_env, settings.plane_comments,
                                settings.plane_projects)
    return Desk(settings.rule_file, tickets)


def live_help(service: Service, action: str, *args: Any) -> dict[str, Any]:
    """One desk action, with its refusal turned into an answer for the page."""
    if service.live_help is None:
        raise RequestError(LIVE_HELP_OFF, 404)
    try:
        return getattr(service.live_help, action)(*args)
    except DeskError as error:
        raise RequestError(str(error), error.status) from None
