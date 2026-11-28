# Checks run.bat, setup.bat and the bridge process on Windows. Run it after "uv sync":
#   powershell -NoProfile -ExecutionPolicy Bypass -File tests\windows\check.ps1
# Uses no plan quota and opens no Windows Terminal tabs. Needs ports 29901 and 29902 free and leaves a running
# bridge alone: every check works on a copy of the scripts in a temporary folder.
$failed = 0
foreach ($name in 'questions', 'bridge') {
    "== $name"
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "$name.ps1")
    if ($LASTEXITCODE) { $failed++ }
}
if ($failed) { 'Checks failed.'; exit 1 }
'All checks passed.'
