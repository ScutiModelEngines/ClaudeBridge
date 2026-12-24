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
