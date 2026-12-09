param([switch]$Edit)

$routerNames = @{
    freellmapi = 'FreeLLMAPI'
    omniroute = 'OmniRoute'
}
$routerDefaults = @{
    freellmapi = @{ url = 'http://scutiserver1.local:29652'; opus = 'auto:smart'; sonnet = 'auto'
        haiku = 'auto:fast'; fable = 'auto:smart' }
    omniroute = @{ url = 'http://scutiserver1.local:29651'; opus = 'auto/smart'; sonnet = 'auto/coding'
        haiku = 'auto/fast'; fable = 'auto/smart' }
}
$routerTiers = 'opus', 'sonnet', 'haiku', 'fable'
$routerPath = Join-Path $env:USERPROFILE '.claude-bridge\routers.json'

function Read-Routers {
    $settings = @{}
    if (Test-Path -LiteralPath $routerPath) {
        $reader = New-Object IO.StreamReader([IO.File]::Open($routerPath, 'Open', 'Read', 'ReadWrite,Delete'))
        try { $saved = $reader.ReadToEnd() | ConvertFrom-Json }
        finally { $reader.Dispose() }
        foreach ($id in $routerDefaults.Keys) {
            if ($saved.$id) { $settings[$id] = $saved.$id }
        }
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

function Get-RouterToken([Security.SecureString]$key) {
    $address = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($key)
    try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($address) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($address) }
}

# A router builds its list from every provider, so the answer can take many seconds.
function Get-RouterCatalog([string]$url, [Security.SecureString]$key, [switch]$Available, [int]$Seconds = 30) {
    Add-Type -AssemblyName System.Net.Http
    $handler = New-Object Net.Http.HttpClientHandler
    $handler.AllowAutoRedirect = $false
    $handler.UseProxy = $false
    $client = New-Object Net.Http.HttpClient($handler)
    $client.Timeout = [TimeSpan]::FromSeconds($Seconds)
    $client.MaxResponseContentBufferSize = 8MB
    $response = $null
    try {
        $client.DefaultRequestHeaders.Authorization =
            New-Object Net.Http.Headers.AuthenticationHeaderValue('Bearer', (Get-RouterToken $key))
        $suffix = if ($Available) { '?available=true' } else { '' }
        # 503 means the router is still building its list (OmniRoute catalog_build_timeout): wait and retry.
        for ($try = 1; $try -le 4; $try++) {
            $response = $client.GetAsync("$url/v1/models$suffix").GetAwaiter().GetResult()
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

function Start-RouterClaude([string[]]$arguments, $variables, [Security.SecureString]$key) {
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
        $start.EnvironmentVariables[$name] = $variables[$name]
    }
    $start.EnvironmentVariables.Remove('ANTHROPIC_API_KEY')
    $start.EnvironmentVariables['ANTHROPIC_AUTH_TOKEN'] = Get-RouterToken $key
    try { $child = [Diagnostics.Process]::Start($start) }
    finally { $start.EnvironmentVariables.Remove('ANTHROPIC_AUTH_TOKEN') }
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
        $answer = "$(Read-Answer "$tier [Enter = $current, ? = filter catalog, or type an id]")".Trim()
        if (-not $answer) { return $current }
        if ($answer -ne '?') {
            if ($answer -match '^[^\s\x00-\x1f\x7f]+$') { return $answer }
            Write-Host 'Model ids cannot contain spaces or control characters.'
            continue
        }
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
        $choice = Read-Answer 'Router (1 = FreeLLMAPI, 2 = OmniRoute, Enter = back)'
        $id = switch ($choice) { '1' { 'freellmapi' } '2' { 'omniroute' } default { return } }
        $saved = (Read-Routers)[$id]
        $defaults = $routerDefaults[$id]
        $name = $routerNames[$id]
        $url = if ($saved.url) { $saved.url } else { $defaults.url }
        $entered = Read-Answer "$name server URL (Enter = $url)"
        if ($entered) { $url = $entered }
        $url = ConvertTo-RouterUrl $url
        if ($url.StartsWith('http://')) { Write-Host 'This URL sends the API key over plain HTTP on the LAN.' }
        # The saved key goes only to the URL it was saved with: a mistyped host never receives it.
        $keep = $saved.key -and $saved.url -ceq $url
        $question = if ($keep) { 'Router API key (Enter = keep saved key)' }
            elseif ($saved.key) { 'Router API key (the URL changed: enter the key again)' }
            else { 'Router API key' }
        $key = Read-Answer $question -Secret
        if (-not $key.Length) {
            if (-not $keep) {
                Write-Host 'No key for this URL. Nothing changed. Run setup.bat routers to try again.'
                return
            }
            $key = ConvertTo-SecureString $saved.key
        }
        Write-Host 'Reading the model list (up to 30 seconds)...'
        $catalog = Get-RouterCatalog $url $key -Available:($id -eq 'freellmapi')
        if ($catalog.error) { Write-Host "${name}: $($catalog.error). Settings were kept."; exit 1 }
        $settings = @{ url = $url; key = (ConvertFrom-SecureString $key) }
        foreach ($tier in $routerTiers) {
            $current = if ($saved.$tier) { $saved.$tier } else { $defaults[$tier] }
            $settings[$tier] = Read-RouterModel $tier $current $catalog.models
        }
        $window = if ($saved.window) { [int]$saved.window } else { 128000 }
        $maximum = Get-RouterMaxContext $catalog.models @($settings.opus, $settings.sonnet, $settings.haiku, $settings.fable)
        $window = [Math]::Min($window, $maximum)
        while ($true) {
            $answer = Read-Answer "Context window in tokens (Enter = $window)"
            if (-not $answer) { break }
            $size = 0
            if ([int]::TryParse($answer, [ref]$size) -and $size -gt 0) {
                if ($size -gt $maximum) { Write-Host "Note: the router's list says $maximum at most. Using $size as you typed." }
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
        Write-Host "Router setup failed ($($_.Exception.GetBaseException().GetType().Name)). Check the URL and Windows profile access."
        exit 1
    }
}
