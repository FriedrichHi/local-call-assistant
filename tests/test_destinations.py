"""A worker may read different settings from the page that collected consent."""
from dataclasses import replace

import pytest
from conftest import reconfirm

from local_call_assistant.cli import build_pipeline
from local_call_assistant.config import Config, ClaudeConfig, HermesConfig, HomeserverConfig
from local_call_assistant.consent import ConsentError, LiveHelp
from local_call_assistant.integrations import homeserver
from local_call_assistant.models import Attempt, StageStatus
from local_call_assistant.storage.consent_store import expect_revision
from local_call_assistant.web.service import Service


@pytest.mark.parametrize("stage", ["transcription", "analysis", "note"])
@pytest.mark.parametrize("legacy", [False, True])
def test_hold_destination_change(spool, recorded, stage, legacy, tmp_path):
    original = Config(spool.root, claude=ClaudeConfig(enabled=True))
    service = Service(original, build_pipeline(original), None)
    if not legacy:
        reconfirm(spool, recorded.job_id, service._confirmation("only-me", "", True))
    changed = replace(original, claude=ClaudeConfig(),
                      hermes=HermesConfig(True, "https://example.invalid"),
                      homeserver=HomeserverConfig(True, "second"),
                      transcription=replace(original.transcription, enabled=True),
                      obsidian=replace(original.obsidian, inbox=tmp_path / "drafts"))
    worker = build_pipeline(changed)
    for name in worker.handlers:
        if name == stage:
            break
        recorded.stage(name).status = StageStatus.DONE
    spool.save(recorded)
    sent = []
    worker.handlers = {name: lambda ctx: sent.append(ctx.audio_path) or {}
                       for name in worker.handlers}
    worker.process(recorded.job_id)
    assert not sent and spool.path_of(recorded).exists()
    reconfirm(spool, recorded.job_id, Service(changed, worker, None)._confirmation(
        "only-me", "", True))
    worker.process(recorded.job_id)
    assert sent


def test_withdraw_during_second_hash(spool, recorded, monkeypatch):
    cfg = Config(spool.root, homeserver=HomeserverConfig(True, "second"))
    cfg = replace(cfg, transcription=replace(cfg.transcription, enabled=True))
    pipeline = build_pipeline(cfg)
    reconfirm(spool, recorded.job_id, Service(cfg, pipeline, None)._confirmation(
        "only-me", "", False))
    sent = []

    def withdraw(audio):
        spool.consent.withdraw(recorded.job_id)
        return recorded.sha256

    monkeypatch.setattr(homeserver, "_sha256_of", withdraw)
    monkeypatch.setattr(homeserver, "_run", lambda *args, **kw: sent.append(True))
    pipeline.handlers["transcription"] = homeserver.homeserver_handler(
        cfg.transcription, cfg.homeserver, lambda name: name)
    pipeline.process(recorded.job_id)
    assert not sent and not spool.consent.is_confirmed(recorded.job_id)


def test_status_names_the_original_service_and_requires_consent_to_play(spool, recorded):
    from local_call_assistant.web.worker import Worker
    from local_call_assistant.web.service import RequestError

    cfg = Config(spool.root, hermes=HermesConfig(True, "https://example.invalid"))
    service = Service(cfg, build_pipeline(cfg), Worker(spool.root))
    recorded.stage("analysis").outputs["provider"] = "claude-cli"
    spool.save(recorded)
    job = service.job(recorded.job_id)
    assert job["summary_provider"] == "Claude"
    assert job["held_destination"] == "analysis"
    spool.consent.withdraw(recorded.job_id)
    with pytest.raises(RequestError):
        service.audio(recorded.job_id)
    assert spool.path_of(recorded).exists()


def test_same_provider_different_endpoint_is_held(spool, recorded):
    cfg = Config(spool.root, hermes=HermesConfig(True, "https://example.invalid/first"))
    consent = Service(cfg, build_pipeline(cfg), None)._confirmation("only-me", "", True)
    reconfirm(spool, recorded.job_id, consent)
    assert build_pipeline(cfg).held_destination(recorded) is None
    changed = replace(cfg, hermes=replace(cfg.hermes, base_url="https://example.invalid/second"))
    assert build_pipeline(changed).held_destination(recorded) == "analysis"


