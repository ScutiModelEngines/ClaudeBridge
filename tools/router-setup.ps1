# "setup.bat routers": asks for the address, key, tier models and context window of one provider and saves them.
. (Join-Path $PSScriptRoot 'routers.ps1')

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

$ErrorActionPreference = 'Stop'
try {
    # FreeRouter is reached through the bridge, so it is no choice of the scripts that use $routerNames.
    $routerNames['freemodels'] = 'FreeRouter'
    $routerDefaults['freemodels'] = @{ url = 'http://scutiserver1.local:29659'; auth = 'token' }
    $ids = @('freemodels') + @($apiProviders.Keys) + @('omniroute', 'freellmapi')
    $list = for ($i = 0; $i -lt $ids.Count; $i++) {
        "$($i + 1) = $($routerNames[$ids[$i]])"
    }
    $choice = Read-Answer "Connection ($($list -join ', '), Enter = back)"
    $number = 0
    if (-not ([int]::TryParse($choice, [ref]$number) -and $number -ge 1 -and $number -le $ids.Count)) { return }
    $id = $ids[$number - 1]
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
    # FreeRouter chooses models itself. Anthropic has no window to choose; its tier models are set in the web UI (providers.json has the defaults).
    if ($defaults.auth -ceq 'api_key' -or $id -ceq 'freemodels') {
        Save-Router $id $settings
        Write-Host "$name settings saved."
        return
    }
    if (-not $defaults.api) {
        Write-Host 'Tier models and context window apply to direct sessions, not to FreeRouter.'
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
