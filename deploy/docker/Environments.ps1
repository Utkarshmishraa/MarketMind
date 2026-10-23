#Requires -Version 5.1
# T-1575 (owner 24 Oct: one localhost and one prod env): the two environments come from ONE list,
# deploy/docker/environments.json (url, port, name = compose project and container/volume prefix, image tag, Kite login,
# market source, data folder). Dot-source this file; every PowerShell script reads the environments through it.
function Get-MmEnvironment {
    param([ValidateSet('prod', 'dev')] [string]$Name = 'prod')
    $all = (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'environments.json') -Raw | ConvertFrom-Json).environments
    return $all.$Name
}
