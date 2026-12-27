# Removes what the launcher set up: the icons, the line in the Windows app list and
# its parts in the folder .call-assistant. Speech models and recordings only if the box
# is ticked. The project folder itself stays, and so does everything this setup did not
# make: only named parts are deleted, never a whole folder that might hold other files.
# A running recording is never cut off: then this only says so.

try {
    . (Join-Path $PSScriptRoot 'Common.ps1')
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    [System.Windows.Forms.Application]::EnableVisualStyles()
    $p = Get-Paths
    $name = Get-AppName
    $marker = Read-Marker
    $ModelFolderPattern = 'models--Systran--faster-whisper-*'
    $DeleteTries = 10
    # What the setup puts into .call-assistant, and what the program keeps in its
    # runtime folder (docs/architecture.md). Anything else in those folders is not ours.
    $SetupParts = @('venv', 'uv', 'python', 'cache', 'logs', 'uv.zip', 'setup.json', 'incomplete')
    $RuntimeParts = @('recordings', 'manifests', 'transcripts', 'analysis', 'consent', 'incoming', 'locks', 'logs', 'window', 'page-key', 'config.toml', 'app.json')

    function Get-DeletableRuntime {
        # The runtime folder, if its recordings may be offered for deletion at all.
        $folder = Get-RuntimeFolder
        if (-not $folder) { return $null }
        if (-not (Split-Path -Parent $folder) -or $folder -eq $env:USERPROFILE.TrimEnd('\')) { return $null }
        # Never the project folder or a folder around it.
        if (Test-Inside $p.App $folder) { return $null }
        return $folder
    }

    function Remove-Folder([string]$Folder) {
        for ($try = 0; $try -lt $DeleteTries -and (Test-Path -LiteralPath $Folder); $try++) {
            try {
                Remove-Item -LiteralPath $Folder -Recurse -Force -ErrorAction Stop
            } catch {
                # Very long paths, or a file a program that is just ending still holds.
                try { [IO.Directory]::Delete('\\?\' + $Folder, $true) } catch { Start-Sleep -Milliseconds 500 }
            }
        }
        return (-not (Test-Path -LiteralPath $Folder))
    }

    function Remove-Parts([string]$Folder, [string[]]$Names, [switch]$NeverRecordings) {
        # Deletes the named parts of a folder. Returns the parts that could not be deleted.
        # With -NeverRecordings a part that has a runtime folder somewhere in it stays.
        $stuck = @()
        foreach ($part in $Names) {
            $item = Join-Path $Folder $part
            if (-not (Test-Path -LiteralPath $item)) { continue }
            if ($NeverRecordings -and (Test-HoldsRuntime $item)) { continue }
            if (-not (Remove-Folder $item)) { $stuck += $item }
        }
        return $stuck
    }

    function Remove-IfEmpty([string]$Folder) {
        # The folder itself goes only if nothing else is left in it.
        if ((Test-Path -LiteralPath $Folder) -and @(Get-ChildItem -LiteralPath $Folder -Force).Count -eq 0) {
            Remove-Item -LiteralPath $Folder -Force
        }
    }

    $models = @()
    if ($null -ne $marker -and $marker.models_downloaded) {
        $models = @($marker.models_downloaded | Where-Object { $_ -and ((Split-Path -Leaf $_) -like $ModelFolderPattern) -and (Test-Path -LiteralPath $_) })
    }
    $runtime = Get-DeletableRuntime

    $form = New-Object System.Windows.Forms.Form
    $form.Text = $name
    $form.ClientSize = New-Object System.Drawing.Size(640, 424)
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false
    $form.Font = New-Object System.Drawing.Font('Segoe UI', 9.5)
    try { $form.Icon = New-Object System.Drawing.Icon($p.Icon) } catch { }

    function Add-Control($Control, [string]$Text, [int]$Top, [int]$Height, [int]$Left = 20, [int]$Width = 600) {
        $Control.Text = $Text
        $Control.Location = New-Object System.Drawing.Point($Left, $Top)
        $Control.Size = New-Object System.Drawing.Size($Width, $Height)
        $form.Controls.Add($Control)
        return $Control
    }

    $title = Add-Control (New-Object System.Windows.Forms.Label) 'Remove Call Assistant from this computer?' 14 32
    $title.Font = New-Object System.Drawing.Font('Segoe UI', 13, [System.Drawing.FontStyle]::Bold)
    [void](Add-Control (New-Object System.Windows.Forms.Label) ("This removes:`n  -  the icon on the desktop and the entry in the Start menu`n  -  the line in the Windows app list`n  -  the parts that were set up: $($p.Setup)") 54 100)
    $modelsBox = Add-Control (New-Object System.Windows.Forms.CheckBox) '' 160 40
    if ($models.Count -gt 0) {
        $names = ($models | ForEach-Object { (Split-Path -Leaf $_) -replace '^models--Systran--faster-whisper-', '' }) -join ', '
        $modelsBox.Text = "Also the speech models this setup downloaded ($names). Other programs that use Whisper would download them again."
        $modelsBox.Checked = $true
    } else {
        $modelsBox.Text = 'This setup downloaded no speech model, so none is removed.'
        $modelsBox.Enabled = $false
    }
    $dataBox = Add-Control (New-Object System.Windows.Forms.CheckBox) '' 208 40
    if ($runtime) {
        $dataBox.Text = "Also my recordings, transcripts and settings: $runtime"
    } else {
        $dataBox.Text = 'Recordings, transcripts and settings are not touched.'
        $dataBox.Enabled = $false
    }
    [void](Add-Control (New-Object System.Windows.Forms.Label) ("Not removed: the folder of the project itself ($($p.App)). Delete it yourself afterwards if you do not want it any more. Nothing else on this computer was changed by the setup.") 260 96)
    $remove = Add-Control (New-Object System.Windows.Forms.Button) 'Remove' 374 32 360 120
    $cancel = Add-Control (New-Object System.Windows.Forms.Button) 'Cancel' 374 32 490 130
    $remove.DialogResult = 'OK'
    $cancel.DialogResult = 'Cancel'
    $form.AcceptButton = $cancel   # Enter does not remove anything by accident
    $form.CancelButton = $cancel
    $answer = $form.ShowDialog()
    $withModels = $modelsBox.Checked -and $modelsBox.Enabled
    $withData = $dataBox.Checked -and $dataBox.Enabled
    $form.Dispose()
    if ($answer -ne 'OK') { exit 0 }
    if ($withData -and -not (Confirm-Choice "This deletes every recording, every transcript and the settings in`n$runtime`nfor good. There is no way back.`n`nDelete them?")) { exit 0 }
    # From here until the end nothing else sets this folder up, and no Call Assistant,
    # however it is started, can record into the runtime folder.
    $held = Enter-Maintenance 'remove it'
    if ($null -eq $held) { exit 1 }
    $left = @()
    try {
        if ($withData) {
            # No command, typed or scheduled, works on a recording or brings one in meanwhile.
            $jobs = $null
            if ($held.Runtime -eq $runtime) { $jobs = Lock-Jobs $runtime }
            if ($null -eq $jobs) {
                Show-Note ("Something is still working with the recordings in`n$runtime`n`nNothing was removed. Close every Call Assistant, wait a moment and remove it again.") 'Warning'
                exit 1
            }
            $held.Locks += $jobs
        }
        # Only a folder that carries the setup's own record is the setup's to take apart.
        $own = (Test-Path -LiteralPath $p.Marker) -or (Test-Path -LiteralPath $p.Incomplete)
        if ($own) { [IO.File]::WriteAllText($p.Incomplete, "removal started $(Get-Date -Format s)`n", $script:Utf8) }
        foreach ($file in (Get-ShortcutPaths).Values) {
            if (Test-OwnShortcut $file) { Remove-Item -LiteralPath $file -Force }
        }
        $key = Get-UninstallKey
        if ((Test-Path -LiteralPath $key) -and (Get-ItemProperty -LiteralPath $key).InstallLocation -eq $p.App) {
            Remove-Item -LiteralPath $key -Recurse -Force
        }
        if ($withModels) { foreach ($folder in $models) { if (-not (Remove-Folder $folder)) { $left += $folder } } }
        if ($withData) {
            $left += @(Remove-Parts $runtime @($RuntimeParts | Where-Object { $_ -ne 'locks' }))
            # The locks are given back only now, when nothing is left to work on.
            Exit-Locks $held
            $left += @(Remove-Parts $runtime @('locks'))
            Remove-IfEmpty $runtime
        }
        if ($own) {
            # A part that holds recordings (a runtime folder put inside it) stays, whatever
            # its folder is called: that goes by what is in it. If the setup folder itself
            # is a runtime folder, its log folder is the program's and stays too.
            $mine = $SetupParts
            if (Test-Path -LiteralPath (Join-Path $p.Setup $script:PageLock)) { $mine = @($SetupParts | Where-Object { $_ -ne 'logs' }) }
            $left += @(Remove-Parts $p.Setup $mine -NeverRecordings)
            Remove-IfEmpty $p.Setup
        }
    } finally {
        Exit-Maintenance $held
    }
    $kept = @(@($p.Setup, $runtime) | Where-Object { $_ -and ($_ -ne $runtime -or $withData) -and (Test-Path -LiteralPath $_) } | Select-Object -Unique)

    if ($left.Count -gt 0) {
        Show-Note ("Call Assistant is removed, but these folders could not be deleted, probably because a program still uses them:`n`n" + ($left -join "`n") + "`n`nNext step: restart the computer and delete them by hand.") 'Warning'
        exit 1
    }
    $more = ''
    if ($kept.Count -gt 0) { $more = "`n`nFiles that the setup did not make were found and kept in:`n" + ($kept -join "`n") }
    Show-Note ("Call Assistant is removed.`n`nThe folder of the project is still there: $($p.App)`nDelete it if you do not want it any more." + $more)
    exit 0
} catch {
    Add-Type -AssemblyName System.Windows.Forms
    [void][System.Windows.Forms.MessageBox]::Show("The removal did not finish.`n`n$_`n`nNext step: close Call Assistant and try again.", 'Call Assistant', 'OK', 'Error')
    exit 1
}
