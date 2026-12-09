# Stops the bridge that listens on the port, so cli.bat can start the current code. Exit code 1: nothing stopped.
# Only a process started as "python -m src.run" is stopped, never another program that took the port.
param([Parameter(Mandatory)][int]$Port)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$marker = Join-Path $root '.bridge.restart'
$lock = Join-Path $root '.bridge.lock'

$owner = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
    Select-Object -First 1 -ExpandProperty OwningProcess
if (-not $owner) { Write-Host "Nothing listens on port $Port."; exit 1 }
$process = Get-CimInstance Win32_Process -Filter "ProcessId=$owner"
if ($process.CommandLine -notmatch '\s-m\s+src\.run(\s|$)') {
    Write-Host "The program on port $Port is not this bridge."
    exit 1
}
# setup.bat finds the marker and closes the old bridge tab without a failure message.
Set-Content -Encoding ascii $marker 'restart'
Stop-Process -Id $owner -Force

# The old setup.bat holds the lock a moment longer. A new bridge cannot start before it is free.
for ($i = 0; $i -lt 50; $i++) {
    try { [IO.File]::Open($lock, 'OpenOrCreate', 'Write', 'None').Dispose(); exit 0 }
    catch [IO.IOException] { Start-Sleep -Milliseconds 200 }
}
Write-Host 'The old bridge did not let go of .bridge.lock.'
exit 1
