# The API-key providers of providers.json, in file order: they work like routers. "auth" says where the key goes:
# "token" to Claude Code as a bearer token, "api_key" to Claude Code as ANTHROPIC_API_KEY, "bridge" to the bridge
# only, which serves the provider under /<id>/v1/messages.
function Get-ApiProviders {
    $found = [ordered]@{}
    try {
        $table = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot '..\providers.json') -ErrorAction Stop |
            ConvertFrom-Json
    }
    catch { return $found }
    foreach ($property in $table.PSObject.Properties) {
        $entry = $property.Value
        if ($property.Name -cmatch '^[a-z][a-z0-9-]*$' -and $entry.name -is [string] -and $entry.auth -cin 'token', 'api_key', 'bridge') {
            $found[$property.Name] = $entry
        }
    }
    $found
}
