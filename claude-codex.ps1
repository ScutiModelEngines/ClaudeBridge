# Runs Claude Code against the local bridge. Changes the environment for this run only.
# The bridge must be running; run.bat starts it and then calls this script. Check a new model id with tools/probe.py.
$ErrorActionPreference = 'Stop'
$port = if ($env:BRIDGE_PORT) { $env:BRIDGE_PORT } else { '29654' }
$models = & (Join-Path $PSScriptRoot 'tools\models.ps1')  # change them with: setup.bat models
$variables = [ordered]@{
    ANTHROPIC_BASE_URL                     = "http://127.0.0.1:$port"
    ANTHROPIC_AUTH_TOKEN                   = 'local'
    ANTHROPIC_DEFAULT_OPUS_MODEL           = $models.opus
    ANTHROPIC_DEFAULT_SONNET_MODEL         = $models.sonnet
    ANTHROPIC_DEFAULT_HAIKU_MODEL          = $models.haiku
    ANTHROPIC_DEFAULT_FABLE_MODEL          = $models.fable
    CLAUDE_CODE_ATTRIBUTION_HEADER         = '0'
    CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS = '1'
}
$claudeArgs = @($args)
if (-not ($claudeArgs | Where-Object { $_ -eq '--model' -or $_ -like '--model=*' })) {
    $claudeArgs = @('--model', 'sonnet') + $claudeArgs
}
# Claude Code takes one context size per run. Use the smallest of the conversation tiers and the start model.
$start = ''
for ($i = 0; $i -lt $claudeArgs.Count; $i++) {
    if ($claudeArgs[$i] -eq '--model') { $start = [string]$claudeArgs[$i + 1] }
    elseif ($claudeArgs[$i] -like '--model=*') { $start = $claudeArgs[$i].Substring(8) }
}
if ($models.Contains($start)) { $start = $models[$start] }
$ids = @($models.opus, $models.sonnet, $models.fable, $start) | Where-Object { $_ }
$window = & (Join-Path $PSScriptRoot 'tools\models.ps1') -WindowFor $ids
if ($window -and -not $env:CLAUDE_CODE_MAX_CONTEXT_TOKENS) {
    $variables['CLAUDE_CODE_MAX_CONTEXT_TOKENS'] = "$window"
}
$old = @{}
$code = 1
try {
    foreach ($name in $variables.Keys) {
        $old[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $variables[$name], 'Process')
    }
    & claude @claudeArgs
    $code = $LASTEXITCODE
}
finally {
    foreach ($name in $old.Keys) { [Environment]::SetEnvironmentVariable($name, $old[$name], 'Process') }
}
exit $code
