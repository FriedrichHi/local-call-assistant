"""No usage data to the maker of a library."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


def _run(code: str, home: Path, **extra: str) -> str:
    # Only the basics: with "CI" or "GITHUB_ACTIONS" the library stays silent by itself.
    basics = ("PATH", "PYTHONPATH", "SYSTEMROOT", "TEMP", "TMP")
    environment = {k: os.environ[k] for k in basics if k in os.environ}
    environment |= {"HOME": str(home), "XDG_CACHE_HOME": str(home / "cache"), "LOCALAPPDATA": str(home)} | extra
    return subprocess.run([sys.executable, "-c", code], env=environment, check=True,
                          capture_output=True, text=True, timeout=60).stdout.strip()


def test_onnx_runtime_is_told_before_anything_is_loaded(tmp_path: Path) -> None:
    code = ("import sys, os, local_call_assistant.cli; "
            "print(os.environ['ORT_DISABLE_TELEMETRY'], 'onnxruntime' in sys.modules)")
    assert _run(code, tmp_path) == "1 False"
    assert _run(code, tmp_path, ORT_DISABLE_TELEMETRY="0") == "0 False"  # somebody's own choice


def test_onnx_runtime_makes_no_identifier(tmp_path: Path) -> None:
    pytest.importorskip("faster_whisper")
    # The speech detection that every transcription uses. With usage data on, it leaves a
    # "deviceid" and a database in the cache folder.
    load = "from faster_whisper.vad import get_vad_model; get_vad_model()"
    _run("import local_call_assistant; " + load, tmp_path)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []
