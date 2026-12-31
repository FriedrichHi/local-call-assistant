# The window of the first start: what is missing, what would be downloaded, how large,
# from where and under which licence, with one yes. Then progress, and in plain words
# what to do if something fails. Dot-sourced by Start-CallAssistant.ps1.

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$script:PollMilliseconds = 300
$script:DiskMarginMegabytes = 500
$script:Here = 'already on this computer'

function Get-Plan([string]$Model, $Card) {
    # The lines of the list: what, megabytes to download (0: nothing), from where, licence.
    $parts = $script:Parts
    $rows = @()
    $uv = Find-Uv
    if ($uv) {
        $rows += @{ What = 'uv (fetches the other parts)'; Megabytes = 0; From = $script:Here; Licence = $parts.Uv.Licence }
    } else {
        $rows += @{ What = 'uv (fetches the other parts)'; Megabytes = $parts.Uv.Megabytes; From = $parts.Uv.From; Licence = $parts.Uv.Licence }
    }
    $version = $parts.PythonVersion
    if ($uv -and (Find-Python $uv)) {
        $rows += @{ What = "Python $version (yours is used and not changed)"; Megabytes = 0; From = $script:Here; Licence = $parts.Python.Licence }
    } else {
        $rows += @{ What = "Python $version (a copy of its own in this folder)"; Megabytes = $parts.Python.Megabytes; From = $parts.Python.From; Licence = $parts.Python.Licence }
    }
    $rows += @{ What = 'Window (WebView2 control and pythonnet)'; Megabytes = 0; From = 'nuget.org and pypi.org'; Licence = 'BSD, MIT' }
    $rows += @{ What = 'Speech and recording parts (faster-whisper, PyAV, pypdf and others)'; Megabytes = $parts.Packages.Megabytes; From = $parts.Packages.From; Licence = $parts.Packages.Licence }
    if ($Card) {
        $rows += @{ What = 'Graphics card parts (NVIDIA cuBLAS)'; Megabytes = $parts.Gpu.Megabytes; From = $parts.Gpu.From; Licence = $parts.Gpu.Licence }
    }
    $entry = $parts.Models | Where-Object { $_.Name -eq $Model } | Select-Object -First 1
    $megabytes = 0
    if ($entry) { $megabytes = $entry.Megabytes }
    if (Test-ModelHere $Model) {
        $rows += @{ What = "Speech model Whisper $Model"; Megabytes = 0; From = $script:Here; Licence = $parts.ModelLicence }
    } else {
        $rows += @{ What = "Speech model Whisper $Model"; Megabytes = $megabytes; From = $parts.ModelFrom; Licence = $parts.ModelLicence }
    }
    return $rows
}

function Get-DiskMegabytes($Rows, $Card) {
    # Roughly what the folder and the model take once unpacked.
    $parts = $script:Parts
    $needed = $parts.Packages.DiskMegabytes + $script:DiskMarginMegabytes
    if ($Card) { $needed += $parts.Gpu.DiskMegabytes }
    foreach ($row in $Rows) { if ($row.What -like 'Speech model*' -or $row.What -like 'Python*' -or $row.What -like 'uv *') { $needed += 2 * $row.Megabytes } }
    return $needed
}

function Get-FailureText([string]$Kind, [string]$Step, [string]$Detail, [int]$DiskMegabytes) {
    $p = Get-Paths
    $again = 'Next step: press Try again. What is already downloaded is kept.'
    if ($Kind -eq 'offline') {
        return "The download did not work.`n`nIs this computer connected to the internet? A company network or a VPN can also block it.`n`nNext step: check the connection, then press Try again. What is already downloaded is kept."
    }
    if ($Kind -eq 'disk') {
        return "The disk is full.`n`nCall Assistant needs about $(Format-Size $DiskMegabytes) free on the drive of this folder.`n`nNext step: make some room, then press Try again."
    }
    if ($Kind -eq 'changed') {
        return "A downloaded file is not the one this version was tested with, so nothing from it was installed.`n`n$again If it happens again, get the newest version of Call Assistant: $($script:Parts.Home)"
    }
    if ($Step -eq 'model') {
        return "The speech model could not be made ready on this computer.`n`nNext step: press Try again. If it happens again, choose a smaller speech model above and try once more. Show details has the reason."
    }
    return "Something unexpected stopped the setup.`n`n$again If it happens again, press Show details and send that text to $($script:Parts.Home)/issues"
}

