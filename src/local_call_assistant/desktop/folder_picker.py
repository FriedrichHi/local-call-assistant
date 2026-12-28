"""Windows' folder window. The embedded Python has no Tk. No user text in the command."""

import os
import subprocess
from pathlib import Path

_TIMEOUT = 120
_PICK = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
$window = New-Object System.Windows.Forms.FolderBrowserDialog
$window.ShowNewFolderButton = $false
# Without an owner in front, Windows can open it behind the browser.
$front = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true; ShowInTaskbar = $false }
try {
    if ($window.ShowDialog($front) -eq 'OK') {
        [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
        [Console]::Write($window.SelectedPath)
    }
} finally { $window.Dispose(); $front.Dispose() }
"""


def choose() -> str:
    system = Path(os.environ["SystemRoot"]) / "System32"
    program = system / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    result = subprocess.run(
        [str(program), "-NoLogo", "-NoProfile", "-NonInteractive", "-STA", "-Command", _PICK],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        cwd=system, creationflags=0x08000000, timeout=_TIMEOUT, check=True)
    return result.stdout.decode("utf-8")
