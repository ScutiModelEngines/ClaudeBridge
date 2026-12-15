# The web UI's update and restart: waits until the bridge that started it has ended, runs update.ps1, then starts the
# bridge again in the background. The result goes to .update.log, which the page reads once it is back.
# -Port: the bridge's port. -NoUpdate: restart only.
param([Parameter(Mandatory)][int]$Port, [switch]$NoUpdate)
$ErrorActionPreference = 'Continue'
$root = Split-Path $PSScriptRoot
$lock = Join-Path $root '.bridge.lock'
$log = Join-Path $root '.update.log'

# The old bridge ends first: it closes its sessions, then exits.
for ($i = 0; $i -lt 120; $i++) {
    if (-not (Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)) { break }
    Start-Sleep -Milliseconds 500
}
# Its setup.bat still holds the lock a moment: a file it is reading must not be replaced under it.
for ($i = 0; $i -lt 50; $i++) {
    try { [IO.File]::Open($lock, 'OpenOrCreate', 'Write', 'None').Dispose(); break }
    catch [IO.IOException] { Start-Sleep -Milliseconds 200 }
}

if (-not $NoUpdate) {
    $output = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'update.ps1') 2>&1 | Out-String
    Set-Content -Encoding utf8 -LiteralPath $log -Value $output.Trim()
}

# Back up, whether the update worked or not: the page needs a bridge to come back to.
$env:BRIDGE_HIDDEN = '1'
Start-Process -WindowStyle Hidden cmd -ArgumentList "/c call `"$(Join-Path $root 'setup.bat')`" start"
