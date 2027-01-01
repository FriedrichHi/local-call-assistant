"""Final transcript voices, with invented speech and no model."""

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from conftest import AGREED, knows

from local_call_assistant import speaker_model, transcription as speech
from local_call_assistant.config import ClaudeConfig, HomeserverConfig, TranscriptionConfig, load_config
from local_call_assistant.integrations import claude_cli, homeserver
from local_call_assistant.integrations.obsidian import render_note
from local_call_assistant.models import StageStatus
from local_call_assistant.processing import Pipeline, StageContext
from local_call_assistant.transcription import Segment, Transcript
from local_call_assistant.web.service import Service
from local_call_assistant.web.worker import Worker

ON = TranscriptionConfig(enabled=True, device="cpu", speakers=True)
TURNS = [(0, 3, 0), (1, 2, 1), (3, 6, 1)]


def line():
    words = tuple(Segment(i, i + 1, w) for i, w in enumerate(
        ["  Ask", " for", " Zela", " Lumo,", "  this", " week. "]))
    return Segment(0, 6, "".join(w.text for w in words), words=words)


def transcript():
    return Transcript("en", 6, [line()], "fake", "cpu", "int8")


def page(spool):
    return Service(load_config(spool.root), Pipeline(spool, {}, 1), Worker(spool.root))


def publish(spool, job):
    stage = job.stage("transcription")
    lines = [Segment(0, 3, "  Ask for Zela", speaker=0),
             Segment(3, 6, " Lumo,  this week. ", speaker=1, continued=True)]
    stage.outputs = speech.write_transcript(spool.root, job.job_id, replace(transcript(), segments=lines),
                                            "local", TURNS)
    stage.status = StageStatus.DONE
    spool.save(job)
    return stage.outputs


@pytest.mark.parametrize("bad", [True, -1, 8, 1.0, "0"])
def test_speaker_numbers_are_strict_and_never_accepted_from_elsewhere(bad):
    with pytest.raises(ValueError):
        Segment(0, 1, "Hi", speaker=bad)
    data = speech.transcript_to_dict(transcript())
    assert set(data["segments"][0]) == {"start", "end", "text"}
    for number in (None, 0, 7, bad):
        data["segments"][0]["speaker"] = number
        with pytest.raises(ValueError):
            speech.transcript_from_dict(data)


def test_numbers_in_note_page_and_text_but_only_original_filtered_words_to_claude(
        spool, recorded, monkeypatch):
    outputs = publish(spool, recorded)
    job = page(spool).job(recorded.job_id)
    page(spool).rename_speaker(recorded.job_id, job["transcript_revision"], 0, "Fivo")
    lines = speech.load_segments(spool.root, outputs)
    assert [s.speaker for s in lines] == [0, 1]
    expected = ["Speaker 1: Ask for Zela", "Speaker 2: Lumo,  this week."]
    assert [s["text"] for s in job["segments"]] == expected
    assert (spool.root / outputs["transcript_text"]).read_text().splitlines() == expected
    note = render_note(recorded, lines, None, spool.root / outputs["transcript_json"], AGREED)
    assert all(text in note for text in expected)
    sent = []

    def analyse(config, job_id, text, **kwargs):
        sent.append(text)
        return "Done"

    monkeypatch.setattr(claude_cli, "analyse", analyse)
    handler = claude_cli.claude_handler(ClaudeConfig(enabled=True), knows("Zela Lumo"))
    handler(StageContext(spool, recorded, spool.path_of(recorded)))
    assert sent == ["Ask for [Person 1], this week."]