def test_worker_hold_is_visible_to_the_page_running_old_settings(spool, recorded):
    from local_call_assistant.web.worker import Worker

    old = Config(spool.root)
    page = Service(old, build_pipeline(old), Worker(spool.root))
    reconfirm(spool, recorded.job_id, page._confirmation("only-me", "", False))
    changed = replace(old, homeserver=HomeserverConfig(True, "second"),
                      transcription=replace(old.transcription, enabled=True))
    worker = build_pipeline(changed)
    worker.handlers["transcription"] = lambda ctx: pytest.fail("unapproved transfer")
    worker.process(recorded.job_id)
    assert page.job(recorded.job_id)["held_destination"] == "transcription"
    assert not spool.load(recorded.job_id).stage("transcription").attempts


def _window_yes(spool, recorded, tmp_path):
    """A recording after a yes in the small window: a notes folder is set up, not allowed yet."""
    from local_call_assistant.web.worker import Worker

    cfg = Config(spool.root, claude=ClaudeConfig(enabled=True))
    cfg = replace(cfg, obsidian=replace(cfg.obsidian, inbox=tmp_path / "drafts"),
                  homeserver=HomeserverConfig(True, "second"))
    service = Service(cfg, build_pipeline(cfg), Worker(spool.root))
    consent = service._confirmation("everyone-agreed", "asked at the start", False)
    reconfirm(spool, recorded.job_id, replace(consent, audio_destination="", note_destination=""))
    return service


def test_confirming_destinations_keeps_the_summary_and_live_help(spool, recorded, tmp_path):
    service, job = _window_yes(spool, recorded, tmp_path), recorded.job_id
    service.set_summary(job, True, shown=service.job(job)["destinations"])
    spool.consent.set_live_help(job, LiveHelp.ASKED, "by email", remove_names=False,
                                check=expect_revision(spool.consent.get(job)))
    summary = spool.root / "analysis" / f"{job}.json"
    summary.parent.mkdir(exist_ok=True)
    summary.write_text("{}", encoding="utf-8")
    before = spool.consent.get(job)
    assert before.needs_confirmation(service.config, "transcription")
    assert before.needs_confirmation(service.config, "note")

    service.confirm_destinations(job, "everyone-agreed", "", service.job(job)["destinations"])

    after = spool.consent.get(job)
    assert after == replace(before, at=after.at, audio_destination=service.config.audio_destination,
                            note_destination=service.config.note_destination)
    assert after.summary and after.live_help_allowed and summary.exists()
    assert build_pipeline(service.config).held_destination(recorded) is None


def test_destinations_need_a_standing_confirmation_and_an_answer(spool, recorded, tmp_path):
    service, job = _window_yes(spool, recorded, tmp_path), recorded.job_id
    with pytest.raises(ValueError):
        service.confirm_destinations(job, "", "", service.job(job)["destinations"])
    assert spool.consent.get(job).audio_destination == ""
    spool.consent.withdraw(job)
    with pytest.raises(ConsentError):
        service.confirm_destinations(job, "only-me", "", service.job(job)["destinations"])
    assert not spool.consent.is_confirmed(job)


@pytest.mark.parametrize("change", ["computer", "folder"])
@pytest.mark.parametrize("only", [True, False])
def test_an_open_page_cannot_allow_destinations_it_did_not_show(spool, recorded, tmp_path, change, only):
    from types import SimpleNamespace
    from local_call_assistant.web.server import Handler
    from local_call_assistant.web.service import RequestError

    before, job = _window_yes(spool, recorded, tmp_path), recorded.job_id
    shown = before.job(job)["destinations"]
    changed = (replace(before.config, homeserver=HomeserverConfig(True, "another")) if change == "computer"
               else replace(before.config, obsidian=replace(before.config.obsidian, inbox=tmp_path / "other")))
    after = Service(changed, build_pipeline(changed), before.worker)

    def post(destinations):
        body = {"state": "only-me", "destinations": destinations, **({"destinations_only": True} if only else {})}
        Handler.post_consent(SimpleNamespace(_body=lambda: body, _json=lambda data: None,
                                             server=SimpleNamespace(service=after)), job)

    kept = spool.consent.get(job)
    with pytest.raises(RequestError, match="check it again"):
        post(shown)
    with pytest.raises(RequestError, match="check it again"):
        post("")  # a page from before this check
    assert spool.consent.get(job) == kept
    post(after.job(job)["destinations"])
    assert not spool.consent.get(job).needs_confirmation(changed, "transcription")
    assert not spool.consent.get(job).needs_confirmation(changed, "note")


