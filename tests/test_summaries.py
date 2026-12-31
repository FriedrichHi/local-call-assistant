"""Only cleaned text leaves this computer, only where allowed, and it can be taken back here."""

import json
import sys
import time
from pathlib import Path

import pytest
from conftest import AGREED, FakeTranscriber, knows, reconfirm

from local_call_assistant.cli import main
from local_call_assistant.config import ClaudeConfig, HermesConfig, ObsidianConfig, TranscriptionConfig
from local_call_assistant.consent import Consent, ConsentError, ConsentState, confirmed_now
from local_call_assistant.integrations import claude_cli, hermes
from local_call_assistant.integrations.obsidian import note_handler
from local_call_assistant.models import Manifest, StageStatus
from local_call_assistant.privacy import names as names_module
from local_call_assistant.privacy.deidentify import DeidentifyError
from local_call_assistant.processing import Pipeline
from local_call_assistant.storage.consent_store import expect_revision
from local_call_assistant.storage.filelock import JobLock
from local_call_assistant.storage.spool import RecordingSpool
from local_call_assistant.transcription import Segment, Transcript, transcription_handler

ANSWER = "## Summary\nAnna writes to [Email 1]. [Person 1] calls [Phone 1]."
CLEAN = "Anna here, write to [Email 1].\n[Person 1] has the number [Phone 1]."


class Talk(FakeTranscriber):
    def transcribe(self, audio_path: Path) -> Transcript:
        super().transcribe(audio_path)
        texts = (" Anna Müller here, write to anna@example.org.", " Brandt has the number 0171 5551234.")
        return Transcript(language="en", duration=9.0, model="fake", device="cpu", compute_type="int8",
                          segments=[Segment(i, i + 1.0, text) for i, text in enumerate(texts)])


