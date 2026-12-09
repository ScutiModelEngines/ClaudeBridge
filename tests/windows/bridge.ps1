# One bridge only, and the restart of a bridge that runs older code. Starts the real bridge from the copy, in a
# minimized window. Nothing is sent to the backend. The first run installs the copy's packages with uv.
. (Join-Path $PSScriptRoot 'common.ps1')
$env:UV_CACHE_DIR = 'D:/User/.uv-cache'
$env:UV_LINK_MODE = 'copy'
function Get-Health {
    try { (Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "http://127.0.0.1:$port/health").Content } catch { 'down' }
}
function Get-Owner {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1 -ExpandProperty OwningProcess
}
function Wait-Health([string]$pattern) {
    for ($i = 0; $i -lt 120; $i++) { if ((Get-Health) -match $pattern) { return $true }; Start-Sleep -Milliseconds 500 }
    $false
}
function Start-Hidden([string]$wrapper) { Start-Process cmd -ArgumentList '/c', "`"$wrapper`"" -WindowStyle Hidden -PassThru }
function Stop-Bridge { & powershell -NoProfile -File "$tool\tools\stop-bridge.ps1" $port | Out-Null; $LASTEXITCODE }

$started = @()
$holder = $null
$web = $null
try {
    Set-Content -Encoding ascii "$tool\.defaultfolder" $base
    Invoke-Bat 'cli.bat' @('', '2', '')
    Check 'Claude starts a session without a bridge' ((Test-Path $session) -and -not (Test-Port) -and $out -notmatch 'Starting the bridge')
    Invoke-Bat 'cli.bat' @('') '--plain'
    Check '--plain as an argument starts no bridge' ((Test-Path $session) -and -not (Test-Port) -and $out -notmatch 'Starting the bridge')
    $first = Start-Hidden (New-Wrapper 'first' "call `"$tool\setup.bat`" start < nul > `"$base\first.out`" 2> `"$base\first.err`"")
    $started += $first
    $up = Wait-Health '"stale":false'
    Check 'setup start serves the current code' $up ([string](Get-Content -Raw "$base\first.err"))
    Check 'bridge log (stderr) stays visible' ([string](Get-Content -Raw "$base\first.err") -match 'Uvicorn running')

    $second = Start-Hidden (New-Wrapper 'second' "call `"$tool\setup.bat`" start < nul > `"$base\second.out`" 2> `"$base\second.err`"")
    $started += $second
    Check 'a second start ends at once' ($second.WaitForExit(15000))
    Check 'a second start says why' ([string](Get-Content -Raw "$base\second.out") -match 'already running or starting')
    Check 'a second start prints no error' (-not [string](Get-Content -Raw "$base\second.err"))

    Add-Content "$tool\src\version.py" '# changed by the check'
    Check 'changed source: stale' ((Get-Health) -match '"stale":true')
    $old = Get-Owner
    Invoke-Bat 'cli.bat' @('', '', '', '')
    Check 'Enter keeps the running bridge' ((Get-Owner) -eq $old)
    Check 'Enter: warning shown, session starts' (($out -match 'older code') -and (Test-Path $session))
    Invoke-Bat 'cli.bat' @('', '', '', 'x')
    Check 'another letter keeps it' ((Get-Owner) -eq $old)

    Invoke-Bat 'cli.bat' @('', '2', '')
    Check 'Claude ignores a stale bridge' (($out -notmatch 'older code') -and (Get-Owner) -eq $old)
    Invoke-Bat 'cli.bat' @('', '', '', 'R')
    Check 'R: a new bridge process' ((Get-Owner) -and (Get-Owner) -ne $old)
    Check 'R: the new bridge runs the current code' ((Get-Health) -match '"stale":false')
    Check 'R: session starts' (Test-Path $session)
    Check 'R: the old setup.bat ends without waiting for a key' ($first.WaitForExit(10000))
    Check 'R: marker removed' (-not (Test-Path "$tool\.bridge.restart"))

    Check 'stop script stops the bridge' (((Stop-Bridge) -eq 0) -and ((Get-Health) -eq 'down'))
    Check 'nothing listens: exit 1' ((Stop-Bridge) -eq 1)

    Start-Sleep -Seconds 1
    Remove-Item "$tool\.bridge.restart" -ErrorAction SilentlyContinue
    $web = Start-Process "$root\.venv\Scripts\python.exe" -WindowStyle Hidden -PassThru `
        -ArgumentList '-I', '-m', 'http.server', $port, '--bind', '127.0.0.1', '-d', "`"$stub`""
    for ($i = 0; $i -lt 20 -and -not (Get-Owner); $i++) { Start-Sleep -Milliseconds 300 }
    $other = Get-Owner
    Check 'another program is left alone' (((Stop-Bridge) -eq 1) -and ((Get-Owner) -eq $other))
    Check 'another program: no marker' (-not (Test-Path "$tool\.bridge.restart"))
    Stop-Process -Id $web.Id -Force

    # cli.bat while a bridge holds the lock but does not answer yet. A stub setup.bat shows whether one is started.
    Get-CimInstance Win32_Process -Filter "Name='cmd.exe'" | Where-Object { $_.CommandLine -like "*$tool\setup.bat*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 1
    Set-Content -Encoding ascii "$tool\setup.bat" "@echo off`r`necho started>>`"$base\started.log`""
    [IO.File]::WriteAllText("$base\enter.txt", "`r`n`r`n`r`n", $utf8)
    $env:BRIDGE_PORT = '29902'
    $holder = [IO.File]::Open("$tool\.bridge.lock", 'OpenOrCreate', 'Write', 'None')
    $waiting = Start-Hidden (New-Wrapper 'wait' "call `"$tool\cli.bat`" < `"$base\enter.txt`" > `"$base\wait.out`" 2>&1")
    $started += $waiting
    Start-Sleep -Seconds 8
    Check 'cli.bat waits for a starting bridge' ([string](Get-Content -Raw "$base\wait.out") -match 'already starting')
    Check 'cli.bat starts no second bridge' (-not (Test-Path "$base\started.log"))
    taskkill /t /f /pid $waiting.Id | Out-Null
    $holder.Close()
    $free = Start-Hidden (New-Wrapper 'free' "call `"$tool\cli.bat`" < `"$base\enter.txt`" > `"$base\free.out`" 2>&1")
    $started += $free
    Start-Sleep -Seconds 8
    Check 'cli.bat starts the bridge when the lock is free' (Test-Path "$base\started.log")
}
catch { $script:failed++; "FAIL: $_ $($_.ScriptStackTrace)" }
finally {
    if ($holder) { $holder.Dispose() }
    if ($web -and -not $web.HasExited) { Stop-Process -Id $web.Id -Force }
    foreach ($process in $started) { if (-not $process.HasExited) { taskkill /t /f /pid $process.Id 2>$null | Out-Null } }
    Close-Sandbox
}
exit [int]($script:failed -gt 0)
