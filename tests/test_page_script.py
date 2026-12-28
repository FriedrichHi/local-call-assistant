"""Runs the tests of the page's own script, where Node is installed (GitHub's computers have it)."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
TIMEOUT_SECONDS = 60


@pytest.mark.skipif(NODE is None and not os.environ.get("CI"), reason="Node is not installed")
@pytest.mark.parametrize("name", ["page-privacy.cjs", "settings-window.cjs", "updates-window.cjs"])
def test_the_page_script(name: str) -> None:
    assert NODE, "these tests need Node on GitHub"
    script = Path(__file__).with_name(name)
    done = subprocess.run([NODE, "--test", str(script)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=TIMEOUT_SECONDS)
    assert done.returncode == 0, done.stdout + done.stderr
