# The environment of a Codex or router session, for claude-bridge.ps1 (at the start) and switch-provider.ps1 (the
# provider mod, in a running session). A router call needs tools\routers.ps1 dot-sourced first.

# $router is the router's name, or nothing for Codex. A router's key takes the place of "local". $auth is where a
# provider's key goes (see providers.ps1): with "api_key" Claude Code talks to Anthropic as it does on its own,
# on the tier models saved for it.
function Get-ProviderVariables([string]$url, $models, [string]$router, [string]$auth) {
    $variables = [ordered]@{
        ANTHROPIC_BASE_URL                     = $url
        ANTHROPIC_AUTH_TOKEN                   = 'local'
        ANTHROPIC_DEFAULT_OPUS_MODEL           = $models.opus
        ANTHROPIC_DEFAULT_SONNET_MODEL         = $models.sonnet
        ANTHROPIC_DEFAULT_HAIKU_MODEL          = $models.haiku
        ANTHROPIC_DEFAULT_FABLE_MODEL          = $models.fable
        CLAUDE_CODE_ATTRIBUTION_HEADER         = '0'
        CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS = '1'
        # The bridge cannot run auto mode's checks on the server. Claude Code makes its own check requests instead
        # (it did so already); "0" says so up front, without the notice that holds the first checked action.
        CLAUDE_CODE_AUTO_MODE_SERVER           = '0'
        # A "[1m]" model makes Claude Code assume a million tokens and compact far too late for a GPT window.
        CLAUDE_CODE_DISABLE_1M_CONTEXT         = '1'
        CLAUDE_CODE_BRIDGE_ROUTER              = $(if ($router) { $router })
    }
    if ($router -ceq 'FreeModels') { $variables['ANTHROPIC_API_KEY'] = $null }
    if ($auth -ceq 'api_key') {
        foreach ($name in @($variables.Keys)) {
            if ($name -notin 'ANTHROPIC_BASE_URL', 'CLAUDE_CODE_BRIDGE_ROUTER', 'ANTHROPIC_DEFAULT_OPUS_MODEL',
                'ANTHROPIC_DEFAULT_SONNET_MODEL', 'ANTHROPIC_DEFAULT_HAIKU_MODEL', 'ANTHROPIC_DEFAULT_FABLE_MODEL') {
                $variables[$name] = $null
            }
        }
    }
    $variables
}

# Claude Code takes one context size per run. Use the smallest of the tiers and the start model: the prompt band
# can put any tier, haiku included, on the conversation. $catalog is the router's model list, nothing for Codex.
function Get-ProviderWindow($models, [string]$start, [string]$router, $catalog) {
    $start = $start -replace '\[[^\]]*\]$', ''  # "opus[1m]" names the same model
    if ($start -in 'opus', 'sonnet', 'haiku', 'fable') { $start = $models.$start }
    $ids = @($models.opus, $models.sonnet, $models.haiku, $models.fable, $start) | Where-Object { $_ }
    if (-not $router) { return & (Join-Path $PSScriptRoot 'models.ps1') -WindowFor $ids }
    # The window the user saved wins: a router's list can report a small number for a combo whose real window is larger.
    if ($models.window) { [int]$models.window } else { 128000 }
}

function Test-Bridge([string]$url) {
    try { $null = Invoke-WebRequest "$url/health" -UseBasicParsing -TimeoutSec 2; $true }
    catch { $false }
}

# Whether the bridge at $url has a Codex login. A bridge too old to say is taken as logged in.
function Test-BridgeLogin([string]$url) {
    try { (Invoke-RestMethod "$url/health" -TimeoutSec 2).login -ne $false }
    catch { $false }
}

# In a tab of the "claude-bridge" window as cli.bat does it, else a minimized window. With -Hidden, no visible window
# (FreeRouter starts the bridge this way).
function Start-Bridge([switch]$Hidden) {
    # The bridge needs none of this session's variables, a router's key least of all.
    foreach ($name in 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL', 'ANTHROPIC_API_KEY') {
        [Environment]::SetEnvironmentVariable($name, $null, 'Process')
    }
    $setup = Join-Path (Split-Path $PSScriptRoot) 'setup.bat'
    if ($Hidden) {
        # setup.bat skips its pauses without a console to press a key in.
        $previous = $env:BRIDGE_HIDDEN
        $env:BRIDGE_HIDDEN = '1'
        try { Start-Process cmd -ArgumentList "/c call ""$setup"" start" -WindowStyle Hidden }
        finally {
            if ($null -eq $previous) { Remove-Item Env:BRIDGE_HIDDEN -ErrorAction SilentlyContinue }
            else { $env:BRIDGE_HIDDEN = $previous }
        }
        return
    }
    if (Get-Command wt -ErrorAction SilentlyContinue) {
        # "focus-tab -p": a new tab takes the focus, which belongs to the tab before it.
        Start-Process wt -ArgumentList "-w claude-bridge new-tab --title Bridge cmd /c call ""$setup"" start ; focus-tab -p"
    }
    else { Start-Process cmd -ArgumentList "/c call ""$setup"" start" -WindowStyle Minimized }
}

# Starts the bridge when it is not running and waits for it. Whether it answers.
function Wait-Bridge([string]$url, [int]$Seconds = 60, [switch]$Hidden) {
    if (Test-Bridge $url) { return $true }
    Start-Bridge -Hidden:$Hidden
    $until = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $until) {
        if (Test-Bridge $url) { return $true }
        Start-Sleep -Seconds 1
    }
    $false
}
