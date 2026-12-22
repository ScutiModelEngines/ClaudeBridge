# Runs Claude Code on Codex through the running bridge, or directly with --plain, --freellmapi,
# --omniroute, --freemodels or --<id> of an API provider in providers.json.
# Quiet view (setup.bat view) applies to all choices until a ".fullview" file exists next to this script.
# Every choice loads the mods in "mods"; one of them switches the provider of a running session.
$ErrorActionPreference = 'Stop'
$claudeArgs = @($args)
$plain = $claudeArgs.Count -gt 0 -and $claudeArgs[0] -ceq '--plain'
$freeModels = $claudeArgs.Count -gt 0 -and $claudeArgs[0] -ceq '--freemodels'
$router = $null
if ($claudeArgs.Count -gt 0 -and $claudeArgs[0] -clike '--*' -and -not $plain -and -not $freeModels) {
    . (Join-Path $PSScriptRoot 'tools\routers.ps1')
    $flag = $claudeArgs[0].Substring(2)
    if (@($routerNames.Keys) -ccontains $flag) { $router = $flag }
}
if ($plain -or $router -or $freeModels) { $claudeArgs = @($claudeArgs | Select-Object -Skip 1) }
# 'FreeModels' is the name in conversation records; people see 'FreeRouter'.
$provider = if ($plain) { 'Claude' } elseif ($freeModels) { 'FreeModels' } else { 'Codex' }
$port = if ($env:BRIDGE_PORT) { $env:BRIDGE_PORT } else { '29654' }
$url = "http://127.0.0.1:$port"
. (Join-Path $PSScriptRoot 'tools\provider-env.ps1')
. (Join-Path $PSScriptRoot 'tools\freemodels.ps1')
$auth = if ($router) { $routerDefaults[$router].auth } elseif ($freeModels) { 'bridge' }
if ($freeModels) {
    # Hidden start (no extra terminal window) and shared bridge state; no Codex login is needed.
    if (-not (Wait-Bridge $url 60 -Hidden)) { Write-Host 'FreeRouter: the bridge did not start. See the bridge log.'; exit 1 }
    try { $freeState = Get-FreeModelsChoices $url }
    catch { Write-Host "FreeRouter: $($_.Exception.Message)"; exit 1 }
    if ($claudeArgs -ccontains '--pick-freemodels') {
        $picked = Select-FreeModelsModel $freeState
        if (-not $picked) { exit 0 }
        $claudeArgs = @($claudeArgs | Where-Object { $_ -cne '--pick-freemodels' }) + @('--model', $picked)
    }
    $models = Get-FreeModelsModels
    $catalog = @{ models = @() }
    $url = "$url/freemodels"
}
elseif ($router) {
    $provider = $routerNames[$router]
    try {
        $models = (Read-Routers)[$router]
        if (-not $models.key -or -not $models.url) { throw 'Missing configuration' }
        $url = ConvertTo-ProviderUrl $router $models.url
        $key = ConvertTo-SecureString $models.key
    }
    catch { Write-Host "${provider}: not set up for this Windows user. Run setup.bat routers."; exit 1 }
    $models = Get-ProviderModels $router $models
    $catalog = Get-ProviderCatalog $router $url $key -Seconds 15
    # The bridge serves this provider with the key: Claude Code talks to the bridge.
    if ($auth -ceq 'bridge' -and -not $catalog.error) {
        $url = "http://127.0.0.1:$port"
        if (Wait-Bridge $url) { $url = "$url/$router" }
        else { $catalog = @{ error = 'the bridge did not start' } }
    }
    if ($catalog.error) {
        # A router that does not answer gives way to Codex, then to Claude: the order of the web UI.
        $reason = "${provider}: $($catalog.error)"
        $router = $null
        $auth = $null
        $url = "http://127.0.0.1:$port"
        if ((Wait-Bridge $url) -and (Test-BridgeLogin $url)) {
            $provider = 'Codex'
            Write-Host "$reason. Continuing on Codex."
        }
        else {
            $plain = $true
            $provider = 'Claude'
            Write-Host "$reason. Codex cannot be used either. Continuing on Claude."
        }
    }
}
if (-not $router -and -not $plain -and -not $freeModels) { $models = & (Join-Path $PSScriptRoot 'tools\models.ps1') }
. (Join-Path $PSScriptRoot 'tools\conversation-provider.ps1')
$originNames += 'FreeModels'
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
# A bare "--continue" or "--resume" (cli.bat: C and R) takes only conversations that started on the bridge, whatever provider.
if (-not $plain -and $claudeArgs.Count -eq 1 -and $claudeArgs[0] -cin '--continue', '-c', '--resume', '-r' -and
    $slug.Length -le 200) {
    $chosen = & (Join-Path $PSScriptRoot 'tools\pick-conversation.ps1') -Folder (Join-Path $config "projects\$slug") `
        -Latest:($claudeArgs[0] -cin '--continue', '-c')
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
# The last real answer when it is a FreeRouter one. Its public ID also identifies it without a record.
function Get-FreeModelsLastAnswer([string[]]$words) {
    $pattern = $null
    for ($i = 0; $i -lt $words.Count; $i++) {
        if ($words[$i] -cmatch '^(?:--resume|-r)(?:=(.*))?$') {
            $id = if ($Matches[1]) { $Matches[1] } else { $words[$i + 1] }
            if ($id -match '^[0-9a-f-]{36}$') { $pattern = "*\$id.jsonl" }
        }
        elseif ($words[$i] -cmatch '^(--continue|-c)$') { $pattern = "$slug\????????-*.jsonl" }
    }
    if (-not $pattern) { return }
    $file = Get-ChildItem (Join-Path $config "projects\$pattern") -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime | Select-Object -Last 1
    if (-not $file) { return }
    $answer = $null
    $reader = New-Object IO.StreamReader([IO.File]::Open($file.FullName, 'Open', 'Read', 'ReadWrite'), [Text.Encoding]::UTF8)
    try {
        while ($null -ne ($next = $reader.ReadLine())) {
            if ($next -notmatch '"type":"assistant"' -or $next -notmatch '"model":"([^\"]+)"' -or
                $Matches[1] -eq '<synthetic>') { continue }
            $model = $Matches[1]
            try { $answer = ConvertFrom-Json -InputObject $next }
            catch { $answer = @{ message = @{ model = $model } } }
        }
    }
    finally { $reader.Dispose() }
    if (-not $answer) {
        if ((Get-RecordedOrigin $file.FullName) -ceq 'FreeModels') { return @{ provider = 'FreeModels' } }
        return
    }
    if ($answer.uuid -match '^[0-9a-f-]{36}$') {
        $record = Get-AnswerRecord $file.FullName $answer.uuid
        if ($record.provider -ceq 'FreeModels') { return $record }
        if ($record) { return }
    }
    if ($answer.message.model -like 'freemodels-*') { return @{ provider = 'FreeModels'; model = [string]$answer.message.model } }
}
$answers = @(Get-AnswerModels $claudeArgs)
$freeLast = Get-FreeModelsLastAnswer $claudeArgs
if ($freeLast) {
    if (-not $freeModels) {
        Write-Host 'This conversation last used FreeRouter. Resume it with --freemodels, or choose F (FreeRouter) in cli.bat.'
        exit 1
    }
    $answers = @($answers) + $freeLast
}

# Say when the conversation goes over to the other models: it then counts against the other plan.
if ($answers.Count) {
    $before = $answers[-1].provider
    if ($before -ne $provider) {
        $shown = @($before, $provider) -creplace '^FreeModels$', 'FreeRouter'
        Write-Host "The last answer in this conversation came from $($shown[0]). It continues on $($shown[1])."
    }
}
# Whether the arguments already hold an option, as "--name value" or "--name=value".
function Test-Option([string]$name) { [bool]($claudeArgs | Where-Object { $_ -eq $name -or $_ -like "$name=*" }) }
if (($freeModels -or ($router -and $routerDefaults[$router].ask_guard)) -and -not ((Test-Option '--permission-mode') -or
    (Test-Option '--dangerously-skip-permissions') -or (Test-Option '--allow-dangerously-skip-permissions') -or
    (Test-Option '--permission-prompts') -or (Test-Option '--permission-prompt-tool'))) {
    $claudeArgs = @('--permission-mode', 'default') + $claudeArgs
}
$variables = [ordered]@{}  # Claude: Claude Code's own login and models, none of the bridge's variables
if (-not $plain) {
    if (-not (Test-Option '--model')) {
        # Claude Code resumes on its default model: give it the last model requested from this provider.
        # Without a known one the session starts on sonnet.
        $resumed = ($answers | Where-Object { $_.provider -eq $provider } | Select-Object -Last 1).model
        if ($freeLast -and -not $resumed) {
            Write-Host 'The saved FreeRouter tier could not be recovered. Specify a tier with --model.'
            exit 1
        }
        $claudeArgs = @('--model', $(if ($resumed) { $resumed } else { 'sonnet' })) + $claudeArgs
    }
    $start = ''
    for ($i = 0; $i -lt $claudeArgs.Count; $i++) {
        if ($claudeArgs[$i] -eq '--model') { $start = [string]$claudeArgs[$i + 1] }
        elseif ($claudeArgs[$i] -like '--model=*') { $start = $claudeArgs[$i].Substring(8) }
    }
    $routerName = if ($router) { $provider } elseif ($freeModels) { 'FreeModels' }
    if ($freeModels) {
        # Never switch tier silently: the requested tier must exist and be available in the shared state.
        $tier = ConvertTo-FreeModelsTierId $start $freeState
        if (-not $tier) {
            Write-Host "FreeRouter: unknown model '$start'. Use the FreeRouter picker in cli.bat."
            exit 1
        }
        if (-not (Test-FreeModelsTierAvailable $freeState $tier)) {
            Write-Host (Get-FreeModelsUnavailableMessage $freeState $tier)
            exit 1
        }
    }
    $variables = Get-ProviderVariables $url $models $routerName $auth
    $window = if ($auth -cne 'api_key') { Get-ProviderWindow $models $start $routerName $catalog.models }
    if ($window -and -not $env:CLAUDE_CODE_MAX_CONTEXT_TOKENS) {
        $variables['CLAUDE_CODE_MAX_CONTEXT_TOKENS'] = "$window"
    }
}
else {
    $variables['CLAUDE_CODE_BRIDGE_ROUTER'] = $null
    $claudeTiers = & (Join-Path $PSScriptRoot 'tools\claude-models.ps1')
    foreach ($tier in $claudeTiers.Keys) { $variables["ANTHROPIC_DEFAULT_$($tier.ToUpper())_MODEL"] = $claudeTiers[$tier] }
}
# What the provider-picker mod needs to move the running session to another provider.
$variables['CLAUDE_CODE_BRIDGE_PROVIDER'] = if ($plain) { 'claude' } elseif ($freeModels) { 'freemodels' } elseif ($router) { $router } else { 'codex' }
$variables['CLAUDE_CODE_BRIDGE_HOME'] = $PSScriptRoot
# Names these sessions for the person's hooks, which log it as the host.
$variables['AGENT_HOST'] = 'Bridge'
$variables['CLAUDE_CODE_BRIDGE_FIXED_WINDOW'] = if ($env:CLAUDE_CODE_MAX_CONTEXT_TOKENS) { '1' }
# Every session starts on medium effort; "--effort" of your own and "/effort" change it.
$variables['CLAUDE_CODE_BRIDGE_EFFORT'] = if (-not (Test-Option '--effort')) { 'medium' }
if ($variables['CLAUDE_CODE_BRIDGE_EFFORT']) { $claudeArgs = @('--effort=medium') + $claudeArgs }
# The mods need the plugin API of a recent Claude Code. 2.1.302 is the oldest version tested: warn, never block.
$seen = (& claude --version 2>$null) -join ' '
if ($seen -match '(\d+\.\d+\.\d+)' -and [version]$Matches[1] -lt [version]'2.1.302') {
    Write-Host "Claude Code $($Matches[1]) is older than 2.1.302, the oldest version tested. The prompt band and /bridge may be missing. Update with: claude update" -ForegroundColor Yellow
    Start-Sleep -Seconds 4
}
# The mods in "mods": a folder of mods loads each one. With "=", the option takes this one value and never an
# argument that follows.
$claudeArgs = @("--plugin-dir=$(Join-Path $PSScriptRoot 'mods')") + $claudeArgs
$quiet = -not (Test-Path (Join-Path $PSScriptRoot '.fullview'))
# Settings for these runs only. Bridge sessions show the reasoning summaries and add no commit credit; quiet view is
# Claude Code's focus view, which hides tool calls and needs its fullscreen renderer. A "--settings" of your own
# takes the place of the file.
$settings = if (-not $plain) { if ($quiet) { 'bridge-quiet-settings.json' } else { 'bridge-settings.json' } }
    elseif ($quiet) { 'quiet-settings.json' }
if ($settings -and -not (Test-Option '--settings')) {
    $claudeArgs = @("--settings=$(Join-Path $PSScriptRoot $settings)") + $claudeArgs
}
$append = @()
$projectDir = (Get-Location).ProviderPath
$variables['CLAUDE_CODE_BRIDGE_NATIVE'] = '1'
$variables['CLAUDE_CODE_BRIDGE_PROJECT'] = $projectDir
$variables['CLAUDE_CODE_BRIDGE_LOCAL_PORT'] = "$port"
try {
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    $launch = & $python (Join-Path $PSScriptRoot 'tools\session_control.py') launch $projectDir --provider $variables['CLAUDE_CODE_BRIDGE_PROVIDER']
    if ($LASTEXITCODE) { throw 'Shared session policy unavailable' }
    $policy = $launch | ConvertFrom-Json
    if (-not $policy.prompt) { throw 'Missing shared session policy' }
    $append += $policy.prompt
    foreach ($setting in $policy.environment_defaults.PSObject.Properties) {
        if (-not [Environment]::GetEnvironmentVariable($setting.Name, 'Process')) {
            $variables[$setting.Name] = [string]$setting.Value
        }
    }
    $variables['BRIDGE_PROJECT_HAS_GIT'] = if ($policy.project.git_root) { '1' } else { '0' }
}
catch {
    Write-Warning 'Shared ClaudeBridge session policy unavailable; run setup.bat to restore the virtual environment.'
}
# Claude Code offers its task tools to a few models only, unless asked.
$variables['CLAUDE_CODE_ENABLE_TODO_TOOLS'] = '1'
if ($quiet) {
    # No double quotes in this text: PowerShell would not pass them on.
    $append += ('Quiet view is on: the user does not see tool calls or the text ' +
        'between them, only the task list and your final answer. Put everything the user needs to know in the final answer.')
}
if ($append -and -not (Test-Option '--append-system-prompt')) {
    $claudeArgs = @("--append-system-prompt=$($append -join ' ')") + $claudeArgs
}
# MCP servers for this session's provider: empty when none apply, one or two items otherwise.
# Each array element becomes one claude argument, so paths with spaces survive.
# Run through uv as the project does, without changing the session's working folder.
$mcpProvider = if ($plain) { 'claude' } elseif ($freeModels) { 'freemodels' } elseif ($router) { $router } else { 'codex' }
$mcpArgs = @()
$before = $ErrorActionPreference
try {
    $ErrorActionPreference = 'Continue'  # uv writes progress to stderr
    $catalogOut = & uv --directory $PSScriptRoot run --no-dev python -m src.mcp_servers.catalog $mcpProvider 2>$null
    if ($LASTEXITCODE) { throw 'catalog failed' }
    # Windows PowerShell hands a JSON array on as one object: unroll it, or both options become one argument.
    $parsed = $catalogOut | ConvertFrom-Json
    $mcpArgs = @($parsed | ForEach-Object { $_ })
}
catch { Write-Warning 'The MCP servers could not be read; starting without them.' }
finally { $ErrorActionPreference = $before }
$claudeArgs = @($mcpArgs) + $claudeArgs
if ($auth -ceq 'api_key' -and -not ((Test-Option '-p') -or (Test-Option '--print'))) {
    Write-Host 'Claude Code may ask to approve the API key. If you decline, it uses your subscription login instead.'
}
if ($router) { exit (Start-RouterClaude $claudeArgs $variables $key $auth) }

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
