"""A worker may read different settings from the page that collected consent."""
from dataclasses import replace

import pytest

from local_call_assistant.cli import build_pipeline
from local_call_assistant.config import Config, ClaudeConfig, HermesConfig, HomeserverConfig
from local_call_assistant.consent import ConsentError, LiveHelp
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


def _window_yes(spool, recorded, tmp_path):
    """A recording after a yes in the small window: a notes folder is set up, not allowed yet."""
    from local_call_assistant.web.worker import Worker

    cfg = Config(spool.root, claude=ClaudeConfig(enabled=True))
    cfg = replace(cfg, obsidian=replace(cfg.obsidian, inbox=tmp_path / "drafts"),
                  homeserver=HomeserverConfig(True, "second"))
    service = Service(cfg, build_pipeline(cfg), Worker(spool.root))
    consent = service._confirmation("everyone-agreed", "asked at the start", False)
    spool.confirm_consent(recorded.job_id, replace(consent, audio_destination="", note_destination=""))
    return service


def test_confirming_destinations_keeps_the_summary_and_live_help(spool, recorded, tmp_path):
    service, job = _window_yes(spool, recorded, tmp_path), recorded.job_id
    service.set_summary(job, True)
    spool.consent.set_live_help(job, LiveHelp.ASKED, "by email", remove_names=False)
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
