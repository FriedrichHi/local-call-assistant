<#
Tries the installer for real: install without showing anything, start its Python, let uv
fill the folder for the speech parts, import them, update over it, remove it, and check
after every step that the folder with recordings and settings is the same, byte for byte.
In between, everything that must be refused or put in order: a folder of somebody else,
a program that runs, a recording that runs, a download of the speech parts, recordings
inside the program folder, a second installer, what a power cut left between two names,
an update that fails after it copied its files, one that finds at the very end that a
file is not as it was built, and one that does not get the name of its folder back.

It installs and removes the program for the current user, so it runs on GitHub's
machine only, and always with a data folder of its own.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Setup,
    # The same installer with one file that is not there (Build-Installer.ps1 -WithFailingVariant).
    [Parameter(Mandatory)][string]$FailingSetup,
    # The same installer with a list of files that does not fit what it copies.
    [Parameter(Mandatory)][string]$FailingAtTheEndSetup,
    # The same installer, which leaves the program under its other name after the proof
    # that nothing runs: as if Windows had not given the folder its name back.
    [Parameter(Mandatory)][string]$LosesTheNameSetup,
    # And one that fails at the very end and then does not get the name back for the
    # version from before.
    [Parameter(Mandatory)][string]$LosesTheNameAtTheEndSetup
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# GitHub's own machines only: one that somebody set up for GitHub at home says "true" to
# the first question as well.
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'This test installs and removes the program. It runs on GitHub''s machine only.'
}

$Bundle = Import-PowerShellDataFile (Join-Path $PSScriptRoot 'Bundle.psd1')
$trialInstaller = Join-Path (Split-Path -Parent $FailingSetup) 'LocalCallAssistant-9.9.9-Setup.exe'
$stagedPython = Join-Path (Split-Path -Parent (Split-Path -Parent $FailingSetup)) 'stage\program\python\python.exe'
& $stagedPython -B (Join-Path $PSScriptRoot 'trial_signature.py')
if ($LASTEXITCODE -ne 0) { throw 'The embedded Python failed RFC 8032.' }
$Silent = '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'
$App = Join-Path $env:LOCALAPPDATA "Programs\$($Bundle.Name)"
$Program = Join-Path $App 'program'
# The names the program folder has on its way: the version before an update, the new
# one while it is copied, and the one that is being removed (installer.iss).
$OldProgram = Join-Path $App 'program.old'
$NewProgram = Join-Path $App 'program.new'
$GoneProgram = Join-Path $App 'program.gone'
$List = Join-Path $Program 'files.txt'
$Python = Join-Path $Program 'python\python.exe'
$Parts = Join-Path $App 'parts'
$Key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{$($Bundle.AppId)}_is1"
$Refused = 7  # Inno Setup: the step before installing found that it cannot go on
$RefusedLog = Join-Path $env:RUNNER_TEMP 'refused.log'
$RemovalLog = Join-Path $env:RUNNER_TEMP 'removal.log'
$NotCompleted = 20  # installer.iss: every file was copied, but not all are as they were built
$Notepad = Join-Path $env:WINDIR 'System32\notepad.exe'
$WaitSeconds = 600
# A program that was asked to end is waited for 30 seconds by the program that asks
# (desktop/starter.py, END_SECONDS) and then about 10 more by the installer
# (installer.iss, ClosingTries). One stand-in ends between the two, the other after both.
$EndsInTime = 34
$EndsTooLate = 75

function Get-Icon([string]$Place) {
    # Looked up when needed: a fresh machine may not have these folders yet.
    $base = [Environment]::GetFolderPath([Environment+SpecialFolder]$Place, [Environment+SpecialFolderOption]::DoNotVerify)
    Join-Path $base "$($Bundle.Name).lnk"
}

function Get-Target([string]$Icon) {
    (New-Object -ComObject WScript.Shell).CreateShortcut($Icon).TargetPath
}

function Get-Value($Item, [string]$Name) {
    # A value of the line in the Windows app list, or nothing if it has no such value.
    $found = $Item.PSObject.Properties[$Name]
    if ($found) { $found.Value }
}

function Assert([bool]$Condition, [string]$What) {
    if (-not $Condition) { throw "FAILED: $What" }
    "ok: $What"
}

function Invoke-Checked([string]$File, [string[]]$Arguments) {
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) { throw "FAILED: $File $($Arguments -join ' ') ended with $LASTEXITCODE" }
}

function Get-Arguments([string]$Log, [string[]]$More = @()) {
    # Start-Process joins these with spaces, so a path gets its own quotation marks.
    $Silent + ('/LOG="{0}"' -f (Join-Path $env:RUNNER_TEMP $Log)) + $More
}

function Wait-Ended($Run) {
    # Waits for this one program only. -Wait would also wait for a program it started,
    # and an update opens the program again if it was open.
    $null = $Run.Handle
    if (-not $Run.WaitForExit($WaitSeconds * 1000)) { throw "FAILED: $($Run.Path) did not end within $WaitSeconds seconds" }
    $Run.ExitCode
}

function Invoke-Setup([string]$Log, [string[]]$More = @(), [string]$Installer = $Setup) {
    Wait-Ended (Start-Process -FilePath $Installer -ArgumentList (Get-Arguments $Log $More) -PassThru)
}

function Invoke-Removal {
    Wait-Ended (Start-Process -FilePath (Join-Path $App 'unins000.exe') -ArgumentList ($Silent + ('/LOG="{0}"' -f $RemovalLog)) -PassThru)
}

function Assert-Said([string]$Log, [string]$Words, [string]$What) {
    # Not only that it was refused, but for the reason this case is about.
    Assert ((Test-Path -LiteralPath $Log) -and (Get-Content -LiteralPath $Log -Raw) -match $Words) $What
}

function Get-Digest([string]$Folder) {
    # Every folder and every file with its content, to see that nothing at all changed.
    $lines = foreach ($entry in Get-ChildItem -LiteralPath $Folder -Recurse -Force | Sort-Object FullName) {
        $below = $entry.FullName.Substring($Folder.Length)
        if ($entry.PSIsContainer) { "folder $below" } else { "file $below $($entry.Length) $((Get-FileHash -LiteralPath $entry.FullName -Algorithm SHA256).Hash)" }
    }
    $lines -join [char]10
}

function Assert-DataUntouched([string]$When) {
    Assert ((Get-Digest $data) -eq $dataDigest) "$($When): the folder with recordings and settings is the same, byte for byte"
}

function Assert-Whole([string]$Why) {
    Assert (Test-Path -LiteralPath (Join-Path $Program 'app\local_call_assistant\__init__.py')) "$($Why): the program is whole"
    Assert (Test-Path -LiteralPath (Join-Path $Parts 'faster_whisper')) "$($Why): the speech parts are whole"
    Assert (-not (Get-ChildItem -LiteralPath $App -Force | Where-Object Name -match '\.(new|old|gone|keep|tmp)$')) "$($Why): nothing is left under another name"
    Assert (Test-Path -LiteralPath $Key) "$($Why): Windows still lists the program"
    Assert (Test-Path -LiteralPath (Join-Path $App 'unins000.exe')) "$($Why): it can still be removed"
    $lines = @(Get-Content -LiteralPath $List)
    Assert ($lines.Count -gt 100 -and $lines[-1] -eq "end $($lines.Count - 1)") "$($Why): the version has its list of files, with their number at the end"
    Assert ((Get-Digest $Parts) -eq $partsBefore) "$($Why): the speech parts are the same, byte for byte"
    Invoke-Checked $Python @('-B', '-c', 'import local_call_assistant, faster_whisper')
}

