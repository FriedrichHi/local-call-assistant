<#
Clicks through the pages of the installer and takes a picture of each one.

For GitHub's Windows machine only, after Test-Installer.ps1: it installs, updates and
removes the program for real, with the pages showing, in the light and in the dark look
of Windows. The pictures go into -Pictures and are kept as an artifact of the run.
Recordings and speech models get folders of their own, and nothing is recorded.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Setup,
    # The installer that copies everything and then finds a file that is not as its list
    # says: for the pictures of an update that did not work.
    [Parameter(Mandatory)][string]$FailingAtTheEndSetup,
    [Parameter(Mandatory)][string]$Pictures
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# GitHub's own machines only: one that somebody set up for GitHub at home says "true" to
# the first question as well.
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'This installs and removes the program and presses keys. It runs on GitHub''s machine only.'
}
Add-Type -AssemblyName System.Windows.Forms, System.Drawing

$Bundle = Import-PowerShellDataFile (Join-Path $PSScriptRoot 'Bundle.psd1')
$Title = "Install $($Bundle.Name)"
$RemoveTitle = "Remove $($Bundle.Name)"
# A message of the installer or of the removal has the name of the program.
$MessageTitle = $Bundle.Name
$App = Join-Path $env:LOCALAPPDATA "Programs\$($Bundle.Name)"
$Program = Join-Path $App 'program'
$Python = Join-Path $Program 'python\python.exe'
$Look = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize'
$WaitSeconds = 240

if (Test-Path -LiteralPath $App) { throw 'The program is still installed: the test before this one did not remove it.' }
# The full path: what saves a picture does not know the folder PowerShell is in.
$Pictures = (New-Item -ItemType Directory -Path $Pictures -Force).FullName
$env:LCA_HOME = Join-Path $env:RUNNER_TEMP 'lca-pictures'
$env:HF_HOME = Join-Path $env:RUNNER_TEMP 'hf-pictures'
New-Item -ItemType Directory -Path $env:LCA_HOME, $env:HF_HOME -Force | Out-Null
# Nothing from outside says where settings or speech models are.
foreach ($other in 'LCA_CONFIG', 'HF_HUB_CACHE') { Remove-Item -LiteralPath "Env:$other" -ErrorAction SilentlyContinue }

function Save-Picture([string]$Name) {
    $size = [Windows.Forms.Screen]::PrimaryScreen.Bounds
    $picture = New-Object Drawing.Bitmap $size.Width, $size.Height
    $canvas = [Drawing.Graphics]::FromImage($picture)
    try {
        $canvas.CopyFromScreen($size.Location, [Drawing.Point]::Empty, $size.Size)
        $picture.Save((Join-Path $Pictures "$Name.png"), [Drawing.Imaging.ImageFormat]::Png)
    } finally {
        $canvas.Dispose()
        $picture.Dispose()
    }
    "picture: $Name"
}

$Shell = New-Object -ComObject WScript.Shell
function Press([string[]]$Window, [string]$Keys, [int]$Seconds = 2) {
    # The keys go to the first of these windows that is there.
    $found = $false
    foreach ($wanted in $Window) {
        if ($Shell.AppActivate($wanted)) { $found = $true; break }
    }
    if (-not $found) { throw "No window called $($Window -join ' or ')" }
    Start-Sleep -Milliseconds 400
    [Windows.Forms.SendKeys]::SendWait($Keys)
    Start-Sleep -Seconds $Seconds
}

function Set-Look([int]$Light) {
    # Only made if it is not there: making it again would empty it.
    if (-not (Test-Path -LiteralPath $Look)) { New-Item -Path $Look -Force | Out-Null }
    foreach ($setting in 'AppsUseLightTheme', 'SystemUsesLightTheme') {
        New-ItemProperty -Path $Look -Name $setting -Value $Light -PropertyType DWord -Force | Out-Null
    }
}

function Wait-Until([scriptblock]$Test, [string]$What) {
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    while (-not (& $Test)) {
        if ((Get-Date) -ge $deadline) { throw "FAILED: $What did not happen within $WaitSeconds seconds" }
        Start-Sleep -Milliseconds 500
    }
}

