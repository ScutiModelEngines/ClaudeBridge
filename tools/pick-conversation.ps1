# cli.bat's "C" and "R". Writes the id of the newest (-Latest) or selected conversation that started on the bridge,
# on any provider of it (Codex, FreeLLMAPI, OmniRoute); plain Claude conversations are left out. The list allows
# deletion ("d2") for listed conversations only.
param([Parameter(Mandatory)][string]$Folder, [switch]$Latest)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'conversation-provider.ps1')
$limit = if ($Latest) { 1 } else { 30 }
$startedOn = 'the bridge'

# Read the title in one pass. Without a recorded origin, the first answer tells it: a fork and a conversation from
# before the routers have none.
# As short_title in src/ui/titles.py: the first line with words in it, without markup, cut between words.
$ellipsis = [string][char]0x2026
function Get-ShortTitle([string]$text) {
    foreach ($line in $text -split '\r?\n') {
        if ($line -match '^\s*```\S*\s*$') { continue }
        $line = ($line -replace '[\x00-\x20\x7f-\x9f]+', ' ') -replace '^[\s`>#*_\-+]+|[\s`*_]+$', ''
        if ($line -notmatch '[\p{L}\p{N}]') { continue }
        if ($line.Length -le 60) { return $line }
        $cut = $line.Substring(0, 59)
        if ($cut.Substring(20).Contains(' ')) { $cut = $cut.Substring(0, $cut.LastIndexOf(' ')) }
        return $cut.TrimEnd(' ,.;:-'.ToCharArray()) + $ellipsis
    }
}

# The text a person typed in a "user" line; nothing for tool results, notes and command notices.
function Get-TypedText([string]$line) {
    try { $row = $line | ConvertFrom-Json } catch { return }
    if ($row.type -cne 'user' -or $row.isMeta) { return }
    $content = $row.message.content
    if ($content -isnot [string]) { $content = @($content | Where-Object { $_.type -ceq 'text' })[0].text }
    if ($content -and -not $content.TrimStart().StartsWith('<')) { $content }
}

function Get-ConversationTitle([string]$path) {
    $started = [bool](Get-RecordedOrigin $path)
    $titles = @{}
    $first = $null
    # "ReadWrite": a running session may be writing the file.
    $reader = New-Object IO.StreamReader([IO.File]::Open($path, 'Open', 'Read', 'ReadWrite'), [Text.Encoding]::UTF8)
    try {
        while ($null -ne ($line = $reader.ReadLine())) {
            if (-not $started -and $line.Contains('"type":"assistant"')) {
                $answer = Get-LineAnswer $path $line
                if ($answer) {
                    if ($originNames -ccontains $answer.provider) { Save-RecordedOrigin $path $answer.provider }
                    if ($answer.provider -ceq 'Claude') { return }
                    $started = $true
                }
            }
            # The last entry of each kind counts. Quotes inside a message are escaped, so only entries match.
            elseif ($line -match '"type":"(custom-title|ai-title|last-prompt)"') { $titles[$Matches[1]] = $line }
            elseif (-not $first -and $line.Contains('"type":"user"')) { $first = Get-ShortTitle (Get-TypedText $line) }
        }
    }
    finally { $reader.Dispose() }
    if (-not $started) { return }
    # A name given with /rename or in the web UI, else the title a model wrote, else the first prompt, else the last one.
    foreach ($kind in @(('custom-title', 'customTitle'), ('ai-title', 'aiTitle'))) {
        $entry = $titles[$kind[0]]
        if (-not $entry) { continue }
        try { $text = [string]($entry | ConvertFrom-Json).($kind[1]) } catch { continue }
        # No control characters: the text comes from a model or a pasted prompt and goes to the terminal.
        $text = ($text -replace '[\x00-\x20\x7f-\x9f]+', ' ').Trim()
        # A name cut from a prompt, as older versions saved it, does not count (is_rough in src/ui/titles.py).
        if ($text.StartsWith('```') -or $text.EndsWith($ellipsis) -or ($text.Length -eq 80 -and $text.EndsWith('...'))) { continue }
        if ($text.Length -gt 100) { $text = $text.Substring(0, 100).TrimEnd() }
        if ($text) { return $text }
    }
    if ($first) { return $first }
    if ($titles['last-prompt']) {
        try { $text = Get-ShortTitle ([string]($titles['last-prompt'] | ConvertFrom-Json).lastPrompt) } catch { $text = $null }
        if ($text) { return $text }
    }
    '(no title)'
}

