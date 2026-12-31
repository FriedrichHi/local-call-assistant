"""Invented calls only. No provider, device, model or listening socket needed."""

import hashlib
import io
import json
import re
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import knows

from local_call_assistant import settings
from local_call_assistant.cli import build_pipeline, main
from local_call_assistant.config import PrivacyConfig, _from_dict, load_config
from local_call_assistant.consent import Consent
from local_call_assistant.integrations import analysis, claude_cli, hermes
from local_call_assistant.models import StageStatus
from local_call_assistant.privacy import deidentify as cleaning, names
from local_call_assistant.transcription import Segment, Transcript, transcription_handler
from local_call_assistant.web.service import Service
from local_call_assistant.web.worker import Worker

TEXT = ("Mira Vellum wrote to mira@example.org. Phone 0171 5551234. "
        "Visit 42 Cedar Street. See https://example.org/help?")
CLEAN = "Mira Vellum wrote to [Email 1]. Phone [Phone 1]. Visit [Address 1] See [Link 1]?"


def test_name_defaults_validate_and_save(tmp_path):
    before = load_config(tmp_path)
    assert before.privacy == PrivacyConfig(True, True)
    choices = {"remove_names": False, "web_remove_names": False}
    for key in choices:
        for bad in (0, 1, None, "true", []):
            with pytest.raises(ValueError):
                _from_dict(tmp_path, {"privacy": {key: bad}})
            with pytest.raises(settings.SettingsError):
                settings.changes_from({key: bad}, before)
    settings.save(tmp_path, settings.changes_from(choices, before))
    assert load_config(tmp_path).privacy == PrivacyConfig(False, False)
    assert "[privacy]" in (tmp_path / "config.toml").read_text()


def test_old_and_damaged_pins_are_strict():
    old = {"state": "only-me", "at": "then", "summary": True, "live_help": "asked"}
    pins = ("call_remove_names", "call_follows_default", "summary_remove_names",
            "live_help_remove_names", "web_remove_names")
    for key in pins:
        assert getattr(Consent.from_dict(old), key)
        for value in (None, "false", 0, [], {}, "unknown", True, False):
            record = Consent.from_dict({**old, key: value})
            assert getattr(record, key) is (value is not False)


def test_both_modes_repeat_contacts_and_fail_if_unsettled(monkeypatch):
    assert cleaning.deidentify(TEXT, None)[0] == CLEAN
    finder = knows("Mira Vellum")()
    assert cleaning.deidentify(TEXT, finder)[0] == CLEAN.replace("Mira Vellum", "Mira")
    monkeypatch.setattr(cleaning, "MAX_ROUNDS", 1)
    for mode in (finder, None):
        with pytest.raises(cleaning.DeidentifyError):
            cleaning.deidentify(TEXT, mode)


def test_read_aloud_words_match_beta_three():
    html = (Path(__file__).parents[1] / "src/local_call_assistant/web/static/page.html").read_bytes()
    quotes = re.findall(rb"<blockquote .*?</blockquote>", html)
    strict = [q for q in quotes if b"surnames" in q or b"Nachnamen" in q]
    # SHA-256 of the four unchanged blockquotes at a0913d5, in page order.
    assert len(strict) == 4 and hashlib.sha256(b"".join(strict)).hexdigest() == (
        "432f5a2f46a748cfa16c3e99f69b5382098adb3bdd87153d54d7b14e6ddcf307")
    for quote in strict:
        loose = quote.decode().replace("surnames and contact details first, but it can miss some.",
                                       "contact details first, but it can miss some. Names stay in.")
        loose = loose.replace("Nachnamen und Kontaktdaten heraus, kann aber welche übersehen.",
                              "Kontaktdaten heraus, kann aber welche übersehen. Namen bleiben drin.")
        assert loose.encode() in quotes


class Talk:
    def transcribe(self, audio_path: Path) -> Transcript:
        return Transcript("en", 3, [Segment(0, 3, TEXT)], "fake", "cpu", "int8")


