# FreeModels helpers for the Windows CLI: public tier IDs, shared bridge state and the Learning menu
# (CSV import, custom benchmark, optional route evidence). Dot-sourced by claude-bridge.ps1 and
# switch-provider.ps1; run from setup.bat as: powershell -File tools\freemodels.ps1 -Learn
param([switch]$Learn, [switch]$ListModels)

$FreeModelsTierIds = [ordered]@{
    haiku = 'freemodels-light'; sonnet = 'freemodels-standard'; opus = 'freemodels-heavy'; fable = 'freemodels-extreme'
}
$FreeModelsTierLabels = [ordered]@{
    'freemodels-light' = 'Light'; 'freemodels-standard' = 'Standard'
    'freemodels-heavy' = 'Heavy'; 'freemodels-extreme' = 'Extreme'
}
$FreeModelsRouterNames = [ordered]@{ omniroute = 'OmniRoute'; freellmapi = 'FreeLLMAPI'; opencode = 'OpenCode'; freeclaudecode = 'FreeClaudeCode'; openllm = 'OpenLLM'; ninerouter = '9Router' }

function Get-FreeModelsModels {
    [pscustomobject]@{
        opus = 'freemodels-heavy'; sonnet = 'freemodels-standard'
        haiku = 'freemodels-light'; fable = 'freemodels-extreme'
    }
}

# A Claude tier alias ("sonnet") or public tier ID ("freemodels-standard") -> public tier ID; nothing otherwise.
function ConvertTo-FreeModelsTierId([string]$Value, $State) {
    if (-not $Value) { return }
    $name = $Value.Trim().ToLowerInvariant() -replace '\[[^\]]*\]$', ''
    if ($FreeModelsTierIds.Contains($name)) { return $FreeModelsTierIds[$name] }
    if ($FreeModelsTierLabels.Contains($name) -or @($State.models.id) -ccontains $name) { return $name }
}

function Select-FreeModelsModel($State) {
    $rows = @($State.models)
    if (-not $State.models) { $rows = @($State.tiers) }
    Write-Host 'FreeModels tiers'
    for ($i = 0; $i -lt $rows.Count; $i++) {
        if ($i -eq 4) { Write-Host 'Named models' }
        $row = $rows[$i]
        if ($row.available) { Write-Host ('  {0}. {1}' -f ($i + 1), $row.label) }
        else { Write-Host ('     {0} (Unavailable)' -f $row.label) }
    }
    if (-not ($rows | Where-Object available)) { return }
    while ($true) {
        $answer = Read-Host 'Select an available number, or press Enter to cancel'
        if (-not $answer) { return }
        $number = 0
        if ([int]::TryParse($answer, [ref]$number) -and $number -gt 0 -and $number -le $rows.Count -and $rows[$number - 1].available) {
            return [string]$rows[$number - 1].id
        }
        Write-Host 'Choose a number shown beside an available model.'
    }
}

function Get-FreeModelsTierLabel([string]$TierId) {
    if ($FreeModelsTierLabels.Contains($TierId)) { return $FreeModelsTierLabels[$TierId] }
    return $TierId
}

# The shared state the bridge and the web UI use: tiers (with availability) and discovered candidates.
function Get-FreeModelsState([string]$BaseUrl, [int]$Seconds = 120) {
    Invoke-RestMethod -Uri "$BaseUrl/web/api/freemodels" -Method Get -TimeoutSec $Seconds -UseBasicParsing
}

# Picker and switch checks need only the model rows with availability, not the full candidates list.
function Get-FreeModelsChoices([string]$BaseUrl, [int]$Seconds = 30) {
    try {
        Invoke-RestMethod -Uri "$BaseUrl/web/api/freemodels/choices" -Method Get -TimeoutSec $Seconds -UseBasicParsing
    }
    catch {
        $response = $_.Exception.Response
        if ($response -and [int]$response.StatusCode -eq 404) { return Get-FreeModelsState $BaseUrl $Seconds }
        throw
    }
}

