# Sets Call Assistant up after the user said yes in the window of the first start.
# Runs hidden, started by Setup-Window.ps1, and tells it what happens by appending
# lines of JSON to the progress file: {"step", "state", "text", "percent"}.
# The last line has the state "done" or "failed".
#
# Every step can be run again: "Try again" simply starts this script once more.

param(
    [Parameter(Mandatory = $true)][string]$Model,
    [int]$Desktop = 1,
    [int]$StartMenu = 1,
    [Parameter(Mandatory = $true)][string]$ProgressFile
)

. (Join-Path $PSScriptRoot 'Common.ps1')

$p = Get-Paths
$card = Get-GraphicsCard
$script:Failure = $null
$MaxLogBytes = 1000000
# What curl says when the network is the problem (its exit codes).
$CurlNetworkCodes = @(5, 6, 7, 28, 35, 52, 56)

function Send-Progress([string]$Step, [string]$Text, $Percent = $null, [string]$State = 'running', [hashtable]$More = @{}) {
    $line = (@{ step = $Step; state = $State; text = $Text; percent = $Percent } + $More) | ConvertTo-Json -Compress
    [IO.File]::AppendAllText($ProgressFile, $line + "`n", $script:Utf8)
}

function Stop-Setup([string]$Step, [string]$Kind, [string]$Detail) {
    $script:Failure = @{ step = $Step; kind = $Kind; detail = $Detail }
    throw "setup stopped in step $Step ($Kind)"
}

function Get-FailureKind([string[]]$Lines) {
    $text = $Lines -join "`n"
    if ($text -match '(?i)no space left|not enough space|os error 112|disk is full') { return 'disk' }
    if ($text -match '(?i)hash mismatch|hashes do not match|do not match the expected') { return 'changed' }
    if ($text -match '(?i)error sending request|dns error|failed to lookup|connect|timed out|timeout|tunnel|proxy|network|unreachable|no such host|could not resolve') { return 'offline' }
    return 'other'
}

function Remove-OwnFolder([string]$Step, [string]$Folder, [string]$Sign) {
    # Makes room for a part of the setup. Only a folder that is empty or holds what the
    # setup puts there ($Sign) is removed; anything else is somebody's and stops the setup.
    if (-not (Test-Path -LiteralPath $Folder)) { return }
    $empty = (@(Get-ChildItem -LiteralPath $Folder -Force).Count -eq 0)
    if (-not $empty -and -not (Test-Path -LiteralPath (Join-Path $Folder $Sign))) {
        Stop-Setup $Step 'other' "the folder $Folder holds files that are not from this setup; move it away and try again"
    }
    if (Test-HoldsRuntime $Folder) {
        Stop-Setup $Step 'other' "recordings are kept inside $Folder, which the setup has to replace; move them to another folder first"
    }
    Remove-Item -LiteralPath $Folder -Recurse -Force
}

function Get-LastLines([string[]]$Lines) {
    return (($Lines | Where-Object { "$_".Trim() } | Select-Object -Last 6) -join "`n")
}

function Step-Uv {
    $uv = Find-Uv
    if ($uv) { return $uv }
    $uvParts = $script:Parts.Uv
    Send-Progress 'uv' ('Downloading uv, the program that fetches the parts (' + (Format-Size $uvParts.Megabytes) + ')')
    $folder = Join-Path $p.Setup 'uv'
    $zip = Join-Path $p.Setup 'uv.zip'
    $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
    if (Test-Path -LiteralPath $curl) {
        $done = Invoke-Tool $curl @('--fail', '--location', '--silent', '--show-error', '--connect-timeout', '20', '--retry', '2', '--output', $zip, $uvParts.Url)
        if ($done.Code -ne 0) {
            $kind = 'other'
            if ($CurlNetworkCodes -contains $done.Code) { $kind = 'offline' }
            Stop-Setup 'uv' $kind (Get-LastLines $done.Lines)
        }
    } else {
        try {
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -Uri $uvParts.Url -OutFile $zip -UseBasicParsing
        } catch {
            Stop-Setup 'uv' 'offline' "$_"
        }
    }
    if ((Get-Sha256 $zip) -ne $uvParts.Sha256) {
        Remove-Item -LiteralPath $zip -Force
        Stop-Setup 'uv' 'changed' 'the checksum of uv is not the expected one'
    }
    Remove-OwnFolder 'uv' $folder 'uv.exe'
    Expand-Archive -LiteralPath $zip -DestinationPath $folder
    Remove-Item -LiteralPath $zip -Force
    $uv = Join-Path $folder 'uv.exe'
    if (-not (Test-Path -LiteralPath $uv)) { Stop-Setup 'uv' 'other' 'uv.exe is not in the downloaded file' }
    return $uv
}