function Show-SetupWindow([string]$State) {
    $p = Get-Paths
    $parts = $script:Parts
    $card = Get-GraphicsCard
    $name = Get-AppName
    Set-UvEnvironment
    $ui = @{ Phase = 'ask'; Seen = 0; Worker = $null; Rows = @(); Notice = '' }

    $form = New-Object System.Windows.Forms.Form
    $form.Text = $name
    $form.ClientSize = New-Object System.Drawing.Size(900, 690)
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.Font = New-Object System.Drawing.Font('Segoe UI', 9.5)
    try { $form.Icon = New-Object System.Drawing.Icon($p.Icon) } catch { }

    function New-Label([string]$Text, [int]$Top, [int]$Height, [int]$Left = 20, [int]$Width = 860) {
        $label = New-Object System.Windows.Forms.Label
        $label.Text = $Text
        $label.Location = New-Object System.Drawing.Point($Left, $Top)
        $label.Size = New-Object System.Drawing.Size($Width, $Height)
        $form.Controls.Add($label)
        return $label
    }

    $title = New-Label 'Set up Call Assistant' 6 30
    $title.Font = New-Object System.Drawing.Font('Segoe UI', 15, [System.Drawing.FontStyle]::Bold)

    $reasons = @{
        first   = 'Call Assistant is not set up on this computer yet.'
        changed = 'This version of Call Assistant needs other parts than the ones that are set up.'
        moved   = 'The folder of Call Assistant was moved, so its parts have to be set up again.'
        broken  = 'The parts of Call Assistant are incomplete, so they have to be set up again.'
        ready   = 'Call Assistant is set up. You can set it up again here, for example to repair it.'
    }
    [void](New-Label ("$name turns a call into a transcript on this computer, and into a short summary if you want one. The app opens in a window of its own only when you ask it to, and asks before it ever uses your browser. " + $reasons[$State]) 38 58)

    $list = New-Object System.Windows.Forms.ListView
    $list.Location = New-Object System.Drawing.Point(20, 98)
    $list.Size = New-Object System.Drawing.Size(860, 142)
    $list.View = 'Details'
    $list.FullRowSelect = $true
    $list.HeaderStyle = 'Nonclickable'
    $list.ShowItemToolTips = $true
    [void]$list.Columns.Add('What', 350)
    [void]$list.Columns.Add('Download', 80)
    [void]$list.Columns.Add('From', 190)
    [void]$list.Columns.Add('Licence', 236)
    $form.Controls.Add($list)

    $total = New-Label '' 246 22
    [void](New-Label 'More about each part and its licence: docs\launcher.md in the folder of the project.' 268 20)
    $total.Font = New-Object System.Drawing.Font('Segoe UI', 9.5, [System.Drawing.FontStyle]::Bold)

    if ($card) {
        $found = "Found: $($card.Name) with $(Format-Size $card.Megabytes). Transcripts are written on the graphics card, which is fast. If it cannot be used, the processor takes over."
    } else {
        $found = 'No NVIDIA graphics card was found. Transcripts are written on the processor. That works everywhere, but it is slower.'
    }
    [void](New-Label $found 298 40)

    [void](New-Label 'Speech model' 350 22 20 110)
    $modelBox = New-Object System.Windows.Forms.ComboBox
    $modelBox.DropDownStyle = 'DropDownList'
    $modelBox.Location = New-Object System.Drawing.Point(134, 346)
    $modelBox.Size = New-Object System.Drawing.Size(746, 26)
    $recommended = Get-RecommendedModel $card
    foreach ($model in $parts.Models) {
        $text = "$($model.Name): $($model.About), $(Format-Size $model.Megabytes)"
        if (Test-ModelHere $model.Name) { $text += ', ' + $script:Here }
        if ($model.Name -eq $recommended) { $text += ' (suggested)' }
        [void]$modelBox.Items.Add($text)
        if ($model.Name -eq $recommended) { $modelBox.SelectedIndex = $modelBox.Items.Count - 1 }
    }
    if ($modelBox.SelectedIndex -lt 0) { $modelBox.SelectedIndex = 2 }
    $form.Controls.Add($modelBox)
    [void](New-Label 'You can choose another one later, under Settings on the page.' 376 20 134 746)

    $desktopBox = New-Object System.Windows.Forms.CheckBox
    $desktopBox.Text = 'Icon on the desktop'
    $desktopBox.Checked = $true
    $desktopBox.Location = New-Object System.Drawing.Point(20, 406)
    $desktopBox.Size = New-Object System.Drawing.Size(220, 24)
    $form.Controls.Add($desktopBox)
    $startBox = New-Object System.Windows.Forms.CheckBox
    $startBox.Text = 'Entry in the Start menu'
    $startBox.Checked = $true
    $startBox.Location = New-Object System.Drawing.Point(250, 406)
    $startBox.Size = New-Object System.Drawing.Size(260, 24)
    $form.Controls.Add($startBox)

    [void](New-Label ("Everything goes into the folder .call-assistant inside $($p.App)`nOnly the speech model goes where such models are kept for all programs, and the two icons where you see them. No administrator rights are needed. To remove it all again: Windows Settings, Apps, Installed apps, $name.") 438 78)

    $status = New-Label '' 522 86
    $bar = New-Object System.Windows.Forms.ProgressBar
    $bar.Location = New-Object System.Drawing.Point(20, 614)
    $bar.Size = New-Object System.Drawing.Size(860, 16)
    $bar.Visible = $false
    $form.Controls.Add($bar)

    function New-Button([string]$Text, [int]$Left, [int]$Width) {
        $button = New-Object System.Windows.Forms.Button
        $button.Text = $Text
        $button.Location = New-Object System.Drawing.Point($Left, 642)
        $button.Size = New-Object System.Drawing.Size($Width, 32)
        $form.Controls.Add($button)
        return $button
    }
    $details = New-Button 'Show details' 20 130
    $details.Visible = $false
    $yes = New-Button 'Yes, set it up' 586 150
    $no = New-Button 'Not now' 746 134
    # No key says yes: a window that comes to the front while somebody types must not
    # start a download with their Enter. Yes takes a click, or Tab and then Enter.
    $form.CancelButton = $no

    function Get-ChosenModel { return $parts.Models[$modelBox.SelectedIndex].Name }

    function Show-Plan {
        $ui.Rows = @(Get-Plan (Get-ChosenModel) $card)
        $list.Items.Clear()
        $download = 0
        foreach ($row in $ui.Rows) {
            $item = New-Object System.Windows.Forms.ListViewItem($row.What)
            $size = '-'
            if ($row.What -like 'Window (*') { $size = 'Unknown' }
            if ($row.Megabytes -gt 0) { $size = Format-Size $row.Megabytes }
            [void]$item.SubItems.Add($size)
            [void]$item.SubItems.Add($row.From)
            [void]$item.SubItems.Add($row.Licence)
            $item.ToolTipText = "$($row.What)`nFrom: $($row.From)`nLicence: $($row.Licence)"
            [void]$list.Items.Add($item)
            $download += $row.Megabytes
        }
        $ui.Disk = Get-DiskMegabytes $ui.Rows $card
        if ($download -gt 0) {
            $total.Text = "About $(Format-Size $download) to download plus the window parts. Allow at least $(Format-Size $ui.Disk) on disk."
        } else {
            $total.Text = "Nothing large to download. Space needed on the disk: about $(Format-Size $ui.Disk)."
        }
    }

    function Set-Phase([string]$Phase) {
        $ui.Phase = $Phase
        $asking = ($Phase -eq 'ask' -or $Phase -eq 'failed')
        $modelBox.Enabled = $asking
        $desktopBox.Enabled = $asking
        $startBox.Enabled = $asking
        $yes.Enabled = $asking
        $bar.Visible = ($Phase -eq 'running')
        $details.Visible = ($Phase -eq 'failed')
        if ($Phase -eq 'failed') { $yes.Text = 'Try again'; $no.Text = 'Close' }
        if ($Phase -eq 'running') { $no.Text = 'Stop' }
    }

    function Start-Worker {
        # Before anything is started or made: a folder for recordings that the setup
        # itself would replace is refused.
        $named = Get-HomeFolder
        if ($named -and (Test-Inside $named $p.Setup)) {
            Show-Note ("The folder for recordings`n$named`nis inside the folder the setup replaces, so recordings could be lost with a later setup.`n`nNext step: choose a folder outside`n$($p.Setup)") 'Warning'
            return
        }
        if (-not (Stop-App 'set it up')) { return }
        if (-not (Test-SetupFolderOwn)) {
            Show-Note ("The folder`n$($p.Setup)`nholds files that are not from this setup, so it is not touched.`n`nNext step: move or rename that folder, then say yes again.") 'Warning'
            return
        }
        # From here on the setup counts as unfinished, until its last step takes this away.
        New-Item -ItemType Directory -Path $p.Setup -Force | Out-Null
        [IO.File]::WriteAllText($p.Incomplete, "setup started $(Get-Date -Format s)`n", $script:Utf8)
        New-Item -ItemType Directory -Path (Split-Path -Parent $p.Progress) -Force | Out-Null
        [IO.File]::WriteAllText($p.Progress, '', $script:Utf8)
        $ui.Seen = 0
        $arguments = @('-NoLogo', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + (Join-Path $PSScriptRoot 'Install-Parts.ps1') + '"'),
            '-Model', (Get-ChosenModel), '-Desktop', [int]$desktopBox.Checked, '-StartMenu', [int]$startBox.Checked,
            '-ProgressFile', ('"' + $p.Progress + '"'))
        $ui.Worker = Start-Process -FilePath (Get-PowerShellPath) -ArgumentList $arguments -WindowStyle Hidden -PassThru
        $status.Text = 'Starting ...'
        $bar.Style = 'Marquee'
        Set-Phase 'running'
        $timer.Start()
    }

    function Show-Failure([string]$Kind, [string]$Step, [string]$Detail) {
        $timer.Stop()
        $status.Text = Get-FailureText $Kind $Step $Detail $ui.Disk
        Set-Phase 'failed'
    }

    function Show-Entry($Entry) {
        if ($Entry.state -eq 'failed') { Show-Failure ([string]$Entry.kind) ([string]$Entry.step) ([string]$Entry.text); return }
        if ($Entry.state -eq 'done') {
            $timer.Stop()
            $ui.Notice = [string]$Entry.notice
            $ui.Phase = 'done'
            $form.Close()
            return
        }
        $status.Text = [string]$Entry.text
        if ($null -ne $Entry.percent) {
            $bar.Style = 'Continuous'
            $bar.Value = [Math]::Max(0, [Math]::Min(100, [int]$Entry.percent))
        } else {
            $bar.Style = 'Marquee'
        }
    }

    $timer = New-Object System.Windows.Forms.Timer
    $timer.Interval = $script:PollMilliseconds
    $timer.Add_Tick({
        # Asked before reading: a worker that ends right after its last line is not "silent".
        $ended = $ui.Worker.HasExited
        $lines = @(Get-Content -LiteralPath $p.Progress -Encoding UTF8 -ErrorAction SilentlyContinue | Where-Object { $_ })
        while ($ui.Phase -eq 'running' -and $ui.Seen -lt $lines.Count) {
            try {
                $entry = $lines[$ui.Seen] | ConvertFrom-Json
            } catch {
                if (-not $ended) { break }  # a line still being written
                $ui.Seen += 1               # the worker is gone: this line stays unreadable
                continue
            }
            $ui.Seen += 1
            Show-Entry $entry
        }
        if ($ui.Phase -eq 'running' -and $ended -and $ui.Seen -ge $lines.Count) {
            Show-Failure 'other' 'setup' 'the setup ended without saying why'
        }
    })

    $modelBox.Add_SelectedIndexChanged({ Show-Plan })
    $yes.Add_Click({ Start-Worker })
    $no.Add_Click({ $form.Close() })
    $details.Add_Click({ if (Test-Path -LiteralPath $p.Log) { Start-Process -FilePath 'notepad.exe' -ArgumentList ('"' + $p.Log + '"') } })
    $form.Add_FormClosing({
        param($source, $closing)
        if ($ui.Phase -ne 'running') { return }
        if (-not (Confirm-Choice "The setup is still running.`n`nStop it? What is already downloaded is kept, and you can go on later.")) {
            $closing.Cancel = $true
            return
        }
        $timer.Stop()
        if (-not $ui.Worker.HasExited) { [void](Invoke-Tool 'taskkill.exe' @('/T', '/F', '/PID', [string]$ui.Worker.Id) -Quiet) }
    })
    $form.Add_Shown({ $form.Activate(); $form.ActiveControl = $no })

    Show-Plan
    [void]$form.ShowDialog()
    $timer.Dispose()
    $form.Dispose()

    if ($ui.Phase -eq 'done') {
        if ($ui.Notice) { Show-Note $ui.Notice 'Warning' }
        if (Confirm-Choice 'Setup is finished. Open Local Call Assistant now?') { Start-App }
    }
}
