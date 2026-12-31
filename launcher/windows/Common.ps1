# Shared by the launcher scripts of Call Assistant.
# Windows PowerShell 5.1 reads a script without a byte order mark as the local code
# page, so these files stay plain ASCII (tests/test_desktop.py checks it).

Set-StrictMode -Version 1
$ErrorActionPreference = 'Stop'

$script:Parts = Import-PowerShellDataFile -Path (Join-Path $PSScriptRoot 'Parts.psd1')
$script:Utf8 = New-Object System.Text.UTF8Encoding($false)
$script:AppModule = 'local_call_assistant.desktop'
# Exit codes of "python -m local_call_assistant.desktop --quit" (desktop/starter.py).
$script:QuitEnded = 0
$script:QuitRecording = 3
$script:QuitWorking = 4
$script:QuitNoAnswer = 5
$script:QuitEnding = 9
# How long to wait for it to have ended, once it was asked to.
$script:StopSeconds = 10
# Icons that were wanted but exist already and belong to something else (Set-AppShortcuts).
$script:ShortcutsLeftAlone = @()
# The lock a running Call Assistant holds on its runtime folder (web/app.py, storage/filelock.py).
$script:PageLock = 'locks\page.lock'
$script:IngestLock = 'ingest.lock'
# Folders every runtime folder has, by which one is known wherever it is (storage/spool.py).
$script:RuntimeSigns = @('recordings', 'manifests', 'locks')
$script:LockBytes = 1
$script:BusyNote = 'Call Assistant is being set up, updated or removed right now. Look for its window in the taskbar.'

function Get-AppName {
    # LCA_LAUNCHER_NAME lets a test make its own icons without touching the real ones.
    # After the setup the name it used counts, whoever starts these scripts.
    if ($env:LCA_LAUNCHER_NAME) { return $env:LCA_LAUNCHER_NAME }
    $marker = Read-Marker
    if ($null -ne $marker -and $marker.name) { return [string]$marker.name }
    return $script:Parts.Name
}