def _service(root, provider="claude", *, live_help=False):
    config = _from_dict(root, {"privacy": {"remove_names": False}, provider: {"enabled": True},
                               "transcription": {"enabled": True}, "live_help": {"enabled": live_help}})
    pipeline = build_pipeline(config)
    pipeline.handlers["transcription"] = transcription_handler(config.transcription, Talk())
    made = Service(config, pipeline, Worker(root))
    made.incoming.mkdir(exist_ok=True)
    return made


def _upload(s, shown=False, state="only-me"):
    data = b"invented"
    return s.import_upload(io.BytesIO(data), len(data), "clip.wav", state, "", True, None,
                           summary_remove_names=shown, shown=s.overview_destinations())["job_id"]


@pytest.mark.parametrize("provider", ["claude", "hermes"])
def test_summary_contacts_no_finder_true_prompt_and_past_mode(tmp_path, monkeypatch, provider):
    s = _service(tmp_path, provider)
    job = _upload(s)
    sent = []
    monkeypatch.setattr(names, "LocalNameFinder", lambda: pytest.fail("loaded name model"))

    def send(config, job_id, text, *, remove_names, guard):
        sent.append((text, remove_names))
        return "Done"

    module = claude_cli if provider == "claude" else hermes
    monkeypatch.setattr(module, "analyse", send)
    stage = s.pipeline.process(job).stage("analysis")
    assert stage.status == StageStatus.DONE and sent == [(CLEAN, False)]
    assert stage.outputs["remove_names"] is False
    s.config = replace(s.config, privacy=PrivacyConfig())
    assert s.job(job)["sent_remove_names"] is False
    assert s.job(job)["summary_remove_names"] is True
    assert s.job(job)["sent"].strip() == CLEAN
    prompt = hermes.build_payload(s.config.hermes, job, CLEAN, False)["messages"][0]["content"]
    assert prompt == analysis.system_prompt(False) and "first name" not in prompt
    assert "Keep placeholders exactly as they are" in prompt
    manifest = s.spool.load(job)
    del manifest.stage("analysis").outputs["remove_names"]
    s.spool.save(manifest)
    assert s.job(job)["sent_remove_names"] is True


@pytest.mark.parametrize("shown", [True, False])
def test_later_confirmation_and_switch_use_displayed_choice(tmp_path, shown):
    s = _service(tmp_path)
    job = _upload(s, state="")
    s.confirm(job, "only-me", "", True, shown=s.job(job)["destinations"], summary_remove_names=shown)
    assert s.spool.consent.get(job).summary_remove_names is shown
    s.set_summary(job, False)
    s.set_summary(job, True, shown=s.job(job)["destinations"], summary_remove_names=not shown)
    assert s.spool.consent.get(job).summary_remove_names is not shown


@pytest.mark.parametrize("change_during_cleaning", [True, False])
def test_stricter_choice_survives_retry_with_loose_default(tmp_path, monkeypatch, change_during_cleaning):
    s = _service(tmp_path)
    job = _upload(s, shown=not change_during_cleaning)
    sent = []
    monkeypatch.setattr(claude_cli, "analyse", lambda *args, **kw: sent.append(args[2]) or "Done")
    monkeypatch.setattr(names, "LocalNameFinder", lambda: (_ for _ in ()).throw(names.MissingModel()))
    clean = analysis.deidentify

    def change(text, finder):
        result = clean(text, finder)
        (tmp_path / "config.toml").write_text("[privacy]\nremove_names=true")
        return result

    if change_during_cleaning:
        monkeypatch.setattr(analysis, "deidentify", change)
    assert s.pipeline.process(job).stage("analysis").status == StageStatus.FAILED
    assert not sent and s.spool.consent.get(job).summary_remove_names
    (tmp_path / "config.toml").write_text("[privacy]\nremove_names=false")
    monkeypatch.setattr(analysis, "deidentify", clean)
    monkeypatch.setattr(names, "LocalNameFinder", knows("Mira Vellum"))
    s.pipeline.retry(job, "analysis")
    assert s.pipeline.process(job).stage("analysis").outputs["remove_names"]
    assert sent == [CLEAN.replace("Mira Vellum", "Mira")]


