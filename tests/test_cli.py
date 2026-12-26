import json
import os
import shlex
import time
from pathlib import Path

import pytest

from local_call_assistant.cli import main


def test_ingest_status_and_process_through_the_cli(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    home = tmp_path / "home"
    source = tmp_path / "call.wav"
    source.write_bytes(b"RIFF fake")
    past = time.time() - 3_600
    os.utime(source, (past, past))
    assert main(["--home", str(home), "ingest", str(source)]) == 0
    assert "ingested" in capsys.readouterr().out
    assert main(["--home", str(home), "status", "--json"]) == 0
    [job] = json.loads(capsys.readouterr().out)
    assert job["status"] == "complete" and job["source_kind"] == "ingest"
    assert job["consent"] is None
    # An import waits for consent, which is not a failure.
    assert main(["--home", str(home), "process"]) == 0
    assert "held" in capsys.readouterr().out
    assert main(["--home", str(home), "consent", job["job_id"], "--everyone-agreed"]) == 0
    # Default config: transcription disabled, so processing skips it and succeeds.
    assert main(["--home", str(home), "process"]) == 0
    assert "transcription=skipped" in capsys.readouterr().out


def test_unknown_job_is_reported_not_raised(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--home", str(tmp_path), "retry", "nope"]) == 2
    assert "unknown job" in capsys.readouterr().err


def test_process_says_how_to_switch_transcription_on(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "call.wav"
    source.write_bytes(b"RIFF fake")
    home = tmp_path / "home"
    assert main(["--home", str(home), "ingest", "--only-me", "--min-age", "0", str(source)]) == 0
    capsys.readouterr()
    for _ in range(2):  # a skipped step stays skipped, so the hint has to come every time
        assert main(["--home", str(home), "process"]) == 0
        out = capsys.readouterr().out
        assert "transcription is switched off" in out
        assert str(home / "config.toml") in out
    (home / "config.toml").write_text("[transcription]\nenabled = true\n", encoding="utf-8")
    assert main(["--home", str(home), "process"]) == 0
    out = capsys.readouterr().out
    assert "now switched on" in out
    # The commands it names have to work as printed, also with another folder.
    hints = [shlex.split(line) for line in out.splitlines() if line.strip().startswith("lca ")]
    assert [hint[-2] for hint in hints] == ["retry", "process"]
    assert main(hints[0][1:]) == 0
    assert "transcription reset to pending" in capsys.readouterr().out


@pytest.mark.parametrize("confirmed_with", ["consent", "ingest"])
def test_a_confirmed_summary_says_how_to_read_the_text_first(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], confirmed_with: str) -> None:
    source = tmp_path / "call.wav"
    source.write_bytes(b"RIFF fake")
    root = tmp_path / "my calls"
    root.mkdir()
    (root / "config.toml").write_text("[claude]\nenabled = true\n", encoding="utf-8")
    home = ["--home", str(root)]
    if confirmed_with == "ingest":
        assert main([*home, "ingest", "--everyone-agreed", "--min-age", "0", str(source)]) == 0
    else:
        assert main([*home, "ingest", "--min-age", "0", str(source)]) == 0
        job = capsys.readouterr().out.split()[-1]
        assert main([*home, "consent", job, "--everyone-agreed"]) == 0
    out = capsys.readouterr().out
    assert "right after the transcription" in out and "can be missed" in out
    [hint] = [shlex.split(line) for line in out.splitlines() if line.strip().startswith("lca ")]
    [consent_file] = (root / "consent").glob("*.json")
    assert json.loads(consent_file.read_text(encoding="utf-8"))["summary"] is True
    assert main(hint[1:]) == 0  # as printed, for the same folder
    assert json.loads(consent_file.read_text(encoding="utf-8"))["summary"] is False


def test_ingest_explains_a_file_that_is_too_new(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "call.wav"
    source.write_bytes(b"RIFF fake")
    assert main(["--home", str(tmp_path / "home"), "ingest", str(source)]) == 0
    out = capsys.readouterr().out
    assert "too-new" in out and "--min-age 0" in out
