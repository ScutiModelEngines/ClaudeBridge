@echo off
rem Menu (loops until Q): start the bridge, log in to ChatGPT, change models or the default folder, switch quiet view,
rem set up routers, FreeModels.
rem Usage: setup.bat [start|login|models|folder|view|routers|learning|update]
rem Read the script folder before any "cd".
set "HERE=%~dp0"
set "FOLDERFILE=%HERE%.defaultfolder"
cd /d "%HERE%"
rem cli.bat and web.bat start the bridge in a tab, a minimized window or none: "start" must never ask a question.
if /i "%~1"=="start" goto start
if /i "%~1"=="folder" goto folder
if /i "%~1"=="view" goto view
if /i "%~1"=="routers" goto routers
if /i "%~1"=="learning" goto learning
if /i "%~1"=="update" goto update
rem Interactive setup first checks the programs it needs and offers to install them.
call :deps || exit /b 0
rem The first interactive setup asks for the default project folder.
if not exist "%FOLDERFILE%" call :askfolder
if /i "%~1"=="login" goto login
if /i "%~1"=="models" goto models

:menu
echo ClaudeBridge
echo.
echo   1  Start the bridge
echo   2  Log in ^(own ChatGPT login, apart from the normal Codex CLI one^)
echo   3  Change which model replaces each Claude tier
echo   4  Change the default project folder
set "VIEW=on"
if exist "%HERE%.fullview" set "VIEW=off"
echo   5  Quiet view: show the task list, hide tool calls ^(now %VIEW%^)
echo   6  Connections ^(FreeModels sources or API keys^)
echo   7  Update ClaudeBridge to the latest release
echo   8  Open the web UI ^(starts the bridge in the background if needed^)
echo   9  FreeModels ^(import a benchmark or run a custom benchmark^)
echo   Q  Quit
echo.
choice /c 123456789Q /n /m "What do you want to do? "
if errorlevel 10 exit /b 0
if errorlevel 9 (call :learning & goto menu)
if errorlevel 8 (call :openwebui & goto menu)
if errorlevel 7 goto update
rem Each action comes back to this menu; Q leaves. Update and Start end the script.
if errorlevel 6 (call :routers & goto menu)
if errorlevel 5 (call :view & goto menu)
if errorlevel 4 (call :folder & goto menu)
if errorlevel 3 (call :models & goto menu)
if errorlevel 2 (call :login & goto menu)

:start
set "UV_CACHE_DIR=D:/.uv-cache"
set "UV_LINK_MODE=copy"
rem The bridge holds .bridge.lock while it runs, and Windows frees it when the processes end: one bridge only.
rem Handle 8 keeps the real stderr, so only the "file is in use" message of a taken lock is hidden.
set "HELD="
set "CODE=0"
8>&2 2>nul (9>>"%HERE%.bridge.lock" (call :serve 2>&8))
if not defined HELD (echo A bridge is already running or starting. & exit /b 0)
rem Stopped on purpose (a restart, the web UI's stop or update button): close without a message.
if exist "%HERE%.bridge.restart" (del "%HERE%.bridge.restart" & exit /b 0)
if not "%CODE%"=="0" (echo The bridge stopped with an error. If uv is missing: winget install astral-sh.uv & goto failed)
rem A hidden bridge (web.bat, or started again after a web update) has no one to press a key.
if defined BRIDGE_HIDDEN exit /b 0
pause
exit /b 0

:serve
set "HELD=1"
if exist "%HERE%.bridge.restart" del "%HERE%.bridge.restart"
rem "call": uv can be a batch file (a shim), which would otherwise not come back here.
call uv run --no-dev python -m src.run
set "CODE=%errorlevel%"
exit /b 0

:deps
set "NEED="
where uv >nul 2>&1 || set "NEED=%NEED% astral-sh.uv"
where claude >nul 2>&1 || set "NEED=%NEED% Anthropic.ClaudeCode"
where codex >nul 2>&1 || set "NEED=%NEED% OpenAI.Codex"
if not defined NEED exit /b 0
echo Missing programs:%NEED%
echo ^(uv runs the bridge, Claude Code is the client, Codex CLI does the ChatGPT login^)
where winget >nul 2>&1 || (echo winget not found. Install them yourself, then run setup.bat again. & pause & exit /b 0)
choice /c YN /n /m "Install them now with winget? [Y/N] "
if errorlevel 2 exit /b 0
for %%P in (%NEED%) do winget install --id %%P -e --accept-package-agreements --accept-source-agreements
echo Done. Close this window, open a new one and run setup.bat again: new programs reach only new windows.
pause
exit /b 1

rem Update replaces this file while it runs, so the block is read whole and ends in "exit".
:update
(
    powershell -NoProfile -ExecutionPolicy Bypass -File "tools\update.ps1"
    pause
    exit /b 0
)

:openwebui
call "%HERE%web.bat"
exit /b 0

:models
powershell -NoProfile -ExecutionPolicy Bypass -File "tools\models.ps1" -Edit || goto failed
pause
exit /b 0

:routers
powershell -NoProfile -ExecutionPolicy Bypass -File "tools\routers.ps1" -Edit || goto failed
if "%~1"=="" pause
exit /b 0

:learning
powershell -NoProfile -ExecutionPolicy Bypass -File "tools\freemodels.ps1" -Learn || goto failed
if "%~1"=="" pause
exit /b 0

:login
setlocal
set "CODEX_HOME=%USERPROFILE%\.claude-bridge"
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

:folder
call :askfolder
rem Keep the menu window open; a caller that passed "folder" goes on at once.
if "%~1"=="" pause
exit /b 0

:view
rem The file ".fullview" switches quiet view off; claude-bridge.ps1 reads it.
if exist "%HERE%.fullview" goto quieton
type nul >"%HERE%.fullview" || goto failed
echo Quiet view is off: sessions show every tool call.
goto viewsaved
:quieton
del "%HERE%.fullview"
if exist "%HERE%.fullview" (echo Could not remove .fullview & goto failed)
echo Quiet view is on: sessions show the task list and the answers, not the tool calls. ctrl+o shows everything.
:viewsaved
echo Used by the next session.
if "%~1"=="" pause
exit /b 0

:failed
if defined BRIDGE_HIDDEN exit /b 1
pause
exit /b 1

:askfolder
rem UTF-8, so a saved folder keeps characters outside the console code page.
chcp 65001 >nul <nul
set "SAVED="
if exist "%FOLDERFILE%" set /p "SAVED=" <"%FOLDERFILE%"
set "KEEP=skip"
if defined SAVED set "KEEP=keep %SAVED%"
:askagain
set "FOLDER="
set /p "FOLDER=Default project folder (Enter = %KEEP%): "
if not defined FOLDER exit /b 0
rem A dragged or copied path comes with quotes.
set "FOLDER=%FOLDER:"=%"
if not defined FOLDER exit /b 0
cd /d "%FOLDER%" 2>nul || (echo Folder not found: "%FOLDER%" & goto askagain)
rem "cd" prints the full path, so no character in its name needs escaping.
>"%FOLDERFILE%" cd && echo Saved. Change it with: setup.bat folder
cd /d "%HERE%"
exit /b 0
