[CmdletBinding()]
param(
    # T-1172: ai-on / ai-off start and stop only the on-demand AI services (compose profile 'ai'); scripts/mm.ps1 ai on|off
    [ValidateSet('up', 'down', 'build', 'ps', 'logs', 'aiad-token', 'snapshot', 'ai-on', 'ai-off')]
    [string]$Action = 'up',
    [ValidateSet('', 'live', 'dev')]
    [string]$MachineRole = '',
    # T-760: this host's Kite redirect URL (registered in the Kite developer app). Saved under local-data, outside Git,
    # and reused by later runs; when never set, Settings shows NOT CONFIGURED.
    [string]$KiteRedirectUrl = '',
    # T-791: rebuild and recreate only these Compose services (e.g. -Service decisions). The others keep running,
    # so a market-hours fix does not restart the signal engine (minutes of warm-up without stock prices).
    # T-1201 (owner 21 Oct): role names, the same as the container names (T-972)
    [ValidateSet('web', 'server', 'decisions', 'trades', 'market-data', 'live-signals', 'jobs', 'ai')]
    [string[]]$Service = @(),
    # T-814: -Action snapshot without rebuilding the Orchestrator image (the nightly task snapshots with the running image)
    [switch]$NoBuild,
    # R-106 (owner 17 Oct): build and deploy exactly this commit (the one the full release gate passed), not whatever
    # HEAD is now. Default: HEAD.
    [string]$Ref = '',
    # T-1130 (owner 20 Oct: "keeping other systems running so we don't lose market data at any cost"): on a trading day
    # 08:45-15:45 IST a full up/build/down and any rebuild of the capture services are refused; one named service may be
    # hotfixed. -AllowInSession overrides for an emergency the owner asked for. -Now tests the rule at a given time.
    [switch]$AllowInSession,
    [string]$Now = '',
    # T-1137 (owner 20 Oct: "localhost for you and production docker build for me to debug"): 'dev' is a second, separate
    # stack: project marketmind-dev, web on 127.0.0.1:3400, data in local-data\docker-dev, image tag 'dev' (never
    # production's images), MARKETMIND_ROLE=dev so the server refuses Kite login/keys/token exchange (T-490), no jobs service
    # and no AIAD. Its market data is REPLAY by default (owner decision 20 Oct; no second Kite key).
    [ValidateSet('prod', 'dev')]
    [string]$Stack = 'prod',
    # T-1137: with -Stack dev, read production's live market data read-only (compose.dev-mirror.yaml); default replay
    [switch]$Mirror,
    # T-1137: refresh the dev stack's copy of production's recorded sessions (made automatically on its first start)
    [switch]$ReseedReplay,
    # T-1258 (owner 22 Oct): this host's AI mode and news writer, saved under local-data and reused (AiMode.ps1).
    # always = ai runs with the stack (internet egress for news, required service); on-demand (default) = T-1172 profile.
    [ValidateSet('', 'always', 'on-demand')]
    [string]$AiMode = '',
    [ValidateSet('', 'aiad', 'server')]
    [string]$NewsWriter = '',
    # T-1416 (owner 22 Oct: instant rollback): when every image of this commit exists as marketmind/<service>:<sha8>,
    # retag them :prod and start them without a build (scripts/mm.ps1 rollback and the smoke rollback pass it);
    # any missing tag builds as usual. -DryRun only says whether this up would reuse or build, and changes nothing.
    [switch]$ReuseImages,
    [switch]$DryRun
)
$DevServices = @('web', 'server', 'decisions', 'trades', 'market-data', 'live-signals')
$Project = if ($Stack -eq 'dev') { 'marketmind-dev' } else { 'marketmind-prod' }   # owner 20 Oct: stacks are prod and dev

