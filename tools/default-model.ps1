# The model a new session of a provider starts on, set in the web UI's Connections modal; nothing when none is saved.
# Same file and rules as src/default_models.py.
param([Parameter(Mandatory)][string]$Provider)
$folder = if ($env:BRIDGE_AUTH_DIR) { $env:BRIDGE_AUTH_DIR } else { Join-Path $env:USERPROFILE '.claude-bridge' }
$path = Join-Path $folder 'default-models.json'
if (-not (Test-Path $path)) { return }
try { $model = (Get-Content -Raw -Encoding UTF8 $path | ConvertFrom-Json).$Provider } catch { return }
if ($model -is [string] -and $model -cmatch '^[A-Za-z0-9~@][A-Za-z0-9._:/@\[\]~+-]{0,199}$') { return $model }
