"""A worker may read different settings from the page that collected consent."""
from dataclasses import replace

import pytest

from local_call_assistant.cli import build_pipeline
from local_call_assistant.config import Config, ClaudeConfig, HermesConfig, HomeserverConfig
from local_call_assistant.integrations import homeserver
from local_call_assistant.models import StageStatus
from local_call_assistant.web.service import Service


@pytest.mark.parametrize("stage", ["transcription", "analysis", "note"])
@pytest.mark.parametrize("legacy", [False, True])
def test_hold_destination_change(spool, recorded, stage, legacy, tmp_path):
    original = Config(spool.root, claude=ClaudeConfig(enabled=True))
    service = Service(original, build_pipeline(original), None)
    if not legacy:
        spool.confirm_consent(recorded.job_id, service._confirmation("only-me", "", True))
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
    spool.confirm_consent(recorded.job_id, Service(changed, worker, None)._confirmation(
        "only-me", "", True))
    worker.process(recorded.job_id)
    assert sent


def test_withdraw_during_second_hash(spool, recorded, monkeypatch):
    cfg = Config(spool.root, homeserver=HomeserverConfig(True, "second"))
    cfg = replace(cfg, transcription=replace(cfg.transcription, enabled=True))
    pipeline = build_pipeline(cfg)
    spool.confirm_consent(recorded.job_id, Service(cfg, pipeline, None)._confirmation(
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
    spool.confirm_consent(recorded.job_id, consent)
    assert build_pipeline(cfg).held_destination(recorded) is None
    changed = replace(cfg, hermes=replace(cfg.hermes, base_url="https://example.invalid/second"))
    assert build_pipeline(changed).held_destination(recorded) == "analysis"


def test_worker_hold_is_visible_to_the_page_running_old_settings(spool, recorded):
    from local_call_assistant.web.worker import Worker

    old = Config(spool.root)
    page = Service(old, build_pipeline(old), Worker(spool.root))
    spool.confirm_consent(recorded.job_id, page._confirmation("only-me", "", False))
    changed = replace(old, homeserver=HomeserverConfig(True, "second"),
                      transcription=replace(old.transcription, enabled=True))
    worker = build_pipeline(changed)
    worker.handlers["transcription"] = lambda ctx: pytest.fail("unapproved transfer")
    worker.process(recorded.job_id)
    assert page.job(recorded.job_id)["held_destination"] == "transcription"
    assert not spool.load(recorded.job_id).stage("transcription").attempts