function Test-FreeModelsTierAvailable($State, [string]$TierId) {
    $tier = @($State.models, $State.tiers) | ForEach-Object { $_ } | Where-Object { $_.id -ceq $TierId } | Select-Object -First 1
    [bool]($tier -and $tier.available)
}

function Get-FreeModelsUnavailableMessage($State, [string]$TierId) {
    $label = Get-FreeModelsTierLabel $TierId
    $available = @($State.tiers | Where-Object { $_.available } |
        ForEach-Object { "$($_.label) ($($_.id))" })
    $reason = if ($available.Count) { "Available tiers: $($available -join ', ')." }
        else { 'No tier has an eligible route yet. Add route evidence or run a custom benchmark in setup.bat, option 9.' }
    "FreeModels: the $label tier ($TierId) is unavailable. $reason"
}

function Invoke-FreeModelsApi([string]$BaseUrl, [string]$Method, [string]$Path, $Body, [switch]$Mutation,
    [int]$Seconds = 90) {
    $headers = @{}
    if ($Mutation) { $headers['X-Bridge-UI'] = '1' }
    $request = @{ Uri = "$BaseUrl$Path"; Method = $Method; Headers = $headers; TimeoutSec = $Seconds
        UseBasicParsing = $true }
    if ($null -ne $Body) {
        $request['ContentType'] = 'application/json; charset=utf-8'
        $request['Body'] = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 12 -Compress))
    }
    try { return Invoke-RestMethod @request }
    catch {
        $message = $_.Exception.Message
        try {
            if ($_.ErrorDetails -and $_.ErrorDetails.Message) {
                $reply = $_.ErrorDetails.Message | ConvertFrom-Json
                if ($reply.error -is [string]) { $message = $reply.error }
                elseif ($reply.error.message) { $message = [string]$reply.error.message }
            }
        }
        catch {}
        throw $message
    }
}

function Format-FreeModelsRoute($Row, [int]$Index) {
    $tier = if ($Row.tier) { [string]$Row.tier } else { '-' }
    $upstream = if ($Row.upstream_id) { [string]$Row.upstream_id } else { '-' }
    $flags = @()
    if ($Row.available) { $flags += 'available' }
    if ($Row.free_verified) { $flags += 'free-verified' }
    if ($Row.smart_eligible) { $flags += 'smart' }
    if (-not $flags.Count) { $flags += 'not eligible' }
    '{0,3}  {1,-10} {2}  [{3}] upstream={4}  {5}' -f $Index, $Row.router, $Row.model_id, $tier, $upstream, ($flags -join ' ')
}

