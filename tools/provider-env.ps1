# The environment of a Codex or router session, for claude-bridge.ps1 (at the start) and switch-provider.ps1 (the
# provider mod, in a running session). A router call needs tools\routers.ps1 dot-sourced first.

# $router is the router's name, or nothing for Codex. A router's key takes the place of "local".
function Get-ProviderVariables([string]$url, $models, [string]$router) {
    [ordered]@{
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
