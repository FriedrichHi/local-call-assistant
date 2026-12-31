"""What the page can do, without any HTTP. One instance per running ``lca serve``."""

from __future__ import annotations

import logging
import os
import secrets
import shutil
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO

from local_call_assistant.config import Config, current_privacy, destinations_id
from local_call_assistant.consent import (Consent, ConsentState, LiveHelp, clean_remark,
                                          confirmed_now)
from local_call_assistant.integrations.analysis import sent_path
from local_call_assistant.integrations.obsidian import existing_note
from local_call_assistant.models import Manifest, PROCESSABLE_STATUSES, StageStatus
from local_call_assistant.processing import DESTINATION_HELD, STAGE_ORDER, Pipeline
from local_call_assistant.storage.ingest import AUDIO_EXTENSIONS, ingest_file
from local_call_assistant.storage.spool import RecordingSpool
from local_call_assistant.transcription import load_segments
from local_call_assistant.web.worker import Worker

from local_call_assistant.integrations import claude_cli
from local_call_assistant.privacy import names
from local_call_assistant.live_help import cards
from local_call_assistant.live_help.desk import Desk, DeskError, plane_tickets
from local_call_assistant.privacy.deidentify import DeidentifyError, NameFinder

if TYPE_CHECKING:  # it needs numpy and PyAV, which only recording installs
    from local_call_assistant.web.calls import Calls
    from local_call_assistant.recording.recorder import Recorder

logger = logging.getLogger(__name__)
INCOMING_DIR = "incoming"
MAX_CARDS = 20
WEB_TOOL = "WebSearch"
MAX_UPLOAD_BYTES = 4 * 1024**3
DISK_RESERVE_BYTES = 512 * 1024**2
COPY_CHUNK_BYTES = 1024 * 1024
MAX_NAME_CHARS = 120
EARLIEST_RECORDING = 946_684_800.0  # 2000-01-01; older file times are clock errors


NO_NAMES = ("nothing was sent: the model that finds names is not on this computer; "
            "download it in Settings")
BAD_NAMES = "nothing was sent: the name model did not work. Check live help in Settings."