def test_ingest_consent_summary_and_preview(tmp_path, monkeypatch, capsys):
    s = _service(tmp_path)
    (tmp_path / "config.toml").write_text("[privacy]\nremove_names=false\n[claude]\nenabled=true")
    path = tmp_path / "sample.wav"
    path.write_bytes(b"invented")
    monkeypatch.setattr(names, "LocalNameFinder", lambda: pytest.fail("loaded model"))

    def run(*args):
        assert main(["--home", str(tmp_path), *args]) == 0
        return capsys.readouterr()

    assert "Names: sent as they are" in run("ingest", str(path), "--only-me", "--summary", "--min-age", "0").out
    job = next(iter(s.spool.iter_manifests())).job_id
    run("consent", job, "--only-me", "--no-summary")
    s.pipeline.process(job)
    preview = run("preview", job)
    assert CLEAN in preview.out and "Names: sent as they are" in preview.err
    assert "Names: sent as they are" in run("summary", job, "--on").out
    assert not s.spool.consent.get(job).summary_remove_names
    s.spool.consent.tighten_names(job, call=True)
    assert "Names: taken out" in run("consent", job, "--only-me", "--summary").out


def test_looser_default_after_yes_does_not_change_retry(tmp_path, monkeypatch):
    s = _service(tmp_path)
    s.config = s.pipeline.config = replace(s.config, privacy=PrivacyConfig())
    job = _upload(s)
    monkeypatch.setattr(names, "LocalNameFinder", knows("Mira Vellum"))
    sent = []

    def interrupted(config, job_id, text, *, remove_names, guard):
        sent.append((text, remove_names))
        if len(sent) == 1:
            raise OSError("interrupted")
        return "Done"

    monkeypatch.setattr(claude_cli, "analyse", interrupted)
    assert s.pipeline.process(job).stage("analysis").status == StageStatus.FAILED
    new = _service(tmp_path)
    new.pipeline.retry(job, "analysis")
    assert new.pipeline.process(job).stage("analysis").status == StageStatus.DONE
    assert sent == [(CLEAN.replace("Mira Vellum", "Mira"), True)] * 2


def _record(s, override, *, summary=True, shown=None):
    root = s.spool.root
    folder = root / "notes"
    folder.mkdir()
    (folder / "call.md").write_text("Notes for the call.")
    choice = "" if override is None else f"remove_names = {str(override).lower()}"
    s.live_help.rule_file.write_text(f"""[[clients]]
id = "orchard"
names = ["Orchard"]
{choice}
[[sources]]
id = "notes"
kind = "folder"
client = "orchard"
path = "{folder.as_posix()}"
""")
    s.live_help._run = lambda work: work()
    s.live_help._later = lambda seconds, work: lambda: None
    state = s.live_help.pack("orchard", ["notes"], s.live_help.state()["generation"])
    assert state["stage"] == "review"

    def start(consent, chosen, sequence):
        return s.spool.start(sample_rate=16000, channels=1, consent=consent).job_id

    s.recorder = SimpleNamespace(start=start, status=lambda: {"state": "idle"})
    choices = s.recorder_status()["name_choices"]
    assert choices["summary_remove_names"] is choices["live_help_remove_names"]
    job = s.start_recording("only-me", "", summary, {},
                            summary_remove_names=choices["summary_remove_names"] if shown is None else shown,
                            shown=s.overview_destinations())
    s.spool.append(job, b"\x00\x01" * 16000)
    s.spool.finalize(job)
    s.live_help.end(state["generation"])
    return job


def _default(root, strict):
    (root / "config.toml").write_text(f"[privacy]\nremove_names={str(strict).lower()}\n[claude]\nenabled=true")