function Assert-UpdateRefused([string]$Why, [string[]]$More = @()) {
    # The update does not go through, and the program folder and the data folder are
    # exactly as they were.
    $appDigest = Get-Digest $App
    $code = Invoke-Setup 'refused.log' $More
    Assert ($code -eq $Refused) "$($Why): the update is refused before anything changes (exit code $code)"
    Assert ((Get-Digest $App) -eq $appDigest) "$($Why): nothing in the program folder changed"
    Assert-DataUntouched $Why
}

function Assert-Refused([string]$Why, [string]$Words = '', [string[]]$More = @()) {
    # Neither an update nor the removal may go through, and everything stays as it was.
    # With words: both say them, so it was refused for this reason and not for another.
    Assert-UpdateRefused $Why $More
    if ($Words) { Assert-Said $RefusedLog $Words "$($Why): the update says why" }
    $appDigest = Get-Digest $App
    $code = Invoke-Removal
    Start-Sleep -Seconds 5
    Assert ($code -ne 0) "$($Why): the removal says that it did not happen (exit code $code)"
    if ($Words) { Assert-Said $RemovalLog $Words "$($Why): the removal says why" }
    Assert ((Get-Digest $App) -eq $appDigest) "$($Why): the removal is refused, and nothing in the program folder changed"
    Assert-DataUntouched "$Why, after the removal was refused"
}

function Assert-NotUpdated([string]$Why, [string]$Installer = $FailingAtTheEndSetup) {
    # An update that copies everything and then does not take the place: it says so, and
    # recordings, settings and speech parts are the same as before.
    $code = Invoke-Setup 'not-updated.log' @() $Installer
    Assert ($code -eq $NotCompleted) "$($Why): the update says that it did not take its place (exit code $code)"
    Assert (-not (Get-ChildItem -LiteralPath $App -Force | Where-Object Name -match '\.(new|old|gone|keep|tmp)$')) "$($Why): nothing is left under another name"
    Assert ((Get-Digest $Parts) -eq $partsBefore) "$($Why): the speech parts are the same, byte for byte"
    Assert-DataUntouched $Why
}

# A data folder of its own. What the program itself puts there, it puts there before
# the comparisons that follow its first use.
$data = Join-Path $env:RUNNER_TEMP 'lca-data'
New-Item -ItemType Directory -Path $data -Force | Out-Null
[IO.File]::WriteAllText((Join-Path $data 'keep.txt'), 'must stay')
$env:LCA_HOME = $data
$env:UV_CACHE_DIR = Join-Path $env:RUNNER_TEMP 'uv-cache'
# Nothing from outside says where settings or speech models are.
$env:HF_HOME = Join-Path $env:RUNNER_TEMP 'hf'
foreach ($other in 'LCA_CONFIG', 'HF_HUB_CACHE') { Remove-Item -LiteralPath "Env:$other" -ErrorAction SilentlyContinue }
$env:UV_PYTHON_DOWNLOADS = 'never'
# Wherever this starts the installed Python it passes -B, so that Python writes nothing
# next to the code it runs and folders can be compared. (This Python reads no settings
# from outside, so a variable would not do.)
$dataDigest = Get-Digest $data

Assert (-not (Test-Path -LiteralPath $App)) 'the program is not installed before the test'

# A first installation that finds at the very end that a file is not as it was built:
# Windows has taken it for done by then, so the installer removes it again itself.
$code = Invoke-Setup 'first-failed-late.log' @('/TASKS=desktopicon') $FailingAtTheEndSetup
Assert ($code -eq $NotCompleted) "a first installation with a file that is not as it was built says so (exit code $code)"
$deadline = (Get-Date).AddSeconds(90)
while ((Test-Path -LiteralPath $App) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 1 }
if (Test-Path -LiteralPath $App) { Get-ChildItem -LiteralPath $App -Recurse | Select-Object -First 20 -ExpandProperty FullName }
Assert (-not (Test-Path -LiteralPath $App)) 'and nothing of it is left in the program folder'
Assert (-not (Test-Path -LiteralPath $Key)) 'and Windows does not list the program'
foreach ($spot in 'Programs', 'DesktopDirectory') {
    Assert (-not (Test-Path -LiteralPath (Get-Icon $spot))) "and no icon is left: $spot"
}
Assert-DataUntouched 'after that first installation failed'

# A folder that has other things in it is not taken over.
$foreign = Join-Path $env:RUNNER_TEMP 'somebody else'
foreach ($part in 'program', 'parts') { New-Item -ItemType Directory -Path (Join-Path $foreign $part) -Force | Out-Null }
[IO.File]::WriteAllText((Join-Path $foreign 'program\theirs.txt'), 'theirs')
$theirs = Get-Digest $foreign
$code = Invoke-Setup 'foreign.log' @(('/DIR="{0}"' -f $foreign))
Assert ($code -eq $Refused) "a folder with other things in it is refused (exit code $code)"
Assert ((Get-Digest $foreign) -eq $theirs) 'and nothing in it was changed'
Assert (-not (Test-Path -LiteralPath $Key)) 'and Windows does not list the program'
Assert (-not (Test-Path -LiteralPath $App)) 'and it was not installed somewhere else instead'
Assert-DataUntouched 'after that refusal'

# The first installation, here with the icon on the desktop.
$code = Invoke-Setup 'install.log' @('/TASKS=desktopicon')
Assert ($code -eq 0) "the installer ran without showing anything (exit code $code)"
Assert (Test-Path -LiteralPath $Python) 'its own Python is there'
Assert (-not (Get-Process -Name pythonw -ErrorAction SilentlyContinue)) 'the program was not opened'
foreach ($spot in 'Programs', 'DesktopDirectory') {
    Assert ((Get-Target (Get-Icon $spot)).StartsWith($App, [StringComparison]::OrdinalIgnoreCase)) "icon: $spot"
}
$shown = Get-ItemProperty -LiteralPath $Key
Assert ($shown.DisplayVersion -match '^\d+\.\d+\.\d+\.\d+$') "Windows shows four numbers as the version ($($shown.DisplayVersion))"
if ((Split-Path -Leaf $Setup) -eq 'LocalCallAssistant-0.2.0b11-Setup.exe') {
    Assert ($shown.DisplayVersion -eq '0.2.0.41') 'Windows lists beta 11 as 0.2.0.41'
    Assert ([version]$shown.DisplayVersion -gt [version]'0.2.0.40') 'beta 11 updates beta 10'
}
Assert ($shown.DisplayName -eq $Bundle.Name) "Windows shows the name ($($shown.DisplayName))"
Assert (((Get-ChildItem -LiteralPath $App -Force | ForEach-Object Name | Sort-Object) -join ',') -eq 'program,unins000.dat,unins000.exe') 'the folder has the program and its removal, nothing else'
Assert-DataUntouched 'after the installation'

Invoke-Checked $Python @('-B', '-c', 'import sys, local_call_assistant; print("Python", sys.version.split()[0], "runs the program from", local_call_assistant.__file__)')
$paths = & $Python -B -c 'import sys; print("\n".join(sys.path))'
Assert (-not ($paths | Where-Object { $_ -and -not $_.StartsWith($App, [StringComparison]::OrdinalIgnoreCase) })) 'this Python looks for code only in the program folder'
$found = & $Python -B -c 'from local_call_assistant.desktop import installed; print(installed.program_folder())'
Assert ($found -eq $App) "the program knows where the installer put it ($found)"

# First-start setup has to work with just what the installer brought.
Invoke-Checked $Python @('-B', (Join-Path $PSScriptRoot 'trial_window.py'))