function Wait-Copied {
    # The new version is copied beside the program and then takes its place or goes
    # again: either way its folder comes and goes. If it is not seen coming, it has
    # come and gone already.
    $deadline = (Get-Date).AddSeconds(90)
    while (-not (Test-Path -LiteralPath "$Program.new") -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 200 }
    Wait-Until { (Test-Path -LiteralPath $Python) -and -not (Test-Path -LiteralPath "$Program.new") -and -not (Test-Path -LiteralPath "$Program.old") } 'the change of the versions'
    Start-Sleep -Seconds 6
}

function Show-Pages([string]$Name, [string]$Installer) {
    Start-Process -FilePath $Installer
    Start-Sleep -Seconds 8
    Save-Picture "$Name-1-welcome"
    Press $Title '{ENTER}'
    Save-Picture "$Name-2-icons"
    Press $Title '{ENTER}'
    Save-Picture "$Name-3-summary"
    Press $Title '{ENTER}' 1
    Save-Picture "$Name-4-installing"
    Wait-Copied
}

# A clean desktop, and a browser that does not introduce itself first.
$EdgeRules = 'HKLM:\SOFTWARE\Policies\Microsoft\Edge'
if (-not (Test-Path -LiteralPath $EdgeRules)) { New-Item -Path $EdgeRules -Force | Out-Null }
New-ItemProperty -Path $EdgeRules -Name HideFirstRunExperience -Value 1 -PropertyType DWord -Force | Out-Null
(New-Object -ComObject Shell.Application).MinimizeAll()
# The desktop still draws icons that an earlier step made and deleted again. Told that
# something changed, it draws what is there.
Add-Type -Namespace Lca -Name Desktop -MemberDefinition '[DllImport("shell32.dll")] public static extern void SHChangeNotify(int what, uint how, IntPtr first, IntPtr second);'
[Lca.Desktop]::SHChangeNotify(0x08000000, 0, [IntPtr]::Zero, [IntPtr]::Zero)
Start-Sleep -Seconds 2

# In the light look: a first installation, and the program as it opens from the last page.
Set-Look 1
Show-Pages 'light' $Setup
Save-Picture 'light-5-finished'
Press $Title '{ENTER}' 25
Save-Picture 'light-6-first-start'
if (-not (Test-Path -LiteralPath $Python)) { throw 'FAILED: clicking through the pages installed nothing.' }
# The program is asked to end, the way the installer asks it.
$asked = Start-Process -FilePath (Join-Path $Program 'python\pythonw.exe') -ArgumentList '-B', '-m', 'local_call_assistant.desktop', '--quit' -PassThru
$null = $asked.Handle
if (-not $asked.WaitForExit($WaitSeconds * 1000)) { throw 'FAILED: the program did not answer when asked to end.' }
"asked to end: $($asked.ExitCode)"
Start-Sleep -Seconds 3
(New-Object -ComObject Shell.Application).MinimizeAll()

# In the dark look: an update, whose summary says that a version is there already.
Set-Look 0
Show-Pages 'dark' $Setup
Save-Picture 'dark-5-finished'
Press $Title ' {ENTER}'  # without opening it

# An update that does not work: what it says, and its last page.
Start-Process -FilePath $FailingAtTheEndSetup
Start-Sleep -Seconds 8
Press $Title '{ENTER}'
Press $Title '{ENTER}'
Press $Title '{ENTER}' 1
Wait-Copied
Save-Picture 'dark-6-not-updated-message'
Press @($MessageTitle, $Title) '{ENTER}' 3
Save-Picture 'dark-7-not-updated'
Press $Title '{ENTER}'
if (-not (Test-Path -LiteralPath $Python)) { throw 'FAILED: the version from before is not there after the update that did not work.' }

# The removal: the question, that it is removed, and what stays.
Start-Process -FilePath (Join-Path $App 'unins000.exe')
Start-Sleep -Seconds 4
Save-Picture 'dark-8-remove'
Press $RemoveTitle '%y' 1
Wait-Until { -not (Test-Path -LiteralPath $Program) } 'the removal'
Start-Sleep -Seconds 6
Save-Picture 'dark-9-removed'
Press $RemoveTitle '{ENTER}' 3
Save-Picture 'dark-10-what-stays'
Press @($MessageTitle, $RemoveTitle) '{TAB}{ENTER}' 3  # the second button: leave the folder there
Wait-Until { -not (Test-Path -LiteralPath $App) } 'the end of the removal'
if (-not (Test-Path -LiteralPath $env:LCA_HOME)) { throw 'FAILED: the folder for recordings is gone.' }
"All pictures are in $Pictures."