def test_names_are_local_to_each_recording_and_edits_require_its_lock_and_revision(
        spool, recorded, caplog):
    job_id = recorded.job_id
    publish(spool, recorded)
    service = page(spool)
    revision = service.job(job_id)["transcript_revision"]
    name = "<b>Vulori</b>"
    for n in (0, 1):
        service.rename_speaker(job_id, revision, n, name)
    voices = service.job(job_id)["voices"]
    assert [v["name"] for v in voices] == [name, name]
    assert [v["seconds"] for v in voices] == [3, 4]
    assert [v["sample"] for v in voices] == [(0, 1), (3, 6)]
    other = spool.start(sample_rate=16000, channels=1, consent=AGREED)
    spool.append(other.job_id, b"\0\0" * 16000)
    publish(spool, spool.finalize(other.job_id))
    assert name not in json.dumps(service.job(other.job_id))
    assert name not in caplog.text and name not in spool.manifest_path(job_id).read_text()
    with spool.job(job_id) as owned:
        assert owned
        with pytest.raises(ValueError):
            service.rename_speaker(job_id, revision, 0, "")
    for number, bad in [(0, "A" * 61), (1, "a\n"), (0, "a\x7f"), (0, "a\u2028"), (2, ""), (True, "")]:
        with pytest.raises(ValueError):
            service.rename_speaker(job_id, revision, number, bad)
    with pytest.raises(ValueError):
        service.rename_speaker(job_id, "stale", 0, name)
    service.rename_speaker(job_id, revision, 1, "")
    assert [v["name"] for v in service.job(job_id)["voices"]] == [name, ""]


@pytest.mark.parametrize("action", ["withdraw", "delete", "replace"])
def test_names_disappear_with_the_transcript(spool, recorded, action):
    publish(spool, recorded)
    job_id = recorded.job_id
    service = page(spool)
    job = service.job(job_id)
    service.rename_speaker(job_id, job["transcript_revision"], 0, "Vulori")
    path = speech.speaker_names_path(spool.root, job_id)
    assert path.is_file()
    if action == "withdraw":
        assert spool.withdraw_consent(job_id)
    elif action == "delete":
        assert spool.delete(job_id)
    else:
        publish(spool, recorded)
    assert not path.exists()


@pytest.fixture
def engine(monkeypatch):
    speakers = pytest.importorskip("local_call_assistant.speakers")
    audio = pytest.importorskip("faster_whisper.audio")
    monkeypatch.setattr(speaker_model, "valid", lambda path: True)
    monkeypatch.setattr(audio, "decode_audio", lambda source, **kw:
                        ("mic", "computer") if kw["split_stereo"] else "mix")
    return speakers


@pytest.mark.parametrize("sides", [False, True])
def test_local_word_cuts_only_on_the_right_channel_and_after_release(spool, engine, monkeypatch, sides):
    import faster_whisper
    import weakref

    job = spool.start(sample_rate=16000, channels=2, consent=AGREED)
    spool.append(job.job_id, b"\0" * 64000)
    job = spool.finalize(job.job_id)
    refs, seen = [], []

    class Model:
        def __init__(self, *args, **kwargs):
            refs.append(weakref.ref(self))

        def transcribe(self, source, **options):
            mic = source is left
            assert bool(options.get("word_timestamps")) is (not mic)
            words = [SimpleNamespace(word=w.text, start=w.start, end=w.end) for w in line().words]
            return [SimpleNamespace(start=0, end=6, text="Here" if mic else line().text,
                                    words=[] if mic else words)], SimpleNamespace(language="en", duration=6)

    def turns(samples, model, threads):
        assert refs[0]() is None
        seen.append(samples)
        return [engine.Turn(0, 3, 0), engine.Turn(3, 6, 1)]

    left = engine.np.ones(1)
    right = engine.np.ones(1)
    monkeypatch.setattr(faster_whisper, "WhisperModel", Model)
    monkeypatch.setattr(faster_whisper.audio, "decode_audio", lambda source, **kw:
                        (left, right) if kw["split_stereo"] else "mix")
    monkeypatch.setattr(engine, "speaker_turns", turns)
    outputs = speech.transcription_handler(replace(ON, mark_speakers=sides))(
        StageContext(spool, job, spool.path_of(job)))
    if sides:
        assert len(seen) == 1 and seen[0] is right
    else:
        assert seen == ["mix"]
    lines = speech.load_segments(spool.root, outputs)
    if sides:
        assert [s.display for s in lines if s.side == "You"] == ["You: Here"]
        lines = [s for s in lines if s.side == "Them"]
    assert [s.speaker for s in lines] == [0, 1]
    assert "".join(s.text for s in lines) == line().text
    assert lines[0].end == lines[1].start == 3


