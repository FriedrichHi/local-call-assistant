@echo off
rem Call Assistant: double-click to start it. The first time, it shows what it would set up and asks.
start "" /min "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0launcher\windows\Start-CallAssistant.ps1"
