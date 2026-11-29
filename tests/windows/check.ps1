# Checks run.bat, setup.bat and the bridge process on Windows. Run it after "uv sync":
#   powershell -NoProfile -ExecutionPolicy Bypass -File tests\windows\check.ps1
# Uses no plan quota and opens no Windows Terminal tabs. Needs ports 29901 through 29903.
param([ValidateSet('questions', 'bridge', 'routers')][string[]]$Checks = @('questions', 'bridge', 'routers'))
$failed = 0
foreach ($name in $Checks) {
    "== $name"
    if ($name -eq 'routers') {
        Push-Location (Split-Path (Split-Path $PSScriptRoot))
        try { & .\.venv\Scripts\python.exe -u -m tools.router_check } finally { Pop-Location }
    }
    else { & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "$name.ps1") }
    if ($LASTEXITCODE) { $failed++ }
}
if ($failed) { 'Checks failed.'; exit 1 }
'All checks passed.'
