# The saved conversation that the arguments of claude continue, and what answered in it. Needs conversation-provider.ps1.
# shortcut: a choice in Claude Code's own list (a "--resume" with a search word) is made after claude has started.
function Find-ResumedConversation([string[]]$words, [string]$projects, [string]$slug) {
    $pattern = $null
    for ($i = 0; $i -lt $words.Count; $i++) {
        if ($words[$i] -cmatch '^(?:--resume|-r)(?:=(.*))?$') {
            $id = if ($Matches[1]) { $Matches[1] } else { $words[$i + 1] }
            if ($id -match '^[0-9a-f-]{36}$') { $pattern = "*\$id.jsonl" }
        }
        elseif ($words[$i] -cmatch '^(--continue|-c)$') { $pattern = "$slug\????????-*.jsonl" }
    }
    if (-not $pattern) { return }
    Get-ChildItem (Join-Path $projects $pattern) -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime | Select-Object -Last 1
}

# The last real answer when it is a FreeRouter one. Its public ID also identifies it without a record.
function Get-FreeModelsLastAnswer([IO.FileInfo]$file) {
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
    if ($answer.message.model -match '^(?:(?:freemodels|freerouter)-[a-z0-9]|(?:auto|light|standard|heavy|extreme)$)') {
        return @{ provider = 'FreeModels'; model = [string]$answer.message.model }
    }
}
