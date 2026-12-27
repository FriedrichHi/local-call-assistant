<#
Tries the installer for real: install without showing anything, start its Python, let uv
fill the folder for the speech parts, import them, update over it, remove it, and check
after every step that the folder with recordings and settings is the same, byte for byte.
In between, everything that must be refused or put in order: a folder of somebody else,
a program that runs, recordings inside the program folder, a second installer, what a
cut-off update left, an update that fails after it copied its files, and one that finds
at the very end that a file is not as it was built.

It installs and removes the program for the current user, so it runs on GitHub's
machine only, and always with a data folder of its own.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Setup,
    # The same installer with one file that is not there (Build-Installer.ps1 -WithFailingVariant).
    [Parameter(Mandatory)][string]$FailingSetup,
    # The same installer with a list of files that does not fit what it copies.
    [Parameter(Mandatory)][string]$FailingAtTheEndSetup
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($env:GITHUB_ACTIONS -ne 'true') {
    throw 'This test installs and removes the program. It runs on GitHub''s machine only.'
}

$Bundle = Import-PowerShellDataFile (Join-Path $PSScriptRoot 'Bundle.psd1')
$Silent = '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'
$App = Join-Path $env:LOCALAPPDATA "Programs\$($Bundle.Name)"
$Program = Join-Path $App 'program'
$Aside = Join-Path $App 'program.before'
$Mark = 'installation.txt'
# The installer's note of what it has begun and not finished: its first line is the
# AppId, then a word for each thing. Without the word a folder is not the installer's.
$Note = Join-Path $App 'update-in-progress.txt'
$NewLine = "$([char]13)$([char]10)"
$Python = Join-Path $Program 'python\python.exe'
$Parts = Join-Path $App 'parts'
$Key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{$($Bundle.AppId)}_is1"
$Refused = 7  # Inno Setup: the step before installing found that it cannot go on
$NotCompleted = 20  # installer.iss: every file was copied, but not all are as they were built
$Notepad = Join-Path $env:WINDIR 'System32\notepad.exe'
$WaitSeconds = 600

function Get-Icon([string]$Place) {
    # Looked up when needed: a fresh machine may not have these folders yet.
    $folder = [Environment]::GetFolderPath([Environment+SpecialFolder]$Place, [Environment+SpecialFolderOption]::DoNotVerify)
    Join-Path $folder "$($Bundle.Name).lnk"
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
    Wait-Ended (Start-Process -FilePath (Join-Path $App 'unins000.exe') -ArgumentList $Silent -PassThru)
}

function Get-Digest([string]$Folder) {
    # Every folder and every file with its content, to see that nothing at all changed.
    $lines = foreach ($entry in Get-ChildItem -LiteralPath $Folder -Recurse -Force | Sort-Object FullName) {
        $name = $entry.FullName.Substring($Folder.Length)
        if ($entry.PSIsContainer) { "folder $name" } else { "file $name $($entry.Length) $((Get-FileHash -LiteralPath $entry.FullName -Algorithm SHA256).Hash)" }
    }
    $lines -join [char]10
}

function Assert-DataUntouched([string]$When) {
    Assert ((Get-Digest $data) -eq $before) "$($When): the folder with recordings and settings is the same, byte for byte"
}

function Assert-Whole([string]$Why) {
    Assert (Test-Path -LiteralPath (Join-Path $Program 'app\local_call_assistant\__init__.py')) "$($Why): the program is whole"
    Assert (Test-Path -LiteralPath (Join-Path $Parts 'faster_whisper')) "$($Why): the speech parts are whole"
    Assert (-not (Get-ChildItem -LiteralPath $App -Directory | Where-Object Name -match '\.(before|old)$')) "$($Why): nothing is left moved aside"
    Assert (-not (Test-Path -LiteralPath $Note)) "$($Why): no installation is noted as in progress"
    Assert (Test-Path -LiteralPath $Key) "$($Why): Windows still lists the program"
    Assert (Test-Path -LiteralPath (Join-Path $App 'unins000.exe')) "$($Why): it can still be removed"
    Assert ((Get-Content -LiteralPath (Join-Path $Program $Mark) -Raw).StartsWith($Bundle.AppId)) "$($Why): the version says that it is whole"
    Invoke-Checked $Python @('-c', 'import local_call_assistant, faster_whisper')
}

