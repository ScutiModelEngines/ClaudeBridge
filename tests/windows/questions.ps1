# What run.bat and setup.bat ask: the default folder, Codex or Claude, and new, continue or pick. A small web server plays the bridge.
. (Join-Path $PSScriptRoot 'common.ps1')
$saved = Join-Path $tool '.defaultfolder'
function Get-Saved { if (Test-Path $saved) { Get-Content -Encoding UTF8 $saved } else { 'no file' } }
function Save-Folder([string]$folder) { [IO.File]::WriteAllText($saved, "$folder`r`n", $utf8) }

$server = $null
try {
    Set-Content -Encoding ascii "$stub\uv.cmd" '@echo uv stub reached'
    $web = (New-Item -ItemType Directory "$base\web").FullName
    [IO.File]::WriteAllText("$web\health", '{"status":"ok","stale":false}', $utf8)
    $server = Start-Process "$root\.venv\Scripts\python.exe" -WindowStyle Hidden -PassThru `
        -ArgumentList '-I', '-m', 'http.server', $port, '--bind', '127.0.0.1', '-d', "`"$web`""
    for ($i = 0; $i -lt 20; $i++) {
        try { Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$port/health" | Out-Null; break }
        catch { Start-Sleep -Milliseconds 300 }
    }

    # Default project folder, with characters that trip batch files.
    $name = "caf$([char]0x00E9) $([char]0x65E5) (x) & y;z 50%"
    $target = (New-Item -ItemType Directory -Path (Join-Path $base $name)).FullName
    $other = (New-Item -ItemType Directory -Path (Join-Path $base 'other (2)')).FullName
    Invoke-Bat 'run.bat' @('', '') -from $other
    Check 'not set up, skip: Enter takes the current folder' ((Get-SessionFolder) -ceq $other)
    Check 'skip saves nothing' ((Get-Saved) -ceq 'no file')
    Invoke-Bat 'run.bat' @("`"$target`"", '') -from $other
    Check 'not set up: asks and saves' ((Get-Saved) -ceq $target)
    Check 'then Enter takes the default' ((Get-SessionFolder) -ceq $target)
    Invoke-Bat 'run.bat' @('') -from $other
    Check 'from another folder, Enter takes the default' ((Get-SessionFolder) -ceq $target)
    Invoke-Bat 'run.bat' @($other)
    Check 'a typed folder wins' ((Get-SessionFolder) -ceq $other)
    Check 'a typed folder leaves the default' ((Get-Saved) -ceq $target)
    Invoke-Bat 'setup.bat' @('') 'folder'
    Check 'setup folder: Enter keeps' ((Get-Saved) -ceq $target)
    Invoke-Bat 'setup.bat' @('Z:\no\such', $other) 'folder'
    Check 'setup folder: bad path, then a good one' ((Get-Saved) -ceq $other)
    Check 'setup folder: bad path reported' ($out -match 'Folder not found')
    Invoke-Bat 'setup.bat' @('D:\') 'folder'
    Check 'setup folder: drive root' ((Get-Saved) -ceq 'D:\')
    Invoke-Bat 'run.bat' @('') -from $other
    Check 'drive root as the default' ((Get-SessionFolder) -ceq 'D:\')
    Save-Folder "$base\gone"
    Invoke-Bat 'run.bat' @('') -from $other
    Check 'default folder gone: current folder' ((Get-SessionFolder) -ceq $other)
    Check 'default folder gone: reported' ($out -match 'Default folder not found')
    Remove-Item $saved
    Invoke-Bat 'setup.bat' @($target, 'Q')
    Check 'setup menu, not set up: asks first' ((Get-Saved) -ceq $target)
    Check 'setup menu shows option 4' ($out -match '4  Change the default project folder')
    Invoke-Bat 'setup.bat' @('4', '', 'x')
    Check 'setup menu option 4: Enter keeps' ((Get-Saved) -ceq $target)
    Check 'setup menu option 4 asks' ($out -match 'Enter = keep')
    Remove-Item $saved
    Invoke-Bat 'setup.bat' @('') 'start'
    Check 'setup start never asks' ($out -match 'uv stub reached' -and $out -notmatch 'Default project folder')

    # Models, then new, continue or pick. Each list is: folder, models, conversation. "work" has an earlier conversation, "empty" has none.
    $work = (New-Item -ItemType Directory -Path (Join-Path $base 'work (1) & co')).FullName
    $empty = (New-Item -ItemType Directory -Path (Join-Path $base 'empty (2)')).FullName
    Save-Folder $work
    $conversations = "$base\config\projects\$($work -replace '[^A-Za-z0-9]', '-')"
    New-Item -ItemType Directory -Force $conversations | Out-Null
    [IO.File]::WriteAllText("$conversations\11111111-1111-1111-1111-111111111111.jsonl",
        '{"type":"assistant","message":{"model":"gpt-last","content":[]}}' + "`n", $utf8)
    function Test-Chat([string]$label, [string[]]$typed, [string]$want, [string]$arguments = '') {
        Invoke-Bat 'run.bat' $typed $arguments
        Check $label ((Get-SessionArgs) -ceq $want) "got [$(Get-SessionArgs)]`n$script:out"
    }
    Test-Chat 'Enter starts a new conversation' @('', '', '') '--model sonnet'
    Check 'both questions are asked' ($out -match 'Models \(' -and $out -match 'Conversation \(')
    Check 'Enter means Codex: the bridge settings are passed' ((Get-SessionBridge) -match '^base=http://127\.0\.0\.1:\d+ added=2$')
    Test-Chat 'no input left starts a new one' @('') '--model sonnet'
    Test-Chat 'c continues, on the last model' @('', '', 'c') '--model gpt-last --continue'
    Test-Chat 'C continues' @('', '', 'C') '--model gpt-last --continue'
    Test-Chat 'r opens the list' @('', '', 'r') '--model sonnet --resume'
    Test-Chat 'quoted c' @('', '', '"c"') '--model gpt-last --continue'
    Test-Chat 'another letter asks again' @('', '', 'x', 'r') '--model sonnet --resume'
    Test-Chat 'a lone quote asks again' @('', '', '"', 'c') '--model gpt-last --continue'
    Test-Chat 'special characters ask again' @('', '', 'a & echo b', '') '--model sonnet'
    Test-Chat 'in a tab: asks and continues' @('', '', 'c') '--model gpt-last --continue' '--in-tab'
    Test-Chat 'with arguments: passed on' @('') '--model sonnet --verbose' '--verbose'
    Check 'with arguments: no question' ($out -notmatch 'Conversation \(|Models \(')
    Test-Chat 'with --continue' @('') '--model gpt-last --continue' '--continue'
    Test-Chat 'c in an empty folder starts a new one' @($empty, '', 'c') '--model sonnet'
    Check 'c in an empty folder says so' ($out -match 'No conversation in this folder yet')
    Test-Chat '-c alone in an empty folder' @($empty) '--model sonnet' '-c'
    Test-Chat '--continue with more arguments is kept' @($empty) '--model sonnet --continue --verbose' '--continue --verbose'
    Test-Chat '1 means Codex' @('', '1', '') '--model sonnet'
    Test-Chat '2 means Claude: no model is set' @('', '2', '') ''
    Check 'Claude gets neither the bridge nor its settings' ((Get-SessionBridge) -ceq 'base= added=0')
    Test-Chat 'Claude, continue' @('', '2', 'c') '--continue'
    Test-Chat 'Claude, pick from the list' @('', '"2"', 'r') '--resume'
    Test-Chat 'Claude, continue in an empty folder' @($empty, '2', 'c') ''
    Test-Chat 'another models answer asks again' @('', '3', 'claude', '2', '') ''
    Test-Chat 'Claude in a tab' @('', '2', 'c') '--continue' '--in-tab'
    # The notice when a conversation goes over to the other models. The conversation of "work" is a GPT one.
    $notice = 'The last answer in this conversation came from'
    Test-Chat 'Codex on a Codex conversation' @('', '', 'c') '--model gpt-last --continue'
    Check 'same models: no notice' ($out -notmatch $notice)
    Test-Chat 'Claude on a Codex conversation' @('', '2', 'c') '--continue'
    Check 'says it goes over to Claude' ($out -match "$notice Codex\. It continues on Claude\.")
    Test-Chat 'a new conversation' @('', '2', '') ''
    Check 'new conversation: no notice' ($out -notmatch $notice)
    [IO.File]::AppendAllText("$conversations\11111111-1111-1111-1111-111111111111.jsonl",
        '{"type":"assistant","message":{"model":"claude-last","content":[]}}' + "`n" +
        '{"type":"assistant","message":{"model":"<synthetic>","content":[]}}' + "`n", $utf8)
    Test-Chat 'Codex after Claude: the last GPT model' @('', '', 'c') '--model gpt-last --continue'
    Check 'says it goes over to Codex' ($out -match "$notice Claude\. It continues on Codex\.")
    Test-Chat 'Claude after Claude' @('', '2', 'c') '--continue'
    Check 'Claude after Claude: no notice' ($out -notmatch $notice)
    Test-Chat '--resume with an id says it too' @('') `
        '--model gpt-last --resume 11111111-1111-1111-1111-111111111111' '--resume 11111111-1111-1111-1111-111111111111'
    Check '--resume with an id: notice' ($out -match "$notice Claude")
    Test-Chat '--plain as an argument' @('') '--continue' '--plain --continue'
    $env:PLAIN = '--plain'
    Test-Chat 'an inherited PLAIN variable is ignored' @('') '--model sonnet --verbose' '--verbose'
    $env:CHAT = '--resume'
    Test-Chat 'an inherited CHAT variable is ignored' @('') '--model sonnet --verbose' '--verbose'
}
catch { $script:failed++; "FAIL: $_ $($_.ScriptStackTrace)" }
finally {
    if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force }
    Close-Sandbox
}
exit [int]($script:failed -gt 0)
