# For the provider-picker mod: the environment that moves a running session to Codex or a router, as one line of
# JSON: {"variables": {...}} or {"error": "..."}. Starts the bridge for Codex when it is not running.
# The output holds the router's key: it is meant for the mod's pipe only, never for a file or a log.
param([Parameter(Mandatory)][ValidateSet('codex', 'freellmapi', 'omniroute')][string]$Provider, [int]$Wait = 60)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot

function Write-Answer($answer) { $answer | ConvertTo-Json -Compress }

function Test-Bridge([string]$url) {
    try { $null = Invoke-WebRequest "$url/health" -UseBasicParsing -TimeoutSec 2; $true }
    catch { $false }
}

# In a tab of the "claude-bridge" window as run.bat does it, else a minimized window.
function Start-Bridge {
    # The bridge needs none of this session's variables, a router's key least of all.
    foreach ($name in 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL', 'ANTHROPIC_API_KEY') {
        [Environment]::SetEnvironmentVariable($name, $null, 'Process')
    }
    $setup = Join-Path $root 'setup.bat'
    if (Get-Command wt -ErrorAction SilentlyContinue) {
        # "focus-tab -p": a new tab takes the focus, which belongs to the tab before it.
        Start-Process wt -ArgumentList "-w claude-bridge new-tab --title Bridge cmd /c call ""$setup"" start ; focus-tab -p"
    }
    else { Start-Process cmd -ArgumentList "/c call ""$setup"" start" -WindowStyle Minimized }
}

try {
    . (Join-Path $PSScriptRoot 'provider-env.ps1')
    if ($Provider -eq 'codex') {
        $port = if ($env:BRIDGE_PORT) { $env:BRIDGE_PORT } else { '29654' }
        $url = "http://127.0.0.1:$port"
        if (-not (Test-Bridge $url)) {
            Start-Bridge
            $until = (Get-Date).AddSeconds($Wait)
            while (-not (Test-Bridge $url)) {
                if ((Get-Date) -gt $until) {
                    Write-Answer @{ error = 'Codex: the bridge did not start. Its tab or window shows the error.' }
                    exit 0
                }
                Start-Sleep -Seconds 1
            }
        }
        $models = & (Join-Path $PSScriptRoot 'models.ps1')
        $variables = Get-ProviderVariables $url $models
        $window = Get-ProviderWindow $models 'sonnet'
    }
    else {
        . (Join-Path $PSScriptRoot 'routers.ps1')
        $name = $routerNames[$Provider]
        try {
            $models = (Read-Routers)[$Provider]
            if (-not $models.key -or -not $models.url) { throw 'Missing configuration' }
            $url = ConvertTo-RouterUrl $models.url
            $key = ConvertTo-SecureString $models.key
        }
        catch { Write-Answer @{ error = "${name}: not set up. Run setup.bat routers." }; exit 0 }
        $catalog = Get-RouterCatalog $url $key
        if ($catalog.error) { Write-Answer @{ error = "${name}: $($catalog.error)." }; exit 0 }
        $variables = Get-ProviderVariables $url $models $name
        $variables['ANTHROPIC_AUTH_TOKEN'] = Get-RouterToken $key
        $window = Get-ProviderWindow $models 'sonnet' $name $catalog.models
    }
    $variables['CLAUDE_CODE_MAX_CONTEXT_TOKENS'] = if ($window) { "$window" }
    # An "if" without a result is no $null to ConvertTo-Json, which would write it as "{}".
    foreach ($name in @($variables.Keys)) { if (-not $variables[$name]) { $variables[$name] = $null } }
    Write-Answer @{ variables = $variables }
}
catch {
    # The type only: a message could quote a setting.
    Write-Answer @{ error = "Switching failed ($($_.Exception.GetBaseException().GetType().Name))." }
}