function Assert-UpdateRefused([string]$Why, [string[]]$More = @()) {
    # The update does not go through, and the program folder and the data folder are
    # exactly as they were.
    $program = Get-Digest $App
    $code = Invoke-Setup 'refused.log' $More
    Assert ($code -eq $Refused) "$($Why): the update is refused before anything changes (exit code $code)"
    Assert ((Get-Digest $App) -eq $program) "$($Why): nothing in the program folder changed"
    Assert-DataUntouched $Why
}

function Assert-Refused([string]$Why) {
    # Neither an update nor the removal may go through, and everything stays as it was.
    Assert-UpdateRefused $Why
    $program = Get-Digest $App
    $code = Invoke-Removal
    Start-Sleep -Seconds 5
    Assert ($code -ne 0) "$($Why): the removal says that it did not happen (exit code $code)"
    Assert ((Get-Digest $App) -eq $program) "$($Why): the removal is refused, and nothing in the program folder changed"
    Assert-DataUntouched "$Why, after the removal was refused"
}

function New-Version([string]$Folder, [string]$Sign, [string]$Says) {
    # A folder that stands for a version of the program moved aside, with what it says
    # about itself.
    New-Item -ItemType Directory -Path $Folder -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $Folder $Sign), 'an older version')
    if ($Says) { [IO.File]::WriteAllText((Join-Path $Folder $Mark), $Says) }
}

$Good = "$($Bundle.AppId)$([char]13)$([char]10)$($Bundle.Name) 0.0.1$([char]13)$([char]10)"

# A data folder of its own. What the program itself puts there, it puts there before
# the comparisons that follow its first use.
$data = Join-Path $env:RUNNER_TEMP 'lca-data'
New-Item -ItemType Directory -Path $data -Force | Out-Null
[IO.File]::WriteAllText((Join-Path $data 'keep.txt'), 'must stay')
$env:LCA_HOME = $data
$env:UV_CACHE_DIR = Join-Path $env:RUNNER_TEMP 'uv-cache'
$env:UV_PYTHON_DOWNLOADS = 'never'
$before = Get-Digest $data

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
foreach ($place in 'Programs', 'DesktopDirectory') {
    Assert (-not (Test-Path -LiteralPath (Get-Icon $place))) "and no icon is left: $place"
}
Assert-DataUntouched 'after that first installation failed'

# A folder that has other things in it is not taken over.
$foreign = Join-Path $env:RUNNER_TEMP 'somebody else'
foreach ($name in 'program', 'parts') { New-Item -ItemType Directory -Path (Join-Path $foreign $name) -Force | Out-Null }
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
foreach ($place in 'Programs', 'DesktopDirectory') {
    Assert ((Get-Target (Get-Icon $place)).StartsWith($App, [StringComparison]::OrdinalIgnoreCase)) "icon: $place"
}
$shown = Get-ItemProperty -LiteralPath $Key
Assert ($shown.DisplayVersion -match '^\d+\.\d+\.\d+\.\d+$') "Windows shows four numbers as the version ($($shown.DisplayVersion))"
Assert ($shown.DisplayName -eq $Bundle.Name) "Windows shows the name ($($shown.DisplayName))"
Assert (((Get-ChildItem -LiteralPath $App -Force | ForEach-Object Name | Sort-Object) -join ',') -eq 'program,unins000.dat,unins000.exe') 'the folder has the program and its removal, nothing else'
Assert-DataUntouched 'after the installation'

Invoke-Checked $Python @('-c', 'import sys, local_call_assistant; print("Python", sys.version.split()[0], "runs the program from", local_call_assistant.__file__)')
$paths = & $Python -c 'import sys; print("\n".join(sys.path))'
Assert (-not ($paths | Where-Object { $_ -and -not $_.StartsWith($App, [StringComparison]::OrdinalIgnoreCase) })) 'this Python looks for code only in the program folder'
$found = & $Python -c 'from local_call_assistant.desktop import installed; print(installed.program_folder())'
Assert ($found -eq $App) "the program knows where the installer put it ($found)"

