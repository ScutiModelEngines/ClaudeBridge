@echo off
rem The web UI. The browser opens at once on a loading page (web\loading.html); the bridge starts in the background
rem with no terminal, and the page moves to the web UI when the bridge answers. The page has buttons to update
rem ClaudeBridge and to stop the bridge. cli.bat is for terminal sessions.
setlocal
rem Read the script folder before any "cd".
set "HERE=%~dp0"
set "PORT=29654"
if defined BRIDGE_PORT set "PORT=%BRIDGE_PORT%"
rem "start [port]" comes from the stopped web page's Start button (claudebridge://): its tab is open already.
if /i "%~1"=="start" if not "%~2"=="" set "PORT=%~2" & set "BRIDGE_PORT=%~2"

rem Open the local page before the health check or PowerShell startup can delay the browser.
rem The port rides in the part after the "#".
set "PAGE=%HERE:\=/%web/loading.html"
if /i not "%~1"=="start" start "" "file:///%PAGE%#%PORT%"
call :healthy && exit /b 0

rem A bridge that is still starting holds .bridge.lock: never start a second one, only wait for it on the loading page.
2>nul (>>"%HERE%.bridge.lock" (call )) || exit /b 0
rem No terminal: a hidden bridge has nobody to press a key (setup.bat skips its pauses).
set "BRIDGE_HIDDEN=1"
powershell -NoProfile -Command Start-Process -WindowStyle Hidden cmd -ArgumentList '/c call \"%HERE%setup.bat\" start'
exit /b 0

:healthy
curl -s -f -m 2 "http://127.0.0.1:%PORT%/health" >nul 2>&1
exit /b %errorlevel%
