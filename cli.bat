@echo off
rem Terminal sessions: asks for a project folder and provider, then starts Claude Code there. web.bat is the web UI, update.bat updates.
rem Arguments go to claude. With Windows Terminal, everything shares one window named "claude-bridge": a tab for the
rem bridge, started when it is needed and not running yet, and a tab per session. Without arguments that tab also asks
rem for the folder, the models and whether to start a new conversation or resume one. Without
rem Windows Terminal, Claude Code runs in this window and the bridge in its own minimized one.
setlocal
rem Read the script folder before any "cd".
set "HERE=%~dp0"
set "PORT=29654"
if defined BRIDGE_PORT set "PORT=%BRIDGE_PORT%"

rem "--in-tab" marks the copy of this script that runs inside its tab.
set "TAB="
set "CHAT="
set "TIER="
set "HIDDENBRIDGE="
set "PROVIDER="
if "%~1"=="--in-tab" (set "TAB=1" & goto main)
rem With arguments, ask here: they would not survive a second pass through wt and cmd.
if not "%~1"=="" goto main
where wt >nul 2>&1 || goto main
call :wtfolder
wt -w claude-bridge new-tab --title "Claude Code" -d "%DIR%" cmd /c call "%HERE%cli.bat" --in-tab && exit /b 0
echo Windows Terminal did not start. Using this window.

:main
rem UTF-8, so a saved folder keeps characters outside the console code page.
chcp 65001 >nul <nul
set "FOLDERFILE=%HERE%.defaultfolder"
rem Not set up yet: setup.bat asks once. A new cmd keeps the current folder of this one.
if not exist "%FOLDERFILE%" cmd /c call "%HERE%setup.bat" folder
set "DEFAULT=%CD%"
set "SAVED="
if exist "%FOLDERFILE%" set /p "SAVED=" <"%FOLDERFILE%"
if not defined SAVED goto ask
if exist "%SAVED%\" (set "DEFAULT=%SAVED%") else echo Default folder not found: "%SAVED%". Change it with: setup.bat folder

:ask
set "FOLDER="
set /p "FOLDER=Project folder (Enter = %DEFAULT%, B = browse): "
if not defined FOLDER goto usedefault
rem A dragged or copied path comes with quotes.
set "FOLDER=%FOLDER:"=%"
if /i "%FOLDER%"=="b" goto browse
:usedefault
if not defined FOLDER set "FOLDER=%DEFAULT%"
cd /d "%FOLDER%" 2>nul || (echo Folder not found: "%FOLDER%" & goto ask)
rem With arguments, the caller has already said what claude does.
if defined TAB goto askmodels
if not "%~1"=="" goto bridge

:askmodels
set "CHOICE="
set /p "CHOICE=Models (F = FreeRouter, Enter or 1 = Codex, 2 = Claude, 5 = MiniMax API, 6 = DeepSeek API, 7 = OpenAI API, 8 = Anthropic API, 9 = OpenRouter API): "
if not defined CHOICE goto askchat
set "CHOICE=%CHOICE:"=%"
if /i "%CHOICE%"=="f" (set "PROVIDER=--freemodels" & set "HIDDENBRIDGE=1" & goto askchat)
if "%CHOICE%"=="1" goto askchat
if "%CHOICE%"=="2" (set "PROVIDER=--plain" & goto askchat)
rem Do not reuse the old router shortcuts (3 and 4) for paid providers.
rem shortcut: one line per API provider of providers.json, add one with each new entry.
if "%CHOICE%"=="5" (set "PROVIDER=--minimax" & goto askchat)
if "%CHOICE%"=="6" (set "PROVIDER=--deepseek" & goto askchat)
if "%CHOICE%"=="7" (set "PROVIDER=--openai" & goto askchat)
if "%CHOICE%"=="8" (set "PROVIDER=--anthropic" & goto askchat)
if "%CHOICE%"=="9" (set "PROVIDER=--openrouter" & goto askchat)
echo Type F, 1, 2, 5 to 9, or press Enter.
goto askmodels

:askchat
rem Claude Code's own list, on the Claude choice, cannot delete.
set "ALSO=, also delete"
if "%PROVIDER%"=="--plain" set "ALSO="
set "CHOICE="
set /p "CHOICE=Conversation (Enter = new, C = continue the last one, R = pick from a list%ALSO%): "
if not defined CHOICE (
    if "%PROVIDER%"=="--freemodels" goto freetier
    goto bridge
)
set "CHOICE=%CHOICE:"=%"
if /i "%CHOICE%"=="c" (set "CHAT=--continue" & goto bridge)
if /i "%CHOICE%"=="r" (set "CHAT=--resume" & goto bridge)
echo Type C or R, or press Enter.
goto askchat

:freetier
set "TIER=--pick-freemodels"
goto bridge

