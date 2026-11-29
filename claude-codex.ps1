# Runs Claude Code on Codex through the running bridge, or directly with --plain, --freellmapi or --omniroute.
# Quiet view (setup.bat view) applies to all choices until a ".fullview" file exists next to this script.
$ErrorActionPreference = 'Stop'
$claudeArgs = @($args)
$plain = $claudeArgs.Count -gt 0 -and $claudeArgs[0] -ceq '--plain'
$router = if ($claudeArgs.Count -gt 0 -and $claudeArgs[0] -cin '--freellmapi', '--omniroute') {
    $claudeArgs[0].Substring(2)
}
if ($plain -or $router) { $claudeArgs = @($claudeArgs | Select-Object -Skip 1) }
$provider = if ($plain) { 'Claude' } else { 'Codex' }
$port = if ($env:BRIDGE_PORT) { $env:BRIDGE_PORT } else { '29654' }
$url = "http://127.0.0.1:$port"
if ($router) {
    . (Join-Path $PSScriptRoot 'tools\routers.ps1')
    $provider = $routerNames[$router]
    try {
        $models = (Read-Routers)[$router]
        if (-not $models.key -or -not $models.url) { throw 'Missing configuration' }
        $url = ConvertTo-RouterUrl $models.url
        $key = ConvertTo-SecureString $models.key
    }
    catch { Write-Host "${provider}: not set up for this Windows user. Run setup.bat routers."; exit 1 }
    $catalog = Get-RouterCatalog $url $key
    if ($catalog.error) { Write-Host "${provider}: $($catalog.error). Check setup.bat routers."; exit 1 }
}
elseif (-not $plain) { $models = & (Join-Path $PSScriptRoot 'tools\models.ps1') }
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
    CLAUDE_CODE_BRIDGE_ROUTER              = $(if ($router) { $provider })
}
. (Join-Path $PSScriptRoot 'tools\conversation-provider.ps1')
$config = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $env:USERPROFILE '.claude' }
# The folder under "projects" where Claude Code keeps the conversations of the current folder.
$slug = (Get-Location).ProviderPath -replace '[^A-Za-z0-9]', '-'

