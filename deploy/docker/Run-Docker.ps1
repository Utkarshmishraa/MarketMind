[CmdletBinding()]
param(
    [ValidateSet('up', 'down', 'build', 'ps', 'logs')]
    [string]$Action = 'up',
    [ValidateSet('', 'live', 'dev')]
    [string]$MachineRole = '',
    # T-760: this host's Kite redirect URL (registered in the Kite developer app). Saved under local-data, outside Git,
    # and reused by later runs; when never set, Settings shows NOT CONFIGURED.
    [string]$KiteRedirectUrl = '',
    # T-791: rebuild and recreate only these Compose services (e.g. -Service orchestrator). The others keep running,
    # so a market-hours fix does not restart the signal engine (minutes of warm-up without stock prices).
    [ValidateSet('client', 'athena', 'orchestrator', 'tracker', 'insight-data', 'signal-engine', 'scheduler')]
    [string[]]$Service = @()
)

$ErrorActionPreference = 'Stop'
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
        # The UI's development and UX review pages need the shared board and
        # reviewed UX register/specs. Keep all other root docs, screenshots,
        # design canvases and machine-local data out of the Docker build context.
        $runtimeDocs = @(& git -C $repoRoot ls-tree -r --name-only $sha -- docs/BOARD.md docs/designs)
        if ($LASTEXITCODE -ne 0) { throw 'Could not inspect approved runtime documentation paths' }
        $runtimeDocs = @($runtimeDocs | Where-Object {
            $_ -eq 'docs/BOARD.md' -or
            $_ -eq 'docs/designs/ux-register.json' -or
            $_ -match '^docs/designs/[^/]+\.md$' -or
            $_ -eq 'docs/designs/design-system/tokens.json'
        })
        $archivePaths = @('mia') + $runtimeDocs
        & git -C $repoRoot archive --format=tar "--output=$archivePath" $sha -- $archivePaths
        if ($LASTEXITCODE -ne 0) { throw 'git archive failed' }
        & tar.exe -xf $archivePath -C $contextRoot
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $miaContext)) {
            throw 'Could not unpack the committed MIA build context'
        }
        $miaDocs = Join-Path $miaContext 'docs'
        New-Item -ItemType Directory -Path $miaDocs -Force | Out-Null
        if (Test-Path -LiteralPath (Join-Path $contextRoot 'docs\BOARD.md')) {
            Copy-Item -LiteralPath (Join-Path $contextRoot 'docs\BOARD.md') -Destination $miaDocs -Force
        }
        if (Test-Path -LiteralPath (Join-Path $contextRoot 'docs\designs')) {
            Copy-Item -LiteralPath (Join-Path $contextRoot 'docs\designs') -Destination $miaDocs -Recurse -Force
        }
        if (-not (Test-Path -LiteralPath (Join-Path $miaDocs 'designs\ux-register.json'))) {
            throw 'Docker context is missing the committed UX register'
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
$env:MARKETMIND_ROLE = $MachineRole
$dataRoot = Join-Path $repoRoot 'local-data\docker'
New-Item -ItemType Directory -Path $dataRoot -Force | Out-Null
$dataRoot = (Resolve-Path -LiteralPath $dataRoot).Path
$requiredDataDirs = @(
    'client-cache', 'athena-state', 'athena-candles', 'insight-session',
    'orchestrator-state', 'tracker-state', 'insight-data-state', 'replay-data', 'kite-limiter'
)
foreach ($name in $requiredDataDirs) {
    New-Item -ItemType Directory -Path (Join-Path $dataRoot $name) -Force | Out-Null
}
# Compose bind-mounts these folders directly from the Windows checkout. Runtime data,
# historical Kite candles and the server-side Kite session never live in container layers.
$env:MARKETMIND_DATA_ROOT = $dataRoot.Replace('\', '/')
$redirectFile = Join-Path $dataRoot 'kite-redirect-url'
if ($KiteRedirectUrl) {
    # Same rule as run-docker.sh: https://<host>/kite-callback, or http only on this machine.
    $validRedirect = ($KiteRedirectUrl -match '^https://[A-Za-z0-9.-]+(:[0-9]+)?/kite-callback/?$') -or
        ($KiteRedirectUrl -match '^http://(localhost|127\.0\.0\.1)(:[0-9]+)?/kite-callback/?$')
    if (-not $validRedirect) { throw "Kite redirect must be https://<host>/kite-callback (http only for localhost), got '$KiteRedirectUrl'" }
    Set-Content -LiteralPath $redirectFile -Value $KiteRedirectUrl -NoNewline
}
$env:MARKETMIND_KITE_REDIRECT_URL = ''
if (Test-Path -LiteralPath $redirectFile) { $env:MARKETMIND_KITE_REDIRECT_URL = (Get-Content -LiteralPath $redirectFile -Raw).Trim() }
Push-Location $PSScriptRoot
try {
    $dockerArgs = @('compose', '--project-name', 'marketmind-local', '--file', 'compose.yaml')
    switch ($Action) {
        'up' {
            & docker @dockerArgs build @Service
            if ($LASTEXITCODE -ne 0) { throw 'docker compose build failed' }
            if ($Service.Count -gt 0) {
                $dockerArgs += @('up', '--detach', '--no-build', '--no-deps') + $Service
                Write-Host "Recreating only: $($Service -join ', '); the other services keep their running version." -ForegroundColor Yellow
            } else {
                $dockerArgs += @('up', '--detach', '--no-build', '--remove-orphans')
            }
        }
        'down' { $dockerArgs += @('down', '--remove-orphans') }
        'build' { $dockerArgs += @('build') }
        'ps' { $dockerArgs += @('ps') }
        'logs' { $dockerArgs += @('logs', '--follow') }
    }
    & docker @dockerArgs
    if ($LASTEXITCODE -ne 0) { throw "docker compose $Action failed with exit code $LASTEXITCODE" }
    if ($Action -eq 'up') {
        Write-Host 'Docker/main URL: http://localhost:3300 (develop remains on localhost:3000)' -ForegroundColor Green
        Write-Host 'Tailnet URL: run tailscale serve --bg http://127.0.0.1:3300, then tailscale serve status.' -ForegroundColor Cyan
        if (-not $env:MARKETMIND_KITE_REDIRECT_URL) {
            Write-Host 'Kite redirect not set: Settings shows NOT CONFIGURED. Rerun with -KiteRedirectUrl https://<tailnet name>/kite-callback.' -ForegroundColor Yellow
        }
    }
} finally {
    Pop-Location
}
