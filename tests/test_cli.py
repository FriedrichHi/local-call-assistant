import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

import pytest

from local_call_assistant.cli import _lca, main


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
        assert main([*home, "ingest", "--everyone-agreed", "--summary", "--min-age", "0", str(source)]) == 0
    else:
        assert main([*home, "ingest", "--min-age", "0", str(source)]) == 0
        job = capsys.readouterr().out.split()[-1]
        assert main([*home, "consent", job, "--everyone-agreed", "--summary"]) == 0
    out = capsys.readouterr().out
    assert "right after the transcription" in out and "can be missed" in out
    [hint] = [shlex.split(line) for line in out.splitlines() if line.strip().startswith("lca ")]
    [consent_file] = (root / "consent").glob("*.json")
    assert json.loads(consent_file.read_text(encoding="utf-8"))["summary"] is True
    assert main(hint[1:]) == 0  # as printed, for the same folder
    assert json.loads(consent_file.read_text(encoding="utf-8"))["summary"] is False


@pytest.mark.skipif(sys.platform == "win32", reason="needs a POSIX shell")
def test_a_hint_names_the_same_folder_after_the_shell_read_it() -> None:
    home = """/tmp/Calls $100 `id` "x" it's"""
    printed = subprocess.run(["sh", "-c", _lca(home).replace("lca", "printf %s\\\\n", 1)],
                             capture_output=True, text=True, check=True).stdout
    assert printed.splitlines() == ["--home", home]


def test_a_hint_on_windows_is_safe_in_powershell(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert _lca(r"C:\My calls") == r'lca --home "C:\My calls"'
    assert _lca(r"C:\Tom's $100") == r"lca --home 'C:\Tom''s $100'"
    assert _lca("C:\\O\u2019Brien ($)") == "lca --home 'C:\\O\u2019\u2019Brien ($)'"
    assert _lca("C:\\O\u2019Brien") == 'lca --home "C:\\O\u2019Brien"'
    assert _lca("C:\\the \u201cbig\u201d one") == "lca --home 'C:\\the \u201cbig\u201d one'"


def test_ingest_explains_a_file_that_is_too_new(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "call.wav"
    source.write_bytes(b"RIFF fake")
    assert main(["--home", str(tmp_path / "home"), "ingest", str(source)]) == 0
    out = capsys.readouterr().out
    assert "too-new" in out and "--min-age 0" in out