function Step-Python([string]$Uv) {
    if (Find-Python $Uv) {
        Send-Progress 'python' ('Using the Python ' + $script:Parts.PythonVersion + ' that is on this computer (it is not changed)')
    } else {
        Send-Progress 'python' ('Downloading Python ' + $script:Parts.PythonVersion + ' (' + (Format-Size $script:Parts.Python.Megabytes) + ')')
    }
    Remove-OwnFolder 'python' $p.Venv 'pyvenv.cfg'
    $done = Invoke-Tool $Uv @('venv', '--no-project', '--python', $script:Parts.PythonVersion, $p.Venv)
    if ($done.Code -ne 0 -or -not (Test-Path -LiteralPath $p.Python)) {
        Stop-Setup 'python' (Get-FailureKind $done.Lines) (Get-LastLines $done.Lines)
    }
    # The program itself is not copied: this line makes Python find it in the folder.
    # Written first, so that an icon clicked while the parts are still missing reaches
    # the program's own check (desktop/starter.py) and with it this setup, not nothing.
    $link = Join-Path $p.Venv 'Lib\site-packages\call-assistant.pth'
    [IO.File]::WriteAllText($link, (Join-Path $p.App 'src') + "`n", $script:Utf8)
}

function Step-Packages([string]$Uv) {
    . (Join-Path $PSScriptRoot 'Window-Parts.ps1')
    Install-WindowParts $Uv $p.Python
    $megabytes = $script:Parts.Packages.Megabytes
    $arguments = @('pip', 'install', '--python', $p.Python, '--require-hashes', '--only-binary', ':all:')
    if ($card) {
        $megabytes += $script:Parts.Gpu.Megabytes
    }
    Send-Progress 'packages' ('Downloading and installing the speech and recording parts (' + (Format-Size $megabytes) + '). This can take a few minutes.')
    $done = Invoke-Tool $Uv ($arguments + @('-r', $p.Requirements))
    if ($done.Code -ne 0) { Stop-Setup 'packages' (Get-FailureKind $done.Lines) (Get-LastLines $done.Lines) }
    if ($card) {
        $done = Invoke-Tool $Uv ($arguments + @('--no-deps', '-r', $p.GpuRequirements))
        if ($done.Code -ne 0) { Stop-Setup 'packages' (Get-FailureKind $done.Lines) (Get-LastLines $done.Lines) }
    }
    $done = Invoke-Tool $p.Python @('-c', 'import local_call_assistant.desktop.starter, faster_whisper, av, numpy, onnxruntime, pypdf')
    if ($done.Code -ne 0) { Stop-Setup 'packages' 'other' (Get-LastLines $done.Lines) }
}

function Step-Model {
    if (Test-ModelHere $Model) {
        Send-Progress 'model' ('Speech model ' + $Model + ': already on this computer')
    } else {
        Send-Progress 'model' ('Downloading the speech model ' + $Model) 0
    }
    $env:HF_HUB_DISABLE_PROGRESS_BARS = '1'
    $arguments = @('-m', 'local_call_assistant.desktop.prepare', '--model', $Model, '--progress', $ProgressFile)
    if (-not $card) { $arguments += '--no-graphics-card' }
    $folder = Get-HomeFolder
    if ($folder) { $arguments += @('--home', $folder) }
    $done = Invoke-Tool $p.Python $arguments
    $result = $null
    $answer = $done.Lines | Where-Object { "$_".StartsWith('{') } | Select-Object -Last 1
    if ($answer) { try { $result = $answer | ConvertFrom-Json } catch { $result = $null } }
    if ($null -eq $result) { Stop-Setup 'model' (Get-FailureKind $done.Lines) (Get-LastLines $done.Lines) }
    if (-not $result.ok) { Stop-Setup 'model' ([string]$result.kind) ([string]$result.error) }
    return $result
}