# The speech parts, as the first start downloads them: fixed versions, every file checked.
Invoke-Checked (Join-Path $Program 'uv\uv.exe') @('pip', 'install', '--python', $Python, '--target', $Parts,
    '--require-hashes', '--only-binary', ':all:', '-r', (Join-Path $Program 'requirements.txt'))
Invoke-Checked $Python @('-B', '-c', 'import faster_whisper, av, ctranslate2; print("faster-whisper", faster_whisper.__version__, "imports")')
Assert-DataUntouched 'after the speech parts were downloaded'
# What takes the names out before Ask, Web and a summary comes with the speech parts. Its
# model is not downloaded here.
Invoke-Checked $Python @('-B', '-c', 'import numpy, onnxruntime, huggingface_hub; from tokenizers import Tokenizer; from local_call_assistant.privacy import names; print("the parts of the name filter import, onnxruntime", onnxruntime.__version__)')
# Helpers of the program (a model's download, a device in a recording) talk to it through
# pipes, and the installed program is pythonw, which has no console of its own.
Invoke-Checked $Python @('-B', '-c', 'import pathlib, subprocess, sys; w = pathlib.Path(sys.executable).with_name(''pythonw.exe''); r = subprocess.run([str(w), ''-B'', ''-P'', ''-c'', ''import sys; sys.stdout.buffer.write(sys.stdin.buffer.read(4)); print(1, flush=True)''], input=b''ping'', capture_output=True, timeout=60, creationflags=0x08000000); assert r.stdout.startswith(b''ping1''), r; print(''a helper without a console answers through pipes'')')
# The program makes its folders the first time it is used. From here on nothing may
# change in the folder with recordings and settings.
Invoke-Checked $Python @('-B', '-m', 'local_call_assistant', 'status')
New-Item -ItemType Directory -Path (Join-Path $Parts 'empty') | Out-Null  # an empty folder is no reason to refuse
# The speech parts are beside the program and no part of an update: from here on they
# stay the same, byte for byte, whatever an update does.
$partsBefore = Get-Digest $Parts
$dataDigest = Get-Digest $data
Assert ($dataDigest -match 'keep\.txt' -and $dataDigest -match 'folder \\manifests') 'the data folder has something in it to compare'
Invoke-Checked $Python @('-B', '-m', 'local_call_assistant', 'status')
Assert-DataUntouched 'after the program was used again'

# While something of the program runs, nothing is updated or removed. A recording runs
# in exactly such a process, and the installer must never end it.
$busy = Start-Process -FilePath $Python -ArgumentList '-B', '-c', '"import time; time.sleep(900)"' -PassThru -WindowStyle Hidden
Start-Sleep -Seconds 2
try {
    Assert-Refused 'while the program runs' 'In use: .*python\.exe'
    Assert (-not $busy.HasExited) 'and what ran goes on running'
} finally { Stop-Process -Id $busy.Id -Force }
$busy.WaitForExit()
Assert (-not (Get-Process -Name pythonw -ErrorAction SilentlyContinue)) 'and nothing was opened afterwards: this did not close anything'
Assert-Whole 'after those refusals'

# The same while its uv runs: that is how a download of the speech parts looks from outside.
$info = New-Object Diagnostics.ProcessStartInfo (Join-Path $Program 'uv\uv.exe'), 'pip compile -'
$info.UseShellExecute = $false
$info.CreateNoWindow = $true
$info.RedirectStandardInput = $true  # it waits for a list that never comes
$info.RedirectStandardOutput = $true
$info.RedirectStandardError = $true
$download = [Diagnostics.Process]::Start($info)
Start-Sleep -Seconds 2
try {
    Assert (-not $download.HasExited) 'uv runs'
    Assert-Refused 'while uv runs' 'In use: .*uv\.exe'
    Assert (-not $download.HasExited) 'and it goes on running'
} finally {
    if (-not $download.HasExited) { $download.Kill() }
    $download.WaitForExit()
}
Assert-Whole 'after those refusals'

