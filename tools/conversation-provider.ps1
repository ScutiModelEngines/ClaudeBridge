# Router metadata lives in Claude Code's same-name session folder, outside the transcript.
function Get-ConversationMetadata([string]$path) {
    Join-Path ([IO.Path]::ChangeExtension($path, $null)) 'ccb-providers'
}

function Get-RecordedOrigin([string]$path) {
    $origin = Join-Path (Get-ConversationMetadata $path) 'origin'
    if (Test-Path -LiteralPath $origin) {
        $provider = [IO.File]::ReadAllText($origin)
        if ($provider -cin 'FreeLLMAPI', 'OmniRoute') { return $provider }
    }
}

function Get-ConversationAnswers([IO.FileInfo]$file) {
    $metadata = Get-ConversationMetadata $file.FullName
    $reader = New-Object IO.StreamReader([IO.File]::Open($file.FullName, 'Open', 'Read', 'ReadWrite'))
    try {
        while ($null -ne ($line = $reader.ReadLine())) {
            if (-not $line.Contains('"type":"assistant"')) { continue }
            try { $answer = ConvertFrom-Json -InputObject $line } catch { continue }
            $model = $answer.message.model
            if ($answer.type -ne 'assistant' -or -not $model -or $model -eq '<synthetic>') { continue }
            if ($answer.uuid -match '^[0-9a-f-]{36}$') {
                $record = Join-Path $metadata "$($answer.uuid).json"
                if (Test-Path -LiteralPath $record) {
                    try { $entry = [IO.File]::ReadAllText($record) | ConvertFrom-Json } catch { $entry = $null }
                    if ($entry.provider -cin 'FreeLLMAPI', 'OmniRoute') {
                        $entry
                        continue
                    }
                }
            }
            if ($model -like 'gpt-*') { @{ provider = 'Codex'; model = $model } }
            elseif ($model -like 'claude-*') { @{ provider = 'Claude'; model = $model } }
        }
    }
    finally { $reader.Dispose() }
}