@pytest.mark.parametrize("initial,override,later,expected", [
    (True, False, True, False),
    (False, False, True, False),
    (False, None, True, True),
    (False, True, False, True),
])
def test_recorded_choice_through_provider_and_retry(tmp_path, monkeypatch, initial, override, later, expected):
    s = _service(tmp_path, live_help=True)
    _default(tmp_path, initial)
    job = _record(s, override)
    _default(tmp_path, later)
    sent = []

    def interrupted(config, job_id, text, *, remove_names, guard):
        sent.append((text, remove_names))
        if len(sent) == 1:
            raise OSError("interrupted")
        return "Done"

    monkeypatch.setattr(claude_cli, "analyse", interrupted)
    monkeypatch.setattr(names, "LocalNameFinder", knows("Mira Vellum") if expected else
                        lambda: pytest.fail("loaded name model"))
    assert s.pipeline.process(job).stage("analysis").status == StageStatus.FAILED
    s.pipeline.retry(job, "analysis")
    assert s.pipeline.process(job).stage("analysis").status == StageStatus.DONE
    assert sent == [(CLEAN.replace("Mira Vellum", "Mira") if expected else CLEAN, expected)] * 2
    view = s.job(job)
    assert view["remove_names"] is view["summary_remove_names"] is view["sent_remove_names"] is expected
    stored = json.loads(s.spool.consent.path(job).read_text())
    assert stored["call_follows_default"] is (override is None)
    assert "orchard" not in str(stored)


@pytest.mark.parametrize("via_cli", [False, True])
def test_summary_enabled_later_and_preview_keep_client_names(tmp_path, monkeypatch, capsys, via_cli):
    s = _service(tmp_path, live_help=True)
    _default(tmp_path, True)
    job = _record(s, False, summary=False)
    monkeypatch.setattr(names, "LocalNameFinder", lambda: pytest.fail("loaded name model"))
    s.pipeline.process(job)
    args = ["--home", str(tmp_path)]
    if via_cli:
        assert main([*args, "summary", job, "--on"]) == 0
        assert "Names: sent as they are" in capsys.readouterr().out
    else:
        s.set_summary(job, True, shown=s.job(job)["destinations"], summary_remove_names=False)
    assert not s.spool.consent.get(job).summary_remove_names
    assert main([*args, "preview", job]) == 0
    preview = capsys.readouterr()
    assert CLEAN in preview.out and "Names: sent as they are" in preview.err
    sent = []
    monkeypatch.setattr(claude_cli, "analyse", lambda *args, **kw: sent.append(args[2]) or "Done")
    assert s.pipeline.process(job).stage("analysis").status == StageStatus.DONE
    assert sent == [CLEAN]
    assert main([*args, "consent", job, "--only-me", "--summary"]) == 0
    assert "Names: taken out" in capsys.readouterr().out
    assert s.spool.consent.get(job).call_follows_default


def test_record_without_choice_source_follows_default(tmp_path, monkeypatch):
    s = _service(tmp_path, live_help=True)
    job = _record(s, False)
    path = s.spool.consent.path(job)
    old = json.loads(path.read_text())
    old.pop("call_follows_default", None)
    path.write_text(json.dumps(old))
    _default(tmp_path, True)
    assert s.job(job)["summary_remove_names"]
    assert s.spool.consent.get(job).call_follows_default
    monkeypatch.setattr(names, "LocalNameFinder", knows("Mira Vellum"))
    sent = []
    monkeypatch.setattr(claude_cli, "analyse", lambda *args, **kw: sent.append(args[2]) or "Done")
    assert s.pipeline.process(job).stage("analysis").status == StageStatus.DONE
    assert sent == [CLEAN.replace("Mira Vellum", "Mira")]


def test_strict_words_bind_even_for_explicit_client_choice(tmp_path):
    s = _service(tmp_path, live_help=True)
    _default(tmp_path, True)
    job = _record(s, False, shown=True)
    view = s.job(job)
    assert not view["remove_names"] and view["summary_remove_names"]


def test_package_on_the_default_makes_the_whole_call_follow_it(tmp_path, monkeypatch):
    s = _service(tmp_path, live_help=True)
    _default(tmp_path, False)
    job = _record(s, False)
    assert not s.spool.consent.get(job).call_follows_default
    monkeypatch.setattr(s, "running_job", lambda: job)
    with monkeypatch.context() as patch:
        patch.setattr(s.spool.consent, "tighten_names", lambda *a, **k: pytest.fail("took the consent lock"))
        s._package_opening(False)
    assert not s.spool.consent.get(job).call_follows_default
    s._package_opening(None)
    kept = s.spool.consent.get(job)
    assert kept.call_follows_default and not kept.call_remove_names
    assert not s.job(job)["summary_remove_names"]
    _default(tmp_path, True)
    assert s.job(job)["summary_remove_names"]