$ErrorActionPreference = 'Stop'
# T-1416: commit-tagged images (marketmind/<service>:<sha8>) for a rollback without a build
. (Join-Path $PSScriptRoot 'DeployImages.ps1')
$AllServices = @('web', 'server', 'decisions', 'trades', 'market-data', 'live-signals', 'jobs', 'ai')
if ($DryRun) {
    if ($Action -ne 'up' -or $Stack -ne 'prod') { throw 'T-1416: -DryRun is for a production up' }
    $dryRef = if ($Ref) { "$Ref^{commit}" } else { 'HEAD' }
    $dryRepo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
    $drySha8 = Get-MmSha8 ((& git -C $dryRepo rev-parse --verify $dryRef) | Out-String)
    $dryServices = if ($Service.Count -gt 0) { $Service } else { $AllServices }
    $plan = if ($ReuseImages -and (Test-MmShaImages -Services $dryServices -Sha8 $drySha8)) { 'REUSE (retag :prod, up --no-build, no build)' } else { 'BUILD' }
    Write-Output "DRY RUN up $drySha8 ($($dryServices -join ', ')): $plan"
    return
}
# ── T-1130: market data capture keeps running through any deploy during the session (one hold rule, MarketHoursHold.ps1) ──
$CaptureServices = @('live-signals', 'jobs')   # live ticks/bars/gap refill; the scheduled Kite archive jobs
if ($Action -in @('up', 'build', 'down') -and -not $AllowInSession -and $Stack -eq 'prod') {
    . (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
    $hold = Get-MarketHoursHold -Now $Now -CalendarFile (Join-Path $PSScriptRoot '..\..\mia\config\market_calendar.json')
    if ($hold.Held) {
        $when = "$($hold.Clock) IST on trading day $($hold.Day) ($($hold.Calendar))"
        if ($Action -eq 'down') { throw "T-1130: 'down' refused at ${when}: it would stop market-data capture. Wait for 15:45 IST." }
        if ($Service.Count -eq 0) { throw "T-1130: a full '$Action' refused at ${when}: it would rebuild/restart market-data capture. Hotfix one service: -Service <name> (scripts/mm.ps1 hotfix), or wait for 15:45 IST." }
        $hit = @($Service | Where-Object { $_ -in $CaptureServices })
        if ($hit) { throw "T-1130: $($hit -join ', ') capture market data and are not rebuilt or restarted at $when. Wait for 15:45 IST." }
        Write-Host "Market hours ($when): hotfix of $($Service -join ', ') only; capture services keep running." -ForegroundColor Yellow
    }
}
$smokeFailed = $false   # T-1133: set by the post-deploy smoke
# T-897: a deploy and the nightly snapshot never run in parallel in the one compose project (RunDockerLock.ps1)
. (Join-Path $PSScriptRoot 'RunDockerLock.ps1')
if ($Action -in @('up', 'build', 'down', 'snapshot', 'ai-on', 'ai-off')) {
    $lockMinutes = 30
    if ('snapshot' -eq $Action) { $lockMinutes = 20 }   # a deploy waits out a whole snapshot; a snapshot waits less
    $runDockerLock = Enter-RunDockerLock -Action $Action -WaitMinutes $lockMinutes
}
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$refSpec = if ($Ref) { "$Ref^{commit}" } else { 'HEAD' }
$sha = (& git -C $repoRoot rev-parse --verify $refSpec).Trim()
if ($LASTEXITCODE -ne 0 -or $sha -notmatch '^[0-9a-f]{40}$') {
    throw 'Could not identify the committed source revision. Commit the Docker setup before building.'
}
$sha8 = Get-MmSha8 $sha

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
        # T-1025: the one path list (deploy/docker/context-paths.txt), read from the commit being built; a commit from
        # before that file falls back to the list it would have used.
        $spec = @()
        try { $spec = @(& git -C $repoRoot show "${sha}:deploy/docker/context-paths.txt" 2>$null); if ($LASTEXITCODE -ne 0) { $spec = @() } } catch { $spec = @() }
        if (-not $spec) {
            $spec = @('mia', 'aiad/src', 'aiad/pyproject.toml', 're:^docs/BOARD\.md$', 're:^docs/designs/ux-register\.json$',
                're:^docs/designs/[^/]+\.md$', 're:^docs/designs/design-system/tokens\.json$')
        }
        $spec = @($spec | ForEach-Object { $_.Trim() } | Where-Object { $_ -and -not $_.StartsWith('#') })
        $patterns = @($spec | Where-Object { $_.StartsWith('re:') } | ForEach-Object { $_.Substring(3) })
        $committedDocs = @(& git -C $repoRoot ls-tree -r --name-only $sha -- docs)
        if ($LASTEXITCODE -ne 0) { throw 'Could not inspect approved runtime documentation paths' }
        $runtimeDocs = @($committedDocs | Where-Object { $doc = $_; @($patterns | Where-Object { $doc -match $_ }).Count -gt 0 })
        $archivePaths = @($spec | Where-Object { -not $_.StartsWith('re:') }) + $runtimeDocs
        & git -C $repoRoot archive --format=tar "--output=$archivePath" $sha -- $archivePaths
        if ($LASTEXITCODE -ne 0) { throw 'git archive failed' }
        # T-1443: the Windows tar by full path; from Git Bash a bare tar.exe is GNU tar, which reads "D:" as a host
        & (Join-Path $env:SystemRoot 'System32\tar.exe') -xf $archivePath -C $contextRoot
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
# T-901 / R-107: build contexts are a git-derived cache; keep this one and the newest older one, delete the rest so
# they never pile up on disk again (17 Oct 2026: 76 copies had accumulated).
Get-ChildItem -LiteralPath $contextBase -Directory | Where-Object { $_.Name -ne $sha } |
    Sort-Object LastWriteTime -Descending | Select-Object -Skip 1 |
    ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }

