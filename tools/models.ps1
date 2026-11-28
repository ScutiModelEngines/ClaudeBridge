# Which GPT model replaces each Claude tier.
# Without arguments: returns the current choices. With -Edit: asks for new ones and saves them to models.json.
# With -WindowFor <ids>: returns the smallest usable context window of those models, or nothing if one is unknown.
param([switch]$Edit, [string[]]$WindowFor)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$path = Join-Path $root 'models.json'
$pattern = '^gpt-[A-Za-z0-9._-]+$'  # the bridge accepts gpt- ids only

# The model list Codex cached for this account: the bridge login's, else the normal Codex one.
function Get-CodexModels {
    $authDir = if ($env:BRIDGE_AUTH_DIR) { $env:BRIDGE_AUTH_DIR } else { Join-Path $env:USERPROFILE '.claude-codex-bridge' }
    foreach ($cache in (Join-Path $authDir 'models_cache.json'), (Join-Path $env:USERPROFILE '.codex\models_cache.json')) {
        if (-not (Test-Path $cache)) { continue }
        try { $list = (Get-Content -Raw -Encoding UTF8 $cache | ConvertFrom-Json).models } catch { continue }
        if ($list) { return $list }
    }
}

if ($WindowFor) {
    $cached = @(Get-CodexModels)
    $sizes = @()
    foreach ($id in $WindowFor) {
        $entry = $cached | Where-Object { $_.slug -ceq $id } | Select-Object -First 1
        if (-not $entry.context_window) { return }
        $percent = if ($entry.effective_context_window_percent) { $entry.effective_context_window_percent } else { 100 }
        # Not "$sizes = foreach": "return" would then still emit the sizes found so far.
        $sizes += [long][math]::Floor($entry.context_window * $percent / 100)
    }
    return ($sizes | Measure-Object -Minimum).Minimum
}

$defaults = [ordered]@{}
$shipped = Get-Content -Raw (Join-Path $root 'models.default.json') | ConvertFrom-Json
foreach ($property in $shipped.PSObject.Properties) { $defaults[$property.Name] = $property.Value }

$models = [ordered]@{}
foreach ($tier in $defaults.Keys) { $models[$tier] = $defaults[$tier] }
if (Test-Path $path) {
    try {
        $saved = Get-Content -Raw $path | ConvertFrom-Json
        foreach ($tier in $defaults.Keys) {
            $value = $saved.$tier
            if ($value -cmatch $pattern) { $models[$tier] = $value }
            elseif ($value) { Write-Warning "models.json: '$value' is not a gpt- id; using the default for $tier." }
        }
    }
    catch { Write-Warning 'models.json is not valid JSON; using the defaults.' }
}
if (-not $Edit) { return $models }

# Show the ids Codex last listed for this account, when a list is cached.
$ids = Get-CodexModels | Where-Object { $_.visibility -eq 'list' -and $_.slug -cmatch $pattern } |
    ForEach-Object { $_.slug }
if ($ids) {
    Write-Host "Models in your Codex list (not all may work through the bridge):"
    $ids | ForEach-Object { Write-Host "  $_" }
}
Write-Host ''
Write-Host "For each Claude tier: type a model id, press Enter to keep it, or type 'default'."
foreach ($tier in $defaults.Keys) {
    while ($true) {
        $answer = ([string](Read-Host "$tier [$($models[$tier])]")).Trim()
        if (-not $answer) { break }
        if ($answer -eq 'default') { $models[$tier] = $defaults[$tier]; break }
        if ($answer -cmatch $pattern) { $models[$tier] = $answer; break }
        Write-Host 'A model id starts with gpt- and has no spaces.'
    }
}
$models | ConvertTo-Json | Set-Content -Encoding ascii $path
Write-Host ''
Write-Host 'Saved. New sessions use:'
foreach ($tier in $models.Keys) { Write-Host "  $tier = $($models[$tier])" }
Write-Host 'Check a new id (uses a little quota): uv run python -m tools.probe <model>'
