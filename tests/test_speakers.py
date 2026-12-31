"""Final transcript sides, using invented speech only."""

import json
import wave
from types import SimpleNamespace

import pytest
from conftest import AGREED, knows

from local_call_assistant import settings, transcription as speech
from local_call_assistant.config import TranscriptionConfig, load_config
from local_call_assistant.integrations.analysis import cleaned_transcript
from local_call_assistant.integrations.obsidian import render_note
from local_call_assistant.models import StageStatus
from local_call_assistant.processing import Pipeline, StageContext
from local_call_assistant.web.service import Service
from local_call_assistant.web.worker import Worker
from local_call_assistant.storage.ingest import ingest_file
from local_call_assistant.transcription import Segment


def test_speakers_need_an_explicit_yes(tmp_path):
    current = load_config(tmp_path)
    assert settings.describe(current)["values"]["mark_speakers"] is False
    with pytest.raises(settings.SettingsError):
        settings.changes_from({"mark_speakers": 1}, current)
    saved = settings.save(tmp_path, settings.changes_from({"mark_speakers": True}, current))
    assert saved.transcription.mark_speakers is True


@pytest.mark.parametrize("start,words,keep", [
    (1.1, "The blue box!", False),
    (0.9, "The blue box", True),  # microphone first
    (1.1, "The blue box too", True),
    (1.1, "The blue", True),
    (2.9, "The blue box", True),
    (3.1, "The blue box", True),
])
def test_echo_only_discards_a_whole_matching_mic_line(start, words, keep):
    mic = Segment(start, start + 2, words, "You")
    computer = Segment(1, 3, " the blue box.", "Them")
    result = speech.merge_sides([mic], [computer])
    assert computer in result and (mic in result) is keep
    assert result == sorted(result, key=lambda s: s.start)


def test_old_transcripts_and_bad_labels():
    old = speech.Transcript("en", 3, [Segment(1, 2, "Hello")], "fake", "cpu", "int8")
    document = speech.transcript_to_dict(old)
    assert "side" not in document["segments"][0]
    assert speech.transcript_from_dict(document).text == "Hello"
    document["segments"][0]["side"] = "Someone"
    with pytest.raises(ValueError):
        speech.transcript_from_dict(document)


@pytest.mark.parametrize("left,right", [(1, 2), (0, 2), (1, 0), (0, 0)])
def test_session_channels_silence_and_outputs(spool, monkeypatch, left, right):
    whisper = pytest.importorskip("faster_whisper")
    calls = []

    class Model:
        def transcribe(self, audio, **kwargs):
            channel = round(float(audio[0]) * 32768)
            calls.append(channel)
            assert kwargs["vad_filter"]
            return [Segment(2 - channel, 3 - channel, f"line {channel}")], SimpleNamespace(language="en")

    monkeypatch.setattr(whisper, "WhisperModel", lambda *a, **kw: Model())
    job = spool.start(sample_rate=16000, channels=2, consent=AGREED)
    spool.append(job.job_id, bytes([left, 0, right, 0]) * 32000)
    job = spool.finalize(job.job_id)
    config = TranscriptionConfig(enabled=True, device="cpu", mark_speakers=True)
    outputs = speech.transcription_handler(config)(StageContext(spool, job, spool.path_of(job)))
    assert sorted(calls) == [n for n in (left, right) if n]
    segments = speech.load_segments(spool.root, outputs)
    expected = (["Them: line 2"] if right else []) + (["You: line 1"] if left else [])
    assert (spool.root / outputs["transcript_text"]).read_text().strip().splitlines() == expected
    job.stage("transcription").outputs = outputs
    job.stage("transcription").status = StageStatus.DONE
    spool.save(job)
    page = Service(load_config(spool.root), Pipeline(spool, {}, 1), Worker(spool.root))
    assert [s["text"] for s in page.job(job.job_id)["segments"]] == expected
    note = render_note(job, segments, None, spool.root / outputs["transcript_json"], AGREED)
    assert all(line in note for line in expected)


def test_even_a_stereo_import_stays_unlabelled(spool, tmp_path, monkeypatch):
    whisper = pytest.importorskip("faster_whisper")
    audio = tmp_path / "added.wav"
    with wave.open(str(audio), "wb") as file:
        file.setparams((2, 2, 16000, 0, "NONE", ""))
        file.writeframes(b"\x01\x00\x02\x00" * 16000)
    job = spool.load(ingest_file(spool, audio, min_age_seconds=0, consent=AGREED).job_id)

    class Model:
        def transcribe(self, source, **kwargs):
            assert source == str(spool.path_of(job))
            return [Segment(0, 1, "Hello")], SimpleNamespace(language="en", duration=1)

    monkeypatch.setattr(whisper, "WhisperModel", lambda *a, **kw: Model())
    config = TranscriptionConfig(enabled=True, device="cpu", mark_speakers=True)
    outputs = speech.transcription_handler(config)(StageContext(spool, job, spool.path_of(job)))
    assert speech.load_segments(spool.root, outputs) == [Segment(0, 1, "Hello")]


def test_both_sides_reach_summary_filter_and_ask_still_filters_live_lines(spool):
    segments = [Segment(0, 2, "Ask Zela Lumo", "You"), Segment(1, 3, "or Fivo Neri", "Them")]
    transcript = speech.Transcript("en", 3, segments, "fake", "cpu", "int8")
    outputs = speech.write_transcript(spool.root, "job", transcript, "local")
    names = knows("Zela Lumo", "Fivo Neri")
    text = cleaned_transcript(spool, outputs, names).text
    assert text == "Ask [Person 1]\nor [Person 2]"
    pytest.importorskip("numpy")
    from local_call_assistant.live_help import cards
    from local_call_assistant.live_help.transcript import Line
    lines = [Line("microphone", 0, 2, segments[0].text), Line("computer", 1, 3, segments[1].text)]
    message, _ = cards.card_message(lines, [], names())
    call = json.loads(message)["call"]
    assert "Ask [Person 1]" in call and "or [Person 2]" in call and "Lumo" not in call and "Neri" not in call
