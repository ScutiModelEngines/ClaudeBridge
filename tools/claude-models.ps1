$root = Split-Path $PSScriptRoot
$pattern = '^claude-[A-Za-z0-9._\[\]-]+$'
$models = [ordered]@{}
foreach ($name in 'claude-models.default.json', 'claude-models.json') {
    $path = Join-Path $root $name
    if (-not (Test-Path $path)) { continue }
    try { $file = Get-Content -Raw -Encoding UTF8 $path | ConvertFrom-Json } catch { continue }
    foreach ($tier in 'opus', 'sonnet', 'haiku', 'fable') {
        $value = $file.$tier
        if ($value -cmatch $pattern -and ($name -ne 'claude-models.json' -or $models.Contains($tier))) { $models[$tier] = $value }
    }
}
return $models
