# For "/bridge" of the provider mod: run.bat once more, in a new tab of the "claude-bridge" window, or without Windows
# Terminal in a window of its own. The new session asks its questions there and starts in the current folder, unless a
# default project folder is saved.
$ErrorActionPreference = 'Stop'
$run = Join-Path (Split-Path $PSScriptRoot) 'run.bat'
$folder = (Get-Location).ProviderPath

# The new session starts like one from a fresh run.bat: with none of the variables of this session and of its Claude
# Code, a router's key least of all. The person's own ones come back from Windows.
$kept = 'CLAUDE_CONFIG_DIR', 'CLAUDE_CODE_GIT_BASH_PATH'
foreach ($name in @([Environment]::GetEnvironmentVariables('Process').Keys)) {
    if ($name -match '^(ANTHROPIC|CLAUDE)' -and $name -notin $kept) {
        [Environment]::SetEnvironmentVariable($name, $null, 'Process')
    }
}
foreach ($scope in 'Machine', 'User') {
    $own = [Environment]::GetEnvironmentVariables($scope)
    foreach ($name in $own.Keys) {
        if ($name -match '^(ANTHROPIC|CLAUDE)' -and $name -notin $kept) {
            [Environment]::SetEnvironmentVariable($name, $own[$name], 'Process')
        }
    }
}

if (Get-Command wt -ErrorAction SilentlyContinue) {
    # As run.bat does: a final backslash would escape the closing quote, and ";" starts the next command of wt.
    if ($folder.EndsWith('\')) { $folder += '\' }
    $folder = $folder.Replace(';', '\;')
    Start-Process wt -ArgumentList ("-w claude-bridge new-tab --title ""Claude Code"" -d ""$folder"" " +
        "cmd /c call ""$run"" --in-tab")
}
else { Start-Process cmd -ArgumentList "/c call ""$run""" -WorkingDirectory $folder }