class RequestError(ValueError):
    """A request that cannot be carried out; the text is shown to the user."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class _StoredCard:
    shown: dict[str, Any]
    history: cards.History
    generation: int | None
    revision: str


class Service:
    def __init__(self, config: Config, pipeline: Pipeline, worker: Worker) -> None:
        self.config = config
        self.pipeline = pipeline
        self.spool: RecordingSpool = pipeline.spool
        self.worker = worker
        self.incoming = config.runtime_root / INCOMING_DIR
        self.recorder: Recorder | None = None
        self.calls: Calls | None = None
        self.no_recorder_reason = ""
        self.live_help: Desk | None = _desk(config)
        self.cards: dict[str, list[_StoredCard]] = {}  # per running recording, newest first
        self._card_busy = threading.Lock()  # one card at a time
        self._card_phase: tuple[str, str, str] | None = None  # job, revision, phase
        # Lock order: cards and desk share one RLock, then the job's consent lock.
        # Neither may be held while waiting for a provider to finish.
        self._cards_lock = self.live_help._lock if self.live_help else threading.RLock()
        if self.live_help:
            self.live_help.on_drop = self.cards.clear
            self.live_help.on_pack = self._package_opening
        self._web_confirm: tuple[str, str, str, str, bool] | None = None
        self._help_since: dict[str, float] = {}
        self._names: NameFinder | None = None
        self._loading = threading.Lock()
        self._names_problem = ""
        self.call_claude = claude_cli.run_live
        self._claude_problem = ""

    def prepare(self) -> None:
        """What ``lca process`` does first, plus clearing uploads that were cut off."""
        shutil.rmtree(self.incoming, ignore_errors=True)
        self.incoming.mkdir(parents=True, exist_ok=True)
        self.spool.recover_incomplete()
        self.pipeline.recover_stages()
        for manifest in self.spool.iter_manifests():
            self._process_if_allowed(manifest.job_id)

    # ----- reading -------------------------------------------------------
    def overview_destinations(self, answer: Consent | None = None) -> str:
        # A notes folder link could change between two lookups. Check the
        # resolved path in the actual answer that will be saved.
        return destinations_id("", answer.audio_destination if answer else self.config.audio_destination,
                               answer.note_destination if answer else self.config.note_destination,
                               answer.summary_destination if answer and answer.summary
                               else self.config.summary_recipient, None)

    def _check_overview(self, shown: str, answer: Consent | None) -> None:
        if shown != self.overview_destinations(answer):
            raise RequestError("A destination changed, so please check where the recording will go.", 409)

    def jobs(self) -> dict[str, Any]:
        working_on, waiting = self.worker.busy_with()
        damaged: list[str] = []
        jobs = [self._summary(m, working_on, waiting, self.spool.consent.get(m.job_id))
                for m in self.spool.iter_manifests(damaged=damaged)]
        jobs.sort(key=lambda job: job["started_at"], reverse=True)
        return {"remove_names": current_privacy(self.config).remove_names,
                "jobs": jobs, "damaged": damaged,
                "destinations": self.overview_destinations(),
                "transcription_enabled": self.config.transcription.enabled,
                "live_enabled": self.config.live.enabled,
                "audio_destination": self.config.audio_destination,
                "writes_notes": bool(self.config.obsidian.inbox),
                "summaries_by": self.config.summary_destination or None}

    def job(self, job_id: str) -> dict[str, Any]:
        manifest = self.spool.load(job_id)
        working_on, waiting = self.worker.busy_with()
        consent = self.spool.consent.get(job_id)
        result = self._summary(manifest, working_on, waiting, consent)
        result["remark"] = consent.remark if consent else ""
        result["consent_at"] = consent.at if consent else None
        result["messages"] = manifest.notes
        result["summaries_by"] = self.config.summary_destination or None
        result["audio_destination"] = self.config.audio_destination
        result["writes_notes"] = bool(self.config.obsidian.inbox)
        result["destinations"] = destinations_id(job_id, result["audio_destination"], self.config.note_destination,
                                                 self.config.summary_recipient, consent)
        provider = manifest.stage("analysis").outputs.get("provider")
        result["summary_provider"] = {"claude-cli": "Claude", "hermes": "Hermes"}.get(provider)
        default = current_privacy(self.config).remove_names
        result["remove_names"] = consent.call_filter(default) if consent else default
        result["summary_remove_names"] = consent.summary_filter(default) if consent else default
        result["sent_remove_names"] = manifest.stage("analysis").outputs.get("remove_names") is not False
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
                segments = [{"start": s.start, "end": s.end, "text": s.text.strip()}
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
        manifest = self.spool.load(job_id)
        if not self.spool.consent.is_confirmed(job_id):
            raise RequestError("confirm recording consent before playback", 409)
        path = self.spool.path_of(manifest)
        if not path.is_file():
            raise KeyError(f"unknown job: {job_id}")
        return path

    def _summary(self, manifest: Manifest, working_on: str | None,
                 waiting: list[str], consent: Consent | None) -> dict[str, Any]:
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
            "held_destination": self.pipeline.held_destination(manifest) or next(
                (name for name in STAGE_ORDER if manifest.stage(name).reason == DESTINATION_HELD), None),
            "activity": activity, "stages": stages,
            "problem": self.worker.problem(manifest.job_id),
        }

    # ----- recording -----------------------------------------------------
    def _package_opening(self, override: bool | None) -> None:
        job = self.running_job()
        if not job or override is False:
            return  # nothing to tighten, so don't wait for the consent lock
        strict = current_privacy(self.config).remove_names if override is None else override
        # A package on the default brings the default with it, also for a later summary.
        self.spool.consent.tighten_names(job, call=strict, live=strict, follows_default=override is None)

    def _choices(self) -> dict[str, bool]:
        privacy = current_privacy(self.config)
        default = privacy.remove_names
        remove = self.live_help.remove_names(default) if self.live_help else default
        return {"live_help_remove_names": remove, "web_remove_names": privacy.web_remove_names,
                "summary_remove_names": remove}

    def _remove_names(self, job_id: str, *, web: bool = False) -> bool:
        with self._cards_lock:
            consent = self.spool.consent.get(job_id)
            if consent is None:
                return True
            if web:
                if consent.web_remove_names:
                    return True
                strict = current_privacy(self.config).web_remove_names
            else:
                if consent.live_help_remove_names:
                    return True
                strict = self._choices()["live_help_remove_names"]
            if strict:
                self.spool.consent.tighten_names(job_id, live=not web, web=web)
            return strict

    def recorder_status(self) -> dict[str, Any]:
        if self.recorder is None:
            return {"state": "unavailable", "message": self.no_recorder_reason}
        with self._cards_lock:
            return self._recorder_status()

    def _recorder_status(self) -> dict[str, Any]:
        status = self._recorder().status()
        status["name_choices"] = self._choices()
        # The local page only needs a cue. Its existing form starts a manual recording.
        if status["state"] == "idle" and self.calls and self.calls.asking():
            status["call_question"] = True
        job_id = status.get("job_id")
        consent = self.spool.consent.get(job_id) if job_id else None
        if consent is not None and consent.confirmed:
            status["live_help"] = {"choice": str(consent.live_help),
                                   "note": consent.live_help_note}
            if consent.live_help_allowed:
                choices = status["name_choices"]
                status["remove_names"] = consent.live_help_remove_names or choices["live_help_remove_names"]
                status["web_remove_names"] = consent.web_remove_names or choices["web_remove_names"]
                # Once the page shows a stricter choice it stays until a new yes,
                # even if a package closes before the next request.
                if (status["remove_names"] != consent.live_help_remove_names
                        or status["web_remove_names"] != consent.web_remove_names):
                    updated = self.spool.consent.tighten_names(
                        job_id, live=status["remove_names"], web=status["web_remove_names"])
                    if not updated or updated.live_help_at != consent.live_help_at:
                        status["live"] = None
                        status.pop("live_help")
                        return status
                    consent = updated
                if self._names_problem and status["remove_names"]:
                    status["names_problem"] = self._names_problem
                if self._names_problem and status["web_remove_names"]:
                    status["web_names_problem"] = self._names_problem
            status["consent_revision"] = consent.revision
            status["help_revision"] = consent.live_help_at
            status["help_seconds"] = max(0, status.get("seconds", 0) - self._help_since.get(job_id, 0))
            status["claude_problem"] = self._claude_problem
            status["card_busy"] = self._card_busy.locked()
            if (self._card_phase and consent.live_help_allowed
                    and self._card_phase[:2] == (job_id, consent.live_help_at)):
                status["card_phase"] = self._card_phase[2]
            status["cards"] = [c.shown for c in self.cards.get(job_id, [])
                               if consent.live_help_allowed and c.revision == consent.live_help_at]
        elif job_id:
            status["live"] = None
        return status

    # ----- live help: cards and web search --------------------------------
    def live_help_ask(self, job_id: str, generation: int | None,
                      ticked: list[tuple[str, int]], question: str = "", span: str = "",
                      follow: str = "", expected: str | None = None) -> dict[str, Any]:
        """Only the card id comes from the page. Recover earlier turns here, before restoration."""
        revision = self.live_help_allowed(job_id)
        if not expected or revision != expected:
            raise RequestError("Live help changed. Reload the page and check the answer.", 409)
        if len(question) > cards.MAX_QUESTION_CHARS or "\x00" in question:
            raise RequestError("Use up to 500 characters for your question.")
        try:
            question.encode("utf-8")
        except UnicodeError:
            raise RequestError("Check the text of your question.") from None
        question = question.strip()
        span = span or ("600" if question else "90")
        if span not in ("90", "600", "all") or (follow and not question):
            raise RequestError("Choose a range and type a question for a follow-up.")
        remove = self._remove_names(job_id)
        finder = self._name_finder() if remove else None
        seconds = float("inf") if span == "all" else float(span)
        lines, heard, clipped = self._allowed_lines(job_id, seconds)
        if not lines:
            raise RequestError(NO_LIVE_TEXT if self.config.live.enabled else LIVE_TEXT_OFF, 409)
        history = self._history(job_id, revision, generation, follow) if follow else ()
        # A longer range must not move keyword search to the start of the call.
        words = question or " ".join(line.text for line in lines
                                     if line.start >= heard - cards.ASK_SECONDS)
        found, held = self._desk().passages_for_ask(generation, words, ticked)
        command = self._claude(cards.CARD_PROMPT)
        timeout = self.config.live_help.card_timeout_seconds
        send = self._guarded(job_id, revision, command, timeout, generation, remove_names=remove,
                             passages=found)
        return self._card(job_id, revision, lambda: cards.ask_card(
            lines, found, finder, send, held, question=question, history=history, span=span, clipped=clipped),
            generation, filtering=remove)

    def _history(self, job_id: str, revision: str, generation: int | None,
                 follow: str) -> cards.History:
        with self._cards_lock:
            for entry in self.cards.get(job_id, []):
                if entry.shown["id"] != follow or not entry.history or entry.revision != revision:
                    continue
                # Removal and package end clear these cards under this same lock.
                # Only additions can carry a package card into a newer generation.
                if entry.generation == generation or (
                        entry.generation is not None and generation is not None
                        and self._desk().current(generation)):
                    return entry.history
        raise RequestError("That card is no longer available. Ask a new question.", 409)

    def live_help_web_words(self, job_id: str) -> dict[str, Any]:
        """Search words proposed from the last question, on this computer, without Claude."""
        revision = self.live_help_allowed(job_id)
        finder = self._name_finder() if self._remove_names(job_id, web=True) else None
        lines, heard, _ = self._allowed_lines(job_id)
        private = self._private_words()
        try:
            words, removed = cards.propose_words(lines, heard, finder, private)
        except DeidentifyError:
            raise RequestError("no proposal: the text could not be filtered reliably", 500) from None
        if revision != self.live_help_allowed(job_id):
            raise RequestError("live help changed", 409)
        return {"words": words, "removed": removed, "revision": revision}

    def live_help_web(self, job_id: str, words: str, confirm: str = "", expected: str = "") -> dict[str, Any]:
        """A web search with exactly the words the user confirmed. A private word needs a second
        press, which must carry the one-use confirmation for exactly these words."""
        revision = self.live_help_allowed(job_id)
        if not expected or revision != expected:
            raise RequestError("Live help changed. Check the answer for this call.", 409)
        finder = self._name_finder() if self._remove_names(job_id, web=True) else None
        remove = finder is not None
        normalized = " ".join(words.split())
        try:
            flagged = cards.private_in(normalized, finder, self._private_words())
        except DeidentifyError:
            raise RequestError("nothing was sent: the text could not be filtered reliably", 500) from None
        if flagged:
            with self._cards_lock:
                if not self._still_allowed(job_id, revision, None):
                    raise RequestError("live help changed", 409)
                pending, self._web_confirm = self._web_confirm, None
                if not (confirm and pending is not None
                        and secrets.compare_digest(confirm, pending[0])
                        and pending[1:] == (job_id, revision, normalized, remove)):
                    token = secrets.token_urlsafe(16)
                    self._web_confirm = (token, job_id, revision, normalized, remove)
                    return {"private": flagged, "confirm": token}
        settings = self.config.live_help
        command = self._claude(cards.WEB_PROMPT, WEB_TOOL)
        send = self._guarded(job_id, revision, command, settings.web_timeout_seconds,
                             remove_names=remove, web=True)
        return self._card(job_id, revision, lambda: cards.web_card(
            normalized, send, remove_names=remove, private_confirmed=bool(flagged)))

    def _claude(self, prompt: str, tool: str | None = None) -> list[str]:
        """How Claude is called for a card. Without the program, the page says so."""
        try:
            return claude_cli.isolated_command(self.config.claude, prompt,
                                               self.config.live_help.card_model, tool=tool)
        except claude_cli.ClaudeError as error:
            raise RequestError(f"no card, nothing was sent: {error}", 502) from None

    def _guarded(self, job_id: str, revision: str, command: list[str],
                 timeout: float, generation: int | None = None, *,
                 remove_names: bool, web: bool = False,
                 passages: list[Any] | None = None) -> Callable[[str], str]:
        """The call to Claude, which checks once more, right before anything leaves, that the
        call still runs and the same yes holds: cleaning takes seconds, and the user may have
        pressed Off or Stop meanwhile. Stop never waits for Claude."""
        @contextmanager
        def start() -> Iterator[None]:
            with self._cards_lock:
                if passages and not self._desk().still_in_package(passages):
                    raise _Withdrawn()
                if not remove_names and self._remove_names(job_id, web=web):
                    raise RequestError("The name setting changed. Nothing was sent. Try again.", 409)
                with self.spool.consent.locked(job_id):
                    if not self._still_allowed(job_id, revision, generation, remove_names, web):
                        raise _Withdrawn()
                    self._card_phase = (job_id, revision, "claude")
                    yield

        def send(message: str) -> str:
            return self.call_claude(command, message, timeout, guard=start())
        return send

    def _card(self, job_id: str, revision: str, make: Callable[[], cards.Card],
              generation: int | None = None, *, filtering: bool = False) -> dict[str, Any]:
        if not self._card_busy.acquire(blocking=False):
            raise RequestError("a card is being written; wait for it", 409)
        try:
            if filtering:
                with self._cards_lock:
                    self._card_phase = (job_id, revision, "filter")
            card = make()
        except _Withdrawn:
            raise RequestError("nothing was sent: the call or package ended or live help was switched off",
                               409) from None
        except DeidentifyError:
            raise RequestError("nothing was sent: the text could not be filtered reliably", 500) from None
        except (claude_cli.ClaudeError, cards.CardError) as error:
            raise RequestError(f"no card: {error}", 502) from None
        finally:
            with self._cards_lock:
                self._card_phase = None
                self._card_busy.release()
        shown = dict(card.shown(), id=uuid.uuid4().hex, at=datetime.now(timezone.utc).isoformat())
        with self._cards_lock:  # the same lock as the end of the recording: never one after it
            if not self._still_allowed(job_id, revision, generation):
                raise RequestError("the card came too late: the call ended or live help changed",
                                   409)
            entry = _StoredCard(shown, card.history, generation, revision)
            self.cards.setdefault(job_id, []).insert(0, entry)
            del self.cards[job_id][MAX_CARDS:]
        return shown

    def recording_ended(self, job_id: str) -> None:
        """After every recording, saved or not: its cards and the package end with it."""
        with self._cards_lock:
            self.cards.pop(job_id, None)
            self._help_since.pop(job_id, None)
            self._web_confirm = None
        if self.live_help is not None:
            self.live_help.dispose("The package ended with the recording. Nothing of it is kept.")

    def _allowed_lines(self, job_id: str, seconds: float = cards.ASK_SECONDS
                       ) -> tuple[list[Any], float, bool]:
        with self._cards_lock:
            lines, heard = self._recorder().recent_lines(job_id, seconds)
            boundary = max(self._help_since.get(job_id, 0.0), heard - seconds)
        return [line for line in lines if line.start >= boundary], heard, boundary > 0

    def _private_words(self) -> cards.PrivateWords:
        try:
            return self._desk().private_words()
        except DeskError as error:  # without the client list, no web search
            raise RequestError(f"no web search: {error}", 409) from None

    def _desk(self) -> Desk:
        if self.live_help is None:
            raise RequestError(LIVE_HELP_OFF, 404)
        return self.live_help

    def _load_names(self) -> None:
        try:
            self._names = names.LocalNameFinder(local_only=True)
            self._names_problem = ""
        except names.MissingModel:
            self._names_problem = NO_NAMES
        except Exception:  # native libraries can fail in several ways
            self._names_problem = BAD_NAMES
        finally:
            self._loading.release()

    def _preload(self, remove_names: bool) -> None:
        try:
            claude_cli.resolve_executable(self.config.claude.command[0])
            self._claude_problem = ""
        except claude_cli.ClaudeError:
            self._claude_problem = "Claude is missing. Install Claude Code and sign in."
        if (not remove_names or self.live_help is None or self._names is not None
                or not self._loading.acquire(False)):
            return
        self._names_problem = ""
        try:
            threading.Thread(target=self._load_names, daemon=True).start()
        except RuntimeError:
            self._names_problem = BAD_NAMES
            self._loading.release()

    def _name_finder(self) -> NameFinder:
        if self._names is None:
            # Tried again after a problem: a download can end during the call.
            if not self._loading.acquire(False):
                raise RequestError("The name model is loading. Try again in a moment.", 409)
            self._load_names()
        if self._names is None:
            raise RequestError(self._names_problem, 409)
        return self._names

    def devices(self) -> dict[str, Any]:
        return {side: [{"id": d.id, "name": d.name, "default": d.default} for d in found]
                for side, found in self._recorder().devices().items()}

    def start_recording(self, state: str, remark: str, summary: bool,
                        chosen: dict[str, str], live_help: str = "off",
                        live_help_note: str = "", sequence: str = "",
                        *, question: Callable[[], bool] | None = None, shown: str = "",
                        summary_remove_names: bool = True, live_help_remove_names: bool = True,
                        web_remove_names: bool = True) -> str:
        with self._cards_lock:
            override = self.live_help.name_override() if self.live_help else None
            consent = self._confirmation(state, remark, summary, summary_remove_names, override)
            if question is not None:
                # The small window names no second computer and no notes folder, so a yes
                # there allows neither. That work is held until the page has asked.
                consent = replace(consent, audio_destination="", note_destination="")
            else:
                self._check_overview(shown, consent)
            choice = _live_help_choice(live_help)
            if choice is not LiveHelp.OFF:
                web = web_remove_names is not False or current_privacy(self.config).web_remove_names
                live = live_help_remove_names is not False or consent.call_remove_names
                consent = replace(consent, live_help=choice, live_help_at=consent.at,
                                  live_help_remove_names=live, web_remove_names=web,
                                  live_help_note=clean_remark(live_help_note))
            if question is None:
                job = self._recorder().start(consent, chosen, sequence)
            else:
                job = self._recorder().start(consent, chosen, sequence, question=question)
        if consent.live_help_allowed:
            self._preload(consent.live_help_remove_names)
        return job

    def set_live_help(self, job_id: str, choice: str, note: str, *, consent_revision: str = "",
                      live_help_remove_names: bool = True, web_remove_names: bool = True) -> dict[str, Any]:
        """One tap during the call: live help for the recording the page shows, with a note."""
        self._require_running(job_id)

        def check(current: Consent | None) -> None:
            if not current or current.revision != consent_revision:
                raise RequestError("Consent changed. Reload the page and check the answer.", 409)

        with self._cards_lock:  # a card on its way checks against this before it is sent
            choices = self._choices()
            changed = self.spool.consent.set_live_help(
                job_id, _live_help_choice(choice), note, check=check,
                remove_names=live_help_remove_names is not False or choices["live_help_remove_names"],
                web_remove_names=web_remove_names is not False or choices["web_remove_names"])
            self._web_confirm = None
            self.cards.pop(job_id, None)
            self._help_since[job_id] = self._recorder().reset_help(job_id, changed.live_help_allowed)
        if changed.live_help_allowed:
            self._preload(changed.live_help_remove_names)
        return {"choice": str(changed.live_help), "note": changed.live_help_note}

    def running_job(self) -> str | None:
        """The recording now running or paused, if any."""
        if self.recorder is None:
            return None
        status = self.recorder.status()
        return status.get("job_id") if status.get("state") in ("recording", "paused") else None

    def _require_running(self, job_id: str) -> None:
        if not job_id or self.running_job() != job_id:
            raise RequestError("this is not the recording that is running; the page now shows "
                               "the current one", 409)

    def live_help_allowed(self, job_id: str) -> str:
        """The answer's revision (when it was given) for the recording the page shows, if it is
        running and its live-help answer is a yes; else a refusal to show."""
        self._require_running(job_id)
        consent = self.spool.consent.get(job_id)
        if consent is None or not consent.live_help_allowed:
            raise RequestError("live help is off for this call; pick a yes in the recording "
                               "panel first", 409)
        return consent.live_help_at

    def _still_allowed(self, job_id: str, revision: str, generation: int | None,
                       filtered: bool = True, web: bool = False) -> bool:
        """The same recording runs and the same yes holds: switched off and on again is not it."""
        consent = self.spool.consent.get(job_id)
        if not consent or not consent.live_help_allowed or consent.live_help_at != revision:
            return False
        if not filtered and (consent.web_remove_names if web else consent.live_help_remove_names):
            return False
        return ((generation is None or self._desk().current(generation))
                and self.running_job() == job_id)

    def _recorder(self) -> Recorder:
        if self.recorder is None:
            raise RequestError(self.no_recorder_reason, 409)
        return self.recorder

    def change_device(self, job_id: str, side: str, device_id: str) -> None:
        self._recorder().change_device(job_id, side, device_id)

    def pause_recording(self, job_id: str) -> None:
        self._recorder().pause(job_id=job_id)

    def resume_recording(self, job_id: str, pause_id: str) -> None:
        self._recorder().resume(job_id=job_id, pause_id=pause_id)

    def answer_notice(self, job_id: str, token: str, choice: str) -> None:
        self._recorder().answer_notice(job_id, token, choice)

    def stop_recording(self, job_id: str) -> None:
        self._recorder().stop(job_id=job_id)

    def recording_saved(self, job_id: str) -> None:
        # Cards and the package end in recording_ended, which runs after every recording.
        try:
            self._process_if_allowed(job_id)
        except KeyError:
            pass  # deleted while it was being recorded

    # ----- changing ------------------------------------------------------
    def import_upload(self, stream: BinaryIO, length: int, name: str, state: str, remark: str,
                      summary: bool, modified_ms: float | None, *, shown: str = "",
                      summary_remove_names: bool = True) -> dict[str, Any]:
        """Store an uploaded recording. ``state`` may be empty: it is then held."""
        suffix = Path(name).suffix.lower()
        if suffix not in AUDIO_EXTENSIONS:
            raise RequestError("this is not a recording the program can read "
                               f"({', '.join(sorted(AUDIO_EXTENSIONS))})", 415)
        consent = self._confirmation(state, remark, summary, summary_remove_names) if state else None
        self._check_overview(shown, consent)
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

    def confirm(self, job_id: str, state: str, remark: str, summary: bool, *,
                summary_remove_names: bool = True, shown: str = "") -> None:
        answer = self._confirmation(state, remark, summary, summary_remove_names)
        check = _require_shown(job_id, shown, answer.audio_destination, answer.note_destination,
                               answer.summary_destination if answer.summary else self.config.summary_recipient)
        self.spool.confirm_consent(job_id, answer, check=check)
        self._process_if_allowed(job_id)

    def confirm_destinations(self, job_id: str, state: str, remark: str, shown: str) -> None:
        answer = self._confirmation(state, remark, False)
        check = _require_shown(job_id, shown, answer.audio_destination, answer.note_destination,
                               self.config.summary_recipient)
        self.spool.load(job_id)
        self.spool.consent.confirm_destinations(job_id, answer, check=check)
        self._process_if_allowed(job_id)

    def set_summary(self, job_id: str, allowed: bool, *, shown: str = "",
                    summary_remove_names: bool = True) -> dict[str, Any]:
        """Switch the summary of one recording on, or off and remove it."""
        recipient = self.config.summary_recipient
        check = None
        if allowed:
            check = _require_shown(job_id, shown, self.config.audio_destination,
                                   self.config.note_destination, recipient)
            if not recipient:
                check(self.spool.consent.get(job_id))
                raise RequestError("summaries are switched off in the configuration file", 409)
        else:
            self.spool.load(job_id)
            self.spool.consent.set_summary(job_id, False)  # the mark first, then stop the work
            analysis = self.spool.load(job_id).stages.get("analysis")
            if analysis is not None and analysis.status is StageStatus.RUNNING:
                self.worker.stop_job(job_id)
                self.pipeline.recover_stages()
        finished = self.spool.set_summary(job_id, allowed, recipient, check=check,
                                          remove_names=summary_remove_names is not False,
                                          default=current_privacy(self.config).remove_names)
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
        with self._cards_lock:
            self.cards.pop(job_id, None)
            self._help_since.pop(job_id, None)
            if self._web_confirm and self._web_confirm[1] == job_id:
                self._web_confirm = None
        if self.recorder is not None:
            self.recorder.stop_job(job_id)
        self.worker.stop_job(job_id)

    def retry(self, job_id: str, stage: str) -> None:
        self.pipeline.retry(job_id, stage)
        self._process_if_allowed(job_id)

    def _confirmation(self, state: str, remark: str, summary: bool, shown: bool = True,
                      override: bool | None = None) -> Consent:
        try:
            return confirmed_now(ConsentState(state), remark, summary=summary, config=self.config,
                                 call_remove_names=override, summary_remove_names=shown is not False)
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


class _Withdrawn(Exception):
    """The call ended or live help changed before anything was sent."""


def _require_shown(job_id: str, shown: str, audio: str, note: str,
                   summary: str) -> Callable[[Consent | None], None]:
    """Bind the settings being saved now to the answer read under the consent lock."""
    def check(current: Consent | None) -> None:
        if shown != destinations_id(job_id, audio, note, summary, current):
            raise RequestError("The previous answer or a destination has changed. "
                               "Please check it again.", 409)
    return check


def _live_help_choice(value: str) -> LiveHelp:
    try:
        return LiveHelp(value)
    except ValueError:
        raise RequestError("say off, asked or already for live help") from None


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

LIVE_HELP_OFF = "live help is switched off; switch it on in Settings"
LIVE_TEXT_OFF = "this needs the live text; switch it on in Settings"
NO_LIVE_TEXT = ("There is no live text in this range after your latest yes. "
                "Wait for the next sentence or choose a longer range.")


def _desk(config: Config) -> Desk | None:
    settings = config.live_help
    if not settings.enabled or settings.rule_file is None:
        return None
    tickets = None
    if settings.plane_origin and settings.plane_workspace:
        tickets = plane_tickets(settings.plane_origin, settings.plane_workspace,
                                settings.plane_key_env, settings.plane_comments,
                                settings.plane_projects)
    return Desk(settings.rule_file, tickets, inbox=config.obsidian.inbox, recordings=config.runtime_root)


def live_help(service: Service, action: str, *args: Any) -> dict[str, Any]:
    """One desk action, with its refusal turned into an answer for the page."""
    if service.live_help is None:
        raise RequestError(LIVE_HELP_OFF, 404)
    try:
        return getattr(service.live_help, action)(*args)
    except DeskError as error:
        raise RequestError(str(error), error.status) from None