# The newest conversations that started on the bridge, up to the limit.
function Find-Conversations {
    $found = @()
    $files = Get-ChildItem (Join-Path $Folder '????????-*.jsonl') -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending
    foreach ($file in $files) {
        $title = Get-ConversationTitle $file.FullName
        if ($title) {
            $found += [pscustomobject]@{ Id = $file.BaseName; Path = $file.FullName; Time = $file.LastWriteTime
                Title = $title }
        }
        if ($found.Count -eq $limit) { break }
    }
    $found
}

# Whether a running Claude Code has the conversation open. It keeps one record per session: sessions\<process id>.json.
function Test-Open([string]$id) {
    $records = Join-Path (Split-Path (Split-Path $Folder)) 'sessions\*.json'
    foreach ($record in Get-ChildItem $records -ErrorAction SilentlyContinue) {
        try { $session = Get-Content -Raw -Encoding UTF8 $record.FullName | ConvertFrom-Json } catch { continue }
        if ($session.sessionId -eq $id -and (Get-Process -Id $session.pid -ErrorAction SilentlyContinue)) {
            return $true
        }
    }
    $false
}

# Moves a conversation to the Recycle Bin after a "y": the folder of the same name (subagents, long tool results),
# then the transcript, so a conversation that could not be removed whole stays listed.
function Remove-Conversation($chat) {
    $question = "Delete ""$($chat.Title)""? It goes to the Recycle Bin. Y = delete, Enter = keep"
    if ("$(Read-Host $question)".Trim() -ne 'y') { Write-Host 'Kept.'; return }
    # Asked after the answer: a session can open it while the question waits.
    if (Test-Open $chat.Id) { Write-Host 'Not deleted: it is open in a running session. Close that one first.'; return }
    try {
        & (Join-Path $PSScriptRoot 'recycle.ps1') -Transcript $chat.Path
        Write-Host 'Deleted.'
    }
    catch { Write-Host "Not deleted: $($_.Exception.Message)" }
}

while ($true) {
    $found = @(Find-Conversations)
    if (-not $found.Count) {
        Write-Host "No conversation of this folder started on $startedOn. Starting a new one."
        return
    }
    if ($Latest) { return $found[0].Id }
    Write-Host "Conversations of this folder that started on $startedOn, newest first (up to $limit):"
    for ($i = 0; $i -lt $found.Count; $i++) {
        Write-Host ('{0,3}  {1:yyyy-MM-dd HH:mm}  {2}' -f ($i + 1), $found[$i].Time, $found[$i].Title)
    }
    while ($true) {
        # In quotes: at the end of redirected input "Read-Host" gives nothing at all, which "[string]" leaves null.
        $answer = "$(Read-Host 'Number (Enter = new conversation, D and a number = delete it)')".Trim()
        if (-not $answer) { return }
        $delete = $answer -match '^d\s*(\d+)$'
        if ($delete) { $answer = $Matches[1] }
        $number = 0
        if ([int]::TryParse($answer, [ref]$number) -and $number -ge 1 -and $number -le $found.Count) {
            if (-not $delete) { return $found[$number - 1].Id }
            Remove-Conversation $found[$number - 1]
            break  # list again: the numbers have moved
        }
        Write-Host "Type a number from 1 to $($found.Count), D and such a number, or press Enter."
    }
}
