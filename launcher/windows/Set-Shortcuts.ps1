# Makes or removes the icon on the desktop and the entry in the Start menu.
# Run by the Settings of the page (desktop/shortcuts.py) with 1 or 0 for each.

param(
    [Parameter(Mandatory = $true)][int]$Desktop,
    [Parameter(Mandatory = $true)][int]$StartMenu
)

. (Join-Path $PSScriptRoot 'Common.ps1')

$record = ConvertTo-Table (Read-Marker)
if ($record.Count -eq 0) { exit 2 }  # not set up by the launcher: nothing to change
$record['shortcuts'] = Set-AppShortcuts ([bool]$Desktop) ([bool]$StartMenu)
Write-Marker $record
if ($script:ShortcutsLeftAlone.Count -gt 0) { exit 3 }  # a name that something else has (desktop/shortcuts.py)
exit 0
