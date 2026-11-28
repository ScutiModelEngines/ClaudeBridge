# run.bat's "C" and "R" on Codex: only the conversations of a folder that started on the bridge, which means a GPT
# model gave the first answer. Writes the id of one: with -Latest the newest, else the one chosen from a list.
# Writes nothing for a new conversation. Claude Code's own "--continue" and list take every conversation of the
# folder and no such filter.
param([Parameter(Mandatory)][string]$Folder, [switch]$Latest)
$ErrorActionPreference = 'Stop'
$limit = if ($Latest) { 1 } else { 30 }

# The title of a conversation that started on the bridge; nothing for any other. One pass, line by line, which ends
# at the first answer of another conversation: a transcript can be many megabytes.
function Get-BridgeTitle([string]$path) {
    $started = $false
    $titles = @{}
    # "ReadWrite": a running session may be writing the file.
    $reader = New-Object IO.StreamReader([IO.File]::Open($path, 'Open', 'Read', 'ReadWrite'), [Text.Encoding]::UTF8)
    try {
        while ($null -ne ($line = $reader.ReadLine())) {
            if (-not $started -and $line.Contains('"type":"assistant"') -and $line -match '"model":"(gpt|claude)-') {
                if ($Matches[1] -ne 'gpt') { return }
                $started = $true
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

$found = @()
$files = Get-ChildItem (Join-Path $Folder '????????-*.jsonl') -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending
foreach ($file in $files) {
    $title = Get-BridgeTitle $file.FullName
    if ($title) { $found += [pscustomobject]@{ Id = $file.BaseName; Time = $file.LastWriteTime; Title = $title } }
    if ($found.Count -eq $limit) { break }
}
if (-not $found.Count) {
    Write-Host 'No conversation of this folder started on the bridge. Starting a new one.'
    return
}
if ($Latest) { return $found[0].Id }
Write-Host "Conversations of this folder that started on the bridge, newest first (up to $limit):"
for ($i = 0; $i -lt $found.Count; $i++) {
    Write-Host ('{0,3}  {1:yyyy-MM-dd HH:mm}  {2}' -f ($i + 1), $found[$i].Time, $found[$i].Title)
}
while ($true) {
    # In quotes: at the end of redirected input "Read-Host" gives nothing at all, which "[string]" leaves null.
    $answer = "$(Read-Host 'Number (Enter = new conversation)')".Trim()
    if (-not $answer) { return }
    $number = 0
    if ([int]::TryParse($answer, [ref]$number) -and $number -ge 1 -and $number -le $found.Count) {
        return $found[$number - 1].Id
    }
    Write-Host "Type a number from 1 to $($found.Count), or press Enter."
}
