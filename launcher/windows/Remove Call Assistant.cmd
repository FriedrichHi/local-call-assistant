@echo off
rem Removes what Call Assistant set up on this computer. It asks first.
start "" /min "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0Remove-CallAssistant.ps1"
