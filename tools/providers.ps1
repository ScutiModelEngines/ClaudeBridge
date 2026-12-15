# The API-key providers of providers.json, in file order: they work like routers. Only "token" sign-in is supported here.
function Get-ApiProviders {
    $found = [ordered]@{}
    try {
        $table = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot '..\providers.json') -ErrorAction Stop |
            ConvertFrom-Json
    }
    catch { return $found }
    foreach ($property in $table.PSObject.Properties) {
        $entry = $property.Value
        if ($property.Name -cmatch '^[a-z][a-z0-9-]*$' -and $entry.name -is [string] -and $entry.auth -ceq 'token') {
            $found[$property.Name] = $entry
        }
    }
    $found
}
