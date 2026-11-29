# run.bat's "C" and "R" on Codex or a router. Writes the id of the newest (-Latest) or selected conversation
# that started on that provider. The list allows deletion ("d2") for listed conversations only.
param([Parameter(Mandatory)][string]$Folder, [switch]$Latest,
    [ValidateSet('Codex', 'FreeLLMAPI', 'OmniRoute')][string]$Provider = 'Codex')
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'conversation-provider.ps1')
$limit = if ($Latest) { 1 } else { 30 }
$startedOn = if ($Provider -eq 'Codex') { 'the bridge' } else { $Provider }

# Read the title in one pass. Without a recorded origin, the first answer tells it: a fork and a conversation from
# before the routers have none.
function Get-ConversationTitle([string]$path) {
    $recorded = Get-RecordedOrigin $path
    if ($recorded -and $recorded -ne $Provider) { return }
    $started = [bool]$recorded
    $titles = @{}
    # "ReadWrite": a running session may be writing the file.
    $reader = New-Object IO.StreamReader([IO.File]::Open($path, 'Open', 'Read', 'ReadWrite'), [Text.Encoding]::UTF8)
    try {
        while ($null -ne ($line = $reader.ReadLine())) {
            if (-not $started -and $line.Contains('"type":"assistant"')) {
                $answer = Get-LineAnswer $path $line
                if ($answer) {
                    if ($answer.provider -cin 'FreeLLMAPI', 'OmniRoute') { Save-RecordedOrigin $path $answer.provider }
                    if ($answer.provider -cne $Provider) { return }
                    $started = $true
                }
            }
            # The last entry of each kind counts. Quotes inside a message are escaped, so only entries match.
            elseif ($line -match '"type":"(custom-title|ai-title|last-prompt)"') { $titles[$Matches[1]] = $line }
        }
    }
    finally { $reader.Dispose() }
    if (-not $started) { return }
    # A name given with /rename, else Claude Code's own title, else the last prompt.
    foreach ($kind in @(('custom-title', 'customTitle'), ('ai-title', 'aiTitle'), ('last-prompt', 'lastPrompt'))) {
        $entry = $titles[$kind[0]]
        if (-not $entry) { continue }
        try { $text = [string]($entry | ConvertFrom-Json).($kind[1]) } catch { continue }
        # No control characters: the text comes from a model or a pasted prompt and goes to the terminal.
        $text = ($text -replace '[\x00-\x20\x7f-\x9f]+', ' ').Trim()
        if ($text.Length -gt 70) { $text = $text.Substring(0, 67) + '...' }
        if ($text) { return $text }
    }
    '(no title)'
}

# The newest conversations of the selected provider, up to the limit.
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
        Add-Type -AssemblyName Microsoft.VisualBasic
        $beside = $chat.Path -replace '\.jsonl$', ''
        if (Test-Path -LiteralPath $beside -PathType Container) {
            [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($beside, 'OnlyErrorDialogs', 'SendToRecycleBin')
        }
        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($chat.Path, 'OnlyErrorDialogs', 'SendToRecycleBin')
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
