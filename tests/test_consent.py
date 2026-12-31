"""No recording without consent, no processing without it, and a way back."""

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import AGREED, FakeTranscriber, knows, reconfirm

from local_call_assistant.cli import main
from local_call_assistant.config import ObsidianConfig, TranscriptionConfig
from local_call_assistant.consent import Consent, ConsentError, ConsentState, confirmed_now
from local_call_assistant.integrations.analysis import prepare, write_analysis
from local_call_assistant.integrations.obsidian import note_handler
from local_call_assistant.models import JobStatus, Manifest, StageStatus
from local_call_assistant.processing import Pipeline, StageContext
from local_call_assistant.recording.session import RecordingSession
from local_call_assistant.storage import atomic as atomic_module
from local_call_assistant.storage import ingest as ingest_module
from local_call_assistant.storage import spool as spool_module
from local_call_assistant.storage.filelock import JobLock
from local_call_assistant.storage.ingest import ingest_directory, ingest_file
from local_call_assistant.storage.spool import RecordingSpool
from local_call_assistant.transcription import transcription_handler

WITHDRAWN = Consent(ConsentState.WITHDRAWN, "2026-12-12T00:00:00+00:00")


def _pipeline(spool: RecordingSpool, transcriber: FakeTranscriber | None = None,
              inbox: Path | None = None) -> Pipeline:
    return Pipeline(spool, {
        "transcription": transcription_handler(TranscriptionConfig(enabled=True),
                                               transcriber or FakeTranscriber()),
        "analysis": lambda context: write_analysis(
            context, "# Summary\nfine", prepare(context, knows()), "fake", None),
        "note": note_handler(ObsidianConfig(inbox=inbox)),
    }, max_attempts=3)


def _source(tmp_path: Path, name: str = "call.wav", data: bytes = b"imported audio") -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    os.utime(path, (0, 0))
    return path


def _files_of(spool: RecordingSpool, job_id: str, *folders: str) -> list[str]:
    return sorted(str(p.relative_to(spool.root)) for folder in folders
                  for p in (spool.root / folder).rglob(f"*{job_id}*"))


DERIVED = ("transcripts", "analysis")
EVERYTHING = (*DERIVED, "recordings", "manifests")


# ----- recording ------------------------------------------------------------

@pytest.mark.parametrize("consent", [None, WITHDRAWN, True, "everyone-agreed"])
def test_recording_does_not_start_without_consent(tmp_path: Path, consent: object) -> None:
    spool = RecordingSpool(tmp_path)
    for start in (RecordingSession(spool).start, spool.start):
        with pytest.raises(ConsentError):
            start(sample_rate=16_000, channels=1, consent=consent)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


def test_a_mark_is_not_a_confirmation(spool: RecordingSpool, recorded: Manifest) -> None:
    with pytest.raises(ConsentError):
        confirmed_now(ConsentState.WITHDRAWN)
    with pytest.raises(ConsentError):
        spool.consent.confirm(recorded.job_id, WITHDRAWN)


def test_consent_survives_a_crash_and_recovery(tmp_path: Path) -> None:
    owner = RecordingSpool(tmp_path)
    job_id = owner.start(sample_rate=16_000, channels=1, consent=AGREED).job_id
    owner._close(job_id)
    spool = RecordingSpool(tmp_path)
    assert [m.job_id for m in spool.recover_incomplete()] == [job_id]
    assert spool.consent.get(job_id) == AGREED