# The speech parts, as the first start downloads them: fixed versions, every file checked.
Invoke-Checked (Join-Path $Program 'uv\uv.exe') @('pip', 'install', '--python', $Python, '--target', $Parts,
    '--require-hashes', '--only-binary', ':all:', '-r', (Join-Path $Program 'requirements.txt'))
Invoke-Checked $Python @('-c', 'import faster_whisper, av, ctranslate2; print("faster-whisper", faster_whisper.__version__, "imports")')
Assert-DataUntouched 'after the speech parts were downloaded'
# The program makes its folders the first time it is used. From here on nothing may
# change in the folder with recordings and settings.
Invoke-Checked $Python @('-m', 'local_call_assistant', 'status')
New-Item -ItemType Directory -Path (Join-Path $Parts 'empty') | Out-Null  # an empty folder is no reason to refuse
$before = Get-Digest $data
Assert ($before -match 'keep\.txt' -and $before -match 'folder \\manifests') 'the data folder has something in it to compare'
Invoke-Checked $Python @('-m', 'local_call_assistant', 'status')
Assert-DataUntouched 'after the program was used again'

# While something of the program runs, nothing is updated or removed. A recording runs
# in exactly such a process, and the installer must never end it.
$busy = Start-Process -FilePath $Python -ArgumentList '-c', '"import time; time.sleep(900)"' -PassThru -WindowStyle Hidden
Start-Sleep -Seconds 2
try {
    Assert-Refused 'while the program runs'
    Assert (-not $busy.HasExited) 'and what ran goes on running'
} finally { Stop-Process -Id $busy.Id -Force }
$busy.WaitForExit()
Assert (-not (Get-Process -Name pythonw -ErrorAction SilentlyContinue)) 'and nothing was opened afterwards: this did not close anything'
Assert-Whole 'after those refusals'

# The same when somebody keeps recordings inside the program folder, also half a set.
$own = Join-Path $Parts 'my calls'
New-Item -ItemType Directory -Path (Join-Path $own 'recordings') -Force | Out-Null
[IO.File]::WriteAllText((Join-Path $own 'recordings\call.wav'), 'invented')
[IO.File]::WriteAllText((Join-Path $own 'config.toml'), '')
Assert-Refused 'with recordings inside the program folder'
Remove-Item -LiteralPath $own -Recurse -Force
Assert-Whole 'after those refusals'

# Only one installer, update or removal at a time, and meanwhile the program does not start.
$seen = & $Python -c 'from local_call_assistant.desktop import installed; print(installed.being_maintained())'
Assert ($seen -eq 'False') 'no installer at work: the program may start'
$held = [Threading.Mutex]::new($false, $Bundle.MaintenanceMutex)
try {
    $seen = & $Python -c 'from local_call_assistant.desktop import installed; print(installed.being_maintained())'
    Assert ($seen -eq 'True') 'the program sees the lock of the installer'
    Assert-Refused 'while another installation is at work'
} finally { $held.Dispose() }
Assert-Whole 'after those refusals'

# Windows lists the program in this folder: a copy of it somewhere else is not taken
# for the installation, whatever it says about itself.
$copy = Join-Path $env:RUNNER_TEMP 'a copy'
New-Version (Join-Path $copy 'program') 'theirs.txt' $Good
$theirs = Get-Digest $copy
Assert-UpdateRefused 'for a copy in another folder' @(('/DIR="{0}"' -f $copy))
Assert ((Get-Digest $copy) -eq $theirs) 'and nothing in that copy was changed'
# Nor is it installed a second time, into a folder that is still empty.
$elsewhere = Join-Path $env:RUNNER_TEMP 'an empty place'
Assert-UpdateRefused 'for a second installation in an empty folder' @(('/DIR="{0}"' -f $elsewhere))
Assert (-not (Test-Path -LiteralPath $elsewhere)) 'and nothing was put there'
Assert ((Get-ItemProperty -LiteralPath $Key).'Inno Setup: App Path' -eq $App) 'and Windows still lists the program where it is'

