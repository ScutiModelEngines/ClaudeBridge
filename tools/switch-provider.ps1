# For the provider-picker mod: the environment that moves a running session to Codex or a router, as one line of
# JSON: {"variables": {...}} or {"error": "..."}. Starts the bridge for Codex when it is not running.
# The output holds the router's key: it is meant for the mod's pipe only, never for a file or a log.
param([Parameter(Mandatory)][string]$Provider, [int]$Wait = 60, [string]$Tier)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot

function Write-Answer($answer) { $answer | ConvertTo-Json -Compress }

try {
    . (Join-Path $PSScriptRoot 'provider-env.ps1')
    . (Join-Path $PSScriptRoot 'freemodels.ps1')
    if ($Provider -eq 'codex') {
        $port = if ($env:BRIDGE_PORT) { $env:BRIDGE_PORT } else { '29654' }
        $url = "http://127.0.0.1:$port"
        if (-not (Wait-Bridge $url $Wait)) {
            Write-Answer @{ error = 'Codex: the bridge did not start. Its tab or window shows the error.' }
            exit 0
        }
        $models = & (Join-Path $PSScriptRoot 'models.ps1')
        $variables = Get-ProviderVariables $url $models
        $window = Get-ProviderWindow $models 'sonnet'
    }
    elseif ($Provider -eq 'freemodels') {
        $port = if ($env:BRIDGE_PORT) { $env:BRIDGE_PORT } else { '29654' }
        $url = "http://127.0.0.1:$port"
        if (-not (Wait-Bridge $url $Wait -Hidden)) {
            Write-Answer @{ error = 'FreeRouter: the bridge did not start. See the bridge log.' }
            exit 0
        }
        try { $state = Get-FreeModelsChoices $url }
        catch { Write-Answer @{ error = "FreeRouter: $($_.Exception.Message)" }; exit 0 }
        $tierId = if ($Tier) { ConvertTo-FreeModelsTierId $Tier $state } else { 'freemodels-standard' }
        if (-not $tierId) {
            Write-Answer @{ error = "FreeRouter: '$Tier' is not one of its models." }
            exit 0
        }
        if (-not (Test-FreeModelsTierAvailable $state $tierId)) {
            Write-Answer @{ error = (Get-FreeModelsUnavailableMessage $state $tierId) }
            exit 0
        }
        $models = Get-FreeModelsModels
        $variables = Get-ProviderVariables "$url/freemodels" $models 'FreeModels' 'bridge'
        $window = Get-ProviderWindow $models 'sonnet' 'FreeModels'
    }
    else {
        . (Join-Path $PSScriptRoot 'routers.ps1')
        if (@($routerNames.Keys) -cnotcontains $Provider) { Write-Answer @{ error = 'Unknown provider.' }; exit 0 }
        $name = $routerNames[$Provider]
        try {
            $models = (Read-Routers)[$Provider]
            if (-not $models.key -or -not $models.url) { throw 'Missing configuration' }
            $url = ConvertTo-ProviderUrl $Provider $models.url
            $key = ConvertTo-SecureString $models.key
        }
        catch { Write-Answer @{ error = "${name}: not set up. Run setup.bat routers." }; exit 0 }
        $models = Get-ProviderModels $Provider $models
        $catalog = Get-ProviderCatalog $Provider $url $key
        if ($catalog.error) { Write-Answer @{ error = "${name}: $($catalog.error)." }; exit 0 }
        $auth = $routerDefaults[$Provider].auth
        if ($auth -ceq 'bridge') {
            $port = if ($env:BRIDGE_PORT) { $env:BRIDGE_PORT } else { '29654' }
            if (-not (Wait-Bridge "http://127.0.0.1:$port" $Wait)) {
                Write-Answer @{ error = "${name}: the bridge did not start. Its tab or window shows the error." }
                exit 0
            }
            $url = "http://127.0.0.1:$port/$Provider"  # the bridge holds the key: Claude Code keeps "local"
        }
        $variables = Get-ProviderVariables $url $models $name $auth
        if ($auth -ceq 'token') { $variables['ANTHROPIC_AUTH_TOKEN'] = Get-RouterToken $key }
        if ($auth -ceq 'api_key') {
            $variables['ANTHROPIC_API_KEY'] = Get-RouterToken $key
            $window = $models.window
        }
        else { $window = Get-ProviderWindow $models 'sonnet' $name $catalog.models }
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
