"""Small, offline archives for the one speaker download."""

import hashlib
import io
import tarfile
import threading
import time

import pytest

from local_call_assistant import settings, speaker_model as model
from local_call_assistant.config import TranscriptionConfig, load_config
from local_call_assistant.desktop.download import SpeakerDownload

DATA = b"small stand-in"
MEMBER = f"{model.RELEASE}/{model.FILE}"


def package(monkeypatch, member=MEMBER, kind=tarfile.REGTYPE):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:bz2") as archive:
        archive.addfile(tarfile.TarInfo("../outside"))
        entry = tarfile.TarInfo(member)
        entry.type = kind
        if entry.isfile():
            entry.size = len(DATA)
        archive.addfile(entry, io.BytesIO(DATA))
    blob = buffer.getvalue()
    for name, value in (("ARCHIVE_", blob), ("", DATA)):
        monkeypatch.setattr(model, name + "SIZE", len(value))
        monkeypatch.setattr(model, name + "SHA", hashlib.sha256(value).hexdigest())

    def stream(self, url, limit, deadline, stop):
        assert url.startswith("https://github.com/k2-fsa/") and limit == model.ARCHIVE_SIZE
        yield blob[:20]
        yield blob[20:]

    monkeypatch.setattr(model.Transport, "stream", stream)


def test_settings_require_a_verified_model_and_check_it_again(tmp_path, monkeypatch):
    package(monkeypatch)
    current = load_config(tmp_path)
    assert settings.describe(current)["values"]["speakers"] is False
    with pytest.raises(ValueError):
        TranscriptionConfig(speakers=1)
    for value in (True, 1, "yes"):
        with pytest.raises(settings.SettingsError):
            settings.changes_from({"speakers": value}, current)
    progress = []
    model.install(tmp_path, threading.Event(), progress.append)
    target = model.path(tmp_path)
    assert progress == [20, model.ARCHIVE_SIZE] and target.read_bytes() == DATA
    assert list(target.parent.iterdir()) == [target]
    changes = settings.changes_from({"speakers": True}, current)
    assert settings.save(tmp_path, changes).transcription.speakers
    target.write_bytes(b"x" * len(DATA))
    assert not model.valid(target)
    with pytest.raises(settings.SettingsError):
        settings.save(tmp_path, changes)
    target.write_bytes(DATA[:-1])
    assert not model.valid(target)


@pytest.mark.parametrize("fault", ["large", "short", "archive", "file", "link", "wrong", "size", "cancel"])
def test_failed_download_keeps_previous_model_and_removes_temporaries(tmp_path, monkeypatch, fault):
    package(monkeypatch, "../" + MEMBER if fault == "wrong" else MEMBER,
            tarfile.SYMTYPE if fault == "link" else tarfile.REGTYPE)
    if fault == "large":
        monkeypatch.setattr(model, "ARCHIVE_SIZE", 21)
    if fault == "short":
        monkeypatch.setattr(model, "ARCHIVE_SIZE", model.ARCHIVE_SIZE + 1)
    if fault == "archive":
        monkeypatch.setattr(model, "ARCHIVE_SHA", "bad")
        monkeypatch.setattr(tarfile, "open", lambda *a, **k: pytest.fail("unpacked before checking"))
    if fault == "file":
        monkeypatch.setattr(model, "SHA", "bad")
    if fault == "size":
        monkeypatch.setattr(model, "SIZE", len(DATA) - 1)
    stop = threading.Event()
    target = model.path(tmp_path)
    target.parent.mkdir()
    target.write_bytes(b"old")
    with pytest.raises((ValueError, InterruptedError)):
        model.install(tmp_path, stop, lambda size: stop.set() if fault == "cancel" else None)
    assert target.read_bytes() == b"old"
    assert list(target.parent.iterdir()) == [target]


def test_only_cancel_the_run_seen_by_the_page(tmp_path, monkeypatch):
    entered = threading.Event()

    def install(root, stop, progress):
        entered.set()
        stop.wait(2)
        raise InterruptedError

    monkeypatch.setattr(model, "install", install)
    task = SpeakerDownload(tmp_path)
    assert not task.state()["ready"] and not entered.is_set()
    run = task.start()["run"]
    assert entered.wait(1)
    assert task.cancel(run + 1)["running"] and not task.stop.is_set()
    task.cancel(run)
    deadline = time.monotonic() + 2
    while task.running() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not task.running() and "cancelled" in task.state()["message"]