# Files of an earlier update that cannot be deleted: nothing is moved before they are gone.
New-Item -ItemType Directory -Path (Join-Path $App 'program.old') | Out-Null
[IO.File]::WriteAllText((Join-Path $App 'program.old\rest.txt'), 'left over')
[IO.File]::WriteAllText($Note, "$($Bundle.AppId)$($NewLine)waste$NewLine")
$whole = Get-Digest $App
$stuck = [IO.File]::Open((Join-Path $App 'program.old\rest.txt'), 'Open', 'Read', 'None')
try {
    $code = Invoke-Setup 'stuck.log'
    Assert ($code -eq $Refused) "with files of an earlier update that cannot go, the update is refused (exit code $code)"
} finally { $stuck.Dispose() }
Assert ((Get-Digest $App) -eq $whole) 'and nothing in the program folder changed'
Assert-DataUntouched 'after that refusal'

# The same folder without the installer's note that it is its waste: it could be
# somebody's work, so it is not deleted, and removing the program does not delete it either.
Remove-Item -LiteralPath $Note -Force
Assert-Refused 'with a folder of the name for waste that the installer did not make'
Remove-Item -LiteralPath (Join-Path $App 'program.old') -Recurse -Force
# A file with the name of the note that is not the note is not written over.
[IO.File]::WriteAllText($Note, 'my own notes')
Assert-Refused 'with a file of the name of the note that the installer did not write'
Remove-Item -LiteralPath $Note -Force
Assert-Whole 'after those refusals'

# What an earlier update left is acted on only when it is clear which version is whole.
# Not clear: the version here cannot be read, so it may or may not be whole.
New-Version $Aside 'older.txt' $Good
$whole = Get-Digest $App
$unreadable = [IO.File]::Open((Join-Path $Program $Mark), 'Open', 'Read', 'None')
try {
    $code = Invoke-Setup 'unreadable.log'
    Assert ($code -eq $Refused) "with a version that cannot be read next to an older one, the update is refused (exit code $code)"
} finally { $unreadable.Dispose() }
Assert ((Get-Digest $App) -eq $whole) 'and nothing in the program folder changed'
Remove-Item -LiteralPath $Aside -Recurse -Force
Assert-Whole 'after that refusal'
Assert-DataUntouched 'after that refusal'

# Not clear either: the version here says that it is whole but lost a file without which
# it does not start, and an older whole one is aside. That one may be the last that
# works, so both stay.
New-Version $Aside 'older.txt' $Good
Rename-Item -LiteralPath (Join-Path $Program 'python\pythonw.exe') -NewName 'pythonw.exe.gone'
Assert-UpdateRefused 'with a version that lost a file next to an older whole one'
Rename-Item -LiteralPath (Join-Path $Program 'python\pythonw.exe.gone') -NewName 'pythonw.exe'
Remove-Item -LiteralPath $Aside -Recurse -Force
Assert-Whole 'after that refusal'

# Not clear either: the version here does not say that it is whole, and the one moved
# aside does not say what it is.
$said = Get-Content -LiteralPath (Join-Path $Program $Mark) -Raw
Remove-Item -LiteralPath (Join-Path $Program $Mark) -Force
New-Version $Aside 'older.txt' 'something else'
Assert-UpdateRefused 'with two versions of which none says that it is whole'
Remove-Item -LiteralPath $Aside -Recurse -Force
# Not clear either: a mark with more in it than a mark has, or a folder of its name.
[IO.File]::WriteAllText((Join-Path $Program $Mark), ($said + 'and more'))
Assert-UpdateRefused 'with a version whose mark says more than a mark does'
Remove-Item -LiteralPath (Join-Path $Program $Mark) -Force
New-Item -ItemType Directory -Path (Join-Path $Program $Mark) | Out-Null
Assert-UpdateRefused 'with a folder where the mark should be'
Remove-Item -LiteralPath (Join-Path $Program $Mark) -Force
[IO.File]::WriteAllText((Join-Path $Program $Mark), $said)
Assert-Whole 'after that refusal'