function Select-FreeModelsRoutes($State, [switch]$Single) {
    $rows = @($State.candidates)
    if (-not $rows.Count) {
        Write-Host 'No routes were discovered. Save a router connection in setup.bat, option 6.'
        return
    }
    $filter = "$(Read-Host 'Route filter (model, router or tier; Enter = all)')".Trim()
    $found = @($rows | Where-Object {
        if (-not $filter) { return $true }
        $text = "$($_.router) $($_.model_id) $($_.upstream_id) $($_.tier)"
        $text.IndexOf($filter, [StringComparison]::OrdinalIgnoreCase) -ge 0
    })
    if (-not $found.Count) { Write-Host "No routes match '$filter'."; return }
    $shown = [Math]::Min(40, $found.Count)
    for ($i = 0; $i -lt $shown; $i++) { Write-Host (Format-FreeModelsRoute $found[$i] ($i + 1)) }
    if ($found.Count -gt $shown) { Write-Host "Showing $shown of $($found.Count). Type a filter to narrow the list." }
    if ($Single) {
        while ($true) {
            $answer = "$(Read-Host 'Route number (Enter = back)')".Trim()
            if (-not $answer) { return }
            $number = 0
            if ([int]::TryParse($answer, [ref]$number) -and $number -ge 1 -and $number -le $shown) {
                return $found[$number - 1]
            }
            Write-Host "Type a number from 1 to $shown, or press Enter."
        }
    }
    while ($true) {
        $answer = "$(Read-Host 'Route numbers (e.g. 1,3 or 1-4; Enter = back)')".Trim()
        if (-not $answer) { return }
        $chosen = @()
        $ok = $true
        foreach ($part in ($answer -split '[, ]+' | Where-Object { $_ })) {
            if ($part -match '^(\d+)-(\d+)$') {
                $from = [int]$Matches[1]; $to = [int]$Matches[2]
                if ($from -lt 1 -or $to -gt $shown -or $from -gt $to) { $ok = $false; break }
                for ($n = $from; $n -le $to; $n++) { $chosen += $found[$n - 1] }
            }
            else {
                $number = 0
                if (-not [int]::TryParse($part, [ref]$number) -or $number -lt 1 -or $number -gt $shown) {
                    $ok = $false; break
                }
                $chosen += $found[$number - 1]
            }
        }
        if (-not $ok -or -not $chosen.Count) {
            Write-Host "Type numbers from 1 to $shown, like 1,3 or 1-4, or press Enter."
            continue
        }
        $unique = @()
        $seen = @{}
        foreach ($row in $chosen) {
            $key = "$($row.router)`0$($row.model_id)`0$($row.upstream_id)"
            if (-not $seen.ContainsKey($key)) { $seen[$key] = $true; $unique += $row }
        }
        return $unique
    }
}

function ConvertTo-FreeModelsRoute($Row) {
    @{ router = [string]$Row.router; model_id = [string]$Row.model_id; upstream_id = [string]$Row.upstream_id }
}

function Read-FreeModelsNumber([string]$Prompt, [int]$Min, [int]$Max, [int]$Default) {
    while ($true) {
        $answer = "$(Read-Host "$Prompt ($Min-$Max, Enter = $Default)")".Trim()
        if (-not $answer) { return $Default }
        $value = 0
        if ([int]::TryParse($answer, [ref]$value) -and $value -ge $Min -and $value -le $Max) { return $value }
        Write-Host "Enter a whole number from $Min to $Max."
    }
}

function Add-FreeModelsEvidence([string]$BaseUrl) {
    try { $state = Get-FreeModelsState $BaseUrl }
    catch { Write-Host "FreeModels: the bridge state could not be read. $($_.Exception.Message)"; return }
    $route = Select-FreeModelsRoutes $state -Single
    if (-not $route) { return }
    if (-not $route.upstream_id) { Write-Host 'This route has no upstream connection.'; return }
    $tiers = @('light', 'standard', 'heavy', 'extreme')
    $tier = if ($route.tier -cin $tiers) { [string]$route.tier } else { '' }
    $prompt = 'Tier (light, standard, heavy, extreme'
    if ($tier) { $prompt += ", Enter = $tier" }
    $prompt += ')'
    $answer = "$(Read-Host $prompt)".Trim().ToLowerInvariant()
    if ($answer) { $tier = $answer }
    if ($tier -cnotin $tiers) { Write-Host 'Tier must be light, standard, heavy or extreme.'; return }
    $hours = 24
    $answer = "$(Read-Host 'Free verified for hours from now (1-168, Enter = 24)')".Trim()
    if ($answer) {
        $parsed = 0
        if (-not [int]::TryParse($answer, [ref]$parsed) -or $parsed -lt 1 -or $parsed -gt 168) {
            Write-Host 'Enter a whole number of hours from 1 to 168.'; return
        }
        $hours = $parsed
    }
    $until = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() + $hours * 3600
    $body = @{ router = [string]$route.router; model_id = [string]$route.model_id
        upstream_id = [string]$route.upstream_id; tier = $tier; free_verified_until = $until }
    try {
        $saved = Invoke-FreeModelsApi $BaseUrl 'Put' '/web/api/freemodels/evidence' $body -Mutation
        Write-Host "Saved route evidence: $($saved.router) $($saved.model_id) [$($saved.tier)] free_verified=$($saved.free_verified)."
    }
    catch { Write-Host "Evidence was not saved: $($_.Exception.Message)" }
}