def test_withdrawal_from_elsewhere_stops_a_running_recording(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("local_call_assistant.storage.spool.FSYNC_INTERVAL_SECONDS", 0.0)
    recorder = RecordingSpool(tmp_path)
    job_id = recorder.start(sample_rate=16_000, channels=1, consent=AGREED).job_id
    recorder.append(job_id, b"\x01\x00" * 10)
    RecordingSpool(tmp_path).consent.withdraw(job_id)
    with pytest.raises(ConsentError, match="withdrawn"):
        recorder.append(job_id, b"\x02\x00" * 10)
    assert recorder.finalize(job_id).audio_bytes == 20  # what was agreed to is kept, but held


def test_deleting_a_running_recording_leaves_nothing_once_it_stops(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("local_call_assistant.storage.spool.LOCK_WAIT_SECONDS", 0.05)
    recorder = RecordingSpool(tmp_path)
    job_id = recorder.start(sample_rate=16_000, channels=1, consent=AGREED).job_id
    recorder.append(job_id, b"\x01\x00" * 10)
    assert RecordingSpool(tmp_path).delete(job_id) is False  # has to wait for the recorder
    recorder.finalize(job_id)
    assert _files_of(recorder, job_id, *EVERYTHING) == []


# ----- processing -----------------------------------------------------------

def test_nothing_runs_for_an_import_until_consent_is_confirmed(
        spool: RecordingSpool, tmp_path: Path) -> None:
    job_id = ingest_file(spool, _source(tmp_path)).job_id
    calls: list[str] = []
    handlers = {name: (lambda context, name=name: calls.append(name) or {})
                for name in ("transcription", "analysis", "note")}
    pipeline = Pipeline(spool, handlers, max_attempts=3)
    assert pipeline.process(job_id).stages == {}
    assert calls == []
    reconfirm(spool, job_id, AGREED)
    pipeline.process(job_id)
    assert calls == ["transcription", "analysis", "note"]


@pytest.mark.parametrize("content", ["", "{", "[]", "null", '{"state": "yes"}', '{"at": "x"}'])
def test_an_unreadable_consent_file_counts_as_not_confirmed(
        spool: RecordingSpool, recorded: Manifest, content: str) -> None:
    spool.consent.path(recorded.job_id).write_text(content, encoding="utf-8")
    transcriber = FakeTranscriber()
    _pipeline(spool, transcriber).process(recorded.job_id)
    assert transcriber.calls == 0


def test_manifests_from_before_consent_are_read_and_held(
        spool: RecordingSpool, recorded: Manifest) -> None:
    path = spool.manifest_path(recorded.job_id)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema_version"] == 2  # versions that know only 1 refuse it
    data["schema_version"] = 1
    path.write_text(json.dumps(data), encoding="utf-8")
    spool.consent.path(recorded.job_id).unlink()
    transcriber = FakeTranscriber()
    manifest = _pipeline(spool, transcriber).process(recorded.job_id)
    assert manifest.status is JobStatus.COMPLETE and transcriber.calls == 0


def test_the_note_shows_the_consent(spool: RecordingSpool, recorded: Manifest,
                                    tmp_path: Path) -> None:
    remark = 'Anna: "yes"\nstatus: final'
    reconfirm(spool, recorded.job_id, confirmed_now(ConsentState.EVERYONE_AGREED, remark))
    _pipeline(spool, inbox=tmp_path / "inbox").process(recorded.job_id)
    [note] = (tmp_path / "inbox").glob("*.md")
    front = note.read_text(encoding="utf-8").split("---")[1].splitlines()
    assert "consent: everyone-agreed" in front
    assert 'consent_remark: "Anna: \\"yes\\" status: final"' in front
    assert [line for line in front if line.startswith("status:")] == ["status: draft"]


# ----- withdrawal and deletion, also at the worst moment --------------------

def _mark(root: Path, job_id: str, action: str) -> None:
    """What another process does first: write the mark, without the job lock."""
    store = RecordingSpool(root).consent
    store.withdraw(job_id) if action == "withdraw" else store.mark_deleted(job_id, ("x",))


def _assert_gone(spool: RecordingSpool, job_id: str, action: str) -> None:
    if action == "delete":
        assert _files_of(spool, job_id, *EVERYTHING) == []
        return
    assert _files_of(spool, job_id, *DERIVED) == []
    manifest = spool.load(job_id)
    assert manifest.stages == {}
    assert spool.path_of(manifest).exists()  # held, not destroyed


SAVES_PER_RUN = 6  # three stages, each saved as running and as done


@pytest.mark.parametrize("action", ["withdraw", "delete"])
@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("nth", range(1, SAVES_PER_RUN + 1))
def test_mark_at_every_save_leaves_no_result(
        spool: RecordingSpool, recorded: Manifest, tmp_path: Path, action: str, when: str,
        nth: int, monkeypatch: pytest.MonkeyPatch) -> None:
    inbox, real_save, saves = tmp_path / "inbox", spool.save, []

    def save(manifest: Manifest) -> None:
        saves.append(1)
        if len(saves) == nth and when == "before":
            _mark(spool.root, recorded.job_id, action)
        real_save(manifest)
        if len(saves) == nth and when == "after":
            _mark(spool.root, recorded.job_id, action)

    monkeypatch.setattr(spool, "save", save)
    _pipeline(spool, inbox=inbox).process(recorded.job_id)
    assert len(saves) >= nth, "the mark was never set"
    _assert_gone(spool, recorded.job_id, action)
    # The note is written between saves 5 and 6: none may appear after the mark.
    assert len(list(inbox.glob("*.md"))) == (1 if nth == SAVES_PER_RUN else 0)


@pytest.mark.parametrize("action", ["withdraw", "delete"])
def test_mark_while_a_stage_runs(spool: RecordingSpool, recorded: Manifest, action: str) -> None:
    class MarkedWhileTranscribing(FakeTranscriber):
        def transcribe(self, audio_path: Path):
            _mark(spool.root, recorded.job_id, action)
            return super().transcribe(audio_path)

    calls: list[StageContext] = []
    pipeline = _pipeline(spool, MarkedWhileTranscribing())
    pipeline.handlers["analysis"] = lambda context: calls.append(context) or {}
    pipeline.process(recorded.job_id)
    assert calls == []
    _assert_gone(spool, recorded.job_id, action)


@pytest.mark.parametrize("action", ["withdraw", "delete"])
def test_mark_during_retry_is_not_undone_by_its_save(
        spool: RecordingSpool, recorded: Manifest, action: str,
        monkeypatch: pytest.MonkeyPatch) -> None:
    pipeline = _pipeline(spool, FakeTranscriber(failures=1))
    pipeline.process(recorded.job_id)
    real_save = spool.save
    monkeypatch.setattr(spool, "save", lambda manifest: (
        _mark(spool.root, recorded.job_id, action), real_save(manifest)))
    pipeline.retry(recorded.job_id, "transcription")
    monkeypatch.undo()
    _assert_gone(spool, recorded.job_id, action)


def test_withdrawn_then_confirmed_again_is_transcribed_again(
        spool: RecordingSpool, recorded: Manifest, tmp_path: Path) -> None:
    transcriber, inbox = FakeTranscriber(), tmp_path / "inbox"
    pipeline = _pipeline(spool, transcriber, inbox)
    pipeline.process(recorded.job_id)
    assert spool.withdraw_consent(recorded.job_id) is True
    _assert_gone(spool, recorded.job_id, "withdraw")
    [note] = inbox.glob("*.md")  # the user's file stays, and the manifest names it
    assert any(str(note) in line for line in spool.load(recorded.job_id).notes)
    pipeline.process(recorded.job_id)
    assert transcriber.calls == 1
    reconfirm(spool, recorded.job_id, AGREED)
    manifest = pipeline.process(recorded.job_id)
    assert transcriber.calls == 2
    assert manifest.stage("note").status is StageStatus.DONE
    assert list(inbox.glob("*.md")) == [note]


def test_confirming_again_first_finishes_an_interrupted_withdrawal(
        spool: RecordingSpool, recorded: Manifest) -> None:
    pipeline = _pipeline(spool)
    pipeline.process(recorded.job_id)
    spool.consent.withdraw(recorded.job_id)  # killed right after writing the mark
    reconfirm(spool, recorded.job_id, AGREED)
    _assert_gone(spool, recorded.job_id, "withdraw")


def test_a_withdrawn_job_cannot_be_confirmed_while_a_worker_has_it(
        spool: RecordingSpool, recorded: Manifest, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("local_call_assistant.storage.spool.LOCK_WAIT_SECONDS", 0.05)
    worker = JobLock(spool.lock_path(recorded.job_id))
    assert worker.acquire()
    try:
        assert spool.withdraw_consent(recorded.job_id) is False
        with pytest.raises(ConsentError, match="busy"):
            reconfirm(spool, recorded.job_id, AGREED)
        assert not spool.consent.is_confirmed(recorded.job_id)
    finally:
        worker.release()
    reconfirm(spool, recorded.job_id, AGREED)


def test_a_confirmation_cannot_overwrite_a_withdrawal_it_raced(
        spool: RecordingSpool, recorded: Manifest, monkeypatch: pytest.MonkeyPatch) -> None:
    real_get = spool.consent.get

    def get_then_withdraw(job_id: str) -> Consent | None:
        seen = real_get(job_id)
        monkeypatch.undo()
        RecordingSpool(spool.root).consent.withdraw(job_id)  # right after it was read
        return seen

    monkeypatch.setattr(spool.consent, "get", get_then_withdraw)
    with pytest.raises(ConsentError, match="just withdrawn"):
        reconfirm(spool, recorded.job_id, AGREED)
    assert not spool.consent.is_confirmed(recorded.job_id)


def test_files_in_use_on_windows_are_waited_for(
        spool: RecordingSpool, recorded: Manifest, monkeypatch: pytest.MonkeyPatch) -> None:
    real_replace, real_read = os.replace, Path.read_text
    refusals = {"replace": 3, "read": 3}

    def busy(kind: str) -> None:
        if refusals[kind]:
            refusals[kind] -= 1
            raise PermissionError(13, "file is in use")

    monkeypatch.setattr(atomic_module.os, "replace", lambda a, b: (busy("replace"), real_replace(a, b)))
    monkeypatch.setattr(Path, "read_text", lambda self, **k: (busy("read"), real_read(self, **k))[1])
    monkeypatch.setattr(atomic_module, "_is_windows", lambda: False)
    with pytest.raises(PermissionError):  # elsewhere it is a real refusal, reported at once
        spool.consent.withdraw(recorded.job_id)
    monkeypatch.setattr(atomic_module, "_is_windows", lambda: True)
    refusals.update(replace=3, read=3)
    spool.consent.withdraw(recorded.job_id)
    assert refusals == {"replace": 0, "read": 0}
    assert spool.consent.get(recorded.job_id).state is ConsentState.WITHDRAWN


def test_delete_removes_everything_and_is_final(spool: RecordingSpool, recorded: Manifest) -> None:
    _pipeline(spool).process(recorded.job_id)
    leftover = spool.root / "transcripts" / f".{recorded.job_id}.json.abc.tmp"
    leftover.write_text("a killed writer's temporary file", encoding="utf-8")
    assert spool.delete(recorded.job_id) is True
    assert _files_of(spool, recorded.job_id, *EVERYTHING) == []
    with pytest.raises(ConsentError, match="deleted"):
        spool.consent.confirm(recorded.job_id, AGREED)
    spool.consent.withdraw(recorded.job_id)
    assert spool.consent.get(recorded.job_id).state is ConsentState.DELETED


def test_deletion_stopped_at_any_point_is_finished_on_the_next_start(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Killed(BaseException):
        pass

    real_unlink = Path.unlink
    for survive in range(6):
        spool = RecordingSpool(tmp_path / str(survive))
        job_id = spool.start(sample_rate=16_000, channels=1, consent=AGREED).job_id
        spool.append(job_id, b"\x01\x00" * 10)
        spool.finalize(job_id)
        _pipeline(spool).process(job_id)
        removed: list[Path] = []

        def unlink(path: Path, missing_ok: bool = False) -> None:
            if len(removed) == survive:
                raise Killed
            removed.append(path)
            real_unlink(path, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", unlink)
        try:
            spool.delete(job_id)
        except Killed:
            assert spool.manifest_path(job_id).exists()  # removed last, so it is still seen
        monkeypatch.undo()
        RecordingSpool(spool.root).recover_incomplete()
        assert _files_of(spool, job_id, *EVERYTHING) == []


# ----- imports --------------------------------------------------------------

def test_a_deleted_file_is_not_imported_again(spool: RecordingSpool, tmp_path: Path) -> None:
    source = _source(tmp_path)
    job_id = ingest_file(spool, source).job_id
    spool.delete(job_id)
    [result] = ingest_directory(spool, tmp_path)
    assert (result.outcome, result.job_id) == ("deleted", job_id)
    assert list(spool.iter_manifests()) == []


def test_importing_the_same_file_again_does_not_change_its_consent(
        spool: RecordingSpool, tmp_path: Path) -> None:
    source = _source(tmp_path)
    job_id = ingest_file(spool, source).job_id
    again = ingest_file(spool, source, consent=AGREED)
    assert (again.outcome, again.job_id) == ("duplicate", job_id)
    assert not spool.consent.is_confirmed(job_id)


def _run_until_killed(root: Path, source: Path, where: str) -> None:
    """Import in a real process that kills itself at ``where``."""
    script = f"""
import os, signal, sys
from pathlib import Path
from local_call_assistant.storage import ingest
from local_call_assistant.storage.spool import RecordingSpool
def die(*a, **k): os._exit(9)
{where} = die
ingest.ingest_file(RecordingSpool(Path(sys.argv[1])), Path(sys.argv[2]))
"""
    done = subprocess.run([sys.executable, "-c", script, str(root), str(source)], timeout=60)
    assert done.returncode == 9


@pytest.mark.parametrize("where, survives", [("RecordingSpool.save", True),
                                             ("ingest.os.replace", False)])
def test_an_import_killed_halfway_leaves_nothing_unseen(
        tmp_path: Path, where: str, survives: bool) -> None:
    root, source = tmp_path / "runtime", _source(tmp_path)
    _run_until_killed(root, source, where)
    spool = RecordingSpool(root)
    assert len(list(spool.completed.iterdir())) == 1 and not list(spool.iter_manifests())
    deadline = time.monotonic() + 5  # Windows may release the dead process's lock late
    while list(spool.completed.iterdir()) and not list(spool.iter_manifests()):
        spool.recover_incomplete()
        assert time.monotonic() < deadline
    assert [m.source["original_sha256"] for m in spool.iter_manifests()] == (
        [ingest_module.sha256_of(source)] if survives else [])
    for manifest in spool.iter_manifests():
        assert not spool.consent.is_confirmed(manifest.job_id)
        assert spool.delete(manifest.job_id)
    assert list(spool.completed.iterdir()) == []


# ----- one bad job does not hide the others ---------------------------------

def test_damaged_manifests_are_reported_and_do_not_block(
        spool: RecordingSpool, recorded: Manifest, capsys: pytest.CaptureFixture[str]) -> None:
    bad = "0" * 32  # sorts before every real job
    for content in ("{", "[]", '{"schema_version": 2}', '{"schema_version": 99}'):
        spool.manifest_path(bad).write_text(content, encoding="utf-8")
        assert [m.job_id for m in spool.iter_manifests()] == [recorded.job_id]
        assert spool.damaged_jobs() == [bad]
        spool.recover_incomplete()
    assert main(["--home", str(spool.root), "status"]) == 0
    out = capsys.readouterr().out
    assert recorded.job_id in out and f"{bad}  damaged" in out
    assert spool.delete(bad)
    assert spool.damaged_jobs() == []


def test_a_recording_that_cannot_be_recovered_does_not_block_the_others(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    owner = RecordingSpool(tmp_path)
    jobs = sorted(owner.start(sample_rate=16_000, channels=1, consent=AGREED).job_id
                  for _ in range(2))
    for job_id in jobs:
        owner._close(job_id)
    spool = RecordingSpool(tmp_path)
    real_seal = spool._seal

    def seal(manifest: Manifest, status: JobStatus) -> Manifest:
        if manifest.job_id == jobs[0]:
            raise OSError("disk full")
        return real_seal(manifest, status)

    monkeypatch.setattr(spool, "_seal", seal)
    assert [m.job_id for m in spool.recover_incomplete()] == [jobs[1]]
    assert jobs[0] in caplog.text and "disk full" in caplog.text


# ----- commands -------------------------------------------------------------

def _lca(root: Path) -> Callable[..., int]:
    return lambda *args: main(["--home", str(root), *args])


def test_consent_and_delete_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    lca = _lca(tmp_path / "runtime")
    assert lca("ingest", str(_source(tmp_path))) == 0
    [job] = RecordingSpool(tmp_path / "runtime").iter_manifests()
    assert lca("status") == 0 and "consent=not-confirmed" in capsys.readouterr().out
    assert lca("consent", job.job_id, "--everyone-agreed", "--remark", "asked at the start") == 0
    assert lca("status") == 0 and "consent=everyone-agreed" in capsys.readouterr().out
    assert lca("consent", job.job_id, "--withdrawn") == 0
    assert "audio is still kept" in capsys.readouterr().out
    assert lca("delete", job.job_id) == 2  # nothing happens without --yes
    assert len(list(RecordingSpool(tmp_path / "runtime").iter_manifests())) == 1
    assert lca("delete", job.job_id, "--yes") == 0
    assert f"{job.job_id}: deleted" in capsys.readouterr().out
    assert lca("status") == 0 and job.job_id not in capsys.readouterr().out
    assert lca("delete", job.job_id, "--yes") == 0


def test_consent_is_confirmed_for_one_file_at_a_time(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    lca = _lca(tmp_path / "runtime")
    files = [str(_source(tmp_path, name, name.encode())) for name in ("a.wav", "b.wav")]
    assert lca("ingest", "--everyone-agreed", *files) == 2
    assert "one recording at a time" in capsys.readouterr().err
    assert list(RecordingSpool(tmp_path / "runtime").iter_manifests()) == []
    with pytest.raises(SystemExit):
        lca("ingest-dir", "--everyone-agreed", str(tmp_path))


@pytest.mark.parametrize("job_id", ["../config", "..", "", "A" * 32, "0" * 31, "0" * 32 + "\n"])
def test_only_job_ids_become_file_names(spool: RecordingSpool, job_id: str) -> None:
    for call in (spool.load, spool.delete, spool.withdraw_consent, spool.consent.get,
                 spool.consent.withdraw, spool.lock_path, spool.raw_path):
        with pytest.raises(KeyError, match="unknown job"):
            call(job_id)


# ----- from the code review: exception paths and honest messages -------------

@pytest.mark.parametrize("content", ["{", "[]", '{"schema_version": 2}'])
def test_a_damaged_manifest_with_a_mark_does_not_block_anything(
        tmp_path: Path, content: str, capsys: pytest.CaptureFixture[str]) -> None:
    spool = RecordingSpool(tmp_path)
    jobs = sorted(spool.start(sample_rate=16_000, channels=1, consent=AGREED).job_id
                  for _ in range(2))
    for job_id in jobs:
        spool._close(job_id)
    spool.consent.withdraw(jobs[0])
    spool.manifest_path(jobs[0]).write_text(content, encoding="utf-8")
    fresh = RecordingSpool(tmp_path)
    assert [m.job_id for m in fresh.recover_incomplete()] == [jobs[1]]
    assert main(["--home", str(tmp_path), "consent", jobs[0], "--withdrawn"]) == 0
    assert "consent withdrawn" in capsys.readouterr().out


def test_unreadable_stray_audio_does_not_block_recovery(
        spool: RecordingSpool, recorded: Manifest, monkeypatch: pytest.MonkeyPatch) -> None:
    stray = spool.completed / f"{'0' * 32}.wav"
    stray.write_bytes(b"x")
    other = spool.start(sample_rate=16_000, channels=1, consent=AGREED).job_id
    spool._close(other)
    real = Path.open

    def refuse(path: Path, *args: object, **kwargs: object):
        if path == stray:
            raise PermissionError(13, "no")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", refuse)
    assert [m.job_id for m in RecordingSpool(spool.root).recover_incomplete()] == [other]


@pytest.mark.parametrize("command", [("consent", "--withdrawn"), ("delete", "--yes")])
def test_clean_up_that_fails_is_not_reported_as_done(
        spool: RecordingSpool, recorded: Manifest, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str], command: tuple[str, str]) -> None:
    _pipeline(spool).process(recorded.job_id)
    transcript = spool.root / "transcripts" / f"{recorded.job_id}.json"
    real_unlink = Path.unlink

    def unlink(path: Path, missing_ok: bool = False) -> None:
        if path == transcript:
            raise PermissionError(13, "open in another program")
        real_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    lca = _lca(spool.root)
    assert lca(command[0], recorded.job_id, command[1]) == 1
    out = capsys.readouterr().out
    assert "not everything could be removed yet" in out and "lca recover" in out
    assert "are removed" not in out and ": deleted" not in out
    if command[0] == "consent":
        assert lca("consent", recorded.job_id, "--everyone-agreed", "--reconfirm") == 2
        assert "not finished" in capsys.readouterr().err
    capsys.readouterr()
    assert lca("recover") == 1  # says so for as long as it is not finished
    assert "not everything could be removed yet" in capsys.readouterr().out
    monkeypatch.undo()
    assert lca("recover") == 0
    _assert_gone(spool, recorded.job_id, "withdraw" if command[0] == "consent" else "delete")


def test_reconfirming_does_not_erase_a_newer_withdrawal(
        spool: RecordingSpool, recorded: Manifest, monkeypatch: pytest.MonkeyPatch) -> None:
    spool.withdraw_consent(recorded.job_id)
    real_apply = spool_module.apply_marks

    def apply_then_withdrawn_again(*args: object) -> None:
        real_apply(*args)
        RecordingSpool(spool.root).consent.withdraw(recorded.job_id)

    monkeypatch.setattr(spool_module, "apply_marks", apply_then_withdrawn_again)
    with pytest.raises(ConsentError, match="just withdrawn"):
        reconfirm(spool, recorded.job_id, AGREED)
    assert not spool.consent.is_confirmed(recorded.job_id)


def test_a_damaged_recording_is_not_imported_again_after_deletion(
        spool: RecordingSpool, tmp_path: Path) -> None:
    source = _source(tmp_path)
    job_id = ingest_file(spool, source).job_id
    spool.manifest_path(job_id).write_text("{", encoding="utf-8")
    assert spool.delete(job_id)
    assert ingest_file(spool, source).outcome == "deleted"


def test_an_unreadable_consent_file_stops_new_audio_and_preserves_previous_audio(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("local_call_assistant.storage.spool.FSYNC_INTERVAL_SECONDS", 0.0)
    spool = RecordingSpool(tmp_path)
    job_id = spool.start(sample_rate=16_000, channels=1, consent=AGREED).job_id
    spool.append(job_id, b"\x01\x00" * 10)
    spool.consent.path(job_id).write_text("{", encoding="utf-8")
    with pytest.raises(ConsentError):
        spool.append(job_id, b"\x01\x00" * 10)
    assert spool.finalize(job_id).audio_bytes == 20
    transcriber = FakeTranscriber()
    _pipeline(spool, transcriber).process(job_id)
    assert transcriber.calls == 0  # but it is not processed either


def test_messages_for_withdrawn_and_deleted_jobs(
        spool: RecordingSpool, recorded: Manifest, capsys: pytest.CaptureFixture[str],
        tmp_path: Path) -> None:
    (spool.root / "config.toml").write_text(
        f'[obsidian]\ninbox = "{(tmp_path / "inbox").as_posix()}"\n', encoding="utf-8")
    _pipeline(spool, inbox=tmp_path / "inbox").process(recorded.job_id)
    lca = _lca(spool.root)
    lca("consent", recorded.job_id, "--withdrawn")
    assert "still in your vault" in capsys.readouterr().out
    lca("process")
    assert "held: consent was withdrawn" in capsys.readouterr().out
    lca("status")
    assert "a note written earlier was left in place" in capsys.readouterr().out
    lca("delete", recorded.job_id, "--yes")
    capsys.readouterr()
    assert lca("consent", recorded.job_id, "--everyone-agreed") == 2
    assert "was deleted" in capsys.readouterr().err


def test_deletion_during_sealing_keeps_final_checksum_and_can_repeat(spool):
    job = spool.start(sample_rate=16000, channels=1, consent=AGREED).job_id
    spool.append(job, b"\x00\x01" * 100)
    spool.mark_deleted(job)
    final = spool.finalize(job)
    assert spool.delete(job) and spool.delete(job)
    assert spool.consent.find_deleted(final.sha256) == job


def test_cli_replacing_a_known_withdrawal_is_deliberate(spool, recorded, capsys):
    job = recorded.job_id
    spool.withdraw_consent(job)
    lca = _lca(spool.root)
    assert lca("consent", job, "--only-me") == 2
    assert "--reconfirm" in capsys.readouterr().err
    assert not spool.consent.is_confirmed(job)
    assert lca("consent", job, "--only-me", "--reconfirm") == 0
    assert spool.consent.is_confirmed(job)
