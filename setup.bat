@echo off
rem Menu: start the bridge, log it in to ChatGPT, or change the models. Usage: setup.bat [start|login|models]
cd /d "%~dp0"
if /i "%~1"=="start" goto start
if /i "%~1"=="login" goto login
if /i "%~1"=="models" goto models

echo ClaudeCodexBridge
echo.
echo   1  Start the bridge
echo   2  Log in ^(own ChatGPT login, apart from the normal Codex CLI one^)
echo   3  Change which model replaces each Claude tier
echo   Q  Quit
echo.
choice /c 123Q /n /m "What do you want to do? "
if errorlevel 4 exit /b 0
if errorlevel 3 goto models
if errorlevel 2 goto login

:start
set "UV_CACHE_DIR=D:/User/.uv-cache"
set "UV_LINK_MODE=copy"
uv run --no-dev python -m src.run || (echo The bridge stopped with an error. If uv is missing: winget install astral-sh.uv & goto failed)
pause
exit /b 0

:models
powershell -NoProfile -File "tools\models.ps1" -Edit || goto failed
pause
exit /b 0

:login
setlocal
set "CODEX_HOME=%USERPROFILE%\.claude-codex-bridge"
if defined BRIDGE_AUTH_DIR set "CODEX_HOME=%BRIDGE_AUTH_DIR%"
where codex >nul 2>&1 || (echo Codex CLI not found. Install it first. & goto failed)
if not exist "%CODEX_HOME%" mkdir "%CODEX_HOME%" || goto failed
echo Logging in the bridge. Your browser opens; pick your ChatGPT account.
call codex login || (echo Bridge login failed. & goto failed)
rem endlocal restores the previous CODEX_HOME, so the next check reads the normal login.
endlocal
echo.
echo Checking that your normal Codex login still works:
call codex login status || echo WARNING: the normal Codex login does not work. Run "codex login" and report this.
pause
exit /b 0

:failed
pause
exit /b 1