# Clear: this version is whole, and an older one was only not cleared away. The older
# one must never come back, not even when the next update fails and is undone.
New-Version $Aside 'older.txt' $Good
[IO.File]::WriteAllText((Join-Path $Program 'mark.txt'), 'the version in use')
$code = Invoke-Setup 'failed.log' @() $FailingSetup
Assert ($code -ne 0) "an update that cannot finish says so (exit code $code)"
Assert ((Get-Content -LiteralPath (Join-Path $env:RUNNER_TEMP 'failed.log') -Raw) -match 'Rolling back changes') 'it had copied its files and was undone'
Assert ((Get-Content -LiteralPath (Join-Path $Program 'mark.txt') -Raw) -eq 'the version in use') 'the version in use is back, as it was'
Assert (-not (Test-Path -LiteralPath (Join-Path $Program 'older.txt'))) 'the older version did not come back'
Assert-Whole 'after the failed update'
Assert-DataUntouched 'after the failed update'
Invoke-Checked $Python @('-m', 'local_call_assistant', 'status')
Assert-DataUntouched 'after the program was used again'

# The same when every file was copied and one of them is not as it was built: by then
# Windows undoes nothing any more, so the installer does it itself and says so. That
# installer calls itself a later version; Windows must list the version before again.
$listed = Get-ItemProperty -LiteralPath $Key
$code = Invoke-Setup 'failed-late.log' @() $FailingAtTheEndSetup
Assert ($code -eq $NotCompleted) "an update with a file that is not as it was built says so (exit code $code)"
Assert ((Get-Content -LiteralPath (Join-Path $env:RUNNER_TEMP 'failed-late.log') -Raw) -match 'Not in place as it was built') 'it had copied its files and checked them'
Assert ((Get-Content -LiteralPath (Join-Path $Program 'mark.txt') -Raw) -eq 'the version in use') 'the version in use is back, as it was'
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
Assert (-not (Test-Path -LiteralPath (Join-Path $Program 'mark.txt'))) 'nothing of the version before is left'
Assert-Whole 'after that update'
Assert-DataUntouched 'after that update'
Remove-Item -LiteralPath $website -Force

# An icon of the same name that opens something else is left alone too, now and when removing.
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($desktop)
$link.TargetPath = $Notepad
$link.Save()

# A failed update can lose the line in the Windows app list. The folder then says
# itself whose it is, and the next installation puts the line back.
Remove-Item -LiteralPath $Key -Recurse -Force

# Not clear: the whole version is under its other name, and in its place is something
# that no installation began. It could be somebody's work, so nothing is touched.
Rename-Item -LiteralPath $Program -NewName 'program.before'
New-Item -ItemType Directory -Path (Join-Path $Program 'app') | Out-Null
[IO.File]::WriteAllText((Join-Path $Program 'app\half.txt'), 'half written, or somebody''s work')
Assert-Refused 'with something in the place of the program that no installation began'

# Clear: an update was cut off. The installer had noted that it began; the version
# before is whole under its other name, and what the installer began is in its place.
# The next update puts that in order.
[IO.File]::WriteAllText($Note, "$($Bundle.AppId)$($NewLine)filling$NewLine")
$lockSeen = $false
$run = Start-Process -FilePath $Setup -ArgumentList (Get-Arguments 'update.log' @('/TASKS=desktopicon')) -PassThru
$null = $run.Handle
while (-not $run.HasExited) {
    $lock = $null
    if ([Threading.Mutex]::TryOpenExisting($Bundle.MaintenanceMutex, [ref]$lock)) { $lockSeen = $true; $lock.Dispose() }
    Start-Sleep -Milliseconds 50
}
Assert ($run.ExitCode -eq 0) "the update over a cut-off one went through (exit code $($run.ExitCode))"
Assert $lockSeen 'the installer held its lock while it worked'
$lock = $null
Assert (-not [Threading.Mutex]::TryOpenExisting($Bundle.MaintenanceMutex, [ref]$lock)) 'and let it go afterwards'
Assert (-not (Test-Path -LiteralPath (Join-Path $Program 'app\half.txt'))) 'nothing half written is left'
Assert-Whole 'after the update'
Assert (-not (Get-Process -Name pythonw -ErrorAction SilentlyContinue)) 'the program was not opened: it was not open before'
Assert ((Get-Target $desktop) -eq $Notepad) 'the icon of somebody else on the desktop was left alone'
Assert-DataUntouched 'after the update'
Assert ((Get-Target (Get-Icon 'Programs')).StartsWith($App, [StringComparison]::OrdinalIgnoreCase)) 'the Start menu icon is there'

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
