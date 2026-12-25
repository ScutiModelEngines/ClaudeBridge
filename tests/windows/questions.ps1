# What cli.bat and setup.bat ask: the default folder, the provider, and new, continue or pick. A small web server plays the bridge.
. (Join-Path $PSScriptRoot 'common.ps1')
$saved = Join-Path $tool '.defaultfolder'
function Get-Saved { if (Test-Path $saved) { Get-Content -Encoding UTF8 $saved } else { 'no file' } }
function Save-Folder([string]$folder) { [IO.File]::WriteAllText($saved, "$folder`r`n", $utf8) }

$server = $null
try {
    Set-Content -Encoding ascii "$stub\uv.cmd" '@echo uv stub reached'
    # The launcher reads the session policy with the Python of the copy; the policy needs no installed package.
    New-Item -ItemType Directory "$tool\.venv\Scripts" | Out-Null
    Copy-Item "$root\.venv\pyvenv.cfg" "$tool\.venv"
    Copy-Item "$root\.venv\Scripts\python.exe" "$tool\.venv\Scripts"
    Copy-Item "$root\tools\session_control.py" "$tool\tools"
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
    Invoke-Bat 'cli.bat' @('', '') -from $other
    Check 'not set up, skip: Enter takes the current folder' ((Get-SessionFolder) -ceq $other)
    Check 'skip saves nothing' ((Get-Saved) -ceq 'no file')
    Invoke-Bat 'cli.bat' @("`"$target`"", '') -from $other
    Check 'not set up: asks and saves' ((Get-Saved) -ceq $target)
    Check 'then Enter takes the default' ((Get-SessionFolder) -ceq $target)
    Invoke-Bat 'cli.bat' @('') -from $other
    Check 'from another folder, Enter takes the default' ((Get-SessionFolder) -ceq $target)
    Invoke-Bat 'cli.bat' @($other)
    Check 'a typed folder wins' ((Get-SessionFolder) -ceq $other)
    Check 'a typed folder leaves the default' ((Get-Saved) -ceq $target)
    Invoke-Bat 'setup.bat' @('') 'folder'
    Check 'setup folder: Enter keeps' ((Get-Saved) -ceq $target)
    Invoke-Bat 'setup.bat' @('Z:\no\such', $other) 'folder'
    Check 'setup folder: bad path, then a good one' ((Get-Saved) -ceq $other)
    Check 'setup folder: bad path reported' ($out -match 'Folder not found')
    Invoke-Bat 'setup.bat' @('D:\') 'folder'
    Check 'setup folder: drive root' ((Get-Saved) -ceq 'D:\')
    Invoke-Bat 'cli.bat' @('') -from $other
    Check 'drive root as the default' ((Get-SessionFolder) -ceq 'D:\')
    Save-Folder "$base\gone"
    Invoke-Bat 'cli.bat' @('') -from $other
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
        Invoke-Bat 'cli.bat' $typed $arguments
        Check $label ((Get-SessionArgs) -ceq $want) "got [$(Get-SessionArgs)]`n$script:out"
    }
    $first = '11111111-1111-1111-1111-111111111111'
    Test-Chat 'Enter starts a new conversation' @('', '', '') '--model sonnet'
    Check 'the shared session policy is read' ($out -notmatch 'session policy unavailable')
    Check 'both questions are asked' ($out -match 'Models \(' -and $out -match 'Conversation \(')
    Check 'Enter means Codex: the bridge settings are passed' ((Get-SessionBridge) -match '^base=http://127\.0\.0\.1:\d+ added=4$')
    Check 'quiet view is on at first, on Codex' ((Get-SessionView) -ceq
        'settings=bridge-quiet-settings.json todo=1 told=True') (Get-SessionView)
    Test-Chat 'no input left starts a new one' @('') '--model sonnet'
    Test-Chat 'c continues, on the last model' @('', '', 'c') "--model gpt-last --resume $first"
    Test-Chat 'C continues' @('', '', 'C') "--model gpt-last --resume $first"
    Test-Chat 'r, then a number, resumes it' @('', '', 'r', '1') "--model gpt-last --resume $first"
    Test-Chat 'quoted c' @('', '', '"c"') "--model gpt-last --resume $first"
    Test-Chat 'another letter asks again' @('', '', 'x', 'r', '1') "--model gpt-last --resume $first"
    Test-Chat 'a lone quote asks again' @('', '', '"', 'c') "--model gpt-last --resume $first"
    Test-Chat 'special characters ask again' @('', '', 'a & echo b', '') '--model sonnet'
    Test-Chat 'in a tab: asks and continues' @('', '', 'c') "--model gpt-last --resume $first" '--in-tab'
    Test-Chat 'with arguments: passed on' @('') '--model sonnet --verbose' '--verbose'
    Check 'with arguments: no question' ($out -notmatch 'Conversation \(|Models \(')
    Test-Chat 'with --continue' @('') "--model gpt-last --resume $first" '--continue'
    Test-Chat 'c in an empty folder starts a new one' @($empty, '', 'c') '--model sonnet'
    Check 'c in an empty folder says so' ($out -match 'No conversation in this folder yet')
    Test-Chat '-c alone in an empty folder' @($empty) '--model sonnet' '-c'
    Test-Chat '--continue with more arguments is kept' @($empty) '--model sonnet --continue --verbose' '--continue --verbose'
    Test-Chat '1 means Codex' @('', '1', '') '--model sonnet'
    Test-Chat '2 means Claude: no model is set' @('', '2', '') ''
    Check 'Claude gets quiet view, not the bridge' ((Get-SessionBridge) -ceq 'base= added=4' -and
        (Get-SessionView) -ceq 'settings=quiet-settings.json todo=1 told=True') "$(Get-SessionBridge) $(Get-SessionView)"
    Test-Chat 'Claude, continue' @('', '2', 'c') '--continue'
    Test-Chat 'Claude, pick from the list' @('', '"2"', 'r') '--resume'
    Test-Chat 'Claude, continue in an empty folder' @($empty, '2', 'c') ''
    Test-Chat 'another models answer asks again' @('', '0', 'claude', '2', '') ''
    Check 'the menu names FreeRouter, not the routers behind it' ($out -match 'F = FreeRouter' -and
        $out -notmatch 'FreeLLMAPI|OmniRoute')
    Check 'no delete is offered on Claude' ($out -notmatch 'also delete')
    Set-Content -Encoding ascii "$base\auth\default-models.json" '{"codex": "gpt-mine", "claude": "claude-mine"}'
    Test-Chat 'Codex starts on its default model' @('', '1', '') '--model gpt-mine'
    Test-Chat 'Claude starts on its default model' @('', '2', '') '--model claude-mine'
    Test-Chat 'a continued Claude conversation keeps its own' @('', '2', 'c') '--continue'
    Remove-Item "$base\auth\default-models.json"
    Test-Chat 'Codex, new conversation' @('', '1', '') '--model sonnet'
    Check 'a Codex list offers delete' ($out -match 'pick from a list, also delete')
    Set-Content -Encoding ascii "$tool\tools\router-setup.ps1" '"router setup reached"'
    Invoke-Bat 'setup.bat' @('6', 'x')
    Check 'setup option 6 opens router setup' ($out -match 'router setup reached')
    Invoke-Bat 'setup.bat' @('') 'routers'
    Check 'setup routers opens router setup' ($out -match 'router setup reached')
    Test-Chat 'Claude in a tab' @('', '2', 'c') '--continue' '--in-tab'
    # The notice when a conversation goes over to the other models. The conversation of "work" is a GPT one.
    $notice = 'The last answer in this conversation came from'
    Test-Chat 'Codex on a Codex conversation' @('', '', 'c') "--model gpt-last --resume $first"
    Check 'same models: no notice' ($out -notmatch $notice)
    Test-Chat 'Claude on a Codex conversation' @('', '2', 'c') '--continue'
    Check 'says it goes over to Claude' ($out -match "$notice Codex\. It continues on Claude\.")
    Test-Chat 'a new conversation' @('', '2', '') ''
    Check 'new conversation: no notice' ($out -notmatch $notice)
    [IO.File]::AppendAllText("$conversations\11111111-1111-1111-1111-111111111111.jsonl",
        '{"type":"assistant","message":{"model":"claude-last","content":[]}}' + "`n" +
        '{"type":"assistant","message":{"model":"<synthetic>","content":[]}}' + "`n", $utf8)
    Test-Chat 'Codex after Claude: the last GPT model' @('', '', 'c') "--model gpt-last --resume $first"
    Check 'says it goes over to Codex' ($out -match "$notice Claude\. It continues on Codex\.")
    Test-Chat 'Claude after Claude' @('', '2', 'c') '--continue'
    Check 'Claude after Claude: no notice' ($out -notmatch $notice)
    Test-Chat '--resume with an id says it too' @('') `
        '--model gpt-last --resume 11111111-1111-1111-1111-111111111111' '--resume 11111111-1111-1111-1111-111111111111'
    Check '--resume with an id: notice' ($out -match "$notice Claude")
    Test-Chat '--plain as an argument' @('') '--continue' '--plain --continue'
    # The list: only conversations that a GPT model started.
    $listed = (New-Item -ItemType Directory -Path (Join-Path $base 'listed (3)')).FullName
    $folder = "$base\config\projects\$($listed -replace '[^A-Za-z0-9]', '-')"
    New-Item -ItemType Directory -Force $folder | Out-Null
    function Save-Conversation([string]$id, [int]$age, [string[]]$lines) {
        $path = "$folder\$id.jsonl"
        [IO.File]::WriteAllText($path, ($lines -join "`n") + "`n", $utf8)
        (Get-Item $path).LastWriteTime = (Get-Date).AddMinutes(-$age)
    }
    function Get-Answer([string]$model) { '{"type":"assistant","message":{"model":"' + $model + '","content":[]}}' }
    $titled = '22222222-2222-2222-2222-222222222222'
    $switched = '33333333-3333-3333-3333-333333333333'
    Save-Conversation $titled 30 '{"type":"last-prompt","lastPrompt":"the last prompt"}', (Get-Answer 'gpt-old'),
        '{"type":"ai-title","aiTitle":"Own title"}', '{"type":"custom-title","customTitle":"Renamed \u001b[31mred"}'
    Save-Conversation $switched 10 (Get-Answer '<synthetic>'), (Get-Answer 'gpt-start'), (Get-Answer 'claude-later'),
        '{"type":"user","message":{"content":"say \"type\":\"ai-title\""}}', '{"type":"last-prompt","lastPrompt":"caf\u00e9 plan"}'
    Save-Conversation '44444444-4444-4444-4444-444444444444' 5 (Get-Answer 'claude-first'), (Get-Answer 'gpt-later'),
        '{"type":"ai-title","aiTitle":"Started on Claude"}'
    Save-Conversation '55555555-5555-5555-5555-555555555555' 1 '{"type":"ai-title","aiTitle":"Never answered"}'
    Test-Chat 'list: number 1 is the newest bridge conversation' @($listed, '', 'r', '1') "--model gpt-start --resume $switched"
    Check 'list shows the first prompt without a title' ($out -match '1  \d{4}-\d\d-\d\d \d\d:\d\d  say "type":"ai-title"')
    Check 'list shows the given name, without control characters' (
        $out -match '2  .{16}  Renamed \[31mred' -and -not $out.Contains([string][char]27) -and $out -notmatch 'Own title')
    Check 'list leaves out the others' ($out -notmatch 'Started on Claude|Never answered|  3  ')
    Check 'a switched conversation says so' ($out -match "$notice Claude")
    Test-Chat 'list: number 2' @($listed, '', 'r', '2') "--model gpt-old --resume $titled"
    Test-Chat 'list: Enter starts a new conversation' @($listed, '', 'r', '') '--model sonnet'
    Test-Chat 'list: a wrong number asks again' @($listed, '', 'r', '0', '9', 'x', '2') "--model gpt-old --resume $titled"
    Test-Chat 'list: no input left starts a new one' @($listed, '', 'r') '--model sonnet'
    Test-Chat 'c takes the newest bridge conversation, not the newest one' @($listed, '', 'c') `
        "--model gpt-start --resume $switched"
    Check 'c shows no list' ($out -notmatch 'Number \(')
    Test-Chat 'Claude, c: Claude Code picks the newest one' @($listed, '2', 'c') '--continue'
    $claudeOnly = (New-Item -ItemType Directory -Path (Join-Path $base 'claude only (4)')).FullName
    $folder = "$base\config\projects\$($claudeOnly -replace '[^A-Za-z0-9]', '-')"
    New-Item -ItemType Directory -Force $folder | Out-Null
    Save-Conversation '66666666-6666-6666-6666-666666666666' 1 (Get-Answer 'claude-first')
    Test-Chat 'c without a bridge conversation starts a new one' @($claudeOnly, '', 'c') '--model sonnet'
    Check 'c says there is none' ($out -match 'No conversation of this folder started on the bridge')
    Save-Folder $listed
    Test-Chat '--continue as an argument takes the bridge one' @('') "--model gpt-start --resume $switched" '--continue'
    Test-Chat '--resume as an argument shows the list' @('', '1') "--model gpt-start --resume $switched" '--resume'
    Test-Chat 'Claude keeps its own list' @('', '2', 'r') '--resume'
    Test-Chat 'a folder without bridge conversations' @($empty, '', 'r') '--model sonnet'
    Check 'it says there is none' ($out -match 'No conversation of this folder started on the bridge')
    Save-Folder $work
    $env:PLAIN = '--plain'
    Test-Chat 'an inherited PLAIN variable is ignored' @('') '--model sonnet --verbose' '--verbose'
    $env:CHAT = '--resume'
    Test-Chat 'an inherited CHAT variable is ignored' @('') '--model sonnet --verbose' '--verbose'

    # Delete from the list. Bridge conversations here, newest first: $switched, then $titled.
    Save-Folder $listed
    # "$folder" names the last folder made above, so the path of "listed" is built again.
    $mine = "$base\config\projects\$($listed -replace '[^A-Za-z0-9]', '-')"
    $gone = "$mine\$titled.jsonl"
    $beside = "$mine\$titled"
    New-Item -ItemType Directory -Force "$beside\subagents" | Out-Null
    [IO.File]::WriteAllText("$beside\subagents\a.jsonl", 'x', $utf8)
    $others = @(Get-ChildItem "$mine\*.jsonl" | Where-Object { $_.BaseName -notin $titled, $switched }).Count
    Test-Chat 'delete: Enter at the question keeps it' @('', '', 'r', 'd2', '', '2') "--model gpt-old --resume $titled"
    Check 'delete: says it kept it' ($out -match 'Kept\.')
    Test-Chat 'delete: no input left keeps it' @('', '', 'r', 'd2') '--model sonnet'
    Check 'delete: files are still there' ((Test-Path $gone) -and (Test-Path $beside))
    # A session record with the number of a running process: this one.
    New-Item -ItemType Directory -Force "$base\config\sessions" | Out-Null
    [IO.File]::WriteAllText("$base\config\sessions\$PID.json", "{`"pid`":$PID,`"sessionId`":`"$titled`"}", $utf8)
    Test-Chat 'delete: an open conversation stays' @('', '', 'r', 'd2', 'y', '') '--model sonnet'
    Check 'delete: says it is open' ($out -match 'open in a running session' -and (Test-Path $gone))
    [IO.File]::WriteAllText("$base\config\sessions\$PID.json", "{`"pid`":999999999,`"sessionId`":`"$titled`"}", $utf8)
    Test-Chat 'delete: a wrong number asks again' @('', '', 'r', 'd9', 'd', '') '--model sonnet'
    Check 'delete: nothing removed by that' (Test-Path $gone)
    Test-Chat 'delete: y removes it, the list stays' @('', '', 'r', 'D 2', 'Y', '1') "--model gpt-start --resume $switched"
    Check 'delete: transcript and its folder are gone' (-not (Test-Path $gone) -and -not (Test-Path $beside) -and
        $out -match 'Deleted\.')
    Test-Chat 'delete the last one: a new conversation' @('', '', 'r', 'd1', 'y') '--model sonnet'
    Check 'delete: the other conversations are untouched' (-not (Test-Path "$mine\$switched.jsonl") -and
        @(Get-ChildItem "$mine\*.jsonl").Count -eq $others -and $others -gt 0)

    # Quiet view off and on again: the menu and "setup.bat view".
    Invoke-Bat 'setup.bat' @('5', 'x')
    Check 'menu option 5 switches quiet view off' ((Test-Path "$tool\.fullview") -and $out -match 'now on' -and
        $out -match 'Quiet view is off')
    Test-Chat 'full view, Codex: arguments unchanged' @('') '--model sonnet'
    Check 'full view, Codex: mods, effort and bridge settings' ((Get-SessionBridge) -match ' added=4$' -and
        (Get-SessionView) -ceq 'settings=bridge-settings.json todo=1 told=False') "$(Get-SessionBridge) $(Get-SessionView)"
    Test-Chat 'full view, Claude: arguments unchanged' @('', '2') ''
    Check 'full view, Claude gets mods and effort, no settings' ((Get-SessionBridge) -ceq 'base= added=3' -and
        (Get-SessionView) -ceq 'settings= todo=1 told=False') "$(Get-SessionBridge) $(Get-SessionView)"
    Invoke-Bat 'setup.bat' @('Q')
    Check 'menu shows that quiet view is off' ($out -match 'now off')
    Invoke-Bat 'setup.bat' @('') 'view'
    Check 'setup view switches quiet view on again' (-not (Test-Path "$tool\.fullview") -and
        $out -match 'Quiet view is on')
    Test-Chat 'own settings and instruction replace quiet ones' @('') `
        '--model sonnet' '--settings=own.json --append-system-prompt=own'
    Check 'nothing of quiet view is added over them' ((Get-SessionBridge) -match ' added=4$' -and
        (Get-SessionView) -ceq 'settings=--settings=own.json todo=1 told=False') "$(Get-SessionBridge) $(Get-SessionView)"
    Test-Chat 'an own effort replaces the default' @('') '--model sonnet --effort high' '--effort high'
    Check 'no second effort is added' ((Get-SessionBridge) -match ' added=3$') (Get-SessionBridge)

    # The provider mod's script starts a bridge that is not running: here a setup.bat that only leaves a mark.
    Copy-Item "$tool\setup.bat" "$base\setup.keep"
    Set-Content -Encoding ascii "$tool\setup.bat" @('@echo off', 'echo %* [%ANTHROPIC_AUTH_TOKEN%]>"%~dp0started.txt"')
    $env:ANTHROPIC_AUTH_TOKEN = 'a-router-key'
    $env:BRIDGE_PORT = '29902'  # nothing answers here: the fake bridge of these checks is on the other port
    $answer = [string](powershell -NoProfile -ExecutionPolicy Bypass -File "$tool\tools\switch-provider.ps1" codex -Wait 3)
    $env:BRIDGE_PORT = $port
    $env:ANTHROPIC_AUTH_TOKEN = $null
    Copy-Item "$base\setup.keep" "$tool\setup.bat" -Force
    $mark = [string](Get-Content "$tool\started.txt" -ErrorAction SilentlyContinue)
    Check 'switching to Codex starts a bridge without the key' ($mark -ceq 'start []') $mark
    Check 'a bridge that stays down is reported' ($answer -match 'the bridge did not start') $answer

    # "/bridge" without Windows Terminal: cli.bat, here one that only leaves a mark, in a window of its own.
    Copy-Item "$tool\cli.bat" "$base\cli.keep"
    Set-Content -Encoding ascii "$tool\cli.bat" @('@echo off', 'set "TO=%~dp0opened.txt"', 'cd >"%TO%"',
        'echo args=[%*]>>"%TO%"', 'if "%ANTHROPIC_AUTH_TOKEN%"=="a-router-key" echo leaked key>>"%TO%"',
        'if defined CLAUDECODE echo leaked session>>"%TO%"',
        'if defined CLAUDE_CODE_BRIDGE_PROVIDER echo leaked provider>>"%TO%"',
        'if defined CLAUDE_CONFIG_DIR echo config kept>>"%TO%"', 'echo done>>"%TO%"')
    $env:ANTHROPIC_AUTH_TOKEN = 'a-router-key'
    $env:CLAUDECODE = '1'
    $env:CLAUDE_CODE_BRIDGE_PROVIDER = 'deepseek'
    Push-Location -LiteralPath $work
    try { powershell -NoProfile -ExecutionPolicy Bypass -File "$tool\tools\new-session.ps1" } finally { Pop-Location }
    for ($i = 0; $i -lt 40; $i++) {
        if ((Get-Content "$tool\opened.txt" -ErrorAction SilentlyContinue | Select-Object -Last 1) -eq 'done') { break }
        Start-Sleep -Milliseconds 250
    }
    $mark = @(Get-Content "$tool\opened.txt" -ErrorAction SilentlyContinue) -join ' | '
    Check '/bridge starts cli.bat in the folder, with a clean start' (
        $mark -ceq "$work | args=[] | config kept | done") $mark

    # With Windows Terminal: only the command line is recorded, so nothing opens.
    $odd = (New-Item -ItemType Directory -Path (Join-Path $base 'semi;colon & (5)')).FullName
    # A file: PowerShell 5.1 would lose the quotes of a "-Command" text.
    Set-Content -Encoding ascii "$base\fake-wt.ps1" @('function wt {}',
        'function Start-Process($FilePath, $ArgumentList) { "$FilePath $ArgumentList" }',
        "Set-Location -LiteralPath '$odd'", "& '$tool\tools\new-session.ps1'")
    $line = [string](powershell -NoProfile -ExecutionPolicy Bypass -File "$base\fake-wt.ps1")
    $escaped = $odd.Replace(';', '\;')
    Check '/bridge opens a tab as cli.bat does' ($line -ceq ("wt -w claude-bridge new-tab --title ""Claude Code"" " +
        "-d ""$escaped"" cmd /c call ""$tool\cli.bat"" --in-tab")) $line
    $env:ANTHROPIC_AUTH_TOKEN = $null
    $env:CLAUDECODE = $null
    $env:CLAUDE_CODE_BRIDGE_PROVIDER = $null
    Copy-Item "$base\cli.keep" "$tool\cli.bat" -Force
}
catch { $script:failed++; "FAIL: $_ $($_.ScriptStackTrace)" }
finally {
    if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force }
    Close-Sandbox
}
exit [int]($script:failed -gt 0)
