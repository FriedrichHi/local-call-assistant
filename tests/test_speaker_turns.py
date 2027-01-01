"""Model-free checks for the 30.4 second profile."""

import sys
from types import SimpleNamespace

import pytest

from local_call_assistant.transcription import Segment

np = pytest.importorskip("numpy")
from local_call_assistant import speakers  # noqa: E402
from local_call_assistant.speakers import Turn, label_lines, speaker_turns  # noqa: E402


class Session:
    def __init__(self):
        self.metadata = {k: str(v) for k, v in speakers._PROFILE.items()}
        self.calls = []
        self.bad_output = False

    def get_modelmeta(self):
        return SimpleNamespace(custom_metadata_map=self.metadata)

    def run(self, names, feed):
        assert names == ["logits", "embeds", "silence"]
        length = int(feed["chunk_mel_length"])
        context = int(feed["context_length"])
        assert feed["context_embeds"].shape == (1, context, 512)
        frames = min(3040, length + 1)
        assert feed["frontend/preemphasized"].shape == (1, (frames - 1) * 160 + 512)
        rows = context + (frames + 7) // 8
        self.calls.append(feed)
        # Both history and lookahead falsely claim all speakers are talking.
        logits = np.ones((1, rows * 8, 8), np.float32)
        current = logits[0, context * 8 : context * 8 + min(2720, length)]
        current[:] = 0
        current[:, 6] = 2
        current[:1, 2] = 3
        current[-1:, 4] = 1
        if self.bad_output:
            logits[0, 0, 0] = np.nan
        embeddings = np.zeros((1, rows, 512), np.float32)
        embeddings[0, :, 0] = np.arange(rows)
        return logits, embeddings, np.full(512, -1, np.float32)


@pytest.fixture
def model(monkeypatch):
    session = Session()

    def create(path, options, providers):
        assert path == "example.onnx"
        assert options.intra_op_num_threads == 2
        assert providers == ["CPUExecutionProvider"]
        return session

    runtime = SimpleNamespace(InferenceSession=create, SessionOptions=SimpleNamespace)
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
    return session


def test_window_borders_no_lost_or_replayed_frames(model):
    # Two steps plus a short tail. Adjacent markers must remain exactly 10 ms apart.
    x = np.zeros(5445 * 160 + 159, np.float32)
    assert speaker_turns(x, "example.onnx", 2) == [
        Turn(0, .01, 0), Turn(0, 54.45, 1), Turn(27.19, 27.20, 2),
        Turn(27.20, 27.21, 0), Turn(54.39, 54.40, 2), Turn(54.40, 54.41, 0),
        Turn(54.44, 54.45, 2),
    ]
    assert [int(f["chunk_mel_length"]) for f in model.calls] == [3040, 2725, 5]
    assert [int(f["context_length"]) for f in model.calls] == [0, 304, 304]
    for feed, first in zip(model.calls[1:], [300, 604]):
        np.testing.assert_array_equal(feed["context_embeds"][0, -40:, 0], np.arange(first, first + 40))


def test_short_and_exact_windows(model):
    for frames in (1, 8, 2720, 2721, 3040):
        model.calls.clear()
        turns = speaker_turns(np.zeros(frames * 160, np.float32), "example.onnx", 2)
        assert max(t.end for t in turns) == frames / 100
        assert len(model.calls) == (1 if frames <= 2720 else 2)


def test_centered_window_has_continuous_preemphasis_and_zero_padding():
    samples = np.ones(500000, np.float32)
    samples[0] = .5
    first = speakers._window(samples, 0, 3040)[0]
    assert not first[:256].any()
    assert first[256:258] == pytest.approx([.5, .515])
    assert first[-57] == pytest.approx(.03, abs=1e-6)
    assert not first[-56:].any()
    offset = 2720 * 160
    samples[offset - 257] = .25
    later = speakers._window(samples[:offset + 320], offset, 3)[0]
    assert later[0] == pytest.approx(1 - .97 * .25)
    assert not later[576:].any()


def test_selection_repeats_overlap_and_inserts_silence():
    probs = np.zeros((300, 8), np.float32)
    probs[5, 0] = .5
    probs[6, [0, 2]] = .8
    selected = speakers._select(probs)
    assert selected[:5].tolist() == [6, 300, 300, 6, 300]
    assert (selected[5:] == 300).all()


def test_selection_prefers_recent_frames_then_breaks_ties_in_order():
    probs = np.zeros((300, 8), np.float32)
    probs[:, 0] = .9
    selected = speakers._select(probs)
    assert selected.tolist() == [*range(220), *range(264, 300), *([300] * 8)]


def test_cache_keeps_original_probabilities_when_model_revisits_history():
    saved = np.zeros((264, 8), np.float32)
    saved[8, 0] = .9
    logits = np.zeros((644 * 8, 8), np.float32)
    logits[270 * 8 : 271 * 8, 1] = 2
    embeds = np.arange(644, dtype=np.float32)[:, None]
    updated, context = speakers._update(saved, logits, embeds, np.array([-1], np.float32))
    assert updated[0, 0] == pytest.approx(.9)
    assert updated[2, 1] == pytest.approx(.880797)
    assert context[:4, 0].tolist() == [8, -1, 270, -1]
    assert (updated[3:] == 0).all()
    assert context[-40:, 0].tolist() == list(range(604, 644))


@pytest.mark.parametrize("key", list(speakers._PROFILE))
def test_wrong_or_missing_metadata(model, key):
    model.metadata[key] = "unknown"
    with pytest.raises(ValueError, match=key):
        speaker_turns(np.zeros(160, np.float32), "example.onnx", 2)
    del model.metadata[key]
    with pytest.raises(ValueError, match=key):
        speaker_turns(np.zeros(160, np.float32), "example.onnx", 2)
    assert not model.calls


def test_no_complete_frame_needs_no_runtime(monkeypatch):
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    for count in (0, 159):
        assert speaker_turns(np.zeros(count, np.float32), "unused", 1) == []


@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
def test_nonfinite_even_in_uncommitted_tail(value):
    samples = np.zeros(500001, np.float32)
    samples[-1] = value
    with pytest.raises(ValueError, match="finite"):
        speaker_turns(samples, "unused", 1)


def test_nonfinite_model_result(model):
    model.bad_output = True
    with pytest.raises(ValueError, match="output"):
        speaker_turns(np.zeros(160, np.float32), "example.onnx", 2)


def test_labels_sum_turns_and_keep_input_line_order():
    turns = [Turn(1, 2, 4), Turn(1.5, 3, 1), Turn(3, 4, 4)]
    lines = [Segment(4, 5, "Later"), Segment(1, 4, "Ready"), Segment(2, 3, "Yes"),
             Segment(1, 2.5, "Tie"), Segment(0, 1, "Before"), Segment(2, 2, "")]
    assert label_lines(lines, reversed(turns)) == [None, 4, 1, 4, None, None]
    assert label_lines(lines, []) == [None] * len(lines)
    assert label_lines([], turns) == []


def test_equal_overlap_is_stable_even_with_rounding():
    turns = [Turn(.1, .3, 5), Turn(.3, .5, 2)]
    assert label_lines([Segment(0, 1, "Tie")], turns) == [5]
