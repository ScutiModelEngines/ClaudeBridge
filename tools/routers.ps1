param([switch]$Edit)

$routerNames = [ordered]@{
    freellmapi = 'FreeLLMAPI'
    omniroute = 'OmniRoute'
}
$routerDefaults = @{
    freellmapi = @{ url = 'http://scutiserver1.local:29652'; window = 128000; opus = 'auto:smart'; sonnet = 'auto'
        haiku = 'auto:fast'; fable = 'auto:smart'; ask_guard = $true; auth = 'token' }
    omniroute = @{ url = 'http://scutiserver1.local:29651'; window = 128000; opus = 'auto/smart'; sonnet = 'auto/coding'
        haiku = 'auto/fast'; fable = 'auto/smart'; ask_guard = $true; auth = 'token' }
}
# The API-key providers of providers.json join the two routers.
. (Join-Path $PSScriptRoot 'providers.ps1')
$apiProviders = Get-ApiProviders
foreach ($id in $apiProviders.Keys) {
    $entry = $apiProviders[$id]
    $routerNames[$id] = $entry.name
    $routerDefaults[$id] = @{ api = $true; auth = $entry.auth; url = $entry.url; models_url = $entry.models_url
        ask_guard = [bool]$entry.ask_guard; window = $entry.window
        opus = $entry.opus; sonnet = $entry.sonnet; haiku = $entry.haiku; fable = $entry.fable }
}
$routerTiers = 'opus', 'sonnet', 'haiku', 'fable'
$routerPath = Join-Path $env:USERPROFILE '.claude-bridge\routers.json'

function Read-Routers {
    $settings = @{}
    if (Test-Path -LiteralPath $routerPath) {
        $reader = New-Object IO.StreamReader([IO.File]::Open($routerPath, 'Open', 'Read', 'ReadWrite,Delete'))
        try { $saved = $reader.ReadToEnd() | ConvertFrom-Json }
        finally { $reader.Dispose() }
        # Every entry is kept: the web UI may have saved a provider this script does not list.
        if ($saved) { foreach ($entry in $saved.PSObject.Properties) { $settings[$entry.Name] = $entry.Value } }
    }
    $settings
}

function ConvertTo-RouterUrl([string]$value) {
    $uri = $null
    if ([Uri]::TryCreate($value.Trim(), [UriKind]::Absolute, [ref]$uri) -and
        $uri.Scheme -in 'http', 'https' -and $uri.Host -and
        -not ($uri.UserInfo -or $uri.Query -or $uri.Fragment)) {
        return ($uri.AbsoluteUri.TrimEnd('/') -replace '/v1$', '')
    }
    throw 'Enter an HTTP or HTTPS server URL without credentials, a query, or a fragment.'
}

# An API provider's key leaves this computer only over HTTPS.
function ConvertTo-ProviderUrl([string]$id, [string]$value) {
    $url = ConvertTo-RouterUrl $value
    if ($routerDefaults[$id].api -and $url -notmatch '^(https://|http://(localhost|127\.0\.0\.1)([:/]|$))') {
        throw 'An API provider needs an HTTPS URL.'
    }
    $url
}

# The saved tier models and window; an API provider takes the table's where nothing is saved.
function Get-ProviderModels([string]$id, $saved) {
    $models = @{}
    foreach ($name in $routerTiers + 'window') {
        $models[$name] = if ($saved.$name) { $saved.$name } elseif ($routerDefaults[$id].api) { $routerDefaults[$id][$name] }
    }
    [pscustomobject]$models
}

