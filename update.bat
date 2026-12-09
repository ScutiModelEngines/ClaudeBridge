@echo off
rem Updates ClaudeBridge to the latest release. A running bridge keeps its old code until it is restarted.
rem The update replaces files, this one too, while it runs: the block is read whole and ends in "exit".
set "HERE=%~dp0"
(
    powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%tools\update.ps1"
    pause
    exit /b
)
