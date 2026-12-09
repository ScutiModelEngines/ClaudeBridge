@echo off
rem Installs uv, which run.bat and setup.bat need, then the Python packages of this folder.
cd /d "%~dp0"
where uv >nul 2>&1 && goto sync
where winget >nul 2>&1 || (echo winget not found. Install uv from https://docs.astral.sh/uv/ and run this again. & goto failed)
echo Installing uv with winget...
winget install --id astral-sh.uv -e --accept-package-agreements --accept-source-agreements || goto failed
rem The new PATH reaches only windows opened after the install.
where uv >nul 2>&1 || (echo uv is installed. Close this window, open a new one and run uv-installer.bat again to install the packages. & pause & exit /b 0)

:sync
echo Installing the packages of ClaudeBridge...
call uv sync --no-dev || goto failed
echo Done. Next: setup.bat to log in, then run.bat.
pause
exit /b 0

:failed
echo Failed.
pause
exit /b 1