function Step-Finish($Result) {
    Send-Progress 'finish' 'Making the icons'
    $before = ConvertTo-Table (Read-Marker)
    $models = @()
    if ($before.ContainsKey('models_downloaded') -and $before['models_downloaded']) { $models = @($before['models_downloaded']) }
    if ($Result.downloaded) {
        $folder = Get-ModelFolder $Model
        if ($models -notcontains $folder) { $models += $folder }
    }
    $folder = Get-HomeFolder
    $cardName = $null
    if ($card) { $cardName = $card.Name }
    $record = @{
        version                 = 1
        name                    = Get-AppName
        app_dir                 = $p.App
        requirements_sha256     = Get-Sha256 $p.Requirements
        window_requirements_sha256 = Get-Sha256 $p.WindowRequirements
        gpu_requirements_sha256 = Get-Sha256 $p.GpuRequirements
        graphics_card           = $cardName
        model                   = $Model
        device                  = [string]$Result.device
        models_downloaded       = @($models)
        shortcuts               = @{ desktop = $null; start_menu = $null }
        home                    = $folder
        set_up                  = (Get-Date -Format s)
    }
    Write-Marker $record  # before the icons: they read from it where the recordings are kept
    $record.shortcuts = Set-AppShortcuts ([bool]$Desktop) ([bool]$StartMenu)
    Write-Marker $record
    Set-UninstallEntry
    # Last: now it is whole. If the flag cannot be taken away, the setup has not worked.
    if (Test-Path -LiteralPath $p.Incomplete) { Remove-Item -LiteralPath $p.Incomplete -Force }
}

try {
    if (-not (Test-SetupFolderOwn)) {
        Stop-Setup 'setup' 'other' "the folder $($p.Setup) holds files that are not from this setup; move it away and try again"
    }
    $named = Get-HomeFolder
    if ($named -and (Test-Inside $named $p.Setup)) {
        Stop-Setup 'setup' 'other' "the folder for recordings ($named) is inside the folder the setup replaces; choose one outside $($p.Setup)"
    }
    New-Item -ItemType Directory -Path (Split-Path -Parent $p.Log) -Force | Out-Null
    if ((Test-Path -LiteralPath $p.Log) -and (Get-Item -LiteralPath $p.Log).Length -gt $MaxLogBytes) {
        Remove-Item -LiteralPath $p.Log -Force
    }
    Add-Log @("[$(Get-Date -Format s)] setup starts: model $Model, graphics card: $([bool]$card), folder: $($p.App)")
    # From here on the setup counts as unfinished, until the last step takes this away.
    [IO.File]::WriteAllText($p.Incomplete, "setup started $(Get-Date -Format s)`n", $script:Utf8)
    if (Select-String -LiteralPath $p.WindowRequirements -SimpleMatch 'sha256:TODO' -Quiet) {
        Stop-Setup 'packages' 'other' 'The window package hashes are missing from this build.'
    }
    Set-UvEnvironment
    $uv = Step-Uv
    Step-Python $uv
    Step-Packages $uv
    $result = Step-Model
    Step-Finish $result
    $notice = ''
    if ($card -and $result.device -ne 'cuda') {
        $notice = "The graphics card ($($card.Name)) could not be used, so transcripts are written on the processor. That works, but it is slower.`n`nOften a newer NVIDIA driver helps. The reason is in the details: " + $p.Log
        Add-Log @('graphics card problem: ' + [string]$result.graphics_card_problem)
    }
    if ($script:ShortcutsLeftAlone.Count -gt 0) {
        if ($notice) { $notice += "`n`n" }
        $notice += "An icon with the name of Call Assistant exists already and belongs to something else, so it was left as it is:`n" + ($script:ShortcutsLeftAlone -join "`n") + "`n`nStart Call Assistant with the file 'Call Assistant.cmd' in its folder, or rename that icon and tick the icons under Settings on the page."
    }
    Send-Progress 'done' 'Ready' 100 'done' @{ notice = $notice; device = [string]$result.device }
    exit 0
} catch {
    Add-Log @("FAILED: $_", $_.ScriptStackTrace)
    if ($null -eq $script:Failure) { $script:Failure = @{ step = 'setup'; kind = 'other'; detail = "$_" } }
    try {
        Send-Progress $script:Failure.step $script:Failure.detail $null 'failed' @{ kind = $script:Failure.kind }
    } catch {
        Add-Log @("the progress file could not be written: $_")
    }
    exit 1
}
