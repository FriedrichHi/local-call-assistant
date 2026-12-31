"""Hints for the final transcript, with invented names."""

import json
import sys
from types import SimpleNamespace

import pytest
from conftest import knows

from local_call_assistant import settings
from local_call_assistant.config import TranscriptionConfig, load_config
from local_call_assistant.integrations.analysis import cleaned_transcript
from local_call_assistant.processing import StageContext
from local_call_assistant.transcription import Segment, transcription_handler


def test_terms_are_empty_until_saved_and_can_be_cleared(tmp_path):
    current = load_config(tmp_path)
    assert settings.describe(current)["values"]["terms"] == ""
    entries = ["Rüvo #1", 'Luma "Q"'] + ["x" * 60] * 38
    changes = settings.changes_from({"terms": "\r\n\r\n".join(entries)}, current)
    saved = settings.save(tmp_path, changes)
    assert settings.describe(load_config(tmp_path))["values"]["terms"] == "\n".join(entries)
    assert "Rüvo" not in repr(saved.transcription)
    settings.save(tmp_path, settings.changes_from({"terms": ""}, saved))
    assert not load_config(tmp_path).transcription.terms


@pytest.mark.parametrize("bad", ["x" * 61, "one\n" * 41, ["one"], "bad\x00word", 42])
def test_bad_lists_are_refused_before_saving(tmp_path, bad):
    with pytest.raises(settings.SettingsError):
        settings.changes_from({"terms": bad}, load_config(tmp_path))
    assert not (tmp_path / "config.toml").exists()


def test_limits_also_apply_in_the_file(tmp_path):
    (tmp_path / "config.toml").write_text('[transcription]\nterms = ["' + "z" * 61 + '"]')
    with pytest.raises(ValueError):
        load_config(tmp_path)


@pytest.mark.parametrize("language", [None, "de"])
def test_hints_reach_only_whisper_and_spoken_names_still_go_through_filter(
        spool, recorded, monkeypatch, language):
    calls = []

    class Model:
        def transcribe(self, source, **options):
            calls.append(options)
            return [Segment(0, 1, "Call Zela Lumo")], SimpleNamespace(language="en", duration=1)

    module = SimpleNamespace(WhisperModel=lambda *args, **kwargs: Model())
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    context = StageContext(spool, recorded, spool.path_of(recorded))
    for terms in [(), ("Zela Lumo", "Vulori")]:
        config = TranscriptionConfig(enabled=True, device="cpu", terms=terms, language=language)
        outputs = transcription_handler(config)(context)
        assert calls[-1]["language"] == language
        assert calls[-1].get("hotwords") == (", ".join(terms) or None)
        assert calls[-1].get("condition_on_previous_text", True) is (not terms)
        document = (spool.root / outputs["transcript_json"]).read_text()
        assert json.loads(document).get("used_terms", False) is bool(terms)
        assert "Vulori" not in document and "Vulori" not in str(outputs)
        assert cleaned_transcript(spool, outputs, knows("Zela Lumo")).text == "Call [Person 1]"
