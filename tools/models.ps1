# Which GPT model replaces each Claude tier.
# Without arguments: returns the current choices. With -Edit: asks for new ones and saves them to models.json.
param([switch]$Edit)
$ErrorActionPreference = 'Stop'
$path = Join-Path (Split-Path $PSScriptRoot) 'models.json'
$defaults = [ordered]@{ opus = 'gpt-6.2-sol'; sonnet = 'gpt-6.1-sol'; haiku = 'gpt-5.6-terra'; fable = 'gpt-6.2-sol' }
$pattern = '^gpt-[A-Za-z0-9._-]+$'  # the bridge accepts gpt- ids only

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
$authDir = if ($env:BRIDGE_AUTH_DIR) { $env:BRIDGE_AUTH_DIR } else { Join-Path $env:USERPROFILE '.claude-codex-bridge' }
foreach ($cache in (Join-Path $authDir 'models_cache.json'), (Join-Path $env:USERPROFILE '.codex\models_cache.json')) {
    if (-not (Test-Path $cache)) { continue }
    try {
        $ids = (Get-Content -Raw -Encoding UTF8 $cache | ConvertFrom-Json).models |
            Where-Object { $_.visibility -eq 'list' -and $_.slug -cmatch $pattern } | ForEach-Object { $_.slug }
    }
    catch { continue }
    if ($ids) {
        Write-Host "Models in your Codex list (not all may work through the bridge):"
        $ids | ForEach-Object { Write-Host "  $_" }
        break
    }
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