def test_confirming_destinations_needs_to_say_which(spool, recorded, tmp_path):
    from local_call_assistant.web.service import RequestError

    service = _window_yes(spool, recorded, tmp_path)
    with pytest.raises(RequestError):
        service.confirm_destinations(recorded.job_id, "only-me", "", "")


@pytest.mark.parametrize("only", [True, False])
def test_the_answer_that_is_saved_is_the_one_checked(spool, recorded, tmp_path, monkeypatch, only):
    service, job = _window_yes(spool, recorded, tmp_path), recorded.job_id
    shown, folder = service.job(job)["destinations"], service.config.note_destination
    # The folder's link changes right after the first look: what was checked is what is saved.
    folders = iter([folder])
    monkeypatch.setattr(Config, "note_destination",
                        property(lambda config: next(folders, str(tmp_path / "elsewhere"))))
    if only:
        service.confirm_destinations(job, "only-me", "", shown)
    else:
        service.confirm(job, "only-me", "", False, shown=shown)
    assert spool.consent.get(job).note_destination == folder


@pytest.mark.parametrize("stage", ["transcription", "note"])
def test_unmarked_record_holds_on_start_process_and_retry(spool, recorded, tmp_path, monkeypatch, capsys, stage):
    import json
    from argparse import Namespace
    from local_call_assistant import cli

    service, job = _window_yes(spool, recorded, tmp_path), recorded.job_id
    cfg = service.config
    old = replace(service._confirmation("only-me", "", True), live_help=LiveHelp.ASKED,
                  live_help_remove_names=False, web_remove_names=False)
    data = old.to_dict()
    data.pop("destinations_checked", None)
    spool.consent.path(job).write_text(json.dumps(data))
    assert spool.consent.get(job) == replace(old, audio_destination="", note_destination="")
    if stage == "note":
        recorded.stage("transcription").status = recorded.stage("analysis").status = StageStatus.DONE
        recorded.stage("transcription").outputs["transcript_json"] = "transcript.json"
    recorded.stage(stage).status = StageStatus.RUNNING
    recorded.stage(stage).attempts.append(Attempt(started_at=old.at))
    spool.save(recorded)
    sent = []
    pipeline = service.pipeline
    pipeline.handlers = {name: lambda ctx: sent.append(ctx.stage) or {} for name in pipeline.handlers}
    monkeypatch.setattr(cli, "build_pipeline", lambda config: pipeline)
    monkeypatch.setattr(service.worker, "add", pipeline.process)
    service.prepare()
    assert service.job(job)["held_destination"] == stage
    recovered = spool.load(job)
    assert recovered.stage(stage).attempts[-1].outcome == "interrupted" and not sent
    cli.cmd_retry(cfg, Namespace(job=job, stage=stage))
    assert f"held for {stage}" in capsys.readouterr().out
    spool.save(recovered)
    service.retry(job, stage)
    cli.cmd_process(cfg, Namespace(jobs=[job], home=None))
    message = capsys.readouterr().out
    assert f"held for {stage}" in message and "--destinations" in message and "--notes-folder" in message
    assert service.jobs()["jobs"][0]["held_destination"] == stage and not sent
    service.confirm_destinations(job, "only-me", "", service.job(job)["destinations"])
    assert sent == (["note"] if stage == "note" else ["transcription", "analysis", "note"])
    assert spool.consent.get(job) == replace(old, at=spool.consent.get(job).at)


