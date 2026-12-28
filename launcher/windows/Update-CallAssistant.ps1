# Gets the newest version of Call Assistant and starts it. A copy made with git is
# updated with git; a copy downloaded as a file gets the steps to do it by hand.
# A running recording is never cut off: then this only says so.

try {
    . (Join-Path $PSScriptRoot 'Common.ps1')
    $p = Get-Paths
    $start = @('-NoLogo', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', ('"' + (Join-Path $PSScriptRoot 'Start-CallAssistant.ps1') + '"'))
    $git = Get-Command git.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not (Test-Path -LiteralPath (Join-Path $p.App '.git')) -or $null -eq $git) {
        $text = "This copy of Call Assistant was downloaded as a file, so it cannot fetch a new version by itself.`n`n" +
            "1. Close Call Assistant.`n" +
            "2. Download the newest version: $($script:Parts.Home)/archive/refs/heads/main.zip`n" +
            "3. Unpack it over this folder, replacing the files: $($p.App)`n" +
            "4. Start Call Assistant. If the new version needs other parts, it shows them first.`n`n" +
            "Your recordings and settings are not in this folder and are kept.`n`nOpen the page of the project now?"
        if (Confirm-Choice $text) { Start-Process $script:Parts.Home }
        exit 0
    }
    # Until the new version is in place nothing else sets this folder up or starts it.
    $held = Enter-Maintenance 'update it'
    if ($null -eq $held) { exit 1 }
    try {
        $before = (Invoke-Tool $git.Source @('-C', $p.App, 'rev-parse', 'HEAD')).Lines | Select-Object -First 1
        $pull = Invoke-Tool $git.Source @('-C', $p.App, 'pull', '--ff-only')
        $after = (Invoke-Tool $git.Source @('-C', $p.App, 'rev-parse', 'HEAD')).Lines | Select-Object -First 1
    } finally {
        Exit-Maintenance $held
    }
    if ($pull.Code -ne 0) {
        $said = $pull.Lines -join "`n"
        if ($said -match '(?i)could not resolve|unable to access|connection|timed out|network') {
            $why = 'Is this computer connected to the internet?'
            $next = 'check the connection and update again.'
        } else {
            $why = 'This folder has changes of its own, or it is not on the main line of the project.'
            $next = "update it with git yourself. What git said:`n" + (($pull.Lines | Where-Object { "$_".Trim() } | Select-Object -Last 4) -join "`n")
        }
        Show-Note "The newest version could not be fetched. Nothing was changed.`n`n$why`n`nNext step: $next" 'Warning'
        exit 1
    }
    if ($before -eq $after) {
        Show-Note 'Call Assistant is already the newest version. It starts now.'
    } else {
        Show-Note 'Call Assistant was updated. It starts now. If the new version needs other parts, it shows them first.'
    }
    Start-Process -FilePath (Get-PowerShellPath) -ArgumentList $start -WindowStyle Hidden
    exit 0
} catch {
    Add-Type -AssemblyName System.Windows.Forms
    [void][System.Windows.Forms.MessageBox]::Show("The update did not work. Nothing was removed.`n`n$_", 'Call Assistant', 'OK', 'Error')
    exit 1
}