function Invoke-FreeModelsImport([string]$BaseUrl) {
    Write-Host 'Service: 1 = OmniRoute, 2 = FreeLLMAPI (Enter = back)'
    $choice = "$(Read-Host 'Service')".Trim()
    if (-not $choice) { return }
    if ($choice -eq '1') { $router = 'omniroute' }
    elseif ($choice -eq '2') { $router = 'freellmapi' }
    else { Write-Host 'Type 1 or 2.'; return }
    $path = "$(Read-Host 'CSV file path (Enter = back)')".Trim().Trim('"')
    if (-not $path) { return }
    try {
        $info = Get-Item -LiteralPath $path -ErrorAction Stop
        if ($info.PSIsContainer) { Write-Host "Not a file: $path"; return }
        if ($info.Length -gt 2MB) { Write-Host 'The CSV file is larger than 2 MiB.'; return }
        $csv = [IO.File]::ReadAllText($info.FullName, [Text.Encoding]::UTF8)
    }
    catch { Write-Host "The CSV file could not be read ($($_.Exception.GetBaseException().GetType().Name))."; return }
    $allowAssumed = (Read-Host 'Allow assumed-free imported rows in Smart? May incur charges. Type yes to allow').Trim() -ieq 'yes'
    try {
        $preview = Invoke-FreeModelsApi $BaseUrl 'Post' '/web/api/freemodels/import/preview' @{
            router = $router; csv = $csv; allow_assumed_smart = $allowAssumed } -Mutation
    }
    catch { Write-Host "Preview failed: $($_.Exception.Message)"; return }
    $name = $FreeModelsRouterNames[$router]
    Write-Host "Preview for ${name}: $($preview.matching) matching, $($preview.unmatched) unmatched, $($preview.invalid) invalid rows."
    if (-not $preview.matching) { return }
    Write-Host 'Import feeds successful ok/tools=yes rows into Smart routing and sends no generation requests.'
    $question = "Import the $($preview.matching) matching rows? Type yes to import"
    $confirm = "$(Read-Host $question)".Trim()
    if ($confirm -ine 'yes') { Write-Host 'Nothing imported.'; return }
    try {
        $done = Invoke-FreeModelsApi $BaseUrl 'Post' '/web/api/freemodels/import' @{ preview_id = [string]$preview.preview_id } -Mutation
        Write-Host "Imported $($done.matching) matching rows ($($done.unmatched) unmatched, $($done.invalid) invalid)."
    }
    catch { Write-Host "Import failed: $($_.Exception.Message)" }
}

