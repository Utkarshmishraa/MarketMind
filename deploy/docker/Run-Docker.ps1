[CmdletBinding()]
param(
    [ValidateSet('up', 'down', 'build', 'ps', 'logs')]
    [string]$Action = 'up',
    [ValidateRange(1, 65535)]
    [int]$Port = 3300,
    [string]$BindAddress = '127.0.0.1'
)

$ErrorActionPreference = 'Stop'
$parsedBindAddress = $null
try {
    $parsedBindAddress = [System.Net.IPAddress]::Parse($BindAddress)
} catch {
    throw 'BindAddress must be an IPv4 address assigned to this Windows PC.'
}
if ($parsedBindAddress.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork -or
    $parsedBindAddress.Equals([System.Net.IPAddress]::Any)) {
    throw 'BindAddress must be a specific IPv4 address; wildcard binding is not allowed.'
}
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$sha = (& git -C $repoRoot rev-parse --verify HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $sha -notmatch '^[0-9a-f]{40}$') {
    throw 'Could not identify the committed source revision. Commit the Docker setup before building.'
}

$trackedPaths = @(& git -C $repoRoot ls-tree -r --name-only $sha -- mia)
if ($LASTEXITCODE -ne 0) { throw 'Could not inspect committed source paths' }
$unsafePath = $trackedPaths | Where-Object {
    (($_ -match '(^|/)\.env($|\.)') -and ($_ -notmatch '(^|/)\.env\.example$')) -or
    ($_ -match '\.(sqlite|sqlite3|db|pem|key)$')
} | Select-Object -First 1
if ($unsafePath) { throw 'Refusing to build: committed MIA source contains a credential or runtime-state file path.' }

$contextBase = Join-Path $PSScriptRoot '.docker-context'
$contextRoot = Join-Path $contextBase $sha
$miaContext = Join-Path $contextRoot 'mia'
if (-not (Test-Path -LiteralPath $miaContext)) {
    New-Item -ItemType Directory -Path $contextRoot -Force | Out-Null
    $archivePath = Join-Path $contextRoot 'source.tar'
    try {
        & git -C $repoRoot archive --format=tar "--output=$archivePath" $sha -- mia
        if ($LASTEXITCODE -ne 0) { throw 'git archive failed' }
        & tar.exe -xf $archivePath -C $contextRoot
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $miaContext)) {
            throw 'Could not unpack the committed MIA build context'
        }
        Set-Content -LiteralPath (Join-Path $contextRoot '.source-sha') -Value $sha -NoNewline
    } finally {
        if (Test-Path -LiteralPath $archivePath) { Remove-Item -LiteralPath $archivePath }
    }
}
if (-not (Test-Path -LiteralPath (Join-Path $contextRoot '.source-sha'))) {
    throw "Docker context is incomplete at $contextRoot; preserve it for inspection and choose a new source commit."
}
$contextSha = (Get-Content -LiteralPath (Join-Path $contextRoot '.source-sha') -Raw).Trim()
if ($contextSha -ne $sha) { throw 'Docker context source SHA does not match HEAD' }

$env:MARKETMIND_DOCKER_CONTEXT = "./.docker-context/$sha"
$env:MARKETMIND_BUILD_SHA = $sha.Substring(0, 8)
$env:MARKETMIND_DOCKER_PORT = [string]$Port
$env:MARKETMIND_DOCKER_BIND = $parsedBindAddress.ToString()
Push-Location $PSScriptRoot
try {
    $dockerArgs = @('compose', '--project-name', 'marketmind-local', '--file', 'compose.yaml')
    switch ($Action) {
        'up' { $dockerArgs += @('up', '--build', '--detach') }
        'down' { $dockerArgs += @('down') }
        'build' { $dockerArgs += @('build') }
        'ps' { $dockerArgs += @('ps') }
        'logs' { $dockerArgs += @('logs', '--follow') }
    }
    & docker @dockerArgs
    if ($LASTEXITCODE -ne 0) { throw "docker compose $Action failed with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}