:bridge
rem Only Codex, the OpenAI API and FreeRouter need the bridge.
if "%PROVIDER%"=="--openai" goto needbridge
if "%PROVIDER%"=="--freemodels" (set "HIDDENBRIDGE=1" & goto needbridge)
if defined PROVIDER goto session
if "%~1"=="--plain" goto session
if "%~1"=="--minimax" goto session
if "%~1"=="--deepseek" goto session
if "%~1"=="--anthropic" goto session
if "%~1"=="--openrouter" goto session
if "%~1"=="--freemodels" (set "HIDDENBRIDGE=1" & goto needbridge)
:needbridge
call :healthy || goto startbridge
rem A bridge that runs older code, or one too old to say, keeps serving until its window is closed.
curl -s -m 2 "http://127.0.0.1:%PORT%/health" | findstr /r /c:"stale.:false" >nul && goto session
echo WARNING: the running bridge uses older code than this folder.
set "CHOICE="
set /p "CHOICE=R = restart it (cuts answers that run in other tabs), Enter = keep it: "
if not defined CHOICE goto session
set "CHOICE=%CHOICE:"=%"
if /i not "%CHOICE%"=="r" goto session
powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%tools\stop-bridge.ps1" %PORT% && goto startbridge
echo To update it, close the bridge tab or window and start cli.bat again.
echo Press a key to continue with the running bridge.
pause >nul
goto session

:browse
rem The Windows folder dialog of the web UI. Cancelling it asks again.
set "BRIDGE_PICK_START=%DEFAULT%"
set "FOLDER="
for /f "usebackq delims=" %%P in (`powershell -NoProfile -STA -ExecutionPolicy Bypass -File "%HERE%tools\pick-folder.ps1"`) do set "FOLDER=%%P"
if not defined FOLDER goto ask
goto usedefault

:startbridge
rem A bridge that is still starting holds .bridge.lock: wait for it, never start a second one.
2>nul (>>"%HERE%.bridge.lock" (call )) || (echo Waiting for the bridge that is already starting... & goto wait)
echo Starting the bridge on port %PORT%...
if defined HIDDENBRIDGE goto hiddenstart
where wt >nul 2>&1 || goto ownwindow
rem A new tab takes the focus: "focus-tab -p" gives it back to the tab before it, which is the waiting one.
wt -w claude-bridge new-tab --title "Bridge" cmd /c call "%HERE%setup.bat" start ; focus-tab -p && goto wait
:ownwindow
start "ClaudeBridge" /min cmd /c call "%HERE%setup.bat" start
goto wait
:hiddenstart
rem FreeRouter starts the bridge without a visible terminal window; setup.bat skips its pauses when hidden.
set "BRIDGE_HIDDEN=1"
powershell -NoProfile -Command Start-Process -WindowStyle Hidden cmd -ArgumentList '/c call \"%HERE%setup.bat\" start'
:wait
rem The first start also installs the packages, so wait up to about two minutes.
for /l %%i in (1,1,60) do (
    call :healthy && goto session
    ping -n 3 127.0.0.1 >nul
)
if defined HIDDENBRIDGE (echo The bridge did not start. See the bridge log.) else echo The bridge did not start. Its tab or window shows the error.
pause
exit /b 1

:session
for %%I in ("%CD%") do set "TITLE=%%~nxI"
if not defined TITLE set "TITLE=%CD:~0,2%"
if defined TAB goto thistab
where wt >nul 2>&1 || goto here
call :wtfolder
rem Windows Terminal reads ";" as the start of its next command, also inside quotes.
set "TITLE=%TITLE:;=\;%"
rem shortcut: a ";" in a claude argument splits it; call claude-bridge.ps1 directly for such an argument.
wt -w claude-bridge new-tab --title "%TITLE%" -d "%DIR%" powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%claude-bridge.ps1" %PROVIDER% %CHAT% %TIER% %* && exit /b 0
echo Windows Terminal did not start. Using this window.

:here
powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%claude-bridge.ps1" %PROVIDER% %CHAT% %TIER% %*
goto ended

:thistab
rem Delayed expansion keeps "&" and the like in a folder name away from the command parser.
setlocal enabledelayedexpansion
title !TITLE!
endlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%claude-bridge.ps1" %PROVIDER% %CHAT% %TIER%

:ended
set "CODE=%errorlevel%"
rem Keep the window or tab open when claude failed.
if not "%CODE%"=="0" pause
exit /b %CODE%

:wtfolder
rem The current folder as an argument for "wt -d".
set "DIR=%CD%"
rem A final backslash would escape the closing quote.
if "%DIR:~-1%"=="\" set "DIR=%DIR%\"
set "DIR=%DIR:;=\;%"
exit /b 0

:healthy
curl -s -f -m 2 "http://127.0.0.1:%PORT%/health" >nul 2>&1
exit /b %errorlevel%
