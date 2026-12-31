import re
from pathlib import Path

import pytest

from local_call_assistant.consent import ConsentState, confirmed_now
from local_call_assistant.models import Manifest
from local_call_assistant.storage.spool import RecordingSpool
from local_call_assistant.transcription import Segment, Transcript

AGREED = confirmed_now(ConsentState.EVERYONE_AGREED, summary=True)


def knows(*names: str):
    """Stands in for the name model (355 MB): finds exactly these names.

    Returned as the part that loads the model, as the handlers want it.
    """
    pattern = re.compile("|".join(map(re.escape, sorted(names, key=len, reverse=True))) or r"(?!)")
    return lambda: lambda lines: [[m.span() for m in pattern.finditer(line)] for line in lines]


class FakeTranscriber:
    """Stands in for faster-whisper; can be told to fail a number of times."""

    def __init__(self, failures: int = 0) -> None:
        self.failures = failures
        self.calls = 0

    def transcribe(self, audio_path: Path) -> Transcript:
        self.calls += 1
        if self.calls <= self.failures:
            raise RuntimeError("model crashed")
        segments = [Segment(0.0, 2.0, " We agreed to ship on Friday."),
                    Segment(65.0, 67.5, " Anna will send the invoice.")]
        return Transcript(language="en", duration=67.5, segments=segments,
                          model="fake", device="cpu", compute_type="int8")


@pytest.fixture
def spool(tmp_path: Path) -> RecordingSpool:
    return RecordingSpool(tmp_path / "runtime")


@pytest.fixture
def recorded(spool: RecordingSpool) -> Manifest:
    manifest = spool.start(sample_rate=16_000, channels=1, consent=AGREED)
    spool.append(manifest.job_id, b"\x00\x01" * 16_000)
    return spool.finalize(manifest.job_id)


@pytest.fixture(autouse=True)
def temporary_models(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))


def install_model(name: str, size: int = 75_538_270) -> Path:
    """A sparse file stands in for the weights. No model is loaded."""
    from local_call_assistant import settings

    folder = settings.model_folder(name) / "snapshots" / "example"
    folder.mkdir(parents=True, exist_ok=True)
    for file in ("config.json", "tokenizer.json", "vocabulary.txt"):
        (folder / file).write_bytes(b"{}")
    with (folder / "model.bin").open("wb") as stream:
        stream.truncate(size)
    return folder


def reconfirm(spool, job, answer):
    from local_call_assistant.storage.consent_store import expect_revision

    spool.confirm_consent(job, answer, check=expect_revision(spool.consent.get(job)))
