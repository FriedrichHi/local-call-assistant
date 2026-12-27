<#
.SYNOPSIS
  Measures the live text on this laptop's graphics card, with the invented practice calls.

.DESCRIPTION
  One command, run from the checkout:

      powershell -ExecutionPolicy Bypass -File .\scripts\Measure-LiveText.ps1 -From <ssh-host>:<checkout>/runtime/live-help-kit

  1. Copies the two invented calls (German and English, about 4 MB each) with scp from the
     machine that made them (-From, the ssh host and folder), unless they are already in -Calls.
     No real recording is used.
  2. Plays each through `lca replay-live --consent-confirmed --device cuda` on the graphics card
     only, so a result can never come from the processor by mistake.
  3. Writes the results to a text file next to the calls and prints its path.

  SCP contacts the source host. Optional model downloads contact Hugging Face. The Whisper model must already be on the laptop: the
  Hugging Face download is switched off unless -AllowDownload is given (the small model is
  about 460 MB). Pass: text under 4 s behind the words in the median.
#>
param(
  [string]$From = "",
  [string]$Calls = (Join-Path $env:TEMP "lca-live-kit"),
  [string]$Model = "small",
  [string]$Python = (Join-Path $PSScriptRoot "..\.venv\Scripts\python.exe"),
  [switch]$AllowDownload
)
$ErrorActionPreference = "Stop"
$names = @("call-de.wav", "call-en.wav")

if (-not (Test-Path -LiteralPath $Python)) {
  throw "Python of the checkout not found at $Python. Install first: py -m venv .venv; .venv\Scripts\pip install -e "".[transcription,gpu]"""
}
New-Item -ItemType Directory -Force -Path $Calls | Out-Null
foreach ($name in $names) {
  $target = Join-Path $Calls $name
  if (-not (Test-Path -LiteralPath $target)) {
    if (-not $From) { throw "The calls are not in $Calls; give -From <ssh-host>:<checkout>/runtime/live-help-kit to copy them." }
    Write-Host "Copying $name ..."
    # PermitLocalCommand=no: an ssh alias may run a local command on connect.
    & scp -q -o BatchMode=yes -o PermitLocalCommand=no "$From/$name" $target
    if ($LASTEXITCODE -ne 0) { throw "scp could not copy $name; put the two calls into $Calls by hand." }
  }
}

if (-not $AllowDownload) { $env:HF_HUB_OFFLINE = "1" }
$stamp = Get-Date -Format "yyyy-MM-dd-HHmm"
$report = Join-Path $Calls "results-$stamp.txt"
$failed = 0
"Live text on $env:COMPUTERNAME, model $Model, graphics card only, $stamp" | Set-Content -LiteralPath $report -Encoding utf8
foreach ($name in $names) {
  Write-Host "`n$name"
  # Warnings on stderr must not stop the run: Windows PowerShell turns them into errors.
  $ErrorActionPreference = "Continue"
  $output = & $Python -m local_call_assistant.cli replay-live --consent-confirmed --device cuda --model $Model (Join-Path $Calls $name) 2>&1
  $exit = $LASTEXITCODE
  $ErrorActionPreference = "Stop"
  if ($exit -ne 0) { $failed += 1 }
  $output | ForEach-Object { Write-Host $_ }
  @("", "$name (exit $exit)") + ($output | ForEach-Object { "$_" }) | Add-Content -LiteralPath $report -Encoding utf8
}
Write-Host "`nResults: $report"
if ($failed) { Write-Host "$failed of $($names.Count) runs failed; the file says why."; exit 1 }
