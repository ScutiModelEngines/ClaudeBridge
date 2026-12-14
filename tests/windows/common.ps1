# Shared by the Windows checks: a copy of the scripts in a new temporary folder, a stub claude, no Windows Terminal.
# It changes the environment of its process, so check.ps1 runs each check in a process of its own.
$ErrorActionPreference = 'Stop'
$root = Split-Path (Split-Path $PSScriptRoot)
$port = '29901'
$utf8 = New-Object Text.UTF8Encoding($false)
$script:failed = 0
$script:out = ''

function Test-Port { [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) }
if (Test-Port) { throw "Port $port is taken. The checks need it." }

$base = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP "ccb-check-$([guid]::NewGuid().ToString('N').Substring(0, 8))")).FullName
$tool = Join-Path $base 'tool'
$stub = Join-Path $base 'stub'
$session = Join-Path $base 'session.log'
New-Item -ItemType Directory -Force $tool, $stub, "$base\config", "$base\auth", "$tool\tools", "$tool\src" | Out-Null
foreach ($file in 'cli.bat', 'setup.bat', 'claude-bridge.ps1', 'models.default.json', 'bridge-settings.json',
    'bridge-quiet-settings.json', 'quiet-settings.json', 'pyproject.toml', 'uv.lock') { Copy-Item (Join-Path $root $file) $tool }
Copy-Item "$root\tools\models.ps1", "$root\tools\stop-bridge.ps1", "$root\tools\pick-conversation.ps1",
    "$root\tools\conversation-provider.ps1", "$root\tools\routers.ps1", "$root\tools\provider-env.ps1",
    "$root\tools\switch-provider.ps1", "$root\tools\new-session.ps1", "$root\tools\tray.ps1" "$tool\tools"
Copy-Item "$root\src\*.py" "$tool\src"
# The stub records where it ran, its arguments without those the script adds on its own (mods, settings, the quiet
# view instruction), the bridge address with the number of those, and the view: settings file, task tools, whether the
# instruction arrived as one whole argument.
Set-Content -Encoding utf8 "$stub\claude.ps1" @'
$kept = $args | Where-Object { $_ -notlike '--plugin-dir=*' -and $_ -notlike '--settings=*' -and
    $_ -notlike '--append-system-prompt=*' -and $_ -ne '--effort=medium' }
$bridge = "base=$env:ANTHROPIC_BASE_URL added=$(@($args).Count - @($kept).Count)"
$settings = $args | Where-Object { $_ -like '--settings=*' } | ForEach-Object { Split-Path -Leaf $_ }
$told = [bool]($args | Where-Object { $_ -like '--append-system-prompt=Quiet view*in the final answer.' })
$view = "settings=$settings todo=$env:CLAUDE_CODE_ENABLE_TODO_TOOLS told=$told"
Set-Content -Encoding utf8 (Join-Path $PSScriptRoot '..\session.log') (Get-Location).Path, ($kept -join ' '), $bridge, $view
exit 0
'@

$env:CLAUDE_CONFIG_DIR = "$base\config"
$env:BRIDGE_AUTH_DIR = "$base\auth"
$env:BRIDGE_PORT = $port
$env:ANTHROPIC_BASE_URL = $null
$env:CLAUDE_CODE_ENABLE_TODO_TOOLS = $null
$uv = Split-Path (Get-Command uv).Source
$env:PATH = "$stub;$uv;" + (($env:PATH -split ';' | Where-Object { $_ -notmatch 'WindowsApps' }) -join ';')
if (Get-Command wt -ErrorAction SilentlyContinue) { throw 'Windows Terminal is still on PATH: the checks would open tabs.' }

function Check([string]$label, [bool]$ok, [string]$detail = $script:out) {
    if ($ok) { "{0,-58} ok" -f $label }
    else { $script:failed++; "{0,-58} FAIL`n{1}" -f $label, $detail }
}

# A batch file that calls another one with its input and output in files. A bridge window that the called script
# starts inherits these handles, so a pipe would stay open.
function New-Wrapper([string]$name, [string]$line) {
    $path = Join-Path $base "$name.cmd"
    [IO.File]::WriteAllText($path, "@chcp 65001 >nul`r`n@$line`r`n", $utf8)
    $path
}

# Runs "cli.bat" or "setup.bat" of the copy from a folder, with the lines a person would type.
function Invoke-Bat([string]$name, [string[]]$typed, [string]$arguments = '', [string]$from = $base) {
    Remove-Item $session -ErrorAction SilentlyContinue
    [IO.File]::WriteAllText("$base\input.txt", (($typed -join "`r`n") + "`r`n"), $utf8)
    $wrapper = New-Wrapper 'invoke' "call `"$tool\$name`" $arguments < `"$base\input.txt`" > `"$base\output.log`" 2>&1"
    Push-Location -LiteralPath $from
    try { cmd /c $wrapper } finally { Pop-Location }
    $script:out = [string](Get-Content -Raw -Encoding UTF8 "$base\output.log")
}

# One line of what the stub claude recorded.
function Get-SessionLine([int]$line) {
    if (Test-Path $session) { [string]@(Get-Content -Encoding UTF8 $session)[$line] } else { 'no session' }
}
function Get-SessionFolder { Get-SessionLine 0 }
function Get-SessionArgs { Get-SessionLine 1 }
function Get-SessionBridge { Get-SessionLine 2 }
function Get-SessionView { Get-SessionLine 3 }

# Ends what this run started, and removes its folder when every check passed.
function Close-Sandbox {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
    Get-CimInstance Win32_Process -Filter "Name='cmd.exe'" | Where-Object { $_.CommandLine -like "*$base\*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    if ($script:failed) { "Files of this run are kept in $base" }
    else {
        Start-Sleep -Seconds 1
        Remove-Item -LiteralPath $base -Recurse -Force -ErrorAction SilentlyContinue
    }
}