def test_no_tiny_pieces_or_lost_text(engine):
    for cut in (1, 5):
        assert len(engine.split_lines([line()], [engine.Turn(0, cut, 0), engine.Turn(cut, 6, 1)])) == 1
    short = replace(line(), end=1, words=tuple(replace(w, start=w.start/6, end=w.end/6)
                                               for w in line().words))
    assert len(engine.split_lines([short], [engine.Turn(0, .5, 0), engine.Turn(.5, 1, 1)])) == 1
    changed = replace(line(), text="Different words")
    pieces = engine.split_lines([changed], [engine.Turn(0, 3, 0), engine.Turn(3, 6, 1)])
    assert len(pieces) == 1 and pieces[0].text == changed.text


@pytest.mark.parametrize("case", ["missing", "broken", "one", "withdrawn", "off"])
def test_optional_step_never_costs_the_text(spool, recorded, engine, monkeypatch, case):
    seen = []

    def turns(*args, **kwargs):
        seen.append(True)
        if case == "broken":
            raise RuntimeError("private error")
        return [engine.Turn(0, 6, 0)]

    monkeypatch.setattr(engine, "speaker_turns", turns)
    monkeypatch.setattr(speaker_model, "valid", lambda path: case != "missing")
    if case == "withdrawn":
        spool.consent.withdraw(recorded.job_id, "")
    context = StageContext(spool, recorded, spool.path_of(recorded))
    outputs = speech.finish_transcript(context, replace(ON, speakers=case != "off"), transcript(), "local")
    assert bool(seen) == (case in ("one", "broken"))
    assert speech.load_segments(spool.root, outputs) == [line()]
    if case in ("missing", "broken"):
        stage = recorded.stage("transcription")
        stage.status, stage.outputs = StageStatus.DONE, outputs
        spool.save(recorded)
        notice = page(spool).job(recorded.job_id)["speaker_notice"]
        assert notice and "\n" not in notice and "private" not in notice


def test_server_command_unchanged_and_whole_lines_labelled_here(engine, recorded, spool, monkeypatch):
    server = HomeserverConfig(enabled=True, host="test", remote_command="example")
    def command(config):
        return homeserver.build_command("ssh", server, config, "a" * 64)

    assert command(ON) == command(replace(ON, speakers=False))
    result = replace(transcript(), segments=[Segment(0, 6, "Entire line")])
    monkeypatch.setattr(homeserver, "transcribe_remote", lambda *a: result)
    monkeypatch.setattr(engine, "speaker_turns", lambda *a, **kw: [engine.Turn(*t) for t in TURNS])
    outputs = homeserver.homeserver_handler(ON, server)(StageContext(spool, recorded, spool.path_of(recorded)))
    assert speech.load_segments(spool.root, outputs) == [Segment(0, 6, "Entire line", speaker=1)]


def test_word_timing_is_opt_in_and_alignment_failure_can_retry_plain_text():
    options = []

    class Model:
        def transcribe(self, audio, **kwargs):
            options.append(kwargs)
            if kwargs.get("word_timestamps"):
                raise RuntimeError("no word times")
            return [Segment(0, 1, "Hello")], None

    for enabled in (False, True):
        lines, _ = speech.FasterWhisperBackend(replace(ON, speakers=enabled))._decode(Model(), "mix")
        assert lines[0].text == "Hello"
    assert [opts.get("word_timestamps") for opts in options] == [None, True, None]


def test_microphone_and_other_voices_are_excluded_from_samples(spool, recorded):
    stage = recorded.stage("transcription")
    lines = [Segment(0, 2, "Here", "You"), Segment(1, 7, "There", "Them", 0)]
    stage.outputs = speech.write_transcript(spool.root, recorded.job_id, replace(transcript(), segments=lines),
                                            "local", [(1, 7, 0), (3, 4, 1)])
    stage.status = StageStatus.DONE
    spool.save(recorded)
    voices = page(spool).job(recorded.job_id)["voices"]
    assert [v["sample"] for v in voices] == [(4, 7), None]


def test_one_computer_voice_keeps_them_and_no_name_fields(spool, recorded, engine, monkeypatch):
    monkeypatch.setattr(engine, "speaker_turns", lambda *a, **kw: [engine.Turn(0, 3, 0)])
    result = replace(transcript(), segments=[Segment(0, 3, "Here", "Them")])
    context = StageContext(spool, recorded, spool.path_of(recorded))
    outputs = speech.finish_transcript(context, replace(ON, mark_speakers=True), result, "local")
    assert speech.load_segments(spool.root, outputs)[0].display == "Them: Here"
    assert "turns" not in json.loads((spool.root / outputs["transcript_json"]).read_text())