function Get-Paths {
    $app = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path.TrimEnd('\')
    $setup = Join-Path $app '.call-assistant'
    $venv = Join-Path $setup 'venv'
    return @{
        App             = $app
        Setup           = $setup
        Venv            = $venv
        Python          = Join-Path $venv 'Scripts\python.exe'
        Pythonw         = Join-Path $venv 'Scripts\pythonw.exe'
        Marker          = Join-Path $setup 'setup.json'
        # There while a setup is under way, or after one that was cut off.
        Incomplete      = Join-Path $setup 'incomplete'
        Log             = Join-Path $setup 'logs\setup.log'
        Progress        = Join-Path $setup 'logs\progress.jsonl'
        Requirements    = Join-Path $PSScriptRoot 'requirements.txt'
        WindowRequirements = Join-Path $PSScriptRoot 'requirements-window.txt'
        GpuRequirements = Join-Path $PSScriptRoot 'requirements-gpu.txt'
        Icon            = Join-Path $PSScriptRoot 'call-assistant.ico'
    }
}

function Get-InstallId {
    # A short name for this copy of the program. A copy in another folder gets another.
    $p = Get-Paths
    $bytes = [Text.Encoding]::UTF8.GetBytes($p.App.ToLowerInvariant())
    $hash = [Security.Cryptography.SHA256]::Create().ComputeHash($bytes)
    return (-join ($hash[0..3] | ForEach-Object { $_.ToString('x2') }))
}

function Get-PowerShellPath {
    return (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe')
}

function Get-Sha256([string]$File) {
    return (Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Format-Size([int]$Megabytes) {
    if ($Megabytes -ge 1000) {
        return [string]::Format([Globalization.CultureInfo]::InvariantCulture, '{0:0.0} GB', $Megabytes / 1024)
    }
    return "$Megabytes MB"
}

# ----- the record of what was set up ------------------------------------------------

function Read-Marker {
    $p = Get-Paths
    if (-not (Test-Path -LiteralPath $p.Marker)) { return $null }
    try {
        return (Get-Content -LiteralPath $p.Marker -Raw -Encoding UTF8 | ConvertFrom-Json)
    } catch {
        return $null
    }
}

function Write-Marker([hashtable]$Record) {
    # Written beside the record and put in its place in one step, so that a setup that
    # is cut off never leaves half a record.
    $p = Get-Paths
    $new = $p.Marker + '.new'
    [IO.File]::WriteAllText($new, ($Record | ConvertTo-Json -Depth 5), $script:Utf8)
    if (Test-Path -LiteralPath $p.Marker) {
        [IO.File]::Replace($new, $p.Marker, [NullString]::Value)
    } else {
        [IO.File]::Move($new, $p.Marker)
    }
}

function ConvertTo-Table($Record) {
    $table = @{}
    if ($null -ne $Record) {
        foreach ($property in $Record.PSObject.Properties) { $table[$property.Name] = $property.Value }
    }
    return $table
}

function Format-Folder([string]$Folder) {
    # One spelling for one folder ("a\.\b" and "a/b" are "a\b"), so that two folders can
    # be compared. And without a backslash at the end: in front of a closing quote
    # Windows would read the two as a quote that belongs to the name.
    try { $Folder = [IO.Path]::GetFullPath($Folder) } catch { }
    $trimmed = $Folder.TrimEnd('\')
    if ($trimmed -match '^[A-Za-z]:$') { return $trimmed + '\.' }
    return $trimmed
}

function Get-HomeFolder {
    # Where recordings and settings are kept, if it is not the usual place.
    if ($env:LCA_HOME) { return (Format-Folder $env:LCA_HOME) }
    $marker = Read-Marker
    if ($null -ne $marker -and $marker.home) { return (Format-Folder ([string]$marker.home)) }
    return $null
}

function Test-SetupFolderOwn {
    # Whether .call-assistant is this setup's to write into and, later, to remove: it is
    # not there yet, it is empty, or it carries the setup's own record or flag.
    $p = Get-Paths
    if (-not (Test-Path -LiteralPath $p.Setup)) { return $true }
    if ((Test-Path -LiteralPath $p.Marker) -or (Test-Path -LiteralPath $p.Incomplete)) { return $true }
    return (@(Get-ChildItem -LiteralPath $p.Setup -Force).Count -eq 0)
}

function Test-Inside([string]$Inner, [string]$Outer) {
    # Whether a folder is another one, or somewhere in it, going by their names.
    $in = (Format-Folder $Inner).TrimEnd('\', '.')
    $out = (Format-Folder $Outer).TrimEnd('\', '.')
    return (($in + '\').StartsWith($out + '\', [StringComparison]::OrdinalIgnoreCase))
}

function Test-HoldsRuntime([string]$Folder) {
    # Whether recordings are kept somewhere in this folder, going by what is in it and
    # not by names or by which program made it: a runtime folder has the folders
    # "recordings", "manifests" and "locks" side by side (storage/spool.py), also one
    # that only ever saw an import from the command line. Nothing that holds one is ever
    # deleted as a part of the setup. A folder that cannot be read counts as holding one.
    if (-not (Test-Path -LiteralPath $Folder -PathType Container)) { return $false }
    try {
        $folders = @(Get-Item -LiteralPath $Folder -Force) + @(Get-ChildItem -LiteralPath $Folder -Recurse -Force -Directory -ErrorAction Stop)
    } catch {
        return $true
    }
    foreach ($one in $folders) {
        $here = 0
        foreach ($name in $script:RuntimeSigns) {
            if (Test-Path -LiteralPath (Join-Path $one.FullName $name) -PathType Container) { $here++ }
        }
        if ($here -ge 2) { return $true }
        if ($one.Name -eq 'locks' -and @(Get-ChildItem -LiteralPath $one.FullName -Force -File -Filter '*.lock' -ErrorAction SilentlyContinue).Count -gt 0) { return $true }
    }
    return $false
}

function Get-RuntimeFolders {
    # Every folder a Call Assistant of this user may keep recordings in, that exists:
    # the one this start names, the one the setup recorded, and the usual one. The first
    # is the one this copy uses. None of this needs the Python of the setup.
    $base = $env:LOCALAPPDATA
    if (-not $base) { $base = Join-Path $env:USERPROFILE 'AppData\Local' }
    $named = @()
    if ($env:LCA_HOME) { $named += $env:LCA_HOME }
    $marker = Read-Marker
    if ($null -ne $marker -and $marker.home) { $named += [string]$marker.home }
    $named += (Join-Path $base $script:Parts.RuntimeFolder)
    $found = @()
    foreach ($folder in $named) {
        $folder = (Format-Folder $folder).TrimEnd('\', '.')
        if ((Test-Path -LiteralPath (Join-Path $folder 'locks')) -and ($found -notcontains $folder)) { $found += $folder }
    }
    return $found
}

function Get-RuntimeFolder {
    # Where this copy keeps recordings, transcripts and settings, or nothing if no such
    # folder exists yet.
    $used = Get-HomeFolder
    if (-not $used) {
        $base = $env:LOCALAPPDATA
        if (-not $base) { $base = Join-Path $env:USERPROFILE 'AppData\Local' }
        $used = Join-Path $base $script:Parts.RuntimeFolder
    }
    $used = (Format-Folder $used).TrimEnd('\', '.')
    if (@(Get-RuntimeFolders) -contains $used) { return $used }
    return $null
}

function Get-SetupState {
    # ready, or why the setup has to run: first, broken, moved, changed.
    $p = Get-Paths
    $marker = Read-Marker
    if ($null -eq $marker) { return 'first' }
    if (Test-Path -LiteralPath $p.Incomplete) { return 'broken' }  # a setup was cut off
    if (-not (Test-Path -LiteralPath $p.Pythonw)) { return 'broken' }
    if ($marker.app_dir -ne $p.App) { return 'moved' }
    $config = Join-Path $p.Venv 'pyvenv.cfg'
    if (-not (Test-Path -LiteralPath $config)) { return 'broken' }
    foreach ($line in Get-Content -LiteralPath $config -Encoding UTF8) {
        # The Python this environment was made from may have been removed since.
        if ($line -match '^home\s*=\s*(.+)$' -and -not (Test-Path -LiteralPath (Join-Path $Matches[1].Trim() 'python.exe'))) {
            return 'broken'
        }
    }
    if ($marker.requirements_sha256 -ne (Get-Sha256 $p.Requirements)) { return 'changed' }
    if (-not $marker.PSObject.Properties['window_requirements_sha256'] -or
        $marker.window_requirements_sha256 -ne (Get-Sha256 $p.WindowRequirements)) { return 'changed' }
    if ($marker.gpu_requirements_sha256 -ne (Get-Sha256 $p.GpuRequirements)) { return 'changed' }
    return 'ready'
}

# ----- running other programs ---------------------------------------------------------

function Add-Log([string[]]$Lines) {
    # Only into a folder the setup has made its own: nothing is written into the project
    # before, and nothing into a folder of somebody else.
    $p = Get-Paths
    if (-not ((Test-Path -LiteralPath $p.Marker) -or (Test-Path -LiteralPath $p.Incomplete))) { return }
    $folder = Split-Path -Parent $p.Log
    if (-not (Test-Path -LiteralPath $folder)) { New-Item -ItemType Directory -Path $folder -Force | Out-Null }
    [IO.File]::AppendAllText($p.Log, (($Lines -join "`r`n") + "`r`n"), $script:Utf8)
}

function Invoke-Tool {
    # Runs a program and waits. Returns its exit code and what it wrote, and keeps
    # both in the log. A program that cannot be started at all gives code -1.
    param([string]$File, [string[]]$Arguments, [switch]$Quiet)
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $lines = @()
    $code = -1
    try {
        $lines = @(& $File @Arguments 2>&1 | ForEach-Object { "$_" })
        $code = $LASTEXITCODE
    } catch {
        $lines = @("$_")
    } finally {
        $ErrorActionPreference = $old
    }
    if (-not $Quiet) {
        Add-Log (@("[$(Get-Date -Format s)] $File $($Arguments -join ' ')") + $lines + @("exit code $code"))
    }
    return @{ Code = $code; Lines = $lines }
}

# ----- uv and Python --------------------------------------------------------------------

function Set-UvEnvironment {
    # Everything uv keeps goes into the setup folder, so that removing it removes all.
    $p = Get-Paths
    if (-not $env:UV_CACHE_DIR) { $env:UV_CACHE_DIR = Join-Path $p.Setup 'cache' }
    if (-not $env:UV_PYTHON_INSTALL_DIR) { $env:UV_PYTHON_INSTALL_DIR = Join-Path $p.Setup 'python' }
    $env:UV_NO_PROGRESS = '1'
}

function Find-Uv {
    # A uv this setup can use: its own copy, or one that is on the computer already.
    $p = Get-Paths
    $own = Join-Path $p.Setup 'uv\uv.exe'
    if ((Test-Path -LiteralPath $own) -and (Test-UvNewEnough $own)) { return $own }
    if ($env:LCA_SETUP_OWN_UV) { return $null }
    $found = Get-Command uv.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $found -and (Test-UvNewEnough $found.Source)) { return $found.Source }
    return $null
}

function Test-UvNewEnough([string]$File) {
    $said = (Invoke-Tool $File @('--version') -Quiet).Lines | Select-Object -First 1
    return ("$said" -match '^uv (\d+\.\d+\.\d+)' -and [version]$Matches[1] -ge [version]$script:Parts.Uv.MinimumVersion)
}

function Find-Python([string]$Uv) {
    # A Python of the wanted version that is on this computer already, or nothing.
    Set-UvEnvironment
    $done = Invoke-Tool $Uv @('python', 'find', '--no-project', $script:Parts.PythonVersion) -Quiet
    if ($done.Code -ne 0) { return $null }
    return ($done.Lines | Where-Object { $_ -match 'python(\.exe)?$' } | Select-Object -Last 1)
}

# ----- the graphics card and the speech model ---------------------------------------------

function Get-GraphicsCard {
    # An NVIDIA card with its memory, or nothing. LCA_SETUP_NO_GPU is for tests.
    if ($env:LCA_SETUP_NO_GPU) { return $null }
    $tool = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $tool) { return $null }
    $done = Invoke-Tool $tool.Source @('--query-gpu=name,memory.total', '--format=csv,noheader,nounits') -Quiet
    $line = $done.Lines | Select-Object -First 1
    if ($done.Code -eq 0 -and "$line" -match '^(.+),\s*(\d+)\s*$') {
        return @{ Name = $Matches[1].Trim(); Megabytes = [int]$Matches[2] }
    }
    return $null
}

function Get-RecommendedModel($Card) {
    if ($env:LCA_SETUP_MODEL) { return $env:LCA_SETUP_MODEL }
    if ($null -eq $Card) { return 'small' }
    if ($Card.Megabytes -ge 7000) { return 'large-v3' }
    if ($Card.Megabytes -ge 4500) { return 'medium' }
    return 'small'
}

function Get-ModelFolder([string]$Name) {
    # Where the library keeps a model (the Hugging Face cache), as settings.py reads it.
    if ($env:HF_HUB_CACHE) { $cache = $env:HF_HUB_CACHE }
    elseif ($env:HF_HOME) { $cache = Join-Path $env:HF_HOME 'hub' }
    else { $cache = Join-Path $env:USERPROFILE '.cache\huggingface\hub' }
    return (Join-Path $cache ('models--Systran--faster-whisper-' + $Name))
}

function Test-ModelHere([string]$Name) {
    $files = Join-Path (Get-ModelFolder $Name) 'snapshots\*\model.bin'
    return (@(Get-Item -Path $files -ErrorAction SilentlyContinue).Count -gt 0)
}

# ----- the icons and the entry in the Windows app list ------------------------------------------

function Get-AppArguments {
    $arguments = '-m ' + $script:AppModule
    $folder = Get-HomeFolder
    if ($folder) { $arguments += ' --home "' + $folder + '"' }
    return $arguments
}

function Get-ShortcutPaths {
    $file = (Get-AppName) + '.lnk'
    return @{
        desktop    = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) $file
        start_menu = Join-Path ([Environment]::GetFolderPath('Programs')) $file
    }
}

function Test-OwnShortcut([string]$File) {
    # Whether a shortcut starts the program in this folder. Others are never removed.
    if (-not (Test-Path -LiteralPath $File)) { return $false }
    $p = Get-Paths
    try {
        $target = (New-Object -ComObject WScript.Shell).CreateShortcut($File).TargetPath
        return ($target -eq $p.Pythonw)
    } catch {
        return $false
    }
}

function Set-AppShortcuts([bool]$Desktop, [bool]$StartMenu) {
    # Makes or removes the two icons. Returns the file of each one that exists now.
    $p = Get-Paths
    $files = Get-ShortcutPaths
    $wanted = @{ desktop = $Desktop; start_menu = $StartMenu }
    $made = @{}
    $script:ShortcutsLeftAlone = @()
    foreach ($place in @('desktop', 'start_menu')) {
        $file = $files[$place]
        $made[$place] = $null
        if ($wanted[$place] -and (Test-Path -LiteralPath $file) -and -not (Test-OwnShortcut $file)) {
            # Something else has an icon with this name. It is not written over.
            $script:ShortcutsLeftAlone += $file
        } elseif ($wanted[$place]) {
            $link = (New-Object -ComObject WScript.Shell).CreateShortcut($file)
            $link.TargetPath = $p.Pythonw
            $link.Arguments = Get-AppArguments
            $link.WorkingDirectory = $p.App
            $link.IconLocation = $p.Icon + ',0'
            $link.Description = 'Record or import a call and transcribe it on this computer'
            $link.Save()
            & $p.Python -B -m local_call_assistant.desktop.shortcut_id $file
            if ($LASTEXITCODE -ne 0) { throw 'Could not set the shortcut identity.' }
            $made[$place] = $file
        } elseif (Test-OwnShortcut $file) {
            Remove-Item -LiteralPath $file -Force
        }
    }
    return $made
}

function Get-UninstallKey {
    # With the name of this copy, so that the line of another program or of a second
    # copy in another folder is never written over or removed.
    return 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\' + ((Get-AppName) -replace '[^A-Za-z0-9]', '') + '-' + (Get-InstallId)
}

function Get-AppVersion {
    $p = Get-Paths
    foreach ($line in Get-Content -LiteralPath (Join-Path $p.App 'pyproject.toml')) {
        if ($line -match '^version\s*=\s*"([^"]+)"') { return $Matches[1] }
    }
    return '0'
}

function Set-UninstallEntry {
    # The line in "Installed apps" of Windows, for this user only: no administrator rights.
    $p = Get-Paths
    $key = Get-UninstallKey
    $remove = '"' + (Get-PowerShellPath) + '" -NoLogo -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $PSScriptRoot 'Remove-CallAssistant.ps1') + '"'
    New-Item -Path $key -Force | Out-Null
    Set-ItemProperty -Path $key -Name DisplayName -Value (Get-AppName)
    Set-ItemProperty -Path $key -Name DisplayVersion -Value (Get-AppVersion)
    Set-ItemProperty -Path $key -Name DisplayIcon -Value $p.Icon
    Set-ItemProperty -Path $key -Name InstallLocation -Value $p.App
    Set-ItemProperty -Path $key -Name UninstallString -Value $remove
    Set-ItemProperty -Path $key -Name URLInfoAbout -Value $script:Parts.Home
    Set-ItemProperty -Path $key -Name NoModify -Value 1 -Type DWord
    Set-ItemProperty -Path $key -Name NoRepair -Value 1 -Type DWord
}

# ----- small windows ---------------------------------------------------------------------------

function Show-Note([string]$Text, [string]$Icon = 'Information') {
    Add-Type -AssemblyName System.Windows.Forms
    [void][System.Windows.Forms.MessageBox]::Show($Text, (Get-AppName), 'OK', $Icon)
}

function Confirm-Choice([string]$Text) {
    Add-Type -AssemblyName System.Windows.Forms
    return ([System.Windows.Forms.MessageBox]::Show($Text, (Get-AppName), 'YesNo', 'Question', 'Button2') -eq 'Yes')
}

# ----- starting and ending the program ------------------------------------------------------------

function Start-App {
    $p = Get-Paths
    Start-Process -FilePath $p.Pythonw -ArgumentList (Get-AppArguments) -WorkingDirectory $p.App
}

function Test-AppRunning {
    # Whether anything runs with the Python this setup made: Call Assistant itself,
    # whatever it answers, its work on a transcript, or a command typed by hand.
    $p = Get-Paths
    $running = Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and (Test-Inside (Split-Path -Parent $_.Path) $p.Venv) }
    return (@($running).Count -gt 0)
}

function Get-SetupMutex {
    # One setup, update or removal at a time for this folder: two would write into the
    # same files. Returns the mutex, held, or nothing if another one has it.
    $first = $false
    $one = New-Object System.Threading.Mutex($true, ('Local\CallAssistantSetup-' + (Get-InstallId)), [ref]$first)
    if ($first) { return $one }
    $one.Dispose()
    return $null
}

function Test-SetupBusy {
    # Whether a setup, an update or the removal of this folder is under way.
    $one = $null
    if (-not [Threading.Mutex]::TryOpenExisting(('Local\CallAssistantSetup-' + (Get-InstallId)), [ref]$one)) { return $false }
    $one.Dispose()
    return $true
}

function Lock-File([string]$File) {
    # Takes a lock of the program (storage/filelock.py). Returns the open file, which
    # holds the lock until it is closed, or nothing if somebody else holds it.
    try {
        $stream = [IO.File]::Open($File, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, ([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
    } catch {
        return $null
    }
    try {
        $stream.Lock(0, $script:LockBytes)
        return $stream
    } catch {
        $stream.Dispose()
        return $null
    }
}

function Lock-Jobs([string]$Runtime) {
    # Before recordings are deleted: takes the lock of the import and of every recording
    # in this folder (storage/ingest.py, storage/spool.py), so that no command, typed or
    # scheduled, works on one meanwhile or brings a new one in. Returns the open files,
    # or nothing if something is at work right now.
    $locks = Join-Path $Runtime 'locks'
    # The import first: from then on no new recording, and so no new lock, can appear.
    $import = Lock-File (Join-Path $locks $script:IngestLock)
    if ($null -eq $import) { return $null }
    $held = @($import)
    try {
        $names = @(Get-ChildItem -LiteralPath $locks -Filter '*.lock' -File -ErrorAction Stop | ForEach-Object { $_.Name })
    } catch {
        $names = $null
    }
    foreach ($name in $names) {
        if ($name -eq $script:IngestLock -or $name -eq (Split-Path -Leaf $script:PageLock)) { continue }
        $lock = Lock-File (Join-Path $locks $name)
        if ($null -eq $lock) { $names = $null; break }
        $held += $lock
    }
    if ($null -eq $names) {  # something is at work, or the folder cannot be read
        foreach ($one in $held) { $one.Dispose() }
        return $null
    }
    return ,$held
}

function Enter-Maintenance([string]$For) {
    # For an update or the removal: until Exit-Maintenance nothing else sets this folder
    # up, and no Call Assistant, however it is started, serves its runtime folder.
    # Returns what Exit-Maintenance takes, or nothing if it cannot be done now: then it
    # has said why, and nothing was changed.
    $one = Get-SetupMutex
    if ($null -eq $one) {
        Show-Note $script:BusyNote 'Warning'
        return $null
    }
    $held = @{ Mutex = $one; Locks = @(); Runtime = $null }
    if (-not (Stop-App $For)) {
        Exit-Maintenance $held
        return $null
    }
    # Every runtime folder this copy may have used, not only the one named this time.
    foreach ($runtime in @(Get-RuntimeFolders)) {
        $lock = Lock-File (Join-Path $runtime $script:PageLock)
        if ($null -eq $lock) {
            Show-Note ("Call Assistant is running for the folder`n$runtime`nstarted another way, or from another copy of the program.`n`nClose it there, then $For.") 'Warning'
            Exit-Maintenance $held
            return $null
        }
        $held.Locks += $lock
    }
    $held.Runtime = Get-RuntimeFolder
    return $held
}

function Exit-Locks($Held) {
    foreach ($lock in @($Held.Locks)) { $lock.Dispose() }
    $Held.Locks = @()
}

function Exit-Maintenance($Held) {
    if ($null -eq $Held) { return }
    Exit-Locks $Held
    if ($Held.Mutex) { $Held.Mutex.ReleaseMutex(); $Held.Mutex.Dispose(); $Held.Mutex = $null }
}

function Stop-App([string]$For) {
    # Asks a running Call Assistant to end, for an update or the removal. A recording
    # is never cut off: then this says so and returns false, and nothing is changed.
    # True only once no Call Assistant from this folder is running any more.
    $p = Get-Paths
    $ending = $false
    if (Test-Path -LiteralPath $p.Python) {
        $arguments = @('-m', $script:AppModule, '--quit')
        $folder = Get-HomeFolder
        if ($folder) { $arguments += @('--home', $folder) }
        $done = Invoke-Tool $p.Python $arguments
        if ($done.Code -eq $script:QuitRecording) {
            Show-Note ("A recording is running in Call Assistant.`n`nStop and save it there first, then $For.") 'Warning'
            return $false
        }
        if ($done.Code -eq $script:QuitWorking) {
            if (-not (Confirm-Choice "Call Assistant is still writing a transcript or summary.`n`nIf it is closed now, that work is cut off. It is tried again the next time, unless it was tried too often before. Close it now?")) {
                return $false
            }
            $done = Invoke-Tool $p.Python ($arguments + '--anyway')
            if ($done.Code -eq $script:QuitRecording) {
                Show-Note ("A recording is running in Call Assistant.`n`nStop and save it there first, then $For.") 'Warning'
                return $false
            }
        }
        if ($done.Code -eq $script:QuitNoAnswer) {
            Show-Note ("Call Assistant is running but does not answer.`n`nClose its window, wait a moment, then $For.") 'Warning'
            return $false
        }
        # It said yes and needs longer: it closes by itself, so nobody is told to close it.
        $ending = ($done.Code -eq $script:QuitEnding)
    }
    # Whatever the answer was (its settings file may be broken, its Python gone): only
    # the fact that it no longer runs counts.
    $until = (Get-Date).AddSeconds($script:StopSeconds)
    do {
        if (-not (Test-AppRunning)) { return $true }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $until)
    if ($ending) {
        Show-Note ("Call Assistant was asked to close and is still finishing something.`n`nWait a minute, then $For.") 'Warning'
        return $false
    }
    Show-Note ("Call Assistant is still running and could not be closed from here.`n`nClose it with Quit on its page, then $For.") 'Warning'
    return $false
}
