# Updates this folder to the latest GitHub release of ClaudeBridge.
# Git checkout: fast-forward to the release tag (refuses with local changes).
# Zip install: download the release zip and copy it over this folder; models.json, .defaultfolder and .venv are not in it and stay.
# -Check only reports. Exit code 0: up to date or updated, 1: failed, 2: -Check found a newer release.
param([switch]$Check)
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$repo = 'ScutiModelEngines/ClaudeBridge'
$root = Split-Path $PSScriptRoot

# Last resort: the browser may get through where the scripts do not. Open the link, wait for the file in Downloads.
function Wait-BrowserDownload([string]$url, [string]$path, [int]$seconds = 180) {
    $name = ($url -split '/')[-1]
    # The Downloads folder can be moved: ask Windows where it is.
    $folder = try { (New-Object -ComObject Shell.Application).NameSpace('shell:Downloads').Self.Path } catch { $null }
    if (-not $folder) { $folder = Join-Path $env:USERPROFILE 'Downloads' }
    # A browser renames a repeat download to "name (1).zip": match the new file by pattern.
    $pattern = [IO.Path]::GetFileNameWithoutExtension($name) + '*.zip'
    $since = Get-Date
    Write-Host "Opening your browser to download $name. Save it to Downloads; this waits up to $seconds seconds."
    Start-Process $url
    $stop = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $stop) {
        $found = Get-ChildItem -LiteralPath $folder -Filter $pattern -ErrorAction SilentlyContinue |
            Where-Object { $_.LastWriteTime -ge $since.AddSeconds(-5) } | Sort-Object LastWriteTime | Select-Object -Last 1
        if ($found) {
            Start-Sleep -Seconds 1
            Copy-Item $found.FullName $path -Force
            return $true
        }
        Start-Sleep -Seconds 1
    }
    $false
}

# A proxy may refuse one download client and accept another: try Invoke-WebRequest, then BITS, then curl.exe, then the browser.
function Get-File([string]$url, [string]$path) {
    $errors = @()
    # Use the Windows sign-in for a proxy that asks for it.
    try { [Net.WebRequest]::DefaultWebProxy.Credentials = [Net.CredentialCache]::DefaultCredentials } catch { }
    try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 120 -UserAgent 'claude-bridge-update' -Uri $url -OutFile $path; return }
    catch { $errors += "Invoke-WebRequest: $($_.Exception.Message)" }
    try { Start-BitsTransfer -Source $url -Destination $path -ErrorAction Stop; return }
    catch { $errors += "BITS: $($_.Exception.Message)" }
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl) {
        & $curl.Source -fsSL --max-time 120 -o $path $url
        if ($LASTEXITCODE -eq 0) { return }
        $errors += "curl.exe: exit code $LASTEXITCODE"
    }
    Write-Host "Scripts could not download the zip. $($errors -join ' | ')"
    if (Wait-BrowserDownload $url $path) { return }
    throw "Could not download the zip. A proxy or firewall may block scripts. Download it in a browser instead: $url"
}

function Get-Version([string]$path) {
    $match = Select-String -Path $path -Pattern '^version\s*=\s*"([^"]+)"' | Select-Object -First 1
    if (-not $match) { throw "No version in $path" }
    [version]$match.Matches[0].Groups[1].Value
}

try {
    $installed = Get-Version (Join-Path $root 'pyproject.toml')
    $release = Invoke-RestMethod -TimeoutSec 20 -Headers @{ 'User-Agent' = 'claude-bridge-update' } `
        -Uri "https://api.github.com/repos/$repo/releases/latest"
    $tag = [string]$release.tag_name
    if ($tag -notmatch '^v(\d+(\.\d+){1,3})$') { throw "Unexpected release tag: $tag" }
    $latest = [version]$Matches[1]

    if ($latest -le $installed) { Write-Host "Up to date (version $installed)."; exit 0 }
    Write-Host "New release $tag (installed: $installed)."
    if ($Check) { exit 2 }

    if (Test-Path (Join-Path $root '.git')) {
        if (git -C $root status --porcelain --untracked-files=no) {
            throw 'This checkout has local changes. Commit or stash them, then update again.'
        }
        git -C $root fetch origin "refs/tags/${tag}:refs/tags/${tag}"
        if ($LASTEXITCODE) { throw 'git fetch failed.' }
        git -C $root merge --ff-only $tag
        if ($LASTEXITCODE) { throw "Cannot fast-forward to ${tag}: this branch has its own commits." }
    }
    else {
        $asset = @($release.assets) | Where-Object { $_.name -like 'ClaudeBridge-*.zip' } | Select-Object -First 1
        if (-not $asset) { throw "Release $tag has no zip." }
        $url = [string]$asset.browser_download_url
        if (-not $url.StartsWith("https://github.com/$repo/")) { throw "Unexpected download address: $url" }
        $work = Join-Path ([IO.Path]::GetTempPath()) ("claude-bridge-update-" + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory $work | Out-Null
        try {
            $zip = Join-Path $work 'release.zip'
            Get-File $url $zip
            $files = Join-Path $work 'files'
            Expand-Archive -LiteralPath $zip -DestinationPath $files
            if (-not (Test-Path (Join-Path $files 'pyproject.toml'))) { throw 'The zip is not a ClaudeBridge release.' }
            Copy-Item -Path (Join-Path $files '*') -Destination $root -Recurse -Force
            # Built web files carry a hash in their name, so each release leaves the previous ones behind.
            $web = Join-Path $root 'web'
            Get-ChildItem -LiteralPath $web -Recurse -File |
                Where-Object { -not (Test-Path -LiteralPath (Join-Path $files ('web' + $_.FullName.Substring($web.Length)))) } |
                Remove-Item -Force
        }
        finally { Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue }
    }
    # The files of the old layout: run.bat became cli.bat, web.bat and update.bat.
    $old = Join-Path $root 'run.bat'
    if ((Test-Path $old) -and (Test-Path (Join-Path $root 'cli.bat'))) { Remove-Item -LiteralPath $old -Force }
    Write-Host "Updated to $tag. A running bridge keeps its old code until it is restarted (web UI: Stop bridge, then web.bat)."
}
catch {
    $why = if ($_.Exception.Message -match '404') { 'No release is published yet.' } else { $_.Exception.Message }
    Write-Host "Update failed: $why"
    exit 1
}
