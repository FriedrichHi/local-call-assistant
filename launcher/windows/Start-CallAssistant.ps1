# What "Call Assistant.cmd" runs. Set up already: start the program, which opens its
# window (or brings it to the front if it runs). Otherwise: show what would be set up, and ask.
#
#   -Setup   show the setup window even if everything is in place (to repair it)

param([switch]$Setup)

try {
    . (Join-Path $PSScriptRoot 'Common.ps1')
    $state = Get-SetupState
    if ($state -eq 'ready' -and -not $Setup) {
        if (Test-SetupBusy) {
            Show-Note $script:BusyNote
            exit 0
        }
        Start-App
        exit 0
    }
    $one = Get-SetupMutex
    if ($null -eq $one) {
        Show-Note $script:BusyNote
        exit 0
    }
    try {
        . (Join-Path $PSScriptRoot 'Setup-Window.ps1')
        Show-SetupWindow $state
    } finally {
        $one.ReleaseMutex()
        $one.Dispose()
    }
    exit 0
} catch {
    Add-Type -AssemblyName System.Windows.Forms
    $text = "Call Assistant could not be started.`n`n$_`n`nNext step: start it again. If this stays, get the project again from where you downloaded it; your recordings are not in this folder and are kept."
    [void][System.Windows.Forms.MessageBox]::Show($text, 'Call Assistant', 'OK', 'Error')
    exit 1
}