function Wait-FreeModelsRun([string]$BaseUrl, [string]$Id) {
    $shown = 0
    $last = ''
    $cancelled = $false
    while ($true) {
        try { $run = Invoke-FreeModelsApi $BaseUrl 'Get' "/web/api/freemodels/benchmark/$Id" $null -Seconds 30 }
        catch {
            Write-Host "Progress could not be read: $($_.Exception.Message)"
            Write-Host "The run may still be going; its id is $Id."
            return
        }
        $results = @($run.results)
        while ($shown -lt $results.Count) {
            $item = $results[$shown]
            $first = if ($null -ne $item.first_ms) { '{0:N0} ms' -f [double]$item.first_ms } else { '-' }
            $total = if ($null -ne $item.total_ms) { '{0:N0} ms' -f [double]$item.total_ms } else { '-' }
            $problem = if ($item.error) { " error=$($item.error)" } else { '' }
            $requeued = if ($item.requeued) { ' requeued=yes' } else { '' }
            Write-Host ("  {0} {1}: passed={2} tool_call={3} tool_result={4} attempts={5} first={6} total={7}{8}{9}" -f
                $item.router, $item.model_id, $item.passed, $item.tool_call, $item.tool_result, $item.attempts,
                $first, $total, $problem, $requeued)
            $shown++
        }
        $tested = @($results | Where-Object { -not $_.rate_limited -and -not $_.requeued }).Count
        $percent = if ($run.planned_routes -gt 0) { [Math]::Floor(100.0 * $tested / $run.planned_routes) } else { 0 }
        $line = "Progress: $($run.state), $tested of $($run.planned_routes) routes tested ($percent%), $($run.attempted) requests used."
        if ($run.resume_at -or $run.state -eq 'limited') {
            $limit = $results | Where-Object rate_limited | Select-Object -Last 1
            $provider = if ($limit.router) { $FreeModelsRouterNames[$limit.router] } else { 'Provider' }
            if ($run.resume_at) {
                $resume = [DateTimeOffset]::FromUnixTimeSeconds([long]$run.resume_at).LocalDateTime
                $line = "Paused on $provider limit until $resume. $line"
            }
            else { $line = "Stopped on $provider limit. Remaining routes were not tested. $line" }
        }
        if ($line -ne $last) { Write-Host $line; $last = $line }
        if ($run.state -ne 'running') {
            Write-Host "Benchmark ${Id} ended: $($run.state). Attempted $($run.attempted) of $($run.max_requests)."
            return
        }
        if (-not $cancelled) {
            try {
                if ([Console]::KeyAvailable) {
                    $key = [Console]::ReadKey($true)
                    if ($key.Key -eq [ConsoleKey]::C) {
                        try {
                            $null = Invoke-FreeModelsApi $BaseUrl 'Delete' "/web/api/freemodels/benchmark/$Id" $null -Mutation -Seconds 30
                            $cancelled = $true
                            Write-Host 'Cancellation requested.'
                        }
                        catch { Write-Host "Cancel failed: $($_.Exception.Message). Press C to retry." }
                    }
                }
            }
            catch {}
        }
        Start-Sleep -Milliseconds 500
    }
}