class Service:
    """Stands in for Claude and Hermes: keeps what it was sent."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.got: list[str] = []
        self.meanwhile = lambda: None
        for module in (claude_cli, hermes):
            monkeypatch.setattr(module, "analyse", self._analyse)

    def _analyse(self, config: object, job_id: str, text: str, *, remove_names: bool, guard) -> str:
        assert remove_names
        with guard:
            self.got.append(text)
        self.meanwhile()
        return ANSWER


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> Service:
    return Service(monkeypatch)


def _pipeline(spool: RecordingSpool, inbox: Path | None = None, by: str = "claude",
              names=knows("Anna Müller", "Brandt")) -> Pipeline:
    analysis = (claude_cli.claude_handler(ClaudeConfig(enabled=True), names) if by == "claude"
                else hermes.analysis_handler(HermesConfig(enabled=True, base_url="https://example.invalid"), names))
    return Pipeline(spool, {"transcription": transcription_handler(TranscriptionConfig(enabled=True), Talk()),
                            "analysis": analysis, "note": note_handler(ObsidianConfig(inbox=inbox))}, 3)


def _analysis_files(spool: RecordingSpool) -> list[str]:
    folder = spool.root / "analysis"
    return sorted(p.name.split(".", 1)[1] for p in folder.iterdir()) if folder.is_dir() else []


# ----- what is sent -----------------------------------------------------------------

@pytest.mark.parametrize("by", ["claude", "hermes"])
def test_only_the_cleaned_text_is_sent_and_a_copy_is_kept(
        spool: RecordingSpool, recorded: Manifest, service: Service, by: str) -> None:
    _pipeline(spool, by=by).process(recorded.job_id)
    assert service.got == [CLEAN]
    folder = spool.root / "analysis"
    assert (folder / f"{recorded.job_id}.sent.txt").read_text(encoding="utf-8") == CLEAN + "\n"
    assert json.loads((folder / f"{recorded.job_id}.replaced.json").read_text(encoding="utf-8")) == {
        "[Email 1]": "anna@example.org", "[Phone 1]": "0171 5551234", "[Person 1]": "Brandt"}
    # What stays here is readable again.
    assert (folder / f"{recorded.job_id}.md").read_text(encoding="utf-8") == (
        "## Summary\nAnna writes to anna@example.org. Brandt calls 0171 5551234.\n")


def test_the_claude_program_itself_gets_nothing_else(
        spool: RecordingSpool, recorded: Manifest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record = tmp_path / "record.json"
    monkeypatch.setenv("FAKE_CLAUDE_RECORD", str(record))
    monkeypatch.setattr(claude_cli, "ENV_ALLOWLIST", claude_cli.ENV_ALLOWLIST | {"FAKE_CLAUDE_RECORD"})
    config = ClaudeConfig(enabled=True, command=(sys.executable, str(Path(__file__).with_name("fake_claude.py"))))
    pipeline = _pipeline(spool)
    pipeline.handlers["analysis"] = claude_cli.claude_handler(config, knows("Anna Müller", "Brandt"))
    assert pipeline.process(recorded.job_id).stage("analysis").status is StageStatus.DONE
    seen = json.loads(record.read_text(encoding="utf-8"))
    assert seen["stdin"].endswith(f"\n\n{CLEAN}")
    everything = json.dumps({k: seen[k] for k in ("argv", "stdin", "cwd")}, ensure_ascii=False)
    for secret in ("Müller", "Brandt", "anna@", "5551234"):
        assert secret not in everything


def _broken() -> None:
    raise DeidentifyError("the model that finds names could not be downloaded")


def _finds_nothing_reliable():
    def find(lines: list[str]) -> list[list[tuple[int, int]]]:
        raise RuntimeError("bad model")
    return find


@pytest.mark.parametrize("names", [_broken, _finds_nothing_reliable])
def test_without_reliable_cleaning_nothing_is_sent(
        spool: RecordingSpool, recorded: Manifest, service: Service, tmp_path: Path, names) -> None:
    inbox = tmp_path / "inbox"
    pipeline = _pipeline(spool, inbox, names=names)
    for _ in range(4):
        manifest = pipeline.process(recorded.job_id)
    assert manifest.stage("analysis").status is StageStatus.FAILED
    assert (service.got, _analysis_files(spool), inbox.exists()) == ([], [], False)
    assert not pipeline.has_work(manifest)
    check = expect_revision(spool.consent.get(recorded.job_id))
    assert spool.set_summary(recorded.job_id, True, check=check) is True  # another try
    assert pipeline.has_work(spool.load(recorded.job_id))
    assert pipeline.process(recorded.job_id).stage("analysis").status is StageStatus.FAILED
    assert spool.load(recorded.job_id).stage("note").status is StageStatus.PENDING
    # Doing without a summary lets the note through.
    assert spool.set_summary(recorded.job_id, False) is True
    manifest = pipeline.process(recorded.job_id)
    assert manifest.stage("analysis").status is StageStatus.SKIPPED
    assert manifest.stage("note").status is StageStatus.DONE


def test_an_empty_transcript_is_not_sent(spool: RecordingSpool, recorded: Manifest, service: Service) -> None:
    pipeline = _pipeline(spool, names=_broken)
    pipeline.process(recorded.job_id)
    path = spool.root / spool.load(recorded.job_id).stage("transcription").outputs["transcript_json"]
    data = json.loads(path.read_text(encoding="utf-8"))
    data["segments"] = []
    path.write_text(json.dumps(data), encoding="utf-8")
    assert pipeline.process(recorded.job_id).stage("analysis").status is StageStatus.SKIPPED
    assert service.got == []


# ----- which recordings ----------------------------------------------------------------

def test_a_summary_needs_a_yes(spool: RecordingSpool, recorded: Manifest, service: Service) -> None:
    path = spool.consent.path(recorded.job_id)
    data = json.loads(path.read_text(encoding="utf-8"))
    for value in (False, None, "yes", 1):
        path.write_text(json.dumps({**data, "summary": value}), encoding="utf-8")
        assert spool.consent.get(recorded.job_id).summary is False
    del data["summary"]  # a file from before there was this question
    path.write_text(json.dumps(data), encoding="utf-8")
    manifest = _pipeline(spool, names=_broken).process(recorded.job_id)
    assert manifest.stage("transcription").status is StageStatus.DONE
    assert manifest.stage("analysis").status is StageStatus.SKIPPED
    assert "switched off for this recording" in manifest.stage("analysis").reason
    assert service.got == []
    assert confirmed_now(ConsentState.ONLY_ME).summary is False


@pytest.mark.parametrize("change", ["summary", "withdraw"])
def test_switched_off_while_names_are_taken_out(
        spool: RecordingSpool, recorded: Manifest, service: Service, change: str) -> None:
    def names():
        store = RecordingSpool(spool.root).consent
        store.set_summary(recorded.job_id, False) if change == "summary" else store.withdraw(recorded.job_id)
        return knows()()

    _pipeline(spool, names=names).process(recorded.job_id)
    assert (service.got, _analysis_files(spool)) == ([], [])


def test_switched_off_while_the_service_writes(
        spool: RecordingSpool, recorded: Manifest, service: Service, tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    service.meanwhile = lambda: RecordingSpool(spool.root).consent.set_summary(recorded.job_id, False)
    _pipeline(spool, inbox).process(recorded.job_id)
    assert _analysis_files(spool) == []
    assert spool.load(recorded.job_id).stage("analysis").status is StageStatus.SKIPPED
    [note] = inbox.glob("*.md")
    assert "Anna writes to" not in note.read_text(encoding="utf-8")


def test_switched_off_afterwards_and_on_again(
        spool: RecordingSpool, recorded: Manifest, service: Service, tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    pipeline = _pipeline(spool, inbox)
    pipeline.process(recorded.job_id)
    assert _analysis_files(spool) == ["md", "replaced.json", "sent.txt"]
    [note] = inbox.glob("*.md")
    before = note.read_text(encoding="utf-8")
    assert "Anna writes to" in before

    assert spool.set_summary(recorded.job_id, False) is True
    assert _analysis_files(spool) == []
    manifest = pipeline.process(recorded.job_id)
    assert manifest.stage("analysis").status is StageStatus.SKIPPED
    assert (spool.root / manifest.stage("transcription").outputs["transcript_json"]).exists()
    assert spool.consent.is_confirmed(recorded.job_id) and spool.path_of(manifest).exists()
    assert len(service.got) == 1

    assert spool.set_summary(recorded.job_id, True, check=expect_revision(spool.consent.get(recorded.job_id))) is True
    assert pipeline.process(recorded.job_id).stage("analysis").status is StageStatus.DONE
    assert len(service.got) == 2
    assert note.read_text(encoding="utf-8") == before  # the user's file is never rewritten


def test_an_unfinished_switch_off_is_finished_later(
        spool: RecordingSpool, recorded: Manifest, service: Service,
        monkeypatch: pytest.MonkeyPatch) -> None:
    _pipeline(spool).process(recorded.job_id)
    monkeypatch.setattr("local_call_assistant.storage.spool.LOCK_WAIT_SECONDS", 0.05)
    lock = JobLock(spool.lock_path(recorded.job_id))
    assert lock.acquire()
    assert RecordingSpool(spool.root).set_summary(recorded.job_id, False) is False
    assert spool.unfinished_clean_ups() == [recorded.job_id]
    lock.release()
    spool.recover_incomplete()
    assert spool.unfinished_clean_ups() == [] and _analysis_files(spool) == []


def test_switching_while_something_else_has_the_recording(
        spool: RecordingSpool, recorded: Manifest, monkeypatch: pytest.MonkeyPatch) -> None:
    running = spool.start(sample_rate=16_000, channels=1, consent=AGREED)  # holds its job
    other = RecordingSpool(spool.root)
    begun = time.monotonic()
    assert other.set_summary(running.job_id, False) is True  # nothing to remove, nothing to wait for
    assert other.set_summary(running.job_id, True, check=expect_revision(other.consent.get(running.job_id))) is True
    assert time.monotonic() - begun < 2
    monkeypatch.setattr("local_call_assistant.storage.spool.LOCK_WAIT_SECONDS", 0.05)
    spool.finalize(running.job_id)

    for status, finished in ((StageStatus.RUNNING, False), (StageStatus.PENDING, True)):
        manifest = spool.load(recorded.job_id)
        manifest.stage("analysis").status = status
        spool.save(manifest)
        lock = JobLock(spool.lock_path(recorded.job_id))
        assert lock.acquire()
        assert other.set_summary(recorded.job_id, False) is finished
        lock.release()
    manifest.stage("analysis").status = StageStatus.SKIPPED
    spool.save(manifest)
    assert lock.acquire()
    with pytest.raises(ConsentError, match="still busy"):
        other.set_summary(recorded.job_id, True, check=expect_revision(other.consent.get(recorded.job_id)))
    lock.release()


def test_confirming_again_without_a_summary_removes_it(
        spool: RecordingSpool, recorded: Manifest, service: Service) -> None:
    _pipeline(spool).process(recorded.job_id)
    reconfirm(spool, recorded.job_id, confirmed_now(ConsentState.EVERYONE_AGREED))
    assert _analysis_files(spool) == []


def test_only_a_confirmed_recording_has_this_switch(spool: RecordingSpool, recorded: Manifest) -> None:
    spool.withdraw_consent(recorded.job_id)
    for allowed in (True, False):
        with pytest.raises(ConsentError, match="not confirmed"):
            spool.set_summary(recorded.job_id, allowed)
    assert spool.consent.get(recorded.job_id).state is ConsentState.WITHDRAWN
    with pytest.raises(KeyError):
        spool.set_summary("0" * 32, False)


# ----- the command line --------------------------------------------------------------------

@pytest.fixture
def lca(spool: RecordingSpool, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    monkeypatch.setattr(names_module, "LocalNameFinder", knows("Anna Müller", "Brandt"))

    def run(*args: str) -> tuple[int, str, str]:
        code = main(["--home", str(spool.root), *args])
        output = capsys.readouterr()
        return code, output.out, output.err
    return run


def _enable_claude(spool: RecordingSpool) -> None:
    (spool.root / "config.toml").write_text("[claude]\nenabled = true\n", encoding="utf-8")


def _consent(spool: RecordingSpool, job_id: str) -> Consent:
    consent = spool.consent.get(job_id)
    assert consent is not None
    return consent


def test_consent_on_the_command_line_says_what_happens(
        spool: RecordingSpool, recorded: Manifest, lca) -> None:
    code, out, _ = lca("consent", recorded.job_id, "--everyone-agreed")
    assert code == 0 and "summary" not in out  # no service, so nothing to agree to
    assert _consent(spool, recorded.job_id).summary is False
    _enable_claude(spool)
    _, out, _ = lca("consent", recorded.job_id, "--everyone-agreed")
    assert not _consent(spool, recorded.job_id).summary
    _, out, _ = lca("consent", recorded.job_id, "--everyone-agreed", "--summary")
    assert "Claude gets the text right after" in out
    assert _consent(spool, recorded.job_id).summary is True
    _, out, _ = lca("consent", recorded.job_id, "--everyone-agreed", "--no-summary")
    assert "no summary is made" in out and _consent(spool, recorded.job_id).summary is False


def test_summary_switch_on_the_command_line(
        spool: RecordingSpool, recorded: Manifest, service: Service, lca) -> None:
    code, _, err = lca("summary", recorded.job_id, "--on")
    assert code == 2 and "no service for summaries" in err
    _pipeline(spool).process(recorded.job_id)
    assert lca("summary", recorded.job_id, "--off")[0] == 0
    assert _analysis_files(spool) == []
    _enable_claude(spool)
    assert lca("summary", recorded.job_id, "--on")[0] == 0
    assert spool.load(recorded.job_id).stage("analysis").status is StageStatus.PENDING


def test_preview_shows_what_would_be_sent_and_sends_nothing(
        spool: RecordingSpool, recorded: Manifest, service: Service, lca,
        monkeypatch: pytest.MonkeyPatch) -> None:
    code, _, err = lca("preview", recorded.job_id)
    assert code == 2 and "no transcript yet" in err
    spool.consent.set_summary(recorded.job_id, False)
    _pipeline(spool).process(recorded.job_id)
    code, out, err = lca("preview", recorded.job_id)
    assert (code, out) == (0, CLEAN + "\n") and "nothing was sent" in err
    assert (service.got, _analysis_files(spool)) == ([], [])
    spool.consent.withdraw(recorded.job_id)  # the clean-up has not come round yet
    code, out, err = lca("preview", recorded.job_id)
    assert code == 2 and out == "" and "withdrawn" in err


def test_preview_without_a_name_model(
        spool: RecordingSpool, recorded: Manifest, service: Service, lca,
        monkeypatch: pytest.MonkeyPatch) -> None:
    _pipeline(spool).process(recorded.job_id)
    monkeypatch.setattr(names_module, "LocalNameFinder", _broken)
    code, out, err = lca("preview", recorded.job_id)
    assert code == 2 and out == "" and "could not be downloaded" in err


def test_summary_withdrawn_during_discovery_never_starts(spool, recorded, monkeypatch):
    def discover(name):
        spool.consent.withdraw(recorded.job_id)
        return "fake"

    monkeypatch.setattr(claude_cli, "resolve_executable", discover)
    monkeypatch.setattr(claude_cli.subprocess, "Popen", lambda *a, **k: pytest.fail("launched"))
    _pipeline(spool).process(recorded.job_id)
    assert not spool.consent.is_confirmed(recorded.job_id)


@pytest.mark.parametrize("change", ["withdraw", "summary"])
def test_note_rechecks_after_lookup_and_render(spool, recorded, service, tmp_path, monkeypatch, change):
    from local_call_assistant.integrations import obsidian
    inbox = tmp_path / "drafts"

    def lookup(folder, job):
        if change == "withdraw":
            spool.consent.withdraw(job)
        else:
            spool.consent.set_summary(job, False)

    monkeypatch.setattr(obsidian, "existing_note", lookup)
    _pipeline(spool, inbox).process(recorded.job_id)
    notes = list(inbox.glob("*.md"))
    if change == "withdraw":
        assert not notes
    else:
        assert len(notes) == 1 and obsidian.NO_ANALYSIS in notes[0].read_text(encoding="utf-8")


def test_hermes_body_starts_under_lock_but_network_waits_do_not(spool, recorded, monkeypatch):
    from http import client

    job = recorded.job_id
    lock = JobLock(spool.consent.locks / f"{job}.consent.lock")
    events = []

    class Connection:
        def __init__(self, *args, **kwargs):
            self.sock = self

        def putrequest(self, method, path):
            assert method == "POST" and path == "/v1/chat/completions"

        def putheader(self, name, value):
            pass

        def endheaders(self):
            assert not lock.acquire()

        def connect(self):
            assert lock.acquire()
            lock.release()
            events.append("prepared")

        def setblocking(self, value):
            assert not value

        def send(self, body):
            assert not lock.acquire()
            events.append("start")
            return 1

        def settimeout(self, value):
            pass

        def sendall(self, body):
            assert lock.acquire()
            lock.release()
            events.append("rest")
            raise OSError

        def close(self):
            pass

    monkeypatch.setattr(client, "HTTPConnection", Connection)
    monkeypatch.setattr(client, "HTTPSConnection", Connection)
    monkeypatch.setenv(HermesConfig().api_key_env, "test-only")
    _pipeline(spool, by="hermes").process(job)
    assert events == ["prepared", "start", "rest"]


def test_lock_covers_launch_only(spool, recorded, monkeypatch):
    job = recorded.job_id
    lock = JobLock(spool.consent.locks / f"{job}.consent.lock")
    events = []

    class Child:
        returncode = 0

        def __init__(self, *args, **kwargs):
            assert not lock.acquire()
            events.append("launch")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def communicate(self, timeout):
            assert lock.acquire()
            lock.release()
            events.append("wait")
            return '{"result":"ok"}', ""

    monkeypatch.setattr(claude_cli, "resolve_executable", lambda name: "fake")
    monkeypatch.setattr(claude_cli.subprocess, "Popen", Child)
    _pipeline(spool).process(job)
    assert events == ["launch", "wait"]


def test_note_renders_again_if_summary_switched_off_during_render(
        spool, recorded, service, tmp_path, monkeypatch):
    from local_call_assistant.integrations import obsidian
    job = recorded.job_id
    lock = JobLock(spool.consent.locks / f"{job}.consent.lock")
    render, create = obsidian.render_note, obsidian.create_new_text
    attempts = []

    def interrupted(manifest, segments, analysis, transcript, consent):
        text = render(manifest, segments, analysis, transcript, consent)
        attempts.append(bool(analysis))
        if analysis:
            spool.consent.set_summary(job, False)
        return text

    def publish(path, text):
        assert not lock.acquire()
        return create(path, text)

    monkeypatch.setattr(obsidian, "render_note", interrupted)
    monkeypatch.setattr(obsidian, "create_new_text", publish)
    inbox = tmp_path / "drafts"
    _pipeline(spool, inbox).process(job)
    assert attempts == [True, False]
    [note] = inbox.glob("*.md")
    assert obsidian.NO_ANALYSIS in note.read_text(encoding="utf-8")


@pytest.mark.parametrize("withdraw", [False, True])
def test_hermes_rechecks_after_connect_before_headers(spool, recorded, monkeypatch, withdraw):
    import io
    from http import client

    sent = bytearray()

    class Socket:
        def setblocking(self, value):
            pass

        def settimeout(self, value):
            pass

        def sendall(self, data):
            sent.extend(data)

        def send(self, data):
            sent.extend(data)
            return len(data)

        def makefile(self, mode):
            return io.BytesIO(b'HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n'
                              b'{"choices":[{"message":{"content":"OK"}}]}')

        def close(self):
            pass

    def connect(connection):
        if withdraw:
            spool.consent.withdraw(recorded.job_id)
        connection.sock = Socket()

    monkeypatch.setattr(client.HTTPSConnection, "connect", connect)
    monkeypatch.setenv(HermesConfig().api_key_env, "test-only")
    result = _pipeline(spool, by="hermes").process(recorded.job_id)
    if withdraw:
        assert not sent and not spool.consent.is_confirmed(recorded.job_id)
    else:
        headers, body = sent.split(b"\r\n\r\n", 1)
        assert headers.startswith(b"POST /v1/chat/completions HTTP/1.1")
        assert json.loads(body)["messages"][1]["content"].endswith(CLEAN)
        assert result.stage("analysis").status == StageStatus.DONE