# The model list to check a provider with: none for an API provider without "models_url".
function Get-ProviderCatalog([string]$id, [string]$url, [Security.SecureString]$key, [switch]$Available,
    [int]$Seconds = 30) {
    $spec = $routerDefaults[$id]
    if ($spec.api -and -not $spec.models_url) { return @{} }
    # OpenAI and Anthropic list at "<url>/v1/models": the saved address, so the key goes nowhere else.
    $listing = if ($spec.auth -ceq 'token') { $spec.models_url }
    Get-RouterCatalog $url $key -Available:$Available -Seconds $Seconds -ModelsUrl $listing `
        -ApiKey:($spec.auth -ceq 'api_key')
}

function Get-RouterToken([Security.SecureString]$key) {
    $address = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($key)
    try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($address) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($address) }
}

# A router builds its list from every provider, so the answer can take many seconds.
function Get-RouterCatalog([string]$url, [Security.SecureString]$key, [switch]$Available, [int]$Seconds = 30, [string]$ModelsUrl, [switch]$ApiKey) {
    Add-Type -AssemblyName System.Net.Http
    $handler = New-Object Net.Http.HttpClientHandler
    $handler.AllowAutoRedirect = $false
    $handler.UseProxy = $false
    $client = New-Object Net.Http.HttpClient($handler)
    $client.Timeout = [TimeSpan]::FromSeconds($Seconds)
    $client.MaxResponseContentBufferSize = 8MB
    $response = $null
    try {
        if ($ApiKey) {
            $client.DefaultRequestHeaders.Add('x-api-key', (Get-RouterToken $key))
            $client.DefaultRequestHeaders.Add('anthropic-version', '2023-06-01')
        }
        else {
            $client.DefaultRequestHeaders.Authorization =
                New-Object Net.Http.Headers.AuthenticationHeaderValue('Bearer', (Get-RouterToken $key))
        }
        $suffix = if ($Available) { '?available=true' } else { '' }
        # 503 means the router is still building its list (OmniRoute catalog_build_timeout): wait and retry.
        $list = if ($ModelsUrl) { $ModelsUrl } else { "$url/v1/models$suffix" }
        for ($try = 1; $try -le 4; $try++) {
            $response = $client.GetAsync($list).GetAwaiter().GetResult()
            if ([int]$response.StatusCode -ne 503 -or $try -eq 4) { break }
            $response.Dispose()
            Start-Sleep -Seconds 10
        }
        $status = [int]$response.StatusCode
        if ($status -in 401, 403) { return @{ error = 'key refused' } }
        if (-not $response.IsSuccessStatusCode) { return @{ error = "model catalog returned HTTP $status" } }
        try { $reply = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult() | ConvertFrom-Json }
        catch { return @{ error = 'invalid model catalog' } }
        if (-not $reply.PSObject.Properties['data']) { return @{ error = 'invalid model catalog' } }
        @{ models = @($reply.data | Where-Object { $_.id -is [string] -and $_.id -match '^[^\s\x00-\x1f\x7f]+$' }) }
    }
    catch {
        if ($_.Exception.GetBaseException() -is [OperationCanceledException]) {
            @{ error = "no answer within $Seconds seconds" }
        }
        else { @{ error = 'unreachable' } }
    }
    finally {
        if ($response) { $response.Dispose() }
        $client.Dispose()
    }
}

# $auth: where the key goes (see providers.ps1). A "bridge" provider gives Claude Code no key at all.
function Start-RouterClaude([string[]]$arguments, $variables, [Security.SecureString]$key, [string]$auth = 'token') {
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = (Get-Command claude.exe -CommandType Application -ErrorAction Stop).Source
    $start.WorkingDirectory = (Get-Location).ProviderPath
    $start.UseShellExecute = $false
    # PowerShell 5.1 has no ArgumentList API. Escape each argument for Windows argv parsing.
    $quoted = foreach ($argument in $arguments) {
        '"' + (($argument -replace '(\\*)"', '$1$1\"') -replace '(\\+)$', '$1$1') + '"'
    }
    $start.Arguments = $quoted -join ' '
    foreach ($name in $variables.Keys) {
        if ($null -eq $variables[$name]) { $start.EnvironmentVariables.Remove($name) }
        else { $start.EnvironmentVariables[$name] = $variables[$name] }
    }
    $start.EnvironmentVariables.Remove('ANTHROPIC_API_KEY')
    $secret = @{ token = 'ANTHROPIC_AUTH_TOKEN'; api_key = 'ANTHROPIC_API_KEY' }[$auth]
    if ($secret) { $start.EnvironmentVariables[$secret] = Get-RouterToken $key }
    try { $child = [Diagnostics.Process]::Start($start) }
    finally { if ($secret) { $start.EnvironmentVariables.Remove($secret) } }
    try {
        # Keep ownership of the interactive console until Claude Code exits.
        $child.WaitForExit()
        $child.ExitCode
    }
    finally { $child.Dispose() }
}

function Save-Router([string]$id, $settings) {
    $folder = Split-Path $routerPath
    [IO.Directory]::CreateDirectory($folder) | Out-Null
    $lockName = 'Local\ClaudeBridge-routers-' + [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $lock = New-Object Threading.Mutex($false, $lockName)
    $held = $false
    $temp = "$routerPath.$([guid]::NewGuid()).tmp"
    try {
        try { $held = $lock.WaitOne(4000) } catch [Threading.AbandonedMutexException] { $held = $true }
        if (-not $held) { throw 'Router settings are busy. Try setup again.' }
        $all = Read-Routers
        $all[$id] = $settings
        [IO.File]::WriteAllText($temp, ($all | ConvertTo-Json -Depth 4))
        if ([IO.File]::Exists($routerPath)) { [IO.File]::Replace($temp, $routerPath, [NullString]::Value) }
        else { [IO.File]::Move($temp, $routerPath) }
    }
    finally {
        [IO.File]::Delete($temp)
        if ($held) { $lock.ReleaseMutex() }
        $lock.Dispose()
    }
}

# A line break pasted with a URL or key, or an Enter pressed while a list loads, stays in the console's input and
# would answer the next question: clear it before asking.
function Read-Answer([string]$question, [switch]$Secret) {
    try { $Host.UI.RawUI.FlushInputBuffer() }
    catch { Write-Verbose 'No console input to clear.' }
    Read-Host $question -AsSecureString:$Secret
}

function Read-RouterModel([string]$tier, [string]$current, $catalog) {
    while ($true) {
        $hint = if ($catalog) { '? = filter catalog, or type an id' } else { 'or type an id' }
        $answer = "$(Read-Answer "$tier [Enter = $current, $hint]")".Trim()
        if (-not $answer) { return $current }
        if ($answer -ne '?') {
            if ($answer -match '^[^\s\x00-\x1f\x7f]+$') { return $answer }
            Write-Host 'Model ids cannot contain spaces or control characters.'
            continue
        }
        if (-not $catalog) { Write-Host 'No model list for this provider. Type an id.'; continue }
        $filter = [string](Read-Answer 'Model id contains (Enter = all)')
        $matches = @($catalog | Where-Object { $_.id.IndexOf($filter, [StringComparison]::OrdinalIgnoreCase) -ge 0 } |
            Sort-Object id -Unique)
        if (-not $matches.Count) { Write-Host 'No matching model ids.'; continue }
        $shown = [Math]::Min(30, $matches.Count)
        for ($i = 0; $i -lt $shown; $i++) { Write-Host ('{0,3}  {1}' -f ($i + 1), $matches[$i].id) }
        if ($matches.Count -gt $shown) { Write-Host "Showing $shown of $($matches.Count). Refine the filter with ?." }
        $number = 0
        if ([int]::TryParse((Read-Answer 'Number (Enter = back)'), [ref]$number) -and
            $number -ge 1 -and $number -le $shown) { return $matches[$number - 1].id }
    }
}

function Get-RouterMaxContext($catalog, [string[]]$ids) {
    $maximum = [int]::MaxValue
    foreach ($row in $catalog) {
        if ($row.id -cnotin $ids) { continue }
        foreach ($value in @($row.context_window, $row.context_length, $row.top_provider.context_length)) {
            $size = 0
            # Below 8,000 is not a real window (an OmniRoute combo reports 600): ignore it.
            if ([int]::TryParse([string]$value, [ref]$size) -and $size -ge 8000) {
                $maximum = [Math]::Min($maximum, $size)
            }
        }
    }
    $maximum
}

if ($Edit) {
    $ErrorActionPreference = 'Stop'
    try {
        $ids = @('freemodels') + @($apiProviders.Keys)
        $list = for ($i = 0; $i -lt $ids.Count; $i++) {
            $label = if ($ids[$i] -eq 'freemodels') { 'FreeModels sources' } else { $routerNames[$ids[$i]] }
            "$($i + 1) = $label"
        }
        $choice = Read-Answer "Connection ($($list -join ', '), Enter = back)"
        $number = 0
        if (-not ([int]::TryParse($choice, [ref]$number) -and $number -ge 1 -and $number -le $ids.Count)) { return }
        $id = $ids[$number - 1]
        if ($id -eq 'freemodels') {
            switch (Read-Answer 'FreeModels source (O = OmniRoute, F = FreeLLMAPI, C = OpenCode, K = FreeClaudeCode, L = OpenLLM, N = 9Router, Enter = back)') {
                'o' { $id = 'omniroute' }
                'f' { $id = 'freellmapi' }
                'c' {
                    # A FreeModels source only: its API has no Claude endpoint, so it is not a direct Claude provider.
                    $id = 'opencode'
                    $routerNames[$id] = 'OpenCode'
                    $routerDefaults[$id] = @{ url = 'http://scutiserver1.local:29655'; auth = 'token' }
                }
                'k' {
                    $id = 'freeclaudecode'
                    $routerNames[$id] = 'FreeClaudeCode'
                    $routerDefaults[$id] = @{ url = 'http://scutiserver1.local:29657'; auth = 'token' }
                }
                'n' {
                    $id = 'ninerouter'
                    $routerNames[$id] = '9Router'
                    $routerDefaults[$id] = @{ url = 'http://scutiserver1.local:29658'; auth = 'token' }
                }
                'l' {
                    # Hosted openllm.sh gateway: the key is the sk-llm-... key from its dashboard.
                    $id = 'openllm'
                    $routerNames[$id] = 'OpenLLM'
                    $routerDefaults[$id] = @{ url = 'https://www.openllm.sh'; auth = 'token' }
                }
                default { return }
            }
        }
        $saved = (Read-Routers)[$id]
        $defaults = $routerDefaults[$id]
        $name = $routerNames[$id]
        $url = if ($saved.url) { $saved.url } else { $defaults.url }
        $entered = Read-Answer "$name server URL (Enter = $url)"
        if ($entered) { $url = $entered }
        $url = ConvertTo-ProviderUrl $id $url
        if ($url.StartsWith('http://')) { Write-Host 'This URL sends the API key over plain HTTP on the LAN.' }
        # The saved key goes only to the URL it was saved with: a mistyped host never receives it.
        $keep = $saved.key -and $saved.url -ceq $url
        $question = if ($keep) { 'API key (Enter = keep saved key)' }
            elseif ($saved.key) { 'API key (the URL changed: enter the key again)' }
            else { 'API key' }
        $key = Read-Answer $question -Secret
        if (-not $key.Length) {
            if (-not $keep) {
                Write-Host 'No key for this URL. Nothing changed. Run setup.bat routers to try again.'
                return
            }
            $key = ConvertTo-SecureString $saved.key
        }
        if (-not $defaults.api -or $defaults.models_url) { Write-Host 'Reading the model list (up to 30 seconds)...' }
        $catalog = Get-ProviderCatalog $id $url $key -Available:($id -eq 'freellmapi')
        if ($catalog.error) { Write-Host "${name}: $($catalog.error). Settings were kept."; exit 1 }
        $settings = @{ url = $url; key = (ConvertFrom-SecureString $key) }
        # Anthropic has no window to choose; its tier models are set in the web UI (providers.json has the defaults).
        if ($defaults.auth -ceq 'api_key' -or $id -cin 'opencode', 'freeclaudecode', 'openllm', 'ninerouter') {
            Save-Router $id $settings
            Write-Host "$name settings saved."
            return
        }
        if (-not $defaults.api) {
            Write-Host 'Tier models and context window apply only to legacy direct sessions, not FreeModels.'
        }
        # The bridge sends GPT ids only.
        $listed = @($catalog.models | Where-Object { $defaults.auth -cne 'bridge' -or $_.id -clike 'gpt-*' })
        foreach ($tier in $routerTiers) {
            $current = if ($saved.$tier) { $saved.$tier } else { $defaults[$tier] }
            while ($true) {
                $settings[$tier] = Read-RouterModel $tier $current $listed
                if ($defaults.auth -cne 'bridge' -or $settings[$tier] -cmatch '^gpt-[A-Za-z0-9._-]+$') { break }
                Write-Host "$name takes model ids that start with gpt-."
            }
        }
        $window = if ($saved.window) { [int]$saved.window } elseif ($defaults.window) { [int]$defaults.window } else { 128000 }
        $maximum = Get-RouterMaxContext $catalog.models @($settings.opus, $settings.sonnet, $settings.haiku, $settings.fable)
        $window = [Math]::Min($window, $maximum)
        while ($true) {
            $answer = Read-Answer "Context window in tokens (Enter = $window)"
            if (-not $answer) { break }
            $size = 0
            if ([int]::TryParse($answer, [ref]$size) -and $size -gt 0) {
                if ($size -gt $maximum) { Write-Host "Note: the model list says $maximum at most. Using $size as you typed." }
                $window = $size
                break
            }
            Write-Host 'Enter a whole number above 0.'
        }
        $settings.window = $window
        Save-Router $id $settings
        Write-Host "$name settings saved."
    }
    catch {
        Write-Host "Provider setup failed ($($_.Exception.GetBaseException().GetType().Name)). Check the URL and Windows profile access."
        exit 1
    }
}
