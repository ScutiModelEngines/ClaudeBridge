# Router metadata lives in Claude Code's same-name session folder, outside the transcript.
. (Join-Path $PSScriptRoot 'providers.ps1')
# The names an origin record can hold: the API providers, and two routers that FreeRouter has taken over.
$originNames = @('FreeLLMAPI', 'OmniRoute') + @((Get-ApiProviders).Values | ForEach-Object { $_.name })

function Get-ConversationMetadata([string]$path) {
    Join-Path ([IO.Path]::ChangeExtension($path, $null)) 'ccb-providers'
}

function Get-RecordedOrigin([string]$path) {
    $origin = Join-Path (Get-ConversationMetadata $path) 'origin'
    if (Test-Path -LiteralPath $origin) {
        $provider = [IO.File]::ReadAllText($origin)
        if ($originNames -ccontains $provider) { return $provider }
    }
}

# Keeps an origin found through another conversation's records, which go when that one is deleted.
function Save-RecordedOrigin([string]$path, [string]$provider) {
    try {
        $folder = Get-ConversationMetadata $path
        [IO.Directory]::CreateDirectory($folder) | Out-Null
        [IO.File]::WriteAllText((Join-Path $folder 'origin'), $provider)
    }
    catch { Write-Verbose 'Origin not saved; it is looked up again next time.' }
}

# The record files of all conversations in a project folder, by transcript row UUID: a fork copies the rows with
# their UUIDs, but not their records.
$recordFiles = @{}
function Get-AnswerRecord([string]$path, [string]$uuid) {
    $project = Split-Path $path
    if (-not $recordFiles.ContainsKey($project)) {
        $found = @{}
        Get-ChildItem (Join-Path $project '*\ccb-providers\*.json') -ErrorAction SilentlyContinue |
            ForEach-Object { $found[$_.BaseName] = $_.FullName }
        $recordFiles[$project] = $found
    }
    $file = $recordFiles[$project][$uuid]
    if (-not $file) { return }
    try { $entry = [IO.File]::ReadAllText($file) | ConvertFrom-Json } catch { return }
    if ($originNames -ccontains $entry.provider) { $entry }
}

# The provider and model of the answer in a transcript line; nothing for any other line.
function Get-LineAnswer([string]$path, [string]$line) {
    if (-not $line.Contains('"type":"assistant"')) { return }
    try { $answer = ConvertFrom-Json -InputObject $line }
    catch {
        # PowerShell 5.1 cannot parse some lines, such as very long ones: the model id alone still tells.
        if ($line -notmatch '"model":"((?:gpt|claude)-[^"]+)"') { return }
        $answer = @{ type = 'assistant'; message = @{ model = $Matches[1] } }
    }
    $model = $answer.message.model
    if ($answer.type -ne 'assistant' -or -not $model -or $model -eq '<synthetic>') { return }
    if ($answer.uuid -match '^[0-9a-f-]{36}$') {
        $record = Get-AnswerRecord $path $answer.uuid
        if ($record) { return $record }
    }
    if ($model -like 'gpt-*') { @{ provider = 'Codex'; model = $model } }
    elseif ($model -like 'claude-*') { @{ provider = 'Claude'; model = $model } }
}

function Get-ConversationAnswers([IO.FileInfo]$file) {
    $reader = New-Object IO.StreamReader([IO.File]::Open($file.FullName, 'Open', 'Read', 'ReadWrite'))
    try {
        while ($null -ne ($line = $reader.ReadLine())) { Get-LineAnswer $file.FullName $line }
    }
    finally { $reader.Dispose() }
}