@pytest.mark.parametrize("action", ["confirm", "destinations", "summary"])
@pytest.mark.parametrize("changed", ["missing", "recipient", "time", "withdrawn", "race"])
def test_approval_is_for_the_record_and_service_shown(spool, recorded, monkeypatch, action, changed):
    from contextlib import contextmanager
    from local_call_assistant.web.worker import Worker
    from local_call_assistant.web.service import RequestError

    cfg = Config(spool.root, claude=ClaudeConfig(enabled=True))
    service, job = Service(cfg, build_pipeline(cfg), Worker(spool.root)), recorded.job_id
    shown = "" if changed == "missing" else service.job(job)["destinations"]
    if changed == "recipient":
        service.config = replace(cfg, claude=replace(cfg.claude, command=("another",)))
    elif changed == "time":
        reconfirm(spool, job, replace(spool.consent.get(job), at="2026-01-01T10:00:00+00:00"))
    elif changed == "withdrawn":
        spool.consent.withdraw(job)
    elif changed == "race":
        store = service.spool.consent
        lock = store.locked

        @contextmanager
        def withdraw_first(key):
            spool.consent.withdraw(key)
            with lock(key):
                yield

        monkeypatch.setattr(store, "locked", withdraw_first)
    before = spool.consent.get(job)
    with pytest.raises(RequestError, match="check it again") as error:
        if action == "confirm":
            service.confirm(job, "only-me", "", True, shown=shown)
        elif action == "destinations":
            service.confirm_destinations(job, "only-me", "", shown)
        else:
            service.set_summary(job, True, shown=shown)
    assert error.value.status == 409
    if changed == "race":
        assert not spool.consent.is_confirmed(job)
    else:
        assert spool.consent.get(job) == before


def test_absent_record_cannot_replace_a_later_withdrawal(spool, recorded, tmp_path):
    from local_call_assistant.web.service import RequestError

    service, job = _window_yes(spool, recorded, tmp_path), recorded.job_id
    spool.consent.path(job).unlink()
    shown = service.job(job)["destinations"]
    service.confirm(job, "only-me", "", False, shown=shown)
    spool.consent.withdraw(job)
    with pytest.raises(RequestError, match="check it again"):
        service.confirm(job, "only-me", "", False, shown=shown)
    assert not spool.consent.is_confirmed(job)
    service.confirm(job, "only-me", "", False, shown=service.job(job)["destinations"])
    assert spool.consent.is_confirmed(job)


def test_summary_off_defeats_an_earlier_yes_even_after_a_round_trip(spool, recorded, tmp_path):
    from local_call_assistant.web.service import RequestError

    service, job = _window_yes(spool, recorded, tmp_path), recorded.job_id
    shown = service.job(job)["destinations"]
    service.set_summary(job, True, shown=shown)
    service.set_summary(job, False)
    with pytest.raises(RequestError) as error:
        service.set_summary(job, True, shown=shown)
    assert error.value.status == 409 and not spool.consent.get(job).summary


def test_revisions_survive_reload_and_legacy_content_and_change_on_identical_writes(spool, recorded):
    import json

    job = recorded.job_id
    path = spool.consent.path(job)
    legacy = json.loads(path.read_text())
    legacy.pop("revision", None)
    path.write_text(json.dumps(legacy))
    first = spool.consent.get(job).revision
    assert first and spool.consent.get(job).revision == first
    path.write_text(json.dumps(dict(legacy, remark="changed")))
    assert spool.consent.get(job).revision != first
    spool.consent.set_summary(job, False)
    second = json.loads(path.read_text())["revision"]
    spool.consent.set_summary(job, False)
    assert second != spool.consent.get(job).revision


