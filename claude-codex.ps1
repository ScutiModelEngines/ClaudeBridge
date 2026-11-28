# Runs Claude Code against the local bridge. Changes the environment for this run only.
# The bridge must be running; run.bat starts it and then calls this script. Check a new model id with tools/probe.py.
$ErrorActionPreference = 'Stop'
$port = if ($env:BRIDGE_PORT) { $env:BRIDGE_PORT } else { '29654' }
$variables = [ordered]@{
    ANTHROPIC_BASE_URL                     = "http://127.0.0.1:$port"
    ANTHROPIC_AUTH_TOKEN                   = 'local'
    ANTHROPIC_DEFAULT_OPUS_MODEL           = 'gpt-6.2-sol'
    ANTHROPIC_DEFAULT_SONNET_MODEL         = 'gpt-6.1-sol'
    ANTHROPIC_DEFAULT_HAIKU_MODEL          = 'gpt-5.6-terra'
    CLAUDE_CODE_ATTRIBUTION_HEADER         = '0'
    CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS = '1'
}
$claudeArgs = @($args)
if (-not ($claudeArgs | Where-Object { $_ -eq '--model' -or $_ -like '--model=*' })) {
    $claudeArgs = @('--model', 'sonnet') + $claudeArgs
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