function Invoke-FreeModelsBenchmark([string]$BaseUrl) {
    $routes = @()
    $maxRequests = $null
    $timeout = 60
    $parallel = 4
    $assumed = $false
    $smart = $false
    $only = @()
    if ((Read-Host 'Press Enter to preview all picker choices, or type options to customize') -ieq 'options') {
        if ((Read-Host 'Set a request cap? Type yes, or press Enter to test all eligible routes') -ieq 'yes') {
            $maxRequests = Read-FreeModelsNumber 'Maximum generation requests' 2 200 10
        }
        $timeout = Read-FreeModelsNumber 'Per-request timeout in seconds' 1 600 $timeout
        $parallel = Read-FreeModelsNumber 'Routes tested in parallel' 1 16 $parallel
        $assumed = (Read-Host 'Benchmark assumed-free routes? May incur charges. Type yes to include') -ieq 'yes'
        $smart = $assumed -and ((Read-Host 'Allow passing assumed-free routes in Smart? May incur charges. Type yes to allow') -ieq 'yes')
        $only = @("$(Read-Host 'Providers to test (e.g. omniroute,openllm; Enter = all)')".Split(',') | ForEach-Object { $_.Trim().ToLowerInvariant() } | Where-Object { $_ })
        if ((Read-Host 'Choose specific routes? Type yes, or press Enter to use live catalogs') -ieq 'yes') {
            try { $state = Get-FreeModelsState $BaseUrl }
            catch { Write-Host "FreeModels: the bridge state could not be read. $($_.Exception.Message)"; return }
            $routes = @(Select-FreeModelsRoutes $state | ForEach-Object { ConvertTo-FreeModelsRoute $_ })
            if (-not $routes.Count) { return }
        }
    }
    $body = @{ routes = $routes; max_requests = $maxRequests; timeout_seconds = $timeout; parallel = $parallel
        include_assumed = $assumed; allow_assumed_smart = $smart }
    if ($only.Count -and -not $routes.Count) { $body.routers = $only }
    try {
        $preview = Invoke-FreeModelsApi $BaseUrl 'Post' '/web/api/freemodels/benchmark/preview' `
            $body -Mutation
    }
    catch { Write-Host "Preview failed: $($_.Exception.Message)"; return }
    $eligible = @($preview.eligible)
    $excluded = @($preview.excluded)
    Write-Host "Routing plan: $($eligible.Count) routes scheduled, up to $($preview.max_generation_requests) generation requests, $($excluded.Count) routes excluded."
    Write-Host 'Preview sends no generation requests and does not verify remaining provider quota.'
    $shown = if ($preview.parallel) { $preview.parallel } else { 4 }
    Write-Host "Up to $shown routes run in parallel; rate-limited or timed-out routes move to the end and retry once."
    if ($preview.deferred) { Write-Host "Deferred by request budget: $($preview.deferred) routes." }
    foreach ($entry in $preview.coverage) {
        $why = if ($entry.status -eq 'No eligible route') { ' ' + ($entry.reasons -join ' ') } else { '' }
        Write-Host "  $($entry.label): $($entry.status).$why"
    }
    foreach ($row in $eligible) {
        $price = if ($row.pricing -eq 'assumed') { 'assumed free; may incur charges' } else { 'free verified' }
        $purpose = if ($row.benchmark_only) { ' [benchmark only; does not qualify for Smart]' } else { '' }
        Write-Host "  eligible: $($row.router) $($row.model_id) ($price)$purpose $($row.pricing_source)"
    }
    if ($routes.Count) {
        foreach ($row in $excluded) { Write-Host "  excluded: $($row.router) $($row.model_id): $($row.reason)" }
    } else {
        foreach ($group in ($excluded | Group-Object reason)) { Write-Host "  $($group.Count) excluded: $($group.Name)" }
        foreach ($row in ($excluded | Where-Object { $_.reason -like 'Blocked by router settings*' })) {
            Write-Host "  blocked: $($row.router) $($row.model_id)"
        }
    }
    if (-not $eligible.Count) { Write-Host 'No eligible routes. Nothing started.'; return }
    $capNote = "up to $($preview.max_generation_requests) generation requests, $timeout s timeout"
    $question = "Start benchmark ($($eligible.Count) routes, $capNote)? Type yes to start"
    $confirm = "$(Read-Host $question)".Trim()
    if ($confirm -ine 'yes') { Write-Host 'Nothing started.'; return }
    try {
        $started = Invoke-FreeModelsApi $BaseUrl 'Post' '/web/api/freemodels/benchmark' @{ preview_id = [string]$preview.preview_id } -Mutation
    }
    catch { Write-Host "The benchmark did not start: $($_.Exception.Message)"; return }
    $id = [string]$started.id
    Write-Host "Benchmark ${id} is running. Press C to cancel."
    Wait-FreeModelsRun $BaseUrl $id
}

function Show-FreeModelsStatus([string]$BaseUrl) {
    try { $state = Get-FreeModelsState $BaseUrl }
    catch { Write-Host $_.Exception.Message; return }
    Write-Host 'Smart tiers'
    foreach ($tier in $state.tiers) {
        $status = if ($tier.available) { 'Available' } else { 'Unavailable' }
        Write-Host "  $($tier.label): $status"
        if (-not $tier.routes) { Write-Host '    No Smart-qualified routes for this tier right now.' }
        $position = 0
        foreach ($route in $tier.routes) {
            $position++
            $router = if ($FreeModelsRouterNames.ContainsKey($route.router)) { $FreeModelsRouterNames[$route.router] } else { $route.router }
            $price = if ($route.assumed) { 'assumed free' } else { 'free verified' }
            $reliability = if ($null -ne $route.recent_success_rate) { " recent success $([Math]::Round(100 * [double]$route.recent_success_rate))%" } else { '' }
            $latency = if ($null -ne $route.median_latency_ms) { " median $([Math]::Round([double]$route.median_latency_ms)) ms" } else { '' }
            $cooling = if ($route.cooled) { ' | cooling down' } else { '' }
            Write-Host "    $position. $router | $($route.model_id) | $price$reliability$latency$cooling"
        }
    }
    if ($state.strategy) {
        Write-Host 'Routing strategy'
        foreach ($line in $state.strategy) { Write-Host "  - $line" }
    }
    Write-Host 'Named models'
    if (-not $state.named_models) { Write-Host '  No named model status was reported.' }
    foreach ($model in $state.named_models) {
        $status = if ($model.available) { 'Available' } else { 'Unavailable' }
        Write-Host "  $($model.label): $status"
        if (-not $model.routes) { Write-Host '    Not listed in available catalogs.' }
        foreach ($route in $model.routes) {
            $router = if ($FreeModelsRouterNames.ContainsKey($route.router)) { $FreeModelsRouterNames[$route.router] } else { $route.router }
            Write-Host "    catalog: $router | $($route.model_id) | $($route.status)"
        }
        if (-not $model.smart_routes) { Write-Host '    No Smart-qualified routes for this named model right now.' }
        $position = 0
        foreach ($route in $model.smart_routes) {
            $position++
            $router = if ($FreeModelsRouterNames.ContainsKey($route.router)) { $FreeModelsRouterNames[$route.router] } else { $route.router }
            $price = if ($route.assumed) { 'assumed free' } else { 'free verified' }
            $reliability = if ($null -ne $route.recent_success_rate) { " recent success $([Math]::Round(100 * [double]$route.recent_success_rate))%" } else { '' }
            $latency = if ($null -ne $route.median_latency_ms) { " median $([Math]::Round([double]$route.median_latency_ms)) ms" } else { '' }
            $cooling = if ($route.cooled) { ' | cooling down' } else { '' }
            Write-Host "    routed $position. $router | $($route.model_id) | $price$reliability$latency$cooling"
        }
    }
    if ($state.named_strategy) {
        Write-Host 'Named model routing strategy'
        foreach ($line in $state.named_strategy) { Write-Host "  - $line" }
    }
}

function Show-FreeModelsLearning([string]$BaseUrl) {
    while ($true) {
        Write-Host ''
        Write-Host 'FreeModels'
        Write-Host '  1  Run ClaudeBridge benchmark (no import required)'
        Write-Host '  2  Import service benchmarks (CSV, no generation requests)'
        Write-Host '  3  Add route evidence (optional)'
        Write-Host '  4  Show status'
        Write-Host '  B  Back'
        $choice = "$(Read-Host 'Choice')".Trim().ToLowerInvariant()
        if ($choice -eq '1') { Invoke-FreeModelsBenchmark $BaseUrl }
        elseif ($choice -eq '2') { Invoke-FreeModelsImport $BaseUrl }
        elseif ($choice -eq '3') { Add-FreeModelsEvidence $BaseUrl }
        elseif ($choice -eq '4') { Show-FreeModelsStatus $BaseUrl }
        elseif ($choice -eq 'b' -or -not $choice) { return }
        else { Write-Host 'Type 1, 2, 3, 4 or B.' }
    }
}

if ($ListModels) {
    $port = if ($env:BRIDGE_PORT) { $env:BRIDGE_PORT } else { '29654' }
    $state = Get-FreeModelsChoices "http://127.0.0.1:$port" -Seconds 50
    ConvertTo-Json -InputObject @($state.models) -Compress
}

if ($Learn) {
    . (Join-Path $PSScriptRoot 'provider-env.ps1')
    $port = if ($env:BRIDGE_PORT) { $env:BRIDGE_PORT } else { '29654' }
    $base = "http://127.0.0.1:$port"
    if (-not (Wait-Bridge $base 60 -Hidden)) {
        Write-Host 'FreeModels: the bridge did not start. See the bridge log.'
        exit 1
    }
    Show-FreeModelsLearning $base
}