# A recording that runs. It is the page of the installed program with a made-up tone in
# the place of the microphone (trial_program.py), and it gets a data folder of its own.
function Get-Recording {
    # Seconds recorded, pieces of sound delivered and bytes in its data folder, as the
    # stand-in says them. Nothing if it does not record.
    if ((Get-Said) -match '^recording (\d+) (\d+) (\d+)$') { [long]$Matches[1], [long]$Matches[2], [long]$Matches[3] }
}
function Wait-More($Earlier) {
    # The recording as it stands once it has gone on from an earlier look: more seconds,
    # more pieces of sound and more bytes on the disk. Nothing if that does not come
    # within half a minute. (Sound is written to the disk a few seconds at a time.)
    if (-not $Earlier) { return }
    $deadline = (Get-Date).AddSeconds(30)
    while ((Get-Date) -lt $deadline) {
        $now = Get-Recording
        if ($now -and $now[0] -gt $Earlier[0] -and $now[1] -gt $Earlier[1] -and $now[2] -gt $Earlier[2]) { return $now }
        Start-Sleep -Milliseconds 500
    }
}
function Get-Said {
    # What the stand-in says about its recording; it writes that file once a second.
    for ($try = 0; $try -lt 20; $try++) {
        try { $said = Get-Content -LiteralPath $says -Raw -ErrorAction Stop } catch { $said = '' }
        if ($said) { return $said }
        Start-Sleep -Milliseconds 100
    }
    ''
}
function Start-Open([string]$DataName, [int]$SecondsToEnd = 0) {
    # The stand-in, open without a recording, with a data folder of its own. Whoever
    # calls this sets $env:LCA_HOME back and sees to it that the program has ended.
    # With seconds: asked to end, it says yes and then takes that long.
    $env:LCA_HOME = Join-Path $env:RUNNER_TEMP $DataName
    New-Item -ItemType Directory -Path $env:LCA_HOME | Out-Null
    [IO.File]::WriteAllText((Join-Path $env:LCA_HOME 'keep.txt'), 'must stay')
    if (Test-Path -LiteralPath $says) { Remove-Item -LiteralPath $says -Force }
    $slowly = @()
    if ($SecondsToEnd) { $slowly = @("$SecondsToEnd") }
    $standIn = Start-Process -FilePath $Python -ArgumentList (@('-B', ('"{0}"' -f (Join-Path $PSScriptRoot 'trial_program.py')), ('"{0}"' -f $says), 'open') + $slowly) -PassThru -WindowStyle Hidden
    $null = $standIn.Handle
    $deadline = (Get-Date).AddSeconds(90)
    while ((Get-Said) -ne 'open' -and (Get-Date) -lt $deadline -and -not $standIn.HasExited) { Start-Sleep -Milliseconds 500 }
    if ((Get-Said) -ne 'open') {
        $ended = $standIn.HasExited
        if (-not $ended) { Stop-Process -Id $standIn.Id -Force }
        throw "FAILED: the installed program is not open (it says '$(Get-Said)'; ended by itself: $ended)"
    }
    'ok: the installed program is open' | Out-Host
    $standIn
}
function Get-Started {
    # What runs from the folder of the installation.
    @(Get-Process -Name python, pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($App, [StringComparison]::OrdinalIgnoreCase) })
}
$script:Reopened = @()
function Assert-OpenedAgain([string]$Log, [string]$AnswerFile) {
    # The installer opened the program again: it runs, it comes up, and asked to end the
    # way the installer asks, it ends. $script:Reopened holds what it found, also when
    # this stops halfway, for whoever cleans up.
    $script:Reopened = @()
    $state = Join-Path $env:LCA_HOME 'app.json'
    Assert-Said $Log 'so it is opened again' 'the installer opened it again'
    if ($Log -ne (Join-Path $env:LOCALAPPDATA 'LocalCallAssistant-Updates\install.log')) {
        Assert-Said $Log 'Restoring in the background' 'a hidden program stayed hidden'
        # No watcher is configured for these trials, so --background exits.
        Start-Sleep -Seconds 3
        Assert (-not (Get-Started)) 'no page process was left behind'
        return
    }
    $deadline = (Get-Date).AddSeconds(30)
    while (-not $script:Reopened -and (Get-Date) -lt $deadline) {
        $script:Reopened = @(Get-Started | Where-Object { $_.ProcessName -eq 'pythonw' })
        if (-not $script:Reopened) { Start-Sleep -Milliseconds 250 }
    }
    foreach ($one in $script:Reopened) { $null = $one.Handle }
    Assert ($script:Reopened.Count -gt 0) 'and the program of the version from before runs again'
    # It has come up when it has written down where its page is.
    $deadline = (Get-Date).AddSeconds(120)
    while (-not (Test-Path -LiteralPath $state) -and -not ($script:Reopened | Where-Object { $_.HasExited }) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
    Assert ((Test-Path -LiteralPath $state) -and -not ($script:Reopened | Where-Object { $_.HasExited })) 'it came up: it wrote down where its page is'
    if ($Log -eq (Join-Path $env:LOCALAPPDATA 'LocalCallAssistant-Updates\install.log')) {
        Invoke-Checked $Python @('-B', (Join-Path $PSScriptRoot 'trial_program.py'), 'reopened')
    }
    $deadline = (Get-Date).AddSeconds(60)
    while (-not (Get-Started | Where-Object { $_.MainWindowTitle -eq 'Local Call Assistant' }) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 250 }
    Assert ([bool](Get-Started | Where-Object { $_.MainWindowTitle -eq 'Local Call Assistant' })) 'the visible window returned'
    # Asked to end the way the installer asks, it says that it ends, and ends.
    $asked = Wait-Ended (Start-Process -FilePath (Join-Path $Program 'python\pythonw.exe') -ArgumentList '-B', '-m', 'local_call_assistant.desktop', '--quit', '--answer', ('"{0}"' -f $AnswerFile) -PassThru)
    Assert ($asked -eq 10 -and (Get-Content -LiteralPath $AnswerFile -Raw).Trim() -eq '10') "asked to end, it answers that it ends (exit code $asked)"
    foreach ($one in $script:Reopened) {
        Assert ($one.WaitForExit(60000) -and $one.ExitCode -eq 0) 'and it ended by itself, without an error'
    }
}
$ownData = $env:LCA_HOME
$env:LCA_HOME = Join-Path $env:RUNNER_TEMP 'lca-recording'
New-Item -ItemType Directory -Path $env:LCA_HOME | Out-Null
$says = Join-Path $env:RUNNER_TEMP 'says.txt'
$open = Start-Process -FilePath $Python -ArgumentList '-B', ('"{0}"' -f (Join-Path $PSScriptRoot 'trial_program.py')), ('"{0}"' -f $says), 'record', '0', ('"{0}"' -f $trialInstaller) -PassThru -WindowStyle Hidden
try {
    $deadline = (Get-Date).AddSeconds(90)
    while (-not ((Get-Recording) -and (Get-Recording)[0] -ge 1) -and (Get-Date) -lt $deadline -and -not $open.HasExited) { Start-Sleep -Milliseconds 500 }
    $first = Get-Recording
    Assert ($first -and $first[0] -ge 1) "a recording runs in the installed program ($(Get-Said))"
    $appDigest = Get-Digest $App
    $code = Invoke-Setup 'recording.log'
    Assert ($code -eq $Refused) "while a recording runs, the update is refused (exit code $code)"
    Assert-Said (Join-Path $env:RUNNER_TEMP 'recording.log') 'Its answer: 3' 'the program answered that it records'
    Assert-Said (Join-Path $env:RUNNER_TEMP 'recording.log') 'A recording is running' 'and the update says that a recording is running'
    # A new look after the refusal, and from there it has to go on.
    $between = Wait-More (Get-Recording)
    Assert ($between -and $between[2] -gt $first[2] -and -not $open.HasExited) "and the recording goes on, with sound arriving and written ($(Get-Said))"
    $code = Invoke-Removal
    Start-Sleep -Seconds 5
    Assert ($code -ne 0) "and so is the removal (exit code $code)"
    Assert-Said $RemovalLog 'A recording is running' 'and the removal says that a recording is running'
    Assert ((Get-Digest $App) -eq $appDigest) 'nothing in the program folder changed'
    $last = Wait-More (Get-Recording)
    Assert ($last -and $last[2] -gt $between[2] -and -not $open.HasExited) "and the recording still goes on, with sound arriving and written ($(Get-Said))"
} finally {
    if (-not $open.HasExited) { Stop-Process -Id $open.Id -Force }
    $open.WaitForExit()
    $env:LCA_HOME = $ownData
}
Assert (-not (Get-Process -Name pythonw -ErrorAction SilentlyContinue)) 'and nothing was opened afterwards'
Assert-Whole 'after those refusals'
Assert-DataUntouched 'after those refusals'

# The same when somebody keeps recordings inside the program folder, also half a set.
$own = Join-Path $Parts 'my calls'
New-Item -ItemType Directory -Path (Join-Path $own 'recordings') -Force | Out-Null
[IO.File]::WriteAllText((Join-Path $own 'recordings\call.wav'), 'invented')
[IO.File]::WriteAllText((Join-Path $own 'config.toml'), '')
Assert-Refused 'with recordings inside the program folder' 'kept inside the program folder'
Remove-Item -LiteralPath $own -Recurse -Force
Assert-Whole 'after those refusals'

# Only one installer, update or removal at a time, and meanwhile the program does not start.
$seen = & $Python -B -c 'from local_call_assistant.desktop import installed; print(installed.being_maintained())'
Assert ($seen -eq 'False') 'no installer at work: the program may start'
$held = [Threading.Mutex]::new($false, $Bundle.MaintenanceMutex)
try {
    $seen = & $Python -B -c 'from local_call_assistant.desktop import installed; print(installed.being_maintained())'
    Assert ($seen -eq 'True') 'the program sees the lock of the installer'
    Assert-Refused 'while another installation is at work' 'Another installation, update or removal'
} finally { $held.Dispose() }
Assert-Whole 'after those refusals'

# Windows lists the program in this folder: a copy of it somewhere else is not taken
# for the installation, whatever it says about itself.
$copy = Join-Path $env:RUNNER_TEMP 'a copy'
New-Item -ItemType Directory -Path (Join-Path $copy 'program') -Force | Out-Null
[IO.File]::WriteAllText((Join-Path $copy 'program\theirs.txt'), 'a copy of the program')
$theirs = Get-Digest $copy
Assert-UpdateRefused 'for a copy in another folder' @(('/DIR="{0}"' -f $copy))
Assert ((Get-Digest $copy) -eq $theirs) 'and nothing in that copy was changed'
# Nor is it installed a second time, into a folder that is still empty.
$elsewhere = Join-Path $env:RUNNER_TEMP 'an empty place'
Assert-UpdateRefused 'for a second installation in an empty folder' @(('/DIR="{0}"' -f $elsewhere))
Assert (-not (Test-Path -LiteralPath $elsewhere)) 'and nothing was put there'
Assert ((Get-ItemProperty -LiteralPath $Key).'Inno Setup: App Path' -eq $App) 'and Windows still lists the program where it is'

# A plain file with the name of one of the installer's folders is somebody's: it is
# named, and neither deleted nor taken for a folder that is missing.
[IO.File]::WriteAllText($OldProgram, 'mine')
Assert-Refused 'with a file where the installer needs a folder' 'There is a file where'
Assert ((Get-Content -LiteralPath $OldProgram -Raw) -eq 'mine') 'and that file is still there'
Remove-Item -LiteralPath $OldProgram -Force
# Nor is a folder of such a name deleted that is no version of this program: it could
# be somebody's copy of recordings, or of settings.
New-Item -ItemType Directory -Path (Join-Path $NewProgram 'recordings') -Force | Out-Null
[IO.File]::WriteAllText((Join-Path $NewProgram 'recordings\call.wav'), 'invented')
Assert-Refused 'with a folder of somebody else under the name for a new version' 'did not put there'
Assert ((Get-Content -LiteralPath (Join-Path $NewProgram 'recordings\call.wav') -Raw) -eq 'invented') 'and what is in it is still there'
Remove-Item -LiteralPath $NewProgram -Recurse -Force
New-Item -ItemType Directory -Path $GoneProgram | Out-Null
[IO.File]::WriteAllText((Join-Path $GoneProgram 'config.toml'), 'theirs')
Assert-Refused 'with a folder of somebody else under the name for a removal' 'did not put there'
Assert ((Get-Content -LiteralPath (Join-Path $GoneProgram 'config.toml') -Raw) -eq 'theirs') 'and what is in it is still there'
Remove-Item -LiteralPath $GoneProgram -Recurse -Force
# The same for something of the installer with something else beside it, deeper down,
# and for the folder of the program itself.
New-Item -ItemType Directory -Path (Join-Path $NewProgram 'backup\recordings') -Force | Out-Null
[IO.File]::WriteAllText((Join-Path $NewProgram 'requirements.txt'), 'looks like ours')
[IO.File]::WriteAllText((Join-Path $NewProgram 'backup\recordings\call.wav'), 'invented')
Assert-Refused 'with something of somebody else beside something of the installer' 'did not put there'
Assert ((Get-Content -LiteralPath (Join-Path $NewProgram 'backup\recordings\call.wav') -Raw) -eq 'invented') 'and what is in it is still there'
Remove-Item -LiteralPath $NewProgram -Recurse -Force
[IO.File]::WriteAllText((Join-Path $Program 'my settings.toml'), 'theirs')
Assert-Refused 'with a file of somebody else in the folder of the program' 'did not put there'
Assert ((Get-Content -LiteralPath (Join-Path $Program 'my settings.toml') -Raw) -eq 'theirs') 'and that file is still there'
Remove-Item -LiteralPath (Join-Path $Program 'my settings.toml') -Force
Assert-Whole 'after those refusals'

# What a power cut can leave. The installer that follows each time brings a version that
# does not pass its check, so it is seen which version is in the place afterwards.
# The mark is inside the program's own folders: at the top of a version, a file that the
# installer did not bring is taken for somebody's.
$marked = Join-Path $Program 'app\marked.txt'
$missing = Join-Path $Program 'app\local_call_assistant\cli.py'
# It went off exactly between the two names: the version before has its other name, and
# nothing is in its place.
[IO.File]::WriteAllText($marked, 'the version from before')
Rename-Item -LiteralPath $Program -NewName 'program.old'
Assert-NotUpdated 'after a power cut between the two names'
Assert ((Get-Content -LiteralPath $marked -Raw) -eq 'the version from before') 'and the version from before is back in its place'
# It went off right after the change, and the new version is damaged: a file is missing.
Copy-Item -LiteralPath $Program -Destination $OldProgram -Recurse
Remove-Item -LiteralPath $marked, $missing -Force
Assert-NotUpdated 'with a damaged version in the place and the one from before beside it'
Assert ((Test-Path -LiteralPath $marked) -and (Test-Path -LiteralPath $missing)) 'and a damaged new version never costs the good one from before'
# The same when its list of files is cut off: such a list does not get to say that all is well.
Copy-Item -LiteralPath $Program -Destination $OldProgram -Recurse
Remove-Item -LiteralPath $marked -Force
[IO.File]::WriteAllLines($List, [string[]](Get-Content -LiteralPath $List -TotalCount 10))
Assert-NotUpdated 'with a version whose list of files is cut off'
Assert (Test-Path -LiteralPath $marked) 'and the version from before is back'
# It went off right after the change, and the new version is whole: only clearing away
# the one before was left to do.
Copy-Item -LiteralPath $Program -Destination $OldProgram -Recurse
Remove-Item -LiteralPath $marked, (Join-Path $OldProgram 'python\python.exe') -Force
Assert-NotUpdated 'with a whole version in the place and a rest of the one before'
Assert ((Test-Path -LiteralPath $Python) -and -not (Test-Path -LiteralPath $marked)) 'and the whole version stayed'
# Two versions, and neither passes its check: nothing is touched. A file that cannot be
# read for a moment is no proof that a version is damaged.
Copy-Item -LiteralPath $Program -Destination $OldProgram -Recurse
Remove-Item -LiteralPath (Join-Path $OldProgram 'app\local_call_assistant\cli.py') -Force
Rename-Item -LiteralPath $missing -NewName 'cli.away'
Assert-UpdateRefused 'with two versions of which neither is whole'
Assert-Said $RefusedLog 'neither passes its check' 'and it says that neither passes its check'
Rename-Item -LiteralPath (Join-Path (Split-Path -Parent $missing) 'cli.away') -NewName 'cli.py'
Remove-Item -LiteralPath $OldProgram -Recurse -Force
Assert-Whole 'after that refusal'
# It went off while the program was being removed, and somebody wants it again.
Rename-Item -LiteralPath $Program -NewName 'program.gone'
Assert-NotUpdated 'after a removal that was cut off'
Assert (Test-Path -LiteralPath $Python) 'and the program has its name back'
# The same when its programs were being deleted already: they are kept aside until all
# of them are free, and come back.
Rename-Item -LiteralPath $Program -NewName 'program.gone'
$aside = Join-Path $GoneProgram 'python\python.exe'
Copy-Item -LiteralPath $aside -Destination "$aside.keep"
Remove-Item -LiteralPath $aside -Force
Assert-NotUpdated 'after a removal that was cut off while it deleted'
Assert ((Test-Path -LiteralPath $Python) -and -not (Test-Path -LiteralPath "$Python.keep")) 'and the program is whole again under its name'
# Nothing is left but a new version that never took its place, as after a power cut
# between copying and the change of names. It is whole and loads, so it is all there is
# and takes the place, before anything is copied again.
[IO.File]::WriteAllText($marked, 'all that is left')
Rename-Item -LiteralPath $Program -NewName 'program.new'
Assert-NotUpdated 'with nothing but a whole new version that never took its place'
Assert ((Test-Path -LiteralPath $Python) -and (Get-Content -LiteralPath $marked -Raw) -eq 'all that is left') 'and that version has the place'
Remove-Item -LiteralPath $marked -Force
Assert-Whole 'after what a power cut can leave'
Invoke-Checked $Python @('-B', '-m', 'local_call_assistant', 'status')
Assert-DataUntouched 'after the program was used again'

# An update that fails while it copies its files: Windows undoes what was copied, and
# the version in use was never away.
[IO.File]::WriteAllText((Join-Path $Program 'app\mark.txt'), 'the version in use')
$code = Invoke-Setup 'failed.log' @() $FailingSetup
Assert ($code -ne 0) "an update that cannot finish says so (exit code $code)"
Assert ((Get-Content -LiteralPath (Join-Path $env:RUNNER_TEMP 'failed.log') -Raw) -match 'Rolling back changes') 'it had copied its files and was undone'
Assert ((Get-Content -LiteralPath (Join-Path $Program 'app\mark.txt') -Raw) -eq 'the version in use') 'the version in use is in its place, as it was'
Assert-Whole 'after the failed update'
Assert-DataUntouched 'after the failed update'
Invoke-Checked $Python @('-B', '-m', 'local_call_assistant', 'status')
Assert-DataUntouched 'after the program was used again'

# The same when every file was copied and one of them is not as it was built: by then
# Windows undoes nothing any more, so the installer puts the version before back in its
# place itself and says so. That installer calls itself a later version; Windows must
# list the version before again.
$listed = Get-ItemProperty -LiteralPath $Key
$code = Invoke-Setup 'failed-late.log' @() $FailingAtTheEndSetup
Assert ($code -eq $NotCompleted) "an update with a file that is not as it was built says so (exit code $code)"
Assert ((Get-Content -LiteralPath (Join-Path $env:RUNNER_TEMP 'failed-late.log') -Raw) -match 'Not in place as it was built') 'it had copied its files and checked them'
Assert ((Get-Content -LiteralPath (Join-Path $Program 'app\mark.txt') -Raw) -eq 'the version in use') 'the version in use is back, as it was'
$now = Get-ItemProperty -LiteralPath $Key
Assert ($now.DisplayVersion -eq $listed.DisplayVersion -and $now.DisplayVersion -ne '9.9.9.9') "Windows lists the version before again ($($now.DisplayVersion))"
Assert ((Get-Value $now 'MajorVersion') -eq (Get-Value $listed 'MajorVersion') -and (Get-Value $now 'MinorVersion') -eq (Get-Value $listed 'MinorVersion')) 'also by its numbers'
Assert-Whole 'after the update that failed at the end'
Assert-DataUntouched 'after the update that failed at the end'

# A link to a website with the name of the program is not ours. Windows keeps it under
# the same name as an icon, so the installer writes no icon there and leaves it alone.
$desktop = Get-Icon 'DesktopDirectory'
Remove-Item -LiteralPath $desktop -Force
$website = [IO.Path]::ChangeExtension($desktop, '.url')
[IO.File]::WriteAllText($website, "[InternetShortcut]$([char]13)$([char]10)URL=https://example.org/$([char]13)$([char]10)")
$code = Invoke-Setup 'website.log' @('/TASKS=desktopicon')
Assert ($code -eq 0) "the update next to a link of the same name went through (exit code $code)"
Assert ((Get-Content -LiteralPath $website -Raw) -match 'example\.org') 'the link to a website of the same name was left alone'
Assert (-not (Test-Path -LiteralPath $desktop)) 'and no icon was put next to it'
Assert (-not (Test-Path -LiteralPath (Join-Path $Program 'app\mark.txt'))) 'nothing of the version before is left'
Assert-Whole 'after that update'
Assert-DataUntouched 'after that update'
Remove-Item -LiteralPath $website -Force

# An icon of the same name that opens something else is left alone too, now and when removing.
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($desktop)
$link.TargetPath = $Notepad
$link.Save()

# What Windows lists decides whose the folder is. A newer version is not replaced by an
# older one.
$listed = Get-ItemProperty -LiteralPath $Key
Set-ItemProperty -LiteralPath $Key -Name 'DisplayVersion' -Value '9.9.9.9'
try {
    Assert-UpdateRefused 'with a newer version in the Windows app list'
    Assert ((Get-Content -LiteralPath (Join-Path $env:RUNNER_TEMP 'refused.log') -Raw) -match 'A newer version is already installed') 'and it says that a newer version is installed'
} finally {
    Set-ItemProperty -LiteralPath $Key -Name 'DisplayVersion' -Value $listed.DisplayVersion
}
# An installation that Windows lists in another folder is neither updated nor removed
# from here: the removal would take the line of that other installation with it.
# The folder is named, or the installer would go where Windows lists the program.
$listedIn = 'Inno Setup: App Path'
Set-ItemProperty -LiteralPath $Key -Name $listedIn -Value (Join-Path $env:RUNNER_TEMP 'elsewhere')
try {
    Assert-Refused 'with an installation that Windows lists in another folder' 'in another folder' @(('/DIR="{0}"' -f $App))
} finally {
    Set-ItemProperty -LiteralPath $Key -Name $listedIn -Value (Get-Value $listed $listedIn)
}
Assert (-not (Test-Path -LiteralPath (Join-Path $env:RUNNER_TEMP 'elsewhere'))) 'and nothing was put into that other folder'
# And a folder with things in it that Windows does not list at all is somebody's.
function Invoke-Reg([string[]]$Arguments) {
    # Not called with &: reg.exe says on its error output that all went well.
    (Start-Process -FilePath 'reg.exe' -ArgumentList $Arguments -Wait -PassThru -WindowStyle Hidden).ExitCode
}
$kept = Join-Path $env:RUNNER_TEMP 'listed.reg'
$code = Invoke-Reg @('export', ('"{0}"' -f ($Key -replace '^HKCU:', 'HKCU')), ('"{0}"' -f $kept), '/y')
Assert ($code -eq 0 -and (Test-Path -LiteralPath $kept)) 'the line in the Windows app list is kept aside'
Remove-Item -LiteralPath $Key -Recurse -Force
try {
    $appDigest = Get-Digest $App
    $code = Invoke-Setup 'unlisted.log'
    Assert ($code -eq $Refused) "a folder that Windows does not list is not installed into (exit code $code)"
    Assert ((Get-Digest $App) -eq $appDigest) 'and nothing in it changed'
    Assert-Said (Join-Path $env:RUNNER_TEMP 'unlisted.log') 'Windows does not list' 'and it says that Windows does not list the program there'
    Assert (-not (Test-Path -LiteralPath $Key)) 'and it wrote no line into the Windows app list'
} finally {
    $code = Invoke-Reg @('import', ('"{0}"' -f $kept))
}
Assert ($code -eq 0 -and (Get-ItemProperty -LiteralPath $Key).DisplayVersion -eq $listed.DisplayVersion) 'Windows lists the program again, as before'
Assert-Whole 'after those refusals'
Assert-DataUntouched 'after those refusals'

# Windows does not give the folder its name back after the proof that nothing runs.
# The program is open, without a recording, so it is asked to end and ends. Then the
# person is told exactly that, nothing is started that is not there, and the next run
# puts the folder back under its name.
# A mark tells the version from before apart from one the installer brings.
$markName = 'app\from-before.txt'
[IO.File]::WriteAllText((Join-Path $Program $markName), 'before the folder lost its name')
$wholeBefore = Get-Digest $Program
$open = Start-Open 'lca-open'
try {
    $code = Invoke-Setup 'name.log' @() $LosesTheNameSetup
    Assert ($code -eq $Refused) "an update that does not get the name of the folder back stops there (exit code $code)"
    Assert-Said (Join-Path $env:RUNNER_TEMP 'name.log') 'did not give the folder of .+ its name back' 'and it says exactly that'
    Assert-Said (Join-Path $env:RUNNER_TEMP 'name.log') 'open it again afterwards' 'and that it has to be opened again afterwards, because nobody does that then'
    Assert ($open.WaitForExit(30000) -and $open.ExitCode -eq 0) 'the program was asked to end, and ended by itself'
    Assert (-not (Test-Path -LiteralPath $Program)) 'nothing is in the place of the program'
    Assert ((Get-Digest $OldProgram) -eq $wholeBefore -and (Test-Path -LiteralPath (Join-Path $OldProgram $markName))) 'the version is whole under its other name, byte for byte'
    Start-Sleep -Seconds 3
    Assert (-not (Get-Started)) 'and nothing was started that is not there'
    Assert ((Get-Content -LiteralPath (Join-Path $env:LCA_HOME 'keep.txt') -Raw) -eq 'must stay') 'what was in its data folder is still there'
} finally {
    if (-not $open.HasExited) { Stop-Process -Id $open.Id -Force }
    $open.WaitForExit()
    $env:LCA_HOME = $ownData
}
Assert ((Get-Digest $Parts) -eq $partsBefore) 'the speech parts are the same, byte for byte'
Assert-DataUntouched 'after the folder lost its name'

# The next update puts that in order, and holds its lock while it works.
$lockSeen = $false
$update = Start-Process -FilePath $Setup -ArgumentList (Get-Arguments 'update.log' @('/TASKS=desktopicon')) -PassThru
$null = $update.Handle
while (-not $update.HasExited) {
    $lock = $null
    if ([Threading.Mutex]::TryOpenExisting($Bundle.MaintenanceMutex, [ref]$lock)) { $lockSeen = $true; $lock.Dispose() }
    Start-Sleep -Milliseconds 50
}
Assert ($update.ExitCode -eq 0) "the update after that went through (exit code $($update.ExitCode))"
Assert $lockSeen 'the installer held its lock while it worked'
$lock = $null
Assert (-not [Threading.Mutex]::TryOpenExisting($Bundle.MaintenanceMutex, [ref]$lock)) 'and let it go afterwards'
Assert-Whole 'after the update'
Assert (-not (Get-Process -Name pythonw -ErrorAction SilentlyContinue)) 'the program was not opened: it was not open before'
Assert ((Get-Target $desktop) -eq $Notepad) 'the icon of somebody else on the desktop was left alone'
Assert-DataUntouched 'after the update'
Assert ((Get-Target (Get-Icon 'Programs')).StartsWith($App, [StringComparison]::OrdinalIgnoreCase)) 'the Start menu icon is there'

# The same at the very end: the new version does not pass its check, and Windows does
# not give the version from before its name back. The person is told exactly that, the
# version from before is whole under its other name, Windows lists it again, and the
# next run puts it back.
$shownBefore = (Get-ItemProperty -LiteralPath $Key).DisplayVersion
Assert (-not (Test-Path -LiteralPath (Join-Path $Program $markName))) 'the update before this brought a version without the mark'
[IO.File]::WriteAllText((Join-Path $Program $markName), 'before the folder lost its name at the end')
$wholeBefore = Get-Digest $Program
$open = Start-Open 'lca-open-late'
try {
    $code = Invoke-Setup 'name-late.log' @() $LosesTheNameAtTheEndSetup
    Assert ($code -eq $NotCompleted) "an update that fails and does not get the name back says that it did not take its place (exit code $code)"
    Assert-Said (Join-Path $env:RUNNER_TEMP 'name-late.log') 'Not in place as it was built' 'it had copied its files and checked them'
    Assert-Said (Join-Path $env:RUNNER_TEMP 'name-late.log') 'did not give the folder of .+ its name back' 'it says that the folder did not get its name back'
    Assert-Said (Join-Path $env:RUNNER_TEMP 'name-late.log') 'open it again afterwards' 'and that it has to be opened again afterwards'
    Assert ($open.WaitForExit(30000) -and $open.ExitCode -eq 0) 'the program was asked to end, and ended by itself'
    Assert (-not (Test-Path -LiteralPath $Program)) 'nothing is in the place of the program'
    Assert ((Get-Digest $OldProgram) -eq $wholeBefore -and (Test-Path -LiteralPath (Join-Path $OldProgram $markName))) 'the version from before is whole under its other name, byte for byte'
    Assert ((Test-Path -LiteralPath (Join-Path $NewProgram 'python\python.exe')) -and -not (Test-Path -LiteralPath (Join-Path $NewProgram $markName))) 'and the new one is kept beside it: nothing more was deleted'
    Assert ((Get-ItemProperty -LiteralPath $Key).DisplayVersion -eq $shownBefore) "Windows lists the version from before again ($shownBefore)"
    Start-Sleep -Seconds 3
    Assert (-not (Get-Started)) 'and nothing was started that is not there'
    Assert ((Get-Content -LiteralPath (Join-Path $env:LCA_HOME 'keep.txt') -Raw) -eq 'must stay') 'what was in its data folder is still there'
} finally {
    if (-not $open.HasExited) { Stop-Process -Id $open.Id -Force }
    $open.WaitForExit()
    $env:LCA_HOME = $ownData
}
Assert ((Get-Digest $Parts) -eq $partsBefore) 'the speech parts are the same, byte for byte'
Assert-DataUntouched 'after the folder lost its name at the end'
# The next run puts the version from before back first. It is one that fails at the end
# too, so what is in the place afterwards is that version and no new one.
$code = Invoke-Setup 'name-back.log' @() $FailingAtTheEndSetup
Assert ($code -eq $NotCompleted) "the next run brings a version that does not pass either (exit code $code)"
Assert ((Get-Digest $Program) -eq $wholeBefore -and (Test-Path -LiteralPath (Join-Path $Program $markName))) 'and the version from before is back in its place, byte for byte'
Assert-Whole 'after that run'
Assert-DataUntouched 'after that run'

# An update that does not happen closes the open program and opens it again, so nothing
# is lost by trying. What it opens is the program itself, with a data folder of its own
# here. It gets -B from the installer, so it writes nothing next to the code. (What the
# program writes into its speech parts while it works is not looked at here: this one
# has not finished its first start, so it does not load them.)
$open = Start-Open 'lca-reopened'
try {
    $code = Invoke-Setup 'reopened.log' @() $FailingAtTheEndSetup
    Assert ($code -eq $NotCompleted) "an update that fails at the end, with the program open, says that it did not take its place (exit code $code)"
    Assert ($open.WaitForExit(30000) -and $open.ExitCode -eq 0) 'the program was asked to end, and ended by itself'
    Assert-OpenedAgain (Join-Path $env:RUNNER_TEMP 'reopened.log') (Join-Path $env:RUNNER_TEMP 'reopened-answer.txt')
    Assert ((Get-Content -LiteralPath (Join-Path $env:LCA_HOME 'keep.txt') -Raw) -eq 'must stay') 'what was in its data folder is still there'
} finally {
    # Also what was opened and not yet found when a check above stopped this.
    foreach ($left in @($open) + $script:Reopened + @(Get-Started | Where-Object { $_.ProcessName -eq 'pythonw' })) {
        if (-not $left.HasExited) { Stop-Process -Id $left.Id -Force }
        $left.WaitForExit()
    }
    $env:LCA_HOME = $ownData
}
Assert ((Get-Digest $Program) -eq $wholeBefore) 'the program folder is the same as before, byte for byte'
Assert-Whole 'after the program was opened again'
Assert-DataUntouched 'after the program was opened again'

# A program that says yes to closing and then needs longer than it is waited for
# (desktop/starter.py, END_SECONDS). The installer goes on looking for a while. This one
# is gone in that time: it is a program the installer closed, so the update goes on and
# the program is opened again afterwards.
$script:Reopened = @()
$open = Start-Open 'lca-slow-in-time' $EndsInTime
try {
    $code = Invoke-Setup 'slow-in-time.log' @() $FailingAtTheEndSetup
    Assert-Said (Join-Path $env:RUNNER_TEMP 'slow-in-time.log') 'Its answer: 9' 'a program that takes long to end says that it is on its way out'
    Assert ($code -eq $NotCompleted) "it was gone in time, so the update went on to its end (exit code $code)"
    Assert ($open.WaitForExit(30000) -and $open.ExitCode -eq 0) 'it ended by itself'
    Assert-OpenedAgain (Join-Path $env:RUNNER_TEMP 'slow-in-time.log') (Join-Path $env:RUNNER_TEMP 'slow-in-time-answer.txt')
    Assert ((Get-Content -LiteralPath (Join-Path $env:LCA_HOME 'keep.txt') -Raw) -eq 'must stay') 'what was in its data folder is still there'
} finally {
    # Also what was opened and not yet found when a check above stopped this.
    foreach ($left in @($open) + $script:Reopened + @(Get-Started | Where-Object { $_.ProcessName -eq 'pythonw' })) {
        if (-not $left.HasExited) { Stop-Process -Id $left.Id -Force }
        $left.WaitForExit()
    }
    $env:LCA_HOME = $ownData
}
Assert ((Get-Digest $Program) -eq $wholeBefore) 'the program folder is the same as before, byte for byte'
Assert-DataUntouched 'after a program that took long to end'

# This one is not gone in that time. Nothing is changed, the person is told to wait and
# not to close a window that is closing, and nothing is opened beside the one that is
# still on its way out.
$open = Start-Open 'lca-slow' $EndsTooLate
try {
    $code = Invoke-Setup 'slow.log'
    Assert ($code -eq $Refused) "an update stops while the program is still on its way out (exit code $code)"
    Assert-Said (Join-Path $env:RUNNER_TEMP 'slow.log') 'Its answer: 9' 'the program had said that it is on its way out'
    Assert-Said (Join-Path $env:RUNNER_TEMP 'slow.log') 'was asked to close and is still finishing something' 'and the installer says that, not that it does not answer'
    Assert (-not $open.HasExited) 'the program was not ended from outside'
    Assert (-not (Get-Started | Where-Object { $_.Id -ne $open.Id })) 'and nothing was opened beside it'
    Assert (-not ((Get-Content -LiteralPath (Join-Path $env:RUNNER_TEMP 'slow.log') -Raw) -match 'The program was open before')) 'the installer did not try to open it again either'
    Assert ((Get-Digest $Program) -eq $wholeBefore) 'the program folder is the same as before, byte for byte'
    Assert ($open.WaitForExit(120000) -and $open.ExitCode -eq 0) 'afterwards it ended by itself'
    Assert ((Get-Content -LiteralPath (Join-Path $env:LCA_HOME 'keep.txt') -Raw) -eq 'must stay') 'what was in its data folder is still there'
} finally {
    if (-not $open.HasExited) { Stop-Process -Id $open.Id -Force }
    $open.WaitForExit()
    $env:LCA_HOME = $ownData
}
Assert-Whole 'after a program that was too slow to end'
Assert-DataUntouched 'after a program that was too slow to end'

# An icon that cannot be written is no reason to fail: a folder has its name.
$start = Get-Icon 'Programs'
Remove-Item -LiteralPath $start -Force
New-Item -ItemType Directory -Path $start | Out-Null
$code = Invoke-Setup 'no-icon.log'
Assert ($code -eq 0) "the update goes through without that icon (exit code $code)"
Assert (Test-Path -LiteralPath $start -PathType Container) 'and the folder of that name is still there'
Assert-Whole 'after the next update'
Assert-DataUntouched 'after the next update'
Remove-Item -LiteralPath $start -Force
$code = Invoke-Setup 'again.log'
Assert ($code -eq 0) "and once more, with room for the icon (exit code $code)"
Assert ((Get-Target $start).StartsWith($App, [StringComparison]::OrdinalIgnoreCase)) 'the Start menu icon is back'
Assert-DataUntouched 'after all updates'

# A version that a power cut left under another name, with something still running from
# it: the removal would delete that folder, so it waits too.
Copy-Item -LiteralPath $Program -Destination $OldProgram -Recurse
$busy = Start-Process -FilePath (Join-Path $OldProgram 'python\python.exe') -ArgumentList '-B', '-c', '"import time; time.sleep(900)"' -PassThru -WindowStyle Hidden
Start-Sleep -Seconds 2
try {
    $appDigest = Get-Digest $App
    $code = Invoke-Removal
    Start-Sleep -Seconds 5
    Assert ($code -ne 0) "with something running from a version under another name, the removal says that it did not happen (exit code $code)"
    Assert-Said $RemovalLog 'In use: .*program\.old' 'and it says what is in use'
    Assert ((Get-Digest $App) -eq $appDigest) 'nothing in the program folder changed'
    Assert (-not $busy.HasExited) 'and what ran goes on running'
} finally { Stop-Process -Id $busy.Id -Force }
$busy.WaitForExit()
Remove-Item -LiteralPath $OldProgram -Recurse -Force
Assert-Whole 'after that refusal'

# A real handover from the installed program. Only the trial supplies a local release.
$env:LCA_HOME = Join-Path $env:RUNNER_TEMP 'lca-handover'
New-Item -ItemType Directory -Path $env:LCA_HOME | Out-Null
$kept = Join-Path $env:LCA_HOME 'keep.txt'
[IO.File]::WriteAllText($kept, 'must stay')
$updateLog = Join-Path $env:LOCALAPPDATA 'LocalCallAssistant-Updates\install.log'
$open = Start-Process -FilePath $Python -ArgumentList '-B', ('"{0}"' -f (Join-Path $PSScriptRoot 'trial_program.py')), ('"{0}"' -f $says), 'open', '0', ('"{0}"' -f $trialInstaller) -PassThru -WindowStyle Hidden
try {
    Assert ($open.WaitForExit(180000) -and $open.ExitCode -eq 0) "the running program handed over and closed ($(Get-Said))"
    $deadline = (Get-Date).AddSeconds(120)
    while ((Get-Date) -lt $deadline -and -not (Select-String -LiteralPath $updateLog -Pattern 'so it is opened again' -Quiet -ErrorAction SilentlyContinue)) { Start-Sleep -Seconds 1 }
    Assert-OpenedAgain $updateLog (Join-Path $env:RUNNER_TEMP 'higher-answer.txt')
    Assert ((Get-ItemProperty -LiteralPath $Key).DisplayVersion -eq '9.9.9.100') 'Windows lists the higher build'
    Invoke-Checked $Python @('-B', '-c', 'from local_call_assistant.version import VERSION; assert VERSION == "9.9.9"')
    Assert ((Get-Content -LiteralPath $kept -Raw) -eq 'must stay') 'the running program kept its data'
    Assert-DataUntouched 'after the handover'
} finally {
    if (Test-Path -LiteralPath $updateLog) { Copy-Item -LiteralPath $updateLog -Destination (Join-Path $env:RUNNER_TEMP 'handover.log') -Force }
    foreach ($left in @($open) + @(Get-Started)) {
        if (-not $left.HasExited) { Stop-Process -Id $left.Id -Force }
    }
    $env:LCA_HOME = $ownData
}

# Remove it. The uninstaller goes on in a copy of itself; the folder tells when it is through.
$code = Invoke-Removal
$deadline = (Get-Date).AddSeconds(90)
while ((Test-Path -LiteralPath $App) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 1 }
Assert ($code -eq 0) "the removal ran without showing anything (exit code $code)"
Assert (-not (Get-Process -Name pythonw -ErrorAction SilentlyContinue)) 'nothing was opened by all of this'
if (Test-Path -LiteralPath $App) { Get-ChildItem -LiteralPath $App -Recurse | Select-Object -First 20 -ExpandProperty FullName }
Assert (-not (Test-Path -LiteralPath $App)) 'the program folder is gone'
Assert (-not (Test-Path -LiteralPath $start)) 'the Start menu icon is gone'
Assert ((Get-Target $desktop) -eq $Notepad) 'the icon of somebody else is still there'
Remove-Item -LiteralPath $desktop -Force
Assert (-not (Test-Path -LiteralPath $Key)) 'the line in the Windows app list is gone'
Assert-DataUntouched 'after the removal'
'All checks passed.'