$env:MARKETMIND_DOCKER_CONTEXT = "./.docker-context/$sha"
$env:MARKETMIND_BUILD_SHA = $sha.Substring(0, 8)
$dataRoot = Join-Path $repoRoot 'local-data\docker'
if ($Stack -eq 'dev') { $dataRoot = Join-Path $repoRoot 'local-data\docker-dev' }   # T-1137: never production's data
New-Item -ItemType Directory -Path $dataRoot -Force | Out-Null
$dataRoot = (Resolve-Path -LiteralPath $dataRoot).Path
# T-917 (owner 17 Oct: Settings showed "Machine role not set" on the live PC): a container's hostname is its id, so the
# client cannot match deploy/live-machines.txt itself, and a deploy without -MachineRole passed an empty role. The role
# is resolved HERE, on the host, and handed to Compose: -MachineRole (saved under local-data like the Kite redirect URL,
# outside Git) > the saved role > this computer's name listed in deploy/live-machines.txt (live) > not set.
$roleFile = Join-Path $dataRoot 'machine-role'
if ($MachineRole) { Set-Content -LiteralPath $roleFile -Value $MachineRole -NoNewline }
$resolvedRole = $MachineRole
if (-not $resolvedRole -and (Test-Path -LiteralPath $roleFile)) {
    $savedRole = (Get-Content -LiteralPath $roleFile -Raw).Trim().ToLowerInvariant()
    if ($savedRole -in @('live', 'dev')) { $resolvedRole = $savedRole }
}
$liveMachinesFile = Join-Path $repoRoot 'deploy\live-machines.txt'
if (-not $resolvedRole -and (Test-Path -LiteralPath $liveMachinesFile)) {
    $listed = @(Get-Content -LiteralPath $liveMachinesFile | ForEach-Object { $_.Trim().ToUpperInvariant() } |
        Where-Object { $_ -and -not $_.StartsWith('#') })
    if ($listed -contains $env:COMPUTERNAME.ToUpperInvariant()) { $resolvedRole = 'live' }
}
$env:MARKETMIND_ROLE = $resolvedRole
# T-1258: the per-host AI mode and the one news writer (refuses on-demand + aiad); the dev stack has no AI, so the server
# writes its news
. (Join-Path $PSScriptRoot 'AiMode.ps1')
$aiHost = if ($Stack -eq 'dev') { [pscustomobject]@{ Mode = 'on-demand'; NewsWriter = 'server' } } else { Resolve-AiHostMode -DataRoot $dataRoot -AiMode $AiMode -NewsWriter $NewsWriter }
$env:MARKETMIND_AI_MODE = $aiHost.Mode
$env:MARKETMIND_NEWS_WRITER = $aiHost.NewsWriter
Write-Host "AI mode: $($aiHost.Mode); news writer: $($aiHost.NewsWriter)." -ForegroundColor Cyan
# T-1137: the stack's identity: separate images, port, role and market-data source for the dev stack
if ($Stack -eq 'dev') {
    $env:MARKETMIND_NAME_PREFIX = 'marketmind-dev'   # T-972: containers marketmind-dev-web, -decisions, ...
    $env:MARKETMIND_ROLE = 'dev'; $env:MARKETMIND_IMAGE_TAG = 'dev'; $env:MARKETMIND_WEB_PORT = '3400'; $env:MARKETMIND_MARKET_SOURCE = 'replay'
    if ($Action -in @('up', 'build') -and $Service.Count -eq 0) { $Service = $DevServices }
    if (@($Service | Where-Object { $_ -notin $DevServices })) { throw "T-1137: the dev stack runs only $($DevServices -join ', ')" }
} else {
    $env:MARKETMIND_NAME_PREFIX = 'marketmind-prod'  # T-972: containers marketmind-prod-web, -server, -decisions, -trades, ...
    $env:MARKETMIND_IMAGE_TAG = 'prod'; $env:MARKETMIND_WEB_PORT = '3300'; $env:MARKETMIND_MARKET_SOURCE = 'kite'
}
# T-946: only the folders compose still bind-mounts (secrets, host-written and hand-edited files); the live data is in
# the named volumes of deploy/docker/data-volumes.json, prepared by Initialize-MmDataVolumes before 'up'.
$requiredDataDirs = @(
    'server-state', 'server-candles\config', 'server-candles\tickers', 'insight-session', 'orchestrator-state\morning-check',
    'aiad-client', 'archive-outbox', 'secrets', 'watchdog'
)
. (Join-Path $PSScriptRoot 'DataVolumes.ps1')
# T-1200 one-time host folder rename, removed by T-1202: the server's data folders had the old product name. A full 'up'
# renames them while the containers are stopped (never merged, copied or deleted); both present = stop for the owner.
$pendingDataDirRenames = @(foreach ($pair in @(@('athena-state', 'server-state'), @('athena-candles', 'server-candles'))) {  # T-1202
    $oldDir = Join-Path $dataRoot $pair[0]; $newDir = Join-Path $dataRoot $pair[1]
    if (Test-Path -LiteralPath $oldDir) {
        if (Test-Path -LiteralPath $newDir) { throw "T-1200: both $oldDir and $newDir exist. Nothing was changed: keep the right one, move the other out of $dataRoot, then run again." }
        , @($oldDir, $newDir)
    }
})
foreach ($name in $requiredDataDirs) {
    $dir = Join-Path $dataRoot $name
    if (@($pendingDataDirRenames | Where-Object { $dir -eq $_[1] -or $dir.StartsWith($_[1] + '\') })) { continue }   # created by the rename below
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
}
# T-1190: the machine's service token (every write route of decisions, trades and server needs it; compose mounts the
# secrets folder read-only into web and the MIA services, not into ai). Created once, only when absent: 32 random bytes
# as hex, no BOM, never displayed. An existing token file is never read or replaced (delete it to rotate, then restart).
$serviceTokenFile = Join-Path $dataRoot 'secrets\service-token'
if (-not (Test-Path -LiteralPath $serviceTokenFile) -or (Get-Item -LiteralPath $serviceTokenFile).Length -eq 0) {
    $tokenBytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($tokenBytes) } finally { $rng.Dispose() }
    $tokenText = -join ($tokenBytes | ForEach-Object { $_.ToString('x2') })
    [System.IO.File]::WriteAllText($serviceTokenFile, $tokenText, (New-Object System.Text.UTF8Encoding($false)))
    $tokenText = $null; $tokenBytes = $null
    Write-Host "T-1190: service token created at $serviceTokenFile (not shown)." -ForegroundColor Cyan
}
# Compose bind-mounts these folders directly from the Windows checkout (T-946: secrets, host-written and hand-edited
# files only; the live data is in named volumes). Runtime data, candles and the Kite session never live in image layers.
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
    $dockerArgs = @('compose', '--project-name', $Project, '--file', 'compose.yaml')
    if ($Stack -eq 'dev' -and $Mirror) {
        if (-not (& docker network ls --filter 'name=^marketmind-prod_backend$' --format '{{.Name}}')) { throw 'T-1137: -Mirror needs the production stack running (network marketmind-prod_backend)' }
        $dockerArgs += @('--file', 'compose.dev-mirror.yaml')
        Write-Host 'Dev stack market data: MIRRORED read-only from production (no Kite key here).' -ForegroundColor Cyan
    }
    # T-1258: ai-mode always adds the ai service's egress network and limits; every command then includes the 'ai'
    # profile, so ai is built, started, recreated and stopped with the stack like a tier-1 service
    $aiAlways = $Stack -eq 'prod' -and $aiHost.Mode -eq 'always'
    if ($aiAlways) { $dockerArgs += @('--file', 'compose.ai-always.yaml') }
    # T-1172 (owner 21 Oct, tier 3 on demand): ai sits behind the compose profile 'ai', so a plain 'up' does not start
    # it. Every full build still makes its image from the same gated commit as the rest (ai-on then starts that image,
    # never a build of its own); a deploy or rollback recreates it only when AI is running now. T-1225: the ai-web page
    # container is retired (the AI screens are MIA pages under /ai); a full deploy's --remove-orphans removes an old one.
    $AiServices = @('ai')
    $aiProfile = @('--profile', 'ai')
    $aiRunning = $false
    if ($Stack -eq 'prod') {
        foreach ($ai in $AiServices) {
            if (& docker ps -q --filter "label=com.docker.compose.project=$Project" --filter "label=com.docker.compose.service=$ai") { $aiRunning = $true }
        }
        # T-1201: the first deploy after the rename finds AI running under its old service names
        foreach ($ai in 'aiad', 'aiad-web') {
            if (& docker ps -q --filter "label=com.docker.compose.project=$Project" --filter "label=com.docker.compose.service=$ai") { $aiRunning = $true }
        }
    }
    if ($aiAlways) { $aiRunning = $true }
    $aiNamed = @($Service | Where-Object { $_ -in $AiServices }).Count -gt 0
    if ($Action -in @('ai-on', 'ai-off')) {
        if ($Stack -ne 'prod') { throw 'T-1172: the dev stack has no AI services' }
        if ($aiAlways) {
            # T-1258: the container owns news ingestion here and stays up; on/off only loads or unloads the model in
            # Ollama (ai-router warm, T-1169's bounded keep-alive), never stops the container
            $warmArgs = @('warm'); if ($Action -eq 'ai-off') { $warmArgs += '--unload' }
            & docker exec "$($env:MARKETMIND_NAME_PREFIX)-ai" ai-router @warmArgs
            if ($LASTEXITCODE -ne 0) { throw "ai-router $($warmArgs -join ' ') failed in the ai container" }
            $word = if ($Action -eq 'ai-on') { 'loaded (warm)' } else { 'unloaded' }
            Write-Host "AI is on: the model is $word; the ai container keeps running for news (ai-mode always)." -ForegroundColor Green
            return
        }
        if ($Action -eq 'ai-on') {
            foreach ($ai in $AiServices) {
                $image = "marketmind/${ai}:$($env:MARKETMIND_IMAGE_TAG)"
                if (-not (& docker image ls -q $image)) { throw "T-1172: image $image is missing: run one full deploy (scripts\mm.ps1 deploy <gated sha>) first; ai-on never builds." }
            }
            & docker @dockerArgs @aiProfile up --detach --no-build @AiServices
            if ($LASTEXITCODE -ne 0) { throw 'docker compose up of the AI services failed' }
            Write-Host 'AI is on: the ai service (its screens are the AI tab of the web app). Stop it with scripts\mm.ps1 ai off.' -ForegroundColor Green
        } else {
            & docker @dockerArgs @aiProfile rm --stop --force @AiServices
            if ($LASTEXITCODE -ne 0) { throw 'docker compose rm of the AI services failed' }
            Write-Host 'AI is off: the ai service stopped; trading services untouched. Start it with scripts\mm.ps1 ai on.' -ForegroundColor Green
        }
        return
    }
    if ($Action -eq 'snapshot') {
        # T-764 (C-06): an online, consistent snapshot of the data root taken INSIDE the Docker VM (the databases are WAL
        # and their lock files are not shared with Windows), then the restore drill into a scratch folder. Snapshots are
        # kept under local-data\snapshots (copy-only; Backup-MarketMindData.ps1 copies them to an external disk).
        $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
        $snapRoot = Join-Path $repoRoot 'local-data\snapshots'
        New-Item -ItemType Directory -Path $snapRoot -Force | Out-Null
        $snapMount = (Resolve-Path -LiteralPath $snapRoot).Path.Replace('\', '/')
        if (-not $NoBuild) {
            & docker @dockerArgs build decisions
            if ($LASTEXITCODE -ne 0) { throw 'docker compose build failed' }
        }
        # T-946: the live data is in the named volumes: each is laid over its old folder name under /data (the D: copy
        # below it is the pre-migration rollback copy and is hidden), and the host-written morning check over that
        $volumeMounts = @()
        foreach ($v in @(Get-MmDataVolumes -Prefix $env:MARKETMIND_NAME_PREFIX | Where-Object { $_.Copy })) {
            $volumeMounts += @('-v', "$($v.Name):/data/$($v.HostDir)")
        }
        $volumeMounts += @('-v', "${env:MARKETMIND_DATA_ROOT}/orchestrator-state/morning-check:/data/orchestrator-state/morning-check:ro")
        $run = @('run', '--rm', '--no-deps', '-v', "${env:MARKETMIND_DATA_ROOT}:/data") + $volumeMounts + @('-v', "${snapMount}:/snapshots", 'decisions',
                 'python', '-m', 'data_backup.snapshot')
        & docker @dockerArgs @run snapshot --source /data --dest "/snapshots/$stamp"
        if ($LASTEXITCODE -ne 0) { throw "snapshot failed; the folder $snapRoot\$stamp is kept for inspection" }
        $drillOut = & docker @dockerArgs @run drill --backup "/snapshots/$stamp" --scratch "/snapshots/restore-drill-$stamp"
        $drillExit = $LASTEXITCODE
        $scratch = Join-Path $snapRoot "restore-drill-$stamp"
        if ($drillExit -ne 0) { throw "restore drill FAILED; the restored copy is kept at $scratch" }
        Remove-Item -LiteralPath $scratch -Recurse -Force   # only the drill's own temporary restored copy
        # T-814: the success marker, written only after a passed drill (PowerShell 5.1 turns docker's stderr progress into
        # error records, so a caller cannot trust the exit code); it carries the drill's own JSON result.
        Set-Content -LiteralPath (Join-Path $snapRoot "$stamp\DRILL_OK") -Value (@($drillOut) -join "`n") -Encoding utf8
        Write-Host "Snapshot $snapRoot\$stamp verified by a restore drill." -ForegroundColor Green
        return
    }
    if ($Action -eq 'aiad-token') {
        # T-795: create MIA's AIAD client once. The token is captured in memory and written only to the machine-local
        # file that Compose mounts read-only into the decisions and server services; it is never displayed or logged.
        $tokenFile = Join-Path $dataRoot 'aiad-client\client-token'
        if (Test-Path -LiteralPath $tokenFile) { Write-Host 'AIAD client token already present (not shown). Delete the file to replace it.'; return }
        & docker @dockerArgs @aiProfile build ai
        if ($LASTEXITCODE -ne 0) { throw 'docker compose build ai failed' }
        $null = & docker @dockerArgs @aiProfile run --rm --no-deps ai ai-router client revoke mia
        $created = & docker @dockerArgs @aiProfile run --rm --no-deps ai ai-router client add mia --description 'MIA in Docker (T-795)'
        $token = @($created | Where-Object { $_ -match '^aiad_[A-Za-z0-9_-]{20,}$' }) | Select-Object -First 1
        $created = $null
        if (-not $token) { throw 'AIAD returned no client token; nothing was written.' }
        [System.IO.File]::WriteAllText($tokenFile, $token)
        $token = $null
        Write-Host "AIAD client token written to $tokenFile (not shown). Restart decisions and server to use it." -ForegroundColor Green
        return
    }
    switch ($Action) {
        'up' {
            # T-765: a deploy recreates containers; the watchdog pauses healing while this flag is fresh (max 2 h).
            $maintenance = Join-Path $dataRoot 'watchdog\maintenance'
            New-Item -ItemType Directory -Path (Split-Path $maintenance) -Force | Out-Null
            Set-Content -LiteralPath $maintenance -Value "deploy $sha" -Encoding utf8
            # T-1172: a full deploy (or a named AI service) also builds the AI images, so they always match the gated commit
            $buildProfile = if ($Stack -eq 'prod' -and ($Service.Count -eq 0 -or $aiNamed)) { $aiProfile } else { @() }
            # T-1416: the images this deploy needs, tagged :<sha8> as well as :prod (DeployImages.ps1)
            $imageServices = if ($Service.Count -gt 0) { $Service } else { $AllServices }
            $reused = $false
            if ($Stack -eq 'prod' -and $ReuseImages) {
                $reused = Restore-MmShaImages -Services $imageServices -Sha8 $sha8 -Tag $env:MARKETMIND_IMAGE_TAG
                if ($reused) { Write-Host "T-1416: rollback to ${sha8} from its commit-tagged images (no build): $($imageServices -join ', ')." -ForegroundColor Cyan }
                else { Write-Host "T-1416: not every marketmind/<service>:${sha8} image is present; rebuilding $sha8." -ForegroundColor Yellow }
            }
            if (-not $reused) {
                # T-1201: several role images share one recipe (decisions/server/trades/market-data; live-signals/jobs). Build
                # one of each recipe first so the full build reuses the layers instead of running the same pip install twice
                # in parallel (22 Oct 02:40: the duplicate jobs build failed to reach PyPI while live-signals built).
                if ($Service.Count -eq 0) {
                    & docker @dockerArgs build decisions live-signals
                    if ($LASTEXITCODE -ne 0) { throw 'docker compose build failed' }
                }
                & docker @dockerArgs @buildProfile build @Service
                if ($LASTEXITCODE -ne 0) { throw 'docker compose build failed' }
                if ($Stack -eq 'prod') { Save-MmShaTags -Services $imageServices -Sha8 $sha8 -Tag $env:MARKETMIND_IMAGE_TAG }
            }
            # Owner 20 Oct ("we should have prod and dev"): the first production deploy under the new name stops the old
            # 'marketmind-local' project (built first, so the gap is only the restart; data folders are bind mounts and
            # unchanged, nothing is deleted), then starts 'marketmind-prod'. A one-service hotfix waits for that deploy.
            if ($Stack -eq 'prod') {
                $legacy = @(& docker ps -aq --filter 'label=com.docker.compose.project=marketmind-local')
                if ($legacy) {
                    if ($Service.Count -gt 0) { throw "The old 'marketmind-local' stack is still running: do one full deploy (no -Service) outside market hours to switch to 'marketmind-prod'." }
                    Write-Host "Switching from the old 'marketmind-local' project to 'marketmind-prod' (same data folders)." -ForegroundColor Yellow
                    & docker compose --project-name marketmind-local --file compose.yaml --profile ai down --remove-orphans 2>&1 | Out-Null
                }
            }
            # T-1201 (owner 21 Oct: services renamed to their role, no compat aliases): containers still labelled with an old
            # service name hold the container names the renamed services need, so the first deploy after the rename removes
            # them (built first, so the gap is only the restart; data folders are bind mounts and unchanged, nothing is deleted).
            # A one-service hotfix waits for that full deploy.
            $renamed = @('client', 'athena', 'orchestrator', 'tracker', 'insight-data', 'signal-engine', 'scheduler', 'aiad', 'aiad-web')   # T-1202
            $old = @(foreach ($name in $renamed) { & docker ps -aq --filter "label=com.docker.compose.project=$Project" --filter "label=com.docker.compose.service=$name" })
            if ($old) {
                if ($Stack -eq 'prod' -and $Service.Count -gt 0) { throw "T-1201: containers with the old service names are still running: do one full deploy (no -Service) outside market hours first." }
                Write-Host "T-1201: replacing $($old.Count) containers that carry the old service names (same data folders)." -ForegroundColor Yellow
                & docker rm --force @old 2>&1 | Out-Null
            }
            # T-1200 one-time host folder rename (removed by T-1202): stop every container of this stack, so nothing holds
            # the old folders, rename them, then the up below recreates the containers on the new names.
            if ($pendingDataDirRenames.Count -gt 0) {
                if ($Service.Count -gt 0) { throw "T-1200: the server's data folders still have their old names: do one full deploy (no -Service) outside market hours first." }
                $running = @(& docker ps -q --filter "label=com.docker.compose.project=$Project")
                if ($running) { & docker stop @running 2>&1 | Out-Null; if ($LASTEXITCODE -ne 0) { throw 'T-1200: docker stop failed; the data folders were not renamed.' } }
                foreach ($pair in $pendingDataDirRenames) {
                    Move-Item -LiteralPath $pair[0] -Destination $pair[1] -ErrorAction Stop
                    Write-Host "T-1200: renamed $($pair[0]) to $($pair[1])." -ForegroundColor Yellow
                }
            }
            # T-946: every data volume exists with its service owner; refused when a volume is still empty while its D:
            # folder holds data (Migrate-ToVolumes.ps1 has not run). The dev stack starts empty volumes (replay seeded below).
            Initialize-MmDataVolumes -Prefix $env:MARKETMIND_NAME_PREFIX -Project $Project -Image "marketmind/decisions:$($env:MARKETMIND_IMAGE_TAG)" -DataRoot $dataRoot -AllowEmpty:($Stack -eq 'dev')
            # T-1137 (owner decision 20 Oct: replay by default): the dev stack gets a COPY of production's recorded sessions on
            # its first start (or with -ReseedReplay): recordings, catalogue, universe, minute history and VIX. Production is
            # only read (mounted read-only); the backtest cache and the AI notes are left out (rebuildable / not market data).
            # T-946: from production's replay volume into the dev stack's own (from the D: folder before the migration).
            if ($Stack -eq 'dev') {
                $devReplay = "$($env:MARKETMIND_NAME_PREFIX)-replay-data"
                $prodVolume = 'marketmind-prod-replay-data'
                $prodSource = if (@(& docker volume ls -q) -contains $prodVolume) { $prodVolume } else { (Join-Path $repoRoot 'local-data\docker\replay-data').Replace('\', '/') }
                $seeded = (& docker run --rm --network none -v "${devReplay}:/dev-replay:ro" "marketmind/decisions:$($env:MARKETMIND_IMAGE_TAG)" sh -c 'test -d /dev-replay/live_sessions && echo yes') -eq 'yes'
                if ($ReseedReplay -or -not $seeded) {
                    $subs = 'live_sessions catalogue universe minute_history vix reconcile'
                    & docker run --rm --network none --user 0 -v "${prodSource}:/prod:ro" -v "${devReplay}:/dev-replay" "marketmind/decisions:$($env:MARKETMIND_IMAGE_TAG)" sh -c "for s in $subs; do if [ -d /prod/`$s ]; then cp -a /prod/`$s /dev-replay/; fi; done; chown -R 10001:10001 /dev-replay"
                    if ($LASTEXITCODE -ne 0) { throw 'T-1137: copying the recorded sessions into the dev replay volume failed' }
                    Write-Host "Dev stack: recorded sessions copied from production into the volume $devReplay (replay data, production untouched)." -ForegroundColor Cyan
                }
            }
            # T-1172: AI running now (or named) -> it is redeployed with the rest; AI off stays off (a normal state)
            if ($aiRunning -or $aiNamed) { $dockerArgs += $aiProfile }
            elseif ($Stack -eq 'prod' -and $Service.Count -eq 0) { Write-Host 'AI is off (on demand): its images were rebuilt from this commit; start it with scripts\mm.ps1 ai on.' -ForegroundColor Cyan }
            if ($Service.Count -gt 0) {
                $dockerArgs += @('up', '--detach', '--no-build', '--no-deps') + $Service
                Write-Host "Recreating only: $($Service -join ', '); the other services keep their running version." -ForegroundColor Yellow
            } else {
                $dockerArgs += @('up', '--detach', '--no-build', '--remove-orphans')
            }
        }
        # T-1172: down, build, ps and logs include the on-demand AI services (down stops them too; build keeps their images current)
        'down' { $dockerArgs += $aiProfile + @('down', '--remove-orphans') }
        'build' { $dockerArgs += $aiProfile + @('build') }
        'ps' { $dockerArgs += $aiProfile + @('ps') }
        'logs' { $dockerArgs += $aiProfile + @('logs', '--follow') }
    }
    & docker @dockerArgs
    $composeExit = $LASTEXITCODE
    if ($Action -eq 'up' -and $maintenance) { Remove-Item -LiteralPath $maintenance -ErrorAction SilentlyContinue }
    if ($composeExit -ne 0) { throw "docker compose $Action failed with exit code $composeExit" }
    if ($Action -eq 'up') {
        if ($Stack -eq 'dev') { Write-Host "Docker dev stack URL: http://localhost:3400 ($(if ($Mirror) { 'live market data mirrored read-only from production' } else { 'replay data' }); Kite login refused; production untouched)" -ForegroundColor Green }
        else { Write-Host 'Docker/main URL: http://localhost:3300 (develop remains on localhost:3000)' -ForegroundColor Green }
        Write-Host 'Tailnet URL: run tailscale serve --bg http://127.0.0.1:3300, then tailscale serve status.' -ForegroundColor Cyan
        # T-1063 (found live 19 Oct): a deploy can change the backtest gate version; the cache is then stale until it is
        # rebuilt. Check it now and, outside 08:15-15:45 IST on trading days, start the rebuild in the jobs service (detached;
        # log in the replay data folder). Inside that window the nightly backtest_run rebuilds it.
        $scheduler = (& docker ps --filter "label=com.docker.compose.project=$Project" --filter 'label=com.docker.compose.service=jobs' --format '{{.Names}}' | Select-Object -First 1)
        # owner 20 Oct (jobs at 400% CPU): only a deploy that can change the backtest version (a full one, or the
        # decisions / jobs services) checks it; a web-only hotfix never starts a rebuild
        if ($scheduler -and ($Service.Count -eq 0 -or @($Service | Where-Object { $_ -in @('decisions', 'jobs') }))) {
            $check = (& docker exec $scheduler sh -c 'cd /opt/mia && python -m replay_lab.backtest.stale_check' 2>&1 | Select-Object -Last 1)
            Write-Host "Backtest: $check" -ForegroundColor Cyan
            if ($LASTEXITCODE -eq 3) {
                # owner 20 Oct (jobs ~200% CPU after each deploy): lowest priority and one worker, so the live services always win
                & docker exec -d $scheduler sh -c 'cd /opt/mia && MIA_BACKTEST_WORKERS=1 nice -n 19 python -m replay_lab.backtest.stale_check --rebuild >> /opt/mia/replay_lab/data/reports/backtest_rebuild.log 2>&1'
                Write-Host 'Backtest rebuild started if the market is closed (log: replay-data/reports/backtest_rebuild.log).' -ForegroundColor Cyan
            }
        }
        if (-not $env:MARKETMIND_KITE_REDIRECT_URL) {
            Write-Host 'Kite redirect not set: Settings shows NOT CONFIGURED. Rerun with -KiteRedirectUrl https://<tailnet name>/kite-callback.' -ForegroundColor Yellow
        }
        # T-1133 (owner 20 Oct: Playwright on every deployment): read-only smoke of the live pages once the web app is
        # healthy. scripts/mm.ps1 runs its own smoke (with rollback) and sets MM_SMOKE_BY_CALLER so it runs once.
        if ($env:MM_SMOKE_BY_CALLER -ne '1') {
            for ($i = 0; $i -lt 40; $i++) { if ((& docker inspect -f '{{.State.Health.Status}}' "$($env:MARKETMIND_NAME_PREFIX)-web" 2>$null) -eq 'healthy') { break }; Start-Sleep -Seconds 3 }
            $wslRepo = '/mnt/' + $repoRoot.Substring(0, 1).ToLower() + ($repoRoot.Substring(2) -replace '\\', '/')
            & wsl.exe -d Ubuntu-22.04 -u root -- bash "$wslRepo/scripts/wsl-run.sh" "$wslRepo/scripts/post-deploy-smoke.sh" $sha.Substring(0, 8) "http://127.0.0.1:$($env:MARKETMIND_WEB_PORT)" $(if ($Service.Count -eq 0 -or $Service -contains 'web') { $sha.Substring(0, 8) } else { 'none' }) | Out-Host
            if ($LASTEXITCODE -ne 0) { $smokeFailed = $true; Write-Host "POST-DEPLOY SMOKE FAILED for $($sha.Substring(0, 8)): see local-data\deploy-smoke; roll back with scripts\mm.ps1 deploy <last good sha>" -ForegroundColor Red }
        }
    }
} finally {
    Pop-Location
}
if ($smokeFailed) { exit 1 }