# "--continue" alone in a folder without a conversation would only end with an error: start a new one.
# shortcut: Claude Code shortens a folder name over 200 characters, so a longer path is left to claude.
if ($claudeArgs.Count -eq 1 -and $claudeArgs[0] -cin '--continue', '-c' -and $slug.Length -le 200 -and
    -not (Get-ChildItem (Join-Path $config "projects\$slug\????????-*.jsonl") -ErrorAction SilentlyContinue)) {
    Write-Host 'No conversation in this folder yet. Starting a new one.'
    $claudeArgs = @()
}
# A bare "--continue" or "--resume" (run.bat: C and R) filters by starting provider on Codex and the routers.
if (-not $plain -and $claudeArgs.Count -eq 1 -and $claudeArgs[0] -cin '--continue', '-c', '--resume', '-r' -and
    $slug.Length -le 200) {
    $chosen = & (Join-Path $PSScriptRoot 'tools\pick-conversation.ps1') -Folder (Join-Path $config "projects\$slug") `
        -Latest:($claudeArgs[0] -cin '--continue', '-c') -Provider $provider
    $claudeArgs = @()
    if ($chosen) { $claudeArgs = @('--resume', $chosen) }
}

# The providers and models that answered in the selected conversation, oldest first.
# shortcut: a choice in Claude Code's own list (a "--resume" with a search word) is made after claude has started.
function Get-AnswerModels([string[]]$words) {
    $pattern = $null
    for ($i = 0; $i -lt $words.Count; $i++) {
        if ($words[$i] -cmatch '^(?:--resume|-r)(?:=(.*))?$') {
            $id = if ($Matches[1]) { $Matches[1] } else { $words[$i + 1] }
            if ($id -match '^[0-9a-f-]{36}$') { $pattern = "*\$id.jsonl" }
        }
        elseif ($words[$i] -cmatch '^(--continue|-c)$') {
            $pattern = "$slug\????????-*.jsonl"
        }
    }
    if (-not $pattern) { return }
    $file = Get-ChildItem (Join-Path $config "projects\$pattern") -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime | Select-Object -Last 1
    if (-not $file) { return }
    Get-ConversationAnswers $file
}
$answers = @(Get-AnswerModels $claudeArgs)

# Say when the conversation goes over to the other models: it then counts against the other plan.
if ($answers.Count) {
    $before = $answers[-1].provider
    if ($before -ne $provider) {
        Write-Host "The last answer in this conversation came from $before. It continues on $provider."
    }
}
# Whether the arguments already hold an option, as "--name value" or "--name=value".
function Test-Option([string]$name) { [bool]($claudeArgs | Where-Object { $_ -eq $name -or $_ -like "$name=*" }) }
if ($router -and -not ((Test-Option '--permission-mode') -or (Test-Option '--dangerously-skip-permissions') -or
    (Test-Option '--allow-dangerously-skip-permissions') -or (Test-Option '--permission-prompts') -or
    (Test-Option '--permission-prompt-tool'))) {
    $claudeArgs = @('--permission-mode', 'default') + $claudeArgs
}
if ($plain) { $variables = [ordered]@{} }  # no bridge: none of its variables, models or mods
else {
    if (-not (Test-Option '--model')) {
        # Claude Code resumes on its default model: give it the last model requested from this provider.
        # Without a known one the session starts on sonnet.
        $resumed = ($answers | Where-Object { $_.provider -eq $provider } | Select-Object -Last 1).model
        $claudeArgs = @('--model', $(if ($resumed) { $resumed } else { 'sonnet' })) + $claudeArgs
    }
    # Claude Code takes one context size per run. Use the smallest of the tiers and the start model: the tier-picker
    # mod can put any tier, haiku included, on the conversation.
    $start = ''
    for ($i = 0; $i -lt $claudeArgs.Count; $i++) {
        if ($claudeArgs[$i] -eq '--model') { $start = [string]$claudeArgs[$i + 1] }
        elseif ($claudeArgs[$i] -like '--model=*') { $start = $claudeArgs[$i].Substring(8) }
    }
    $start = $start -replace '\[[^\]]*\]$', ''  # "opus[1m]" names the same model
    $window = if ($router) {
        if ($start -in $routerTiers) { $start = $models.$start }
        $ids = @($models.opus, $models.sonnet, $models.haiku, $models.fable, $start)
        $configured = if ($models.window) { [int]$models.window } else { 128000 }
        [Math]::Min($configured, (Get-RouterMaxContext $catalog.models $ids))
    } else {
        if ($models.Contains($start)) { $start = $models[$start] }
        $ids = @($models.opus, $models.sonnet, $models.haiku, $models.fable, $start) | Where-Object { $_ }
        & (Join-Path $PSScriptRoot 'tools\models.ps1') -WindowFor $ids
    }
    if ($window -and -not $env:CLAUDE_CODE_MAX_CONTEXT_TOKENS) {
        $variables['CLAUDE_CODE_MAX_CONTEXT_TOKENS'] = "$window"
    }
    # The mods in "mods" load for Codex and router sessions. With "=", the option takes
    # this one value and never an argument that follows.
    $claudeArgs = @("--plugin-dir=$(Join-Path $PSScriptRoot 'mods')") + $claudeArgs
}
$quiet = -not (Test-Path (Join-Path $PSScriptRoot '.fullview'))
# Settings for these runs only. Bridge sessions show the reasoning summaries and add no commit credit; quiet view is
# Claude Code's focus view, which hides tool calls and needs its fullscreen renderer. A "--settings" of your own
# takes the place of the file.
$settings = if (-not $plain) { if ($quiet) { 'bridge-quiet-settings.json' } else { 'bridge-settings.json' } }
    elseif ($quiet) { 'quiet-settings.json' }
if ($settings -and -not (Test-Option '--settings')) {
    $claudeArgs = @("--settings=$(Join-Path $PSScriptRoot $settings)") + $claudeArgs
}
if ($quiet) {
    # The task list shows the progress. Claude Code offers its task tools to a few models only, unless asked.
    $variables['CLAUDE_CODE_ENABLE_TODO_TOOLS'] = '1'
    if (-not (Test-Option '--append-system-prompt')) {
        # No double quotes in this text: PowerShell would not pass them on.
        $claudeArgs = @(('--append-system-prompt=Quiet view is on: the user does not see tool calls or the text ' +
            'between them, only the task list and your final answer. For every request that needs more than one tool ' +
            'call, create the tasks first, mark each one in progress when you start it and completed as soon as it ' +
            'is done. Put everything the user needs to know in the final answer.')) + $claudeArgs
    }
}
if ($router) { exit (Start-RouterClaude $claudeArgs $variables $key) }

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
