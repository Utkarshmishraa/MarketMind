<#
.SYNOPSIS
  T-1135 (owner, 20 Oct 2026: "perform system cleanup everyday so nothing piles up"): one daily cleanup after the close.

  Removes only rebuildable debris:
    - Docker build cache above -KeepCacheGB (default: deploy\ops.conf BUILD_CACHE_KEEP_GB, 4 GB, owner 16 Nov 2026; was 10 GB,
      owner 29 Oct T-2315; measured with docker system df: BuildCache.ps1) and dangling images
    - with -OlderThanLastGood (the post-deploy run, owner 16 Nov 2026): an image of any name that no container uses
      and that was built before the last good deploy (DeployImages.ps1 Test-MmImageOlderThanLastGood)
    - MarketMind images no container uses: gate leftovers, and marketmind/* older
      than -KeepImageHours (default 2; was 1 day until 23 Oct; owner 22 Oct: "images are getting build up on docker... cleanup everyday is
      necessary for everything on docker" - retired names like aiad-web / client / python-api / signal-engine held ~5 GB)
    - stopped one-off containers (docker run leftovers such as copy helpers); the stack's own compose containers stay
  NEVER Docker volumes: the live databases, tapes and caches are named volumes (T-946) and look 'unused' whenever the
  stack is stopped (a deploy, the storage move), so no volume prune and no 'system prune --volumes', ever.
  T-1416: the commit-tagged rollback images (marketmind/<service>:<sha8>) of last-good.txt and the newest
  -KeepRollbackShas smoke-passed commits (local-data\deploy-smoke\good-history.txt) stay regardless of age; the
  deployed commit's images are in use and stay anyway.
  Skips while a release gate runs (the gate takes the WSL VM's CPUs and memory; since 24 Oct 2026 it builds no images).
    - deploy\docker\.docker-context\<sha> build folders except the newest -KeepContexts (default 3)
    - local-data\gate-logs\<sha> and local-data\deploy-smoke\<sha> older than -KeepDays (default 7), always keeping the newest 5
    - WSL leftovers of gate / test runs in /tmp and /dev/shm older than 12 h
    - T-1571: agent worktrees in .claude\worktrees merged into develop, clean and idle > 2 h (Windows git; AgentWorktrees.ps1)
  Never touches market data, local-data databases, snapshots or the archive outbox. Refuses on a trading day 08:45-15:45 IST
  (holiday-aware MarketHoursHold.ps1; the live stack and data capture share this PC) unless -Force. Appends one JSON line with disk before/after to
  local-data\cleanup\cleanup.jsonl. -DryRun lists what would go and removes nothing.
#>
param(
    [int]$KeepCacheGB = 0,   # 0 = deploy\ops.conf BUILD_CACHE_KEEP_GB (4)
    [int]$KeepContexts = 3,
    [int]$KeepDays = 7,
    [int]$KeepImageHours = 2,
    [int]$KeepRollbackShas = 3,
    [string]$SmokeDir = '',   # T-1416: where last-good.txt / good-history.txt live (tests point it elsewhere)
    [switch]$OlderThanLastGood,
    [switch]$DryRun,
    [switch]$Force,
    [string]$ExternalCopyRoot = '',   # default data-volumes.json after_close.external_copy (tests point it elsewhere)
    [string]$RunDockerLockName = 'Global\MarketMind-RunDocker'
)
$ErrorActionPreference = 'Continue'
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$ist = [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow, 'India Standard Time')
# the one holiday-aware market-hours rule (trading day per core\config\market_calendar.json, 08:45-15:45 IST)
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
$inSession = (Get-MarketHoursHold -CalendarFile (Join-Path $repo 'core\config\market_calendar.json')).Held
if ($KeepCacheGB -le 0) { $KeepCacheGB = [int](Get-MmOpsNumber -Key 'BUILD_CACHE_KEEP_GB' -Default 4) }
if ($inSession -and -not $Force) { Write-Output "SKIP: market hours ($($ist.ToString('HH:mm')) IST); cleanup runs after the close"; exit 0 }
# a running release gate holds the VM's CPUs and memory: the cleanup's docker prune waits for the next run
$gateRunning = @(& wsl.exe -d Ubuntu-22.04 -u root -- pgrep -f 'release-gate.sh' 2>$null).Count -gt 0
if ($gateRunning -and -not $Force) { Write-Output 'SKIP: a release gate is running; the next scheduled cleanup takes it'; exit 0 }

# 10 Dec 2026: held for the whole cleanup, so a disk compact or a WSL size switch never stops Docker or WSL under it,
# and it never prunes beside a deploy or a snapshot. Busy: this run is skipped, the next one takes it. -Force does not
# override it.
. (Join-Path $PSScriptRoot 'RunDockerLock.ps1')
if (-not $DryRun) {
    try { $cleanupLock = Enter-RunDockerLock -Action 'cleanup' -WaitMinutes 0 -Name $RunDockerLockName }
    catch { Write-Output 'SKIP: a deploy, the nightly snapshot or a disk compact is running; the next cleanup takes it'; exit 0 }
}

$removed = New-Object System.Collections.Generic.List[string]
function Drop([string]$path) {
    $removed.Add($path)
    if (-not $DryRun) { Remove-Item -LiteralPath $path -Recurse -Force -ErrorAction SilentlyContinue }
}
function FreeGB([string]$drive) { [math]::Round((Get-PSDrive $drive).Free / 1GB, 1) }
$before = @{C = FreeGB 'C'; D = FreeGB 'D'}

# 1. dangling images (images in use and named tags stay); the build cache is trimmed in 1d, after the image removals
if (Get-Command docker -ErrorAction SilentlyContinue) {
    if ($DryRun) { $removed.Add("docker image prune (dangling)") }
    else { & docker image prune -f 2>&1 | Out-Null; $removed.Add("dangling images removed") }
}

# 1b. owner 20 Oct ("delete old docker images which is taking gb of size"): MarketMind images no container uses.
#     marketmind/* images go once
#     unused, not a rollback target and older than -KeepImageHours (a just-built image of a deploy or the dev stack
#     stays); gate leftovers (:gate-*) go. Owner 23 Oct 19:20 ('docker images pilling up again'): the old 1-day age
#     kept every image of a day with a dozen deploys (45 images, 15.6 GB); hours, not days.
#     Base images (python:*) and every image a container (running or stopped) uses are kept.
if (Get-Command docker -ErrorAction SilentlyContinue) {
    # 23 Oct: 'docker ps --format {{.ImageID}}' is not a docker field (it printed nothing), so a commit tag of the
    # running image looked unused; the image IDs come from 'docker inspect' of every container instead.
    $ids = @(& docker ps -aq 2>$null)
    $inUse = @(& docker ps -a --format '{{.Image}}' 2>$null)
    if ($ids.Count) { $inUse += @(& docker inspect --format '{{.Image}}' $ids 2>$null) }
    $cut = (Get-Date).AddHours(-$KeepImageHours)
    # T-1416: the rollback images of the current, last good and previous good commits (DeployImages.ps1)
    . (Join-Path $PSScriptRoot 'DeployImages.ps1')
    if (-not $SmokeDir) { $SmokeDir = Join-Path $repo 'local-data\deploy-smoke' }
    $keepTags = @(Get-MmKeepShas -SmokeDir $SmokeDir -Count $KeepRollbackShas)
    $pinnedBases = @(Get-MmPinnedBaseIds)   # Pipeline 17 Nov 2026: the digest-pinned bases of the recipes always stay
    foreach ($line in @(& docker images --format '{{.Repository}}|{{.Tag}}|{{.ID}}|{{.CreatedAt}}' 2>$null)) {
        $imgRepo, $tag, $id, $created = $line -split '\|', 4
        $ref = "${imgRepo}:${tag}"   # never $repo: that is the checkout folder (20 Oct bug)
        if ($inUse -contains $ref -or $inUse -contains $id -or ($inUse | Where-Object { $_ -like "sha256:$id*" })) { continue }
        if ($imgRepo -like 'marketmind/*' -and $keepTags -contains $tag) { continue }   # T-1416: a rollback target
        if ($tag -eq 'prod') { continue }   # the tag the stack starts from (compose image: marketmind/<svc>:prod), never removed
        if ($pinnedBases -contains "$id".Replace('sha256:', '').Substring(0, [Math]::Min(12, "$id".Replace('sha256:', '').Length))) { continue }
        $old = $false; $builtAt = $null
        try { $builtAt = [DateTime]::Parse(($created -replace ' [A-Z]{3,4}$', '' -replace ' \+\d{4}', '')); $old = $builtAt -lt $cut } catch { $old = $false }
        # owner 16 Nov 2026: after a good deploy also an unused image of any other name built before that deploy
        $beforeLastGood = $OlderThanLastGood -and (Test-MmImageOlderThanLastGood -Created $builtAt -SmokeDir $SmokeDir)
        $drop = $tag -like 'gate-*' -or ($imgRepo -like 'marketmind/*' -and $old) -or $beforeLastGood
        if (-not $drop) { continue }
        $removed.Add("image $ref")
        if (-not $DryRun) { & docker rmi $ref 2>&1 | Out-Null }
    }
    if (-not $DryRun) { & docker image prune -f 2>&1 | Out-Null }
}

# 1c. stopped one-off containers (docker run leftovers); the compose project's own containers are never removed here
if (Get-Command docker -ErrorAction SilentlyContinue) {
    . (Join-Path $PSScriptRoot 'Environments.ps1')   # T-1575: the production project name from environments.json
    $prodProject = (Get-MmEnvironment prod).name
    if ($DryRun) { $removed.Add("docker container prune (stopped, not compose project $prodProject)") }
    else {
        # T-2123: nor the collector's own project (<prod>-feed)
        & docker container prune -f --filter "label!=com.docker.compose.project=$prodProject" --filter "label!=com.docker.compose.project=$prodProject-feed" 2>&1 | Out-Null
        $removed.Add('stopped one-off containers removed')
    }
}

# 1d. T-1569: the build cache, AFTER the image removals (an image's cache records are "shared" and BuildKit's
#     --max-used-space leaves them out until the image is gone). Reports the size measured after the trim, not the target.
if (Get-Command docker -ErrorAction SilentlyContinue) {
    . (Join-Path $PSScriptRoot 'BuildCache.ps1')
    $cache = Invoke-MmBuildCacheTrim -KeepGB $KeepCacheGB -DryRun:$DryRun
    if ($cache.Line -like 'WARN:*') { Write-Output $cache.Line }
    $removed.Add($cache.Line)
}

# 2. build contexts: keep the newest few
$ctx = Join-Path $PSScriptRoot '.docker-context'
if (Test-Path -LiteralPath $ctx) {
    Get-ChildItem -LiteralPath $ctx -Directory | Sort-Object LastWriteTime -Descending | Select-Object -Skip $KeepContexts | ForEach-Object { Drop $_.FullName }
}

# 3. gate logs and post-deploy smoke results: older than KeepDays, newest 5 always kept
$cut = (Get-Date).AddDays(-$KeepDays)
foreach ($sub in 'gate-logs', 'deploy-smoke') {
    $dir = Join-Path $repo "local-data\$sub"
    if (Test-Path -LiteralPath $dir) {
        Get-ChildItem -LiteralPath $dir -Directory | Sort-Object LastWriteTime -Descending | Select-Object -Skip 5 |
            Where-Object { $_.LastWriteTime -lt $cut } | ForEach-Object { Drop $_.FullName }
    }
}

# 4. WSL leftovers from gate and test runs (never the live stack: it runs in Docker Desktop's own distro)
$wslCmd = "find /tmp /dev/shm -maxdepth 1 -mindepth 1 -mmin +720 \( -name 'release-gate.*' -o -name 'e2e-*' -o -name 'vt' -o -name 'vt-*' -o -name 'precheck.*' -o -name 'up-*' -o -name 'bt-*' \)"
if (-not $DryRun) { $wslCmd += ' -print -exec rm -rf {} +' } else { $wslCmd += ' -print' }
$wslOut = & wsl.exe -d Ubuntu-22.04 -u root -- bash -c $wslCmd 2>$null
foreach ($line in @($wslOut)) { if ($line) { $removed.Add("wsl:$line") } }
# 5. T-1571 (owner 24 Oct: "my C drive is getting full ... why we keep piling up things"): Claude / Codex agent
#    scratch folders, WSL test copies in /var/tmp and /dev/shm, and the collaboration test archives (36.5 GB on 23 Oct)
if (-not $DryRun) {
    $agentOut = & wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh /mnt/d/MarketMind/scripts/agent-scratch-cleanup.sh 2>$null
    $removed.Add("agents: $(@($agentOut) | Select-Object -Last 1)")
}
# 8. owner 10 Dec 2026 ("all these kind of cleanup should be part of the nightly rest every day"): caches and outputs that
#    rebuild themselves. Each step logs one line; no live store, backup, snapshot or archive file is touched here.
#    8a. WSL package caches (pip, npm, the GPU shader cache): rebuilt on first use. Kept while a test, study, AI run or
#        a package install uses WSL (or when WSL does not say).
if (-not $DryRun) {
    $using = "$(& wsl.exe -d Ubuntu-22.04 -u root -- bash -c "pgrep -fc '$MmWslBusyPattern|[p]ip install|[n]pm |[n]px '" 2>$null)".Trim()
    if ($using -ne '0') { $removed.Add('wsl package caches kept: WSL is in use or did not answer') }
    else {
        $null = & wsl.exe -d Ubuntu-22.04 -u root -- bash -c "rm -rf /root/.cache/pip /root/.npm/_cacache /root/.npm/_npx /root/.nv/ComputeCache; apt-get clean" 2>$null
        $removed.Add($(if ($LASTEXITCODE -eq 0) { 'wsl package caches removed' } else { "WARN: wsl package cache removal failed (exit $LASTEXITCODE)" }))
    }
} else { $removed.Add('wsl package caches (pip, npm, shader cache)') }
#    (Test a day run folders are NOT cleaned here: their one owner is the after-close job backtest.sandbox.run_retention,
#    which removes a run's files only behind a verified copy on the external drive and keeps the status files that stop
#    an old request from being run again.)
#    8c. owner 10 Dec 2026 ("automate deleting the safety copy after each close"): the rolling hourly safety copy (volume
#        marketmind-prod-safety, ~20 GB) only covers the session window. Emptied after the close, and only once TODAY's
#        after-close copy is verified on the external drive: its folder there carries COPIED_FROM, written after every
#        file matched (copy_status.json is no proof: a failed copy and a snapshot copy write it too).
function Test-MmSafetyCopyCovered([string]$Root, [string]$Day, [string]$Computer = $env:COMPUTERNAME) {
    if (-not $Root) { return $false }
    return Test-Path -LiteralPath (Join-Path $Root "$Computer-volume-backup-$Day\COPIED_FROM")
}
if ((Get-Command docker -ErrorAction SilentlyContinue) -and -not $inSession) {
    if (-not $ExternalCopyRoot) { $ExternalCopyRoot = (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'data-volumes.json') -Raw | ConvertFrom-Json).after_close.external_copy }
    if (-not (Test-MmSafetyCopyCovered $ExternalCopyRoot $ist.ToString('yyyy-MM-dd'))) { $removed.Add("safety copy kept: no verified after-close copy of today on the external drive") }
    elseif ($DryRun) { $removed.Add("safety copy volume would be emptied (today's after-close copy is on the external drive)") }
    else {
        & docker run --rm --network none --user 0 --entrypoint sh -v marketmind-prod-safety:/v marketmind/ai:prod -c 'find /v -mindepth 1 -delete' 2>&1 | Out-Null
        $removed.Add($(if ($LASTEXITCODE -eq 0) { "safety copy volume emptied (today's after-close copy is on the external drive)" } else { "WARN: the safety copy volume was not emptied (exit $LASTEXITCODE)" }))
    }
}

# 6. T-1571: finished agent worktrees in .claude\worktrees (merged into develop, clean, idle > 2 h, not locked by a
#    running agent). Windows git only, never WSL git (COMMANDS.md Known problem 19). Lists what it removes first.
if (Get-Command git -ErrorAction SilentlyContinue) {
    . (Join-Path $PSScriptRoot 'AgentWorktrees.ps1')
    $wtLine = Remove-MmAgentWorktrees -Repo $repo -Base develop -IdleHours 2 -DryRun:$DryRun
    if ($wtLine -like 'WARN:*') { Write-Output $wtLine }
    $removed.Add($wtLine)
}

# 7. T-1083: Docker's numbers after the cleanup (read-only), so the 23:30 run records the morning's starting point
$docker = $null
. (Join-Path $PSScriptRoot 'DockerFootprint.ps1')
if (Get-Command docker -ErrorAction SilentlyContinue) {
    $docker = Get-MmDockerFootprint -Image 'marketmind/ideas:prod'
    Write-Output $docker.line
}
# T-3340: the WSL Ubuntu disk file (ext4.vhdx) against its data, beside Docker's, in the same record (read-only)
$wsl = Get-MmWslDiskFootprint
Write-Output $wsl.line

$after = @{C = FreeGB 'C'; D = FreeGB 'D'}
$record = [ordered]@{at = $ist.ToString('yyyy-MM-ddTHH:mm:ss+05:30'); dry_run = [bool]$DryRun; removed = $removed.Count;
    free_gb_before = $before; free_gb_after = $after; docker = $docker; wsl = $wsl; items = @($removed | Select-Object -First 50)}
$logDir = Join-Path $repo 'local-data\cleanup'
if (-not $DryRun) {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
    Add-Content -LiteralPath (Join-Path $logDir 'cleanup.jsonl') -Value ($record | ConvertTo-Json -Compress -Depth 4) -Encoding utf8
}
Write-Output ("CLEANUP {0}: {1} item(s); free C: {2} -> {3} GB, D: {4} -> {5} GB" -f ($(if ($DryRun) { 'DRY RUN' } else { 'DONE' }),
    $removed.Count, $before.C, $after.C, $before.D, $after.D))
$removed | ForEach-Object { "  - $_" }
