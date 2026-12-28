@echo off
rem Gets the newest version of Call Assistant and starts it.
start "" /min "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0Update-CallAssistant.ps1"
