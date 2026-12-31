<#
Builds the Windows installer: LocalCallAssistant-<version>-Setup.exe.

It gathers what the installer brings along into one folder and hands it to Inno Setup:
python.org's embeddable Python, uv, the program itself and the hashed package lists.
Each download is checked against a fixed checksum before it is used. The speech parts
are not in the installer: the program downloads them at its first start, after a yes.

Run on GitHub's windows-2025 machine by .github/workflows/installer.yml. It installs
nothing; it only writes into -Work and -Out.
#>
[CmdletBinding()]
param(
    [string]$Out = (Join-Path $PSScriptRoot '..\..\dist'),
    [string]$Work = (Join-Path $PSScriptRoot '..\..\build\installer'),
    [string]$Compiler = (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
    # Also builds, into -Work, four installers that fail: one after it copied its files,
    # one at the very end, when it checks them, and two that leave the program under its
    # other name, as if Windows had not given the folder its name back: one before
    # anything is copied, one at the very end. Only
    # Test-Installer.ps1 uses them, to see what an update that fails leaves behind.
    [switch]$WithFailingVariant
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$ProgressPreference = 'SilentlyContinue'

$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
# Whole paths from here on: Inno Setup reads a path that is not whole from the folder of
# its script, not from the folder this was started in.
$Work = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Work)
$Out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Out)
$Bundle = Import-PowerShellDataFile (Join-Path $PSScriptRoot 'Bundle.psd1')
$Parts = Import-PowerShellDataFile (Join-Path $Root 'launcher\windows\Parts.psd1')

function Get-Checked([string]$Url, [string]$Sha256, [string]$To) {
    # A download counts only with the checksum that is written down here.
    Invoke-WebRequest -Uri $Url -OutFile $To -UseBasicParsing
    $found = (Get-FileHash -LiteralPath $To -Algorithm SHA256).Hash
    if ($found -ne $Sha256) {
        Remove-Item -LiteralPath $To -Force
        throw "The download from $Url does not have the expected checksum. Nothing was built."
    }
}

function Get-Versions {
    # pyproject.toml has the version. Windows and winget want four plain numbers, so the
    # build makes them: 0.1.0 is 0.1.0.100, and test versions come before it
    # (0.1.0a7 is 0.1.0.7, betas start at 31, release candidates at 61).
    $line = Select-String -LiteralPath (Join-Path $Root 'pyproject.toml') -Pattern '^version\s*=\s*"([^"]+)"' | Select-Object -First 1
    if (-not $line) { throw 'pyproject.toml has no version.' }
    $version = $line.Matches[0].Groups[1].Value
    if ($version -notmatch '^(\d+)\.(\d+)\.(\d+)(?:(a|b|rc)(\d+))?$') {
        throw "The version '$version' is not one the installer can number."
    }
    $last = 100
    if ($Matches[4]) {
        $start = @{ a = 0; b = 30; rc = 60 }[$Matches[4]]
        $number = [int]$Matches[5]
        if ($number -lt 1 -or $number -gt 30) { throw "The version '$version' has a test number outside 1 to 30." }
        $last = $start + $number
    }
    @{ Plain = $version; Windows = "$($Matches[1]).$($Matches[2]).$($Matches[3]).$last" }
}

function Get-Publisher {
    # The name is written in one place, the LICENSE file.
    $line = Select-String -LiteralPath (Join-Path $Root 'LICENSE') -Pattern '^Copyright \(c\) \d{4} (.+)$' | Select-Object -First 1
    if (-not $line) { throw 'The LICENSE file names nobody.' }
    $line.Matches[0].Groups[1].Value.Trim()
}

if (-not (Test-Path -LiteralPath $Compiler)) { throw "Inno Setup was not found at $Compiler." }
# Only a folder this build made is emptied; one with anything else in it is left alone.
$mine = Join-Path $Work '.installer-build'
if ((Test-Path -LiteralPath $Work) -and @(Get-ChildItem -LiteralPath $Work -Force).Count -gt 0) {
    if (-not (Test-Path -LiteralPath $mine)) { throw "The folder $Work has other files in it. Give -Work an empty folder." }
    Remove-Item -LiteralPath $Work -Recurse -Force
}
New-Item -ItemType Directory -Path $Work -Force | Out-Null
[IO.File]::WriteAllText($mine, 'made by Build-Installer.ps1')
# Everything the installer brings goes into one folder, so that an update can move the
# version before aside in one step and put it back if the update fails.
$stageRoot = Join-Path $Work 'stage'
$stage = Join-Path $stageRoot 'program'
$downloads = Join-Path $Work 'downloads'
foreach ($folder in $stage, $downloads, $Out) { New-Item -ItemType Directory -Path $folder -Force | Out-Null }

