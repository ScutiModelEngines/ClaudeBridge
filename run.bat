@echo off
rem Logs the bridge in to ChatGPT. It keeps its own login, apart from the normal Codex CLI one.
setlocal
set "CODEX_HOME=%USERPROFILE%\.claude-codex-bridge"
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