def test_cli_destinations_only_preserves_other_answers(spool, recorded, tmp_path, monkeypatch, capsys):
    from local_call_assistant import cli

    service, job = _window_yes(spool, recorded, tmp_path), recorded.job_id
    monkeypatch.setattr(cli, "load_config", lambda *a: service.config)
    service.set_summary(job, True, shown=service.job(job)["destinations"])
    summary = spool.root / "analysis" / f"{job}.md"
    summary.parent.mkdir(exist_ok=True)
    summary.write_text("kept")
    before = spool.consent.set_live_help(job, LiveHelp.ASKED, "by email", remove_names=False,
                                         check=expect_revision(spool.consent.get(job)))
    args = ["consent", job, "--only-me", "--send-audio-to", "second"]
    folder = service.config.note_destination
    assert cli.main(args + ["--destinations"]) == 2
    assert cli.main(args + ["--destinations", "--notes-folder", folder + "other"]) == 2
    assert cli.main(args + ["--destinations", "--notes-folder", folder]) == 0
    out = capsys.readouterr().out
    assert folder in out and "second" in out
    after = spool.consent.get(job)
    assert after.note_destination == folder and after.audio_destination == "SSH second"
    assert replace(after, state=before.state, at=before.at, note_destination="", audio_destination="") == before
    assert summary.read_text() == "kept"
    assert cli.main(args) == 0
    assert not spool.consent.get(job).note_destination


def test_cli_cannot_replace_withdrawal_during_validation(spool, recorded, monkeypatch):
    from local_call_assistant import cli

    original = cli._confirmation

    def delayed(config, args):
        answer = original(config, args)
        spool.consent.withdraw(args.job)
        return answer

    monkeypatch.setattr(cli, "_confirmation", delayed)
    assert cli.main(["--home", str(spool.root), "consent", recorded.job_id, "--only-me"]) == 2
    assert not spool.consent.is_confirmed(recorded.job_id)


@pytest.mark.parametrize("positive", ["confirm", "destinations", "summary"])
def test_identical_off_invalidates_any_positive_answer(spool, recorded, tmp_path, positive):
    from local_call_assistant.web.service import RequestError

    service, job = _window_yes(spool, recorded, tmp_path), recorded.job_id
    shown = service.job(job)["destinations"]
    spool.set_summary(job, False)
    with pytest.raises(RequestError) as error:
        if positive == "confirm":
            service.confirm(job, "only-me", "", True, shown=shown)
        elif positive == "destinations":
            service.confirm_destinations(job, "only-me", "", shown)
        else:
            service.set_summary(job, True, shown=shown)
    assert error.value.status == 409


def test_cli_summary_on_is_checked_under_the_lock(spool, recorded, monkeypatch):
    from local_call_assistant import cli
    from local_call_assistant.storage.spool import RecordingSpool

    config = Config(spool.root, claude=ClaudeConfig(enabled=True))
    monkeypatch.setattr(cli, "load_config", lambda *args: config)
    original = RecordingSpool.set_summary

    def delayed(self, job, allowed, *args, **kwargs):
        spool.consent.set_summary(job, False)
        return original(self, job, allowed, *args, **kwargs)

    monkeypatch.setattr(RecordingSpool, "set_summary", delayed)
    assert cli.main(["summary", recorded.job_id, "--on"]) == 2
    assert not spool.consent.get(recorded.job_id).summary


def test_overview_binds_upload_and_manual_start_before_read_or_capture(tmp_path):
    from io import BytesIO
    from types import SimpleNamespace
    from local_call_assistant.config import ObsidianConfig
    from local_call_assistant.web.service import RequestError

    original = Config(tmp_path, obsidian=ObsidianConfig(tmp_path / "first"))
    worker = SimpleNamespace(busy_with=lambda: (None, []))
    service = Service(original, build_pipeline(original), worker)
    service.recorder = SimpleNamespace(start=lambda *args: pytest.fail("opened a device"))
    shown = service.jobs()["destinations"]
    stream = BytesIO(b"audio")
    for config in (replace(original, obsidian=ObsidianConfig(tmp_path / "other")),
                   replace(original, homeserver=HomeserverConfig(True, "second")),
                   replace(original, claude=ClaudeConfig(True))):
        service.config = config
        assert service.jobs()["destinations"] != shown
        for fields in ({}, {"shown": shown}):
            with pytest.raises(RequestError) as upload:
                service.import_upload(stream, 5, "clip.wav", "only-me", "", True, None, **fields)
            with pytest.raises(RequestError) as start:
                service.start_recording("only-me", "", True, {}, **fields)
            assert upload.value.status == start.value.status == 409
            assert stream.tell() == 0
