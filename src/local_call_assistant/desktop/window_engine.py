"""Optional per-user Evergreen Runtime setup, before the page itself can ask."""
from __future__ import annotations

import ctypes
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from local_call_assistant.desktop import update_files
from local_call_assistant.desktop.page_window import runtime_present as present
from local_call_assistant.desktop.update_transport import Transport

BOOTSTRAPPER = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
HOSTS = frozenset({"go.microsoft.com", "download.microsoft.com",
                   "msedge.sf.dl.delivery.mp.microsoft.com", "msedge.f.tlu.dl.delivery.mp.microsoft.com"})
LIMIT = 5 * 1024 * 1024
INSTALL = ("Microsoft WebView2 shows the page in the app's own window. It is missing.\n\n"
           "Microsoft's 2 MB installer downloads the engine. We don't know the online download "
           "size. The full offline installer is about 295 MB.\n\n"
           "Programs share WebView2 and it stays when you remove Local Call Assistant. "
           "Install it for your account?")
BROWSER = ("The app couldn't start its own window, so you can open the local page in your "
           "browser instead.")


def _powershell(script: str, **values: str) -> bool:
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return subprocess.run(
        [str(shell), "-NoProfile", "-NonInteractive", "-STA", "-Command",
         "$ErrorActionPreference='Stop';" + script],
        creationflags=subprocess.CREATE_NO_WINDOW, env={**os.environ, **values},
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        check=False).returncode == 23


def ask(message: str, yes: str, icon: Path) -> bool:
    # Available even if loading the window's Python dependencies failed.
    return _powershell("""
Add-Type -AssemblyName System.Windows.Forms
[Windows.Forms.Application]::EnableVisualStyles()
$f = New-Object Windows.Forms.Form
$f.Text = 'Local Call Assistant'
if (Test-Path -LiteralPath $env:LCA_ICON) { $f.Icon = New-Object Drawing.Icon($env:LCA_ICON) }
$f.StartPosition = 'CenterScreen'
$f.FormBorderStyle = 'FixedDialog'
$f.MaximizeBox = $false
$f.MinimizeBox = $false
$f.AutoSize = $true
$f.AutoSizeMode = 'GrowAndShrink'
$f.Padding = 16
$table = New-Object Windows.Forms.TableLayoutPanel
$table.AutoSize = $true
$table.ColumnCount = 2
$label = New-Object Windows.Forms.Label
$label.AutoSize = $true
$label.MaximumSize = New-Object Drawing.Size(410,0)
$label.Text = $env:LCA_MESSAGE
$table.Controls.Add($label,0,0)
$table.SetColumnSpan($label,2)
foreach ($choice in 'Cancel','OK') {
    $b = New-Object Windows.Forms.Button
    $b.AutoSize = $true
    $b.Padding = 6
    $b.DialogResult = $choice
    if ($choice -eq 'Cancel') { $b.Text = 'Not now'; $f.CancelButton = $b }
    else { $b.Text = $env:LCA_YES }
    $table.Controls.Add($b)
}
$f.Controls.Add($table)
$f.ActiveControl = $f.CancelButton
if ($f.ShowDialog() -eq 'OK') { exit 23 }
exit 1
""", LCA_MESSAGE=message, LCA_YES=yes, LCA_ICON=str(icon))


def _verified(path: Path) -> bool:
    return _powershell("""
$s = Get-AuthenticodeSignature -LiteralPath $env:LCA_BOOTSTRAPPER
if ($s.Status -ne 'Valid' -or $s.SignatureType -ne 'Authenticode') { exit 1 }
$c = $s.SignerCertificate
if ($c.GetNameInfo('SimpleName',$false) -cne 'Microsoft Corporation') { exit 1 }
if ($c.Subject -cnotmatch '(^|, )O=Microsoft Corporation(,|$)') { exit 1 }
exit 23
""", LCA_BOOTSTRAPPER=str(path))


def install() -> bool:
    # Never run the bootstrapper elevated. Python 3.14 creates the temporary
    # directory with a private ACL. Pin the path AND hold the file against
    # writes and replacement across Authenticode verification and CreateProcess.
    if ctypes.windll.shell32.IsUserAnAdmin():
        return False
    with tempfile.TemporaryDirectory(dir=update_files.local_folder()) as local:
        directory = Path(local)
        path = directory / "MicrosoftEdgeWebview2Setup.exe"
        with update_files.pin(directory):
            with path.open("xb") as file:
                for block in Transport(HOSTS).stream(BOOTSTRAPPER, LIMIT, time.monotonic() + 120,
                                                      threading.Event()):
                    file.write(block)
            with update_files.hold(path):
                if not _verified(path):
                    return False
                result = subprocess.run([str(path), "/silent", "/install"], executable=str(path),
                                        cwd=directory, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        timeout=900, check=False)
                return result.returncode == 0 and present()


def ready(icon: Path) -> bool:
    return present() or (ask(INSTALL, "Install WebView2", icon) and install())
