"""Windows' folder window. The embedded Python has no Tk. No user text in the command."""

import os
import subprocess
import threading
from pathlib import Path

WINDOW = threading.Lock()
_TIMEOUT = 120
_PICK = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
$window = New-Object System.Windows.Forms.FolderBrowserDialog
$window.ShowNewFolderButton = $false
$window.SelectedPath = [Environment]::GetFolderPath('MyDocuments')
if (!$window.SelectedPath) { throw 'No documents folder' }
# Without an owner in front, Windows can open it behind the browser.
$front = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true; ShowInTaskbar = $false }
try {
    if ($window.ShowDialog($front) -eq 'OK') {
        [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
        [Console]::Write($window.SelectedPath)
    }
} finally { $window.Dispose(); $front.Dispose() }
"""


_FILES = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
$window = New-Object System.Windows.Forms.OpenFileDialog
$window.Multiselect = $true
$window.DereferenceLinks = $false
$window.RestoreDirectory = $true
$window.InitialDirectory = [Environment]::GetFolderPath('MyDocuments')
if (!$window.InitialDirectory) { throw 'No documents folder' }
if ($window.PSObject.Properties['AddToRecent']) { $window.AddToRecent = $false }
$front = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true; ShowInTaskbar = $false }
try {
    if ($window.ShowDialog($front) -eq 'OK') {
        [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
        [Console]::Write([string]::Join([char]0, $window.FileNames))
    }
} finally { $window.Dispose(); $front.Dispose() }
"""


def choose() -> str:
    return _run(_PICK)


def files() -> list[str]:
    result = _run(_FILES)
    return result.split("\0") if result else []


def _run(script: str) -> str:
    system = Path(os.environ["SystemRoot"]) / "System32"
    program = system / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    result = subprocess.run(
        [str(program), "-NoLogo", "-NoProfile", "-NonInteractive", "-STA", "-Command", script],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        cwd=system, creationflags=0x08000000, timeout=_TIMEOUT, check=True)
    return result.stdout.decode("utf-8")