# Python, as python.org packs it for being part of another program.
$zip = Join-Path $downloads 'python.zip'
Get-Checked $Bundle.Python.Url $Bundle.Python.Sha256 $zip
Expand-Archive -LiteralPath $zip -DestinationPath (Join-Path $stage 'python')
# Where this Python looks for code: itself, the program, and the folder the speech parts
# are downloaded into later. Nothing else on the computer, and no Python of the user.
$pathFile = Join-Path $stage "python\$($Bundle.Python.PathFile)"
if (-not (Test-Path -LiteralPath $pathFile)) { throw "The Python package has no $($Bundle.Python.PathFile)." }
$zipName = (Get-Content -LiteralPath $pathFile | Where-Object { $_ -like 'python*.zip' } | Select-Object -First 1)
[IO.File]::WriteAllLines($pathFile, @($zipName, '.', '..\app', '..\..\parts'))

# uv, which downloads the speech parts at the first start and checks each one.
$zip = Join-Path $downloads 'uv.zip'
Get-Checked $Parts.Uv.Url $Parts.Uv.Sha256 $zip
$unpacked = Join-Path $downloads 'uv'
Expand-Archive -LiteralPath $zip -DestinationPath $unpacked
New-Item -ItemType Directory -Path (Join-Path $stage 'uv') | Out-Null
Copy-Item -LiteralPath (Join-Path $unpacked 'uv.exe') -Destination (Join-Path $stage 'uv')
Copy-Item -Path (Join-Path $PSScriptRoot 'licenses\uv-LICENSE-*.txt') -Destination (Join-Path $stage 'uv')

. (Join-Path $Root 'launcher\windows\Window-Parts.ps1')
Install-WindowParts (Join-Path $stage 'uv\uv.exe') (Join-Path $stage 'python\python.exe')

# The program, without anything Python wrote next to it.
Copy-Item -LiteralPath (Join-Path $Root 'src\local_call_assistant') -Destination (Join-Path $stage 'app\local_call_assistant') -Recurse
Get-ChildItem -LiteralPath (Join-Path $stage 'app') -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
foreach ($name in 'requirements.txt', 'requirements-gpu.txt', 'call-assistant.ico') {
    Copy-Item -LiteralPath (Join-Path $Root "launcher\windows\$name") -Destination $stage
}
Copy-Item -LiteralPath (Join-Path $Root 'LICENSE') -Destination (Join-Path $stage 'LICENSE.txt')
Copy-Item -LiteralPath (Join-Path $Root 'docs\third-party.md') -Destination (Join-Path $stage 'third-party.md')

# The two pictures on the installer's pages, drawn by the program itself with the Python
# that was just gathered. -B: it writes nothing next to the code, and that is checked.
& (Join-Path $stage 'python\python.exe') -B -m local_call_assistant.desktop.icon --installer $stageRoot
if ($LASTEXITCODE -ne 0) { throw "The pictures of the installer could not be drawn (exit code $LASTEXITCODE)." }
foreach ($name in 'panel.png', 'small.png') {
    if (-not (Test-Path -LiteralPath (Join-Path $stageRoot $name))) { throw "The picture $name was not drawn." }
}
if (Get-ChildItem -LiteralPath $stage -Recurse -Directory -Filter '__pycache__') { throw 'Python wrote next to the code that goes into the installer.' }

