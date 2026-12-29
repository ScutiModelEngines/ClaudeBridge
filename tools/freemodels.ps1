# FreeRouter helpers for the Windows CLI: public model IDs and their availability, asked of the bridge.
# Dot-sourced by claude-bridge.ps1 and switch-provider.ps1. IDs and records keep FreeRouter's former name, FreeModels.
param([switch]$ListModels)

$FreeModelsTierIds = [ordered]@{
    haiku = 'light'; sonnet = 'standard'; opus = 'heavy'; fable = 'extreme'
}
$FreeModelsTierLabels = [ordered]@{
    'light' = 'Light'; 'standard' = 'Standard'
    'heavy' = 'Heavy'; 'extreme' = 'Extreme'; 'auto' = 'Auto'
}
$FreeModelsLegacyIds = @{
    'freemodels-light' = 'light'; 'freemodels-standard' = 'standard'
    'freemodels-heavy' = 'heavy'; 'freemodels-extreme' = 'extreme'; 'freemodels-auto' = 'auto'
}

function Get-FreeModelsModels {
    # The context window saved in Connections; without one Get-ProviderWindow has the default.
    $folder = if ($env:BRIDGE_AUTH_DIR) { $env:BRIDGE_AUTH_DIR } else { Join-Path $env:USERPROFILE '.claude-bridge' }
    $window = try { (Get-Content -Raw -Encoding UTF8 (Join-Path $folder 'routers.json') -ErrorAction Stop | ConvertFrom-Json).freemodels.window } catch { $null }
    [pscustomobject]@{
        window = $window
        opus = 'heavy'; sonnet = 'standard'
        haiku = 'light'; fable = 'extreme'
    }
}

# A Claude tier alias ("sonnet") or public tier ID ("standard", old "freemodels-standard") -> public tier ID; nothing otherwise.
function ConvertTo-FreeModelsTierId([string]$Value, $State) {
    if (-not $Value) { return }
    $name = $Value.Trim().ToLowerInvariant() -replace '\[[^\]]*\]$', ''
    if ($FreeModelsTierIds.Contains($name)) { return $FreeModelsTierIds[$name] }
    if ($FreeModelsLegacyIds.ContainsKey($name)) { return $FreeModelsLegacyIds[$name] }
    if ($FreeModelsTierLabels.Contains($name) -or @($State.models.id) -ccontains $name) { return $name }
}

function Select-FreeModelsModel($State) {
    $rows = @($State.models)
    if (-not $State.models) { $rows = @($State.tiers) }
    Write-Host 'FreeRouter tiers'
    for ($i = 0; $i -lt $rows.Count; $i++) {
        if ($i -eq 4) { Write-Host 'Named models' }
        $row = $rows[$i]
        if ($row.available) { Write-Host ('  {0}. {1}' -f ($i + 1), $row.label) }
        else { Write-Host ('     {0} (Unavailable)' -f $row.label) }
    }
    if (-not ($rows | Where-Object available)) { return }
    while ($true) {
        $answer = Read-Host 'Select an available number, or press Enter to cancel'
        if (-not $answer) { return }
        $number = 0
        if ([int]::TryParse($answer, [ref]$number) -and $number -gt 0 -and $number -le $rows.Count -and $rows[$number - 1].available) {
            return [string]$rows[$number - 1].id
        }
        Write-Host 'Choose a number shown beside an available model.'
    }
}

function Get-FreeModelsTierLabel([string]$TierId) {
    if ($FreeModelsTierLabels.Contains($TierId)) { return $FreeModelsTierLabels[$TierId] }
    return $TierId
}

# The tiers and named models with their availability. Throws the bridge's own message, for example "not set up".
function Get-FreeModelsChoices([string]$BaseUrl, [int]$Seconds = 30) {
    try {
        Invoke-RestMethod -Uri "$BaseUrl/web/api/freemodels/choices" -Method Get -TimeoutSec $Seconds -UseBasicParsing
    }
    catch {
        $message = $_.Exception.Message
        try {
            $reply = [string]$_.ErrorDetails.Message | ConvertFrom-Json
            if ($reply.error.message) { $message = [string]$reply.error.message }
        }
        catch { Write-Verbose 'The answer holds no message of the bridge.' }
        throw $message
    }
}

function Test-FreeModelsTierAvailable($State, [string]$TierId) {
    $tier = @($State.models, $State.tiers) | ForEach-Object { $_ } | Where-Object { $_.id -ceq $TierId } | Select-Object -First 1
    [bool]($tier -and $tier.available)
}

function Get-FreeModelsUnavailableMessage($State, [string]$TierId) {
    $label = Get-FreeModelsTierLabel $TierId
    $available = @($State.tiers | Where-Object { $_.available } |
        ForEach-Object { "$($_.label) ($($_.id))" })
    $reason = if ($available.Count) { "Available tiers: $($available -join ', ')." }
        else { 'No tier has a free route right now. Open FreeRouter to see why.' }
    "FreeRouter: the $label tier ($TierId) is unavailable. $reason"
}

if ($ListModels) {
    $port = if ($env:BRIDGE_PORT) { $env:BRIDGE_PORT } else { '29654' }
    $state = Get-FreeModelsChoices "http://127.0.0.1:$port" -Seconds 50
    ConvertTo-Json -InputObject @($state.models) -Compress
}
