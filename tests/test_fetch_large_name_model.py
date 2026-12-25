"""The download of the larger name model: checked file by file, nothing downloaded here."""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "fetch_large_name_model.py"
spec = importlib.util.spec_from_file_location("fetch_large_name_model", SCRIPT)
fetcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetcher)


@pytest.fixture
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    contents = {name: f"content of {name}".encode() for name in fetcher.FILES}
    monkeypatch.setattr(fetcher, "FILES", {
        name: (hashlib.sha256(data).hexdigest(), len(data)) for name, data in contents.items()})
    monkeypatch.setattr(fetcher, "cache_folder", lambda: tmp_path / "cache")
    asked = []

    def download(repository, name, revision):
        asked.append((repository, name, revision))
        path = tmp_path / "cache" / name.replace("/", "_")
        path.write_bytes(contents[name])
        return str(path)

    return contents, download, asked


def test_every_file_is_fetched_at_the_pinned_revision_and_checked(files) -> None:
    contents, download, asked = files
    assert fetcher.fetch(download, free_bytes=lambda folder: 10**12) == []
    assert {a[2] for a in asked} == {fetcher.REVISION} and len(asked) == 3
    assert {a[0] for a in asked} == {fetcher.REPOSITORY}


def test_a_wrong_file_is_reported(files) -> None:
    contents, download, asked = files
    contents["tokenizer.json"] = b"something else of the same len!!!"[:len(contents["tokenizer.json"])]
    assert fetcher.fetch(download, free_bytes=lambda folder: 10**12) == [
        "tokenizer.json: not the expected file; it is not used"]


def test_too_little_disk_space_stops_before_any_download(files) -> None:
    contents, download, asked = files
    problems = fetcher.fetch(download, free_bytes=lambda folder: 1000)
    assert asked == [] and problems[0].startswith("not enough free disk space")


def test_the_real_pins() -> None:
    import importlib
    real = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real)
    assert len(real.REVISION) == 40 and set(real.FILES) == {"onnx/model_fp16.onnx",
                                                            "tokenizer.json", "config.json"}
    assert all(len(checksum) == 64 for checksum, _ in real.FILES.values())