$versions = Get-Versions
$converted = & (Join-Path $stage 'python\python.exe') -B -c 'from local_call_assistant.desktop.update_manifest import windows; from local_call_assistant.version import VERSION; print(windows(VERSION))'
if ($LASTEXITCODE -ne 0 -or $converted -ne $versions.Windows) { throw 'The program and Windows versions disagree.' }
if ($versions.Plain -notmatch '^[0-9a-z.+-]{1,40}$') { throw "The version $($versions.Plain) has signs the installer does not take for a version." }
# Every file with its checksum, and the number of those lines at the end, so that a
# list that was cut off does not pass. The installer checks each file after copying,
# before the new version counts (installer.iss, Whole and Loads). The list is beside
# the folder for the installer itself, and once more inside it: a later installer
# checks the version it finds against that version's own list (Repair).
$Ascii = New-Object System.Text.ASCIIEncoding
$NewLine = "$([char]13)$([char]10)"
$listed = @(foreach ($file in Get-ChildItem -LiteralPath $stage -Recurse -File | Sort-Object FullName) {
    $name = $file.FullName.Substring($stage.Length + 1)
    if ($name -notmatch '^[\x20-\x7E]+$') { throw "A file name the list cannot hold: $name" }
    "$((Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()) $name"
})
if ($listed.Count -eq 0) { throw 'Nothing was gathered for the installer.' }
$whole = (($listed + "end $($listed.Count)") -join $NewLine) + $NewLine
[IO.File]::WriteAllText((Join-Path $stageRoot 'files.txt'), $whole, $Ascii)
[IO.File]::WriteAllText((Join-Path $stage 'files.txt'), $whole, $Ascii)
$script = Join-Path $PSScriptRoot 'installer.iss'
$setup = Join-Path $Out "LocalCallAssistant-$($versions.Plain)-Setup.exe"
foreach ($old in $setup, "$setup.sha256") { if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Force } }
$megabytes = [int][Math]::Ceiling(((Get-ChildItem -LiteralPath $stage -Recurse -File | Measure-Object Length -Sum).Sum) / 1MB)
$arguments = @(
    "/DAppName=$($Bundle.Name)", "/DAppId=$($Bundle.AppId)", "/DPublisher=$(Get-Publisher)",
    "/DMaintenanceMutex=$($Bundle.MaintenanceMutex)",
    "/DPlainVersion=$($versions.Plain)", "/DWindowsVersion=$($versions.Windows)",
    "/DPythonVersion=$($Bundle.Python.Version)", "/DStage=$stageRoot", "/DMegabytes=$megabytes",
    "/DPartsMegabytes=$($Parts.Packages.Megabytes)",
    "/DSmallestModel=$(($Parts.Models.Megabytes | Measure-Object -Minimum).Minimum)",
    "/DGpuMegabytes=$($Parts.Gpu.Megabytes)",
    # In the words of the page, and with a point whatever this computer's language is.
    "/DLargestModel=$((($Parts.Models.Megabytes | Measure-Object -Maximum).Maximum / 1024).ToString('0.0', [Globalization.CultureInfo]::InvariantCulture)) GB",
    '/Qp'
)
& $Compiler @arguments "/O$Out" $script
if ($LASTEXITCODE -ne 0) { throw "Inno Setup ended with $LASTEXITCODE." }
if ($WithFailingVariant) {
    $failing = Join-Path $Work 'failing'
    # Four more, for the test only. One that misses a file while it copies, so that Windows undoes it.
    & $Compiler @arguments '/DVariant=FailsHalfway' '/DFailsHalfway=1' "/O$failing" $script
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup ended with $LASTEXITCODE for the variant that fails halfway." }
    # One that copies everything and then finds a file that is not as its list says.
    $wrong = @($listed)
    $wrong[0] = ('0' * 64) + $wrong[0].Substring(64)
    [IO.File]::WriteAllText((Join-Path $stageRoot 'files-wrong.txt'), ((($wrong + "end $($wrong.Count)") -join $NewLine) + $NewLine), $Ascii)
    # It says it is a later version, to see that Windows lists the version before again.
    $later = @($arguments | Where-Object { $_ -notmatch '^/D(PlainVersion|WindowsVersion)=' }) + '/DPlainVersion=9.9.9' + '/DWindowsVersion=9.9.9.9'
    & $Compiler @later '/DVariant=FailsAtTheEnd' '/DManifest=files-wrong.txt' "/O$failing" $script
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup ended with $LASTEXITCODE for the variant that fails at the end." }
    # One that proves that nothing runs and then leaves the program under its other name.
    & $Compiler @arguments '/DVariant=LosesTheName' '/DLosesTheName=1' "/O$failing" $script
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup ended with $LASTEXITCODE for the variant that loses the name." }
    # And one that fails at the end and then does not put the version from before back.
    & $Compiler @later '/DVariant=LosesTheNameAtTheEnd' '/DManifest=files-wrong.txt' '/DLosesTheNameAtTheEnd=1' "/O$failing" $script
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup ended with $LASTEXITCODE for the variant that loses the name at the end." }

    # A normal higher build, including the version seen by the new running program.
    $nextStage = Join-Path $Work 'higher-stage'
    Copy-Item -LiteralPath $stageRoot -Destination $nextStage -Recurse
    $nextProgram = Join-Path $nextStage 'program'
    $module = Join-Path $nextProgram 'app\local_call_assistant\version.py'
    $code = [IO.File]::ReadAllText($module).Replace(('VERSION = "{0}"' -f $versions.Plain), 'VERSION = "9.9.9"')
    [IO.File]::WriteAllText($module, $code)
    $nextHash = (Get-FileHash -LiteralPath $module -Algorithm SHA256).Hash.ToLowerInvariant()
    $nextList = $whole -replace '(?m)^[0-9a-f]{64} app\\local_call_assistant\\version\.py', "$nextHash app\local_call_assistant\version.py"
    if ($nextList -eq $whole) { throw 'The trial version did not change.' }
    foreach ($place in $nextStage, $nextProgram) { [IO.File]::WriteAllText((Join-Path $place 'files.txt'), $nextList, $Ascii) }
    $higher = @($later | Where-Object { $_ -notmatch '^/D(Stage|WindowsVersion)=' }) + "/DStage=$nextStage" + '/DWindowsVersion=9.9.9.100'
    & $Compiler @higher "/O$failing" $script
    if ($LASTEXITCODE -ne 0) { throw 'The higher build failed.' }
}

# SIGNING: when there is a certificate, sign the installer here, before its checksum is
# written. It is unsigned today, and the download page says so.

if (-not (Test-Path -LiteralPath $setup)) { throw 'Inno Setup wrote no installer.' }
$setup = Get-Item -LiteralPath $setup
$hash = (Get-FileHash -LiteralPath $setup.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
[IO.File]::WriteAllText("$($setup.FullName).sha256", "$hash  $($setup.Name)`n")
"Built $($setup.Name): $([Math]::Round($setup.Length / 1MB, 1)) MB, version $($versions.Windows), unpacked about $megabytes MB."
"SHA256 $hash"
