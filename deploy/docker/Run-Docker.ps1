[CmdletBinding()]
param(
    # T-1172: ai-on / ai-off start and stop only the on-demand AI services (compose profile 'ai'); scripts/mm.ps1 ai on|off
    # T-2123: feed-up = the collector's own compose project <stack>-feed (compose.feed.yaml): `scripts/mm.ps1 deploy
    # collector` (refused in the change freeze, no override) and the morning start (-StartOnly) are its only callers.
    # T-2344: feed-down = the collector's rest after its own after-close work (deploy/docker/rest_cycle.py
    # rest-collector): the same compose down of <stack>-feed that 'down' runs first; refused in the freeze, no override
    [ValidateSet('up', 'down', 'build', 'ps', 'logs', 'aiad-token', 'snapshot', 'ai-on', 'ai-off', 'feed-up', 'feed-down')]
    [string]$Action = 'up',
    # T-2123: feed-up only: start the collector from its existing image when it is not running (the morning start, the
    # first watchdog run after a PC restart); never builds, never recreates a running collector, so it is allowed in the
    # change freeze (starting a stopped collector interrupts nothing)
    [switch]$StartOnly,
    [ValidateSet('', 'live', 'dev')]
    [string]$MachineRole = '',
    # T-760: this host's Kite redirect URL (registered in the Kite developer app). Saved under local-data, outside Git,
    # and reused by later runs; when never set, Settings shows NOT CONFIGURED.
    [string]$KiteRedirectUrl = '',
    # T-791: rebuild and recreate only these Compose services (e.g. -Service ideas). The others keep running,
    # so a market-hours fix does not restart the signal engine (minutes of warm-up without stock prices).
    # T-1201 (owner 21 Oct): role names, the same as the container names (T-972); T-1495: checked against
    # services.json below (a param block cannot read a file)
    [string[]]$Service = @(),
    # T-814: -Action snapshot without rebuilding the Orchestrator image (the nightly task snapshots with the running image)
    # T-2442: -Action up -ReuseImages -NoBuild (the morning start, scripts\mm.ps1 start-desired) never builds: when an image
    # of this commit is missing it refuses with the list before any container is touched
    [switch]$NoBuild,
    # R-106 (owner 17 Oct): build and deploy exactly this commit (the one the full release gate passed), not whatever
    # HEAD is now. Default: HEAD.
    [string]$Ref = '',
    # T-1130 (owner 20 Oct: "keeping other systems running so we don't lose market data at any cost") and T-3802 (owner
    # 17 Nov 2026: only the collector deploy is blocked in market hours): on a trading day inside the session hold
    # (deploy\ops.conf FREEZE_START/END) a whole-stack up/build/down is refused; named app services restart with a passed
    # gate of this commit or as a -ReuseImages rollback to a smoke-passed commit (DeployEvidence.ps1). -AllowInSession
    # overrides for an emergency the owner asked for and needs -Reason (kept in deploy-log.tsv). -Now tests the rule.
    [switch]$AllowInSession,
    [string]$Reason = '',
    # T-2208: the owner's written reason for restarting market-data in session (services.json session owner_reason;
    # scripts\mm.ps1 deploy ... -OwnerReason). Never the collector (feed-up has no override).
    [string]$EmergencyReason = '',
    [string]$Now = '',
    # T-1137 (owner 20 Oct: "localhost for you and production docker build for me to debug"): 'dev' is a second, separate
    # stack (T-1575: its project, port, data folder and image tag come from deploy/docker/environments.json; never
    # production's images), MARKETMIND_ROLE=dev so the server refuses Kite login/keys/token exchange (T-490), no jobs service
    # and no ai. Its market data is REPLAY by default (owner decision 20 Oct; no second Kite key).
    [ValidateSet('prod', 'dev')]
    [string]$Stack = 'prod',
    # T-1137: with -Stack dev, read production's live market data read-only (compose.dev-mirror.yaml); default replay
    [switch]$Mirror,
    # T-1137: refresh the dev stack's copy of production's recorded sessions (made automatically on its first start)
    [switch]$ReseedReplay,
    # T-2440: dev stack only: start the Python API services under debugpy (compose.dev-debug.yaml; scripts\mm.ps1 dev up -Debug)
    [switch]$DebugPython,
    # T-1258 (owner 22 Oct): this host's AI mode, saved under local-data and reused (AiMode.ps1).
    # always = ai runs with the stack (internet egress for news, required service); on-demand (default) = T-1172 profile.
    [ValidateSet('', 'always', 'on-demand')]
    [string]$AiMode = '',
    # T-1416 (owner 22 Oct: instant rollback): when every image of this commit exists as marketmind/<service>:<sha8>,
    # retag them :prod and start them without a build (scripts/mm.ps1 rollback and the smoke rollback pass it);
    # any missing tag builds as usual. -DryRun only says whether this up would reuse or build, and changes nothing.
    # T-1707: -ReuseImages also takes the images of another commit with the SAME tree (the develop -> main merge commit
    # of a deployed develop commit). A full up recreates only the services whose image or compose config changed
    # (Get-MmRestartPlan); -RestartAll recreates every service as before.
    [switch]$ReuseImages,
    [switch]$RestartAll,
    [switch]$DryRun,
    # The Run-Docker lock (RunDockerLock.ps1) for tests only (the same two parameters as Snapshot-Retention.ps1): a behaviour test passes its own
    # lock name so it never takes, or waits on, the machine-wide lock a real deploy or the nightly snapshot holds.
    # 24 Oct: Test-RunDockerCaptureHold's allowed cases waited up to 30 min on that lock during the 04:30 snapshot.
    # 0 = the action's own wait (30 min; a snapshot 20 min).
    [string]$LockName = 'Global\MarketMind-RunDocker',
    [double]$LockWaitMinutes = 0
)
. (Join-Path $PSScriptRoot 'Services.ps1')   # T-1495: the one service list, services.json
# T-2442: 'a,b' (one argument through powershell.exe -File, scripts\mm.ps1 start-desired / rollback groups) is two services
$Service = @($Service | ForEach-Object { "$_" -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
# T-2123: the app project's services; the collector (services.json project feed) is its own project, never in this list
$AllServices = Get-MmServices -Kind app
$FeedServices = @(Get-MmServices -Kind feed)   # always an array: one service would splat letter by letter (29 Oct "no such service: n")
$DevServices = @(Get-MmServices -Kind dev | Where-Object { $_ -in $AllServices })
$feedNamed = @($Service | Where-Object { $_ -in $FeedServices })
if ($feedNamed) { throw "T-2123: $($feedNamed -join ', ') is the collector (its own project): only scripts\mm.ps1 deploy collector <sha> changes it, off-market" }
$unknownServices = @($Service | Where-Object { $_ -notin $AllServices })
if ($unknownServices) { throw "-Service $($unknownServices -join ', '): not a service ($($AllServices -join ', '); deploy/docker/services.json)" }
if ($StartOnly -and $Action -ne 'feed-up') { throw 'T-2123: -StartOnly is for -Action feed-up' }
# T-1575: the stack's identity (project = container/volume prefix, port, image tag, data folder) from the one list
. (Join-Path $PSScriptRoot 'Environments.ps1')
$StackEnv = Get-MmEnvironment $Stack
$ProdEnv = Get-MmEnvironment prod
$Project = $StackEnv.name

$ErrorActionPreference = 'Stop'
# T-1416: commit-tagged images (marketmind/<service>:<sha8>) for a rollback without a build
. (Join-Path $PSScriptRoot 'DeployImages.ps1')
. (Join-Path $PSScriptRoot 'DeployEvidence.ps1')   # T-1487/T-1488: the in-session lane rule and the deploy record
. (Join-Path $PSScriptRoot 'DesiredStack.ps1')     # T-2442: Get-MmMissingImages, the one image pre-flight
. (Join-Path $PSScriptRoot 'ReleaseSteps.ps1')     # owner 12 Nov 2026: Test-MmReleaseFast (RELEASE_FAST_UNTIL)
. (Join-Path $PSScriptRoot 'LogCopy.ps1')          # T-3477: Write-MmLogCopy, the last lines before a recreate; T-3522 Write-MmJobsCpuTarget
. (Join-Path $PSScriptRoot 'AiHostFirewall.ps1')   # T-3533: Set-MmAiHostFirewall, ai may reach the host only on Ollama's port
$LocalData = Join-Path $PSScriptRoot '..\..\local-data'
$DeployLane = 'run-docker'; $DeployEvidence = ''
if ($DryRun) {
    if ($Action -notin @('up', 'feed-up') -or $Stack -ne 'prod') { throw 'T-1416: -DryRun is for a production up (or feed-up)' }
    $dryRef = if ($Ref) { "$Ref^{commit}" } else { 'HEAD' }
    $dryRepo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
    $dryFull = ((& git -C $dryRepo rev-parse --verify $dryRef) | Out-String).Trim()
    $drySha8 = Get-MmSha8 $dryFull
    # T-2123: an app up lists app services only; the collector's project is named as untouched (the plan proves it)
    $dryServices = if ($Action -eq 'feed-up') { $FeedServices } elseif ($Service.Count -gt 0) { $Service } else { $AllServices }
    $untouched = if ($Action -eq 'feed-up') { 'the app project' } else { "$($FeedServices -join ', ') (project $($StackEnv.name)-feed)" }
    # T-2442: a BUILD plan names the missing commit-tagged images (the pre-flight list)
    $dryMissing = @(Get-MmMissingImages -Groups @(@{ Sha8 = $drySha8; Services = @($dryServices) }))
    $plan = "BUILD (missing: $($dryMissing -join ', '))"
    if ($NoBuild) { $plan = "REFUSED: -NoBuild and missing $($dryMissing -join ', ')" }
    if ($ReuseImages -and (Test-MmShaImages -Services $dryServices -Sha8 $drySha8)) { $plan = 'REUSE (retag :prod, up --no-build, no build)' }
    elseif ($ReuseImages) {
        $twin = Find-MmSameTreeSha8 -Services $dryServices -Repo $dryRepo -FullSha $dryFull
        if ($twin) { $plan = "REUSE same tree as $twin (retag :$drySha8 and :prod, up --no-build, no build)" }
    }
    Write-Output "DRY RUN $Action $drySha8 ($($dryServices -join ', ')): $plan; untouched: $untouched"
    return
}
# ── T-1130: market data capture keeps running through any deploy during the session (one hold rule, MarketHoursHold.ps1) ──
# T-2123 (review 26 Oct #7): the test clock is honoured only under tests. MM_TEST_CLOCK=1 (the tests' marker, which also
# lets scripts/market_hours_guard.py read MM_NOW) refuses every production change unless a test passes its own lock
# second review 17 Nov: the collector is never changed under a test clock, whatever lock a caller names
if ($Action -eq 'feed-up' -and $Stack -eq 'prod' -and "$env:MM_TEST_CLOCK" -eq '1') {
    throw "T-2123: MM_TEST_CLOCK=1 (a test clock) is set: the collector is never changed under a test clock"
}
if ($Action -in @('up', 'build', 'down', 'feed-up', 'feed-down') -and $Stack -eq 'prod' -and "$env:MM_TEST_CLOCK" -eq '1' -and $LockName -eq 'Global\MarketMind-RunDocker') {
    throw "T-2123: MM_TEST_CLOCK=1 (a test clock) is set: no production '$Action' runs under a test clock"
}
# T-3802 review S1: -Now moves the clock every hold below reads (it could lift the collector's refusal), so it is a test
# switch only: honoured with MM_TEST_CLOCK=1 (which also keeps every production change on the machine-wide lock refused)
if ($Now -and "$env:MM_TEST_CLOCK" -ne '1') { throw "T-3802: -Now is a test clock (MM_TEST_CLOCK=1 only); the real clock decides a production '$Action'" }
$script:SessionAtStart = $false   # T-3802 review B1: the session hold as read before the lock wait (app up / build / down)
$script:TagsBefore = @{}   # second review: service -> the image id its :<tag> named before this run (put back on SESSION OPENED)
function Assert-MmSessionUnchanged([string]$Stage) {
    # T-3802 review B1: the holds below are read before the Run-Docker lock wait (up to 30 min, or -LockWaitMinutes) and
    # before a build that can take minutes. Read again after the wait and right before the containers change: when the
    # session hold began in between, this run never started (exit $RunDockerLockTimeoutExit, nothing replaced): the
    # collector is never changed in session, and an app deploy is run again under the session rules (scripts\mm.ps1
    # deploy restarts only the services a change reaches). -StartOnly and the dev stack are not changes in session.
    if ($Stack -ne 'prod' -or $StartOnly) { return }
    $opened = $null
    if ($Action -eq 'feed-up') { $h = Get-CollectorDeployHold -Now $Now; if ($h.Held) { $opened = $h } }
    elseif ($Action -eq 'feed-down') { $h = Get-ChangeFreezeHold -Now $Now; if ($h.Held) { $opened = $h } }
    elseif ($Action -in @('up', 'build', 'down') -and -not $script:SessionAtStart -and -not $AllowInSession) {
        $h = Get-ChangeFreezeHold -Now $Now; if ($h.Held) { $opened = $h }
    }
    if (-not $opened) { return }
    if ($maintenance) { Remove-Item -LiteralPath $maintenance -ErrorAction SilentlyContinue }
    # second review 17 Nov: a build or a reuse may already have moved the images' :<tag>; put back what it named before
    # this run, so "nothing was changed" holds (the containers still run what they ran)
    foreach ($svc in @($script:TagsBefore.Keys)) {
        if ($script:TagsBefore[$svc]) { try { & docker tag $script:TagsBefore[$svc] "marketmind/${svc}:$($StackEnv.image_tag)" 2>$null | Out-Null } catch { Write-Host "could not put back marketmind/${svc}:$($StackEnv.image_tag) ($($_.Exception.Message))" } }
    }
    Write-Host "SESSION OPENED: the session hold began ($($opened.Clock) IST, $($opened.Start)-$($opened.End) on trading day $($opened.Day)) $Stage; '$Action' was never started (nothing was changed). $(if ($Action -like 'feed-*') { "The collector changes after $($opened.End) IST: scripts\mm.ps1 deploy collector <sha>." } else { 'Run it again: scripts\mm.ps1 deploy <sha> (in session it restarts only the services the change reaches).' })"
    exit $RunDockerLockTimeoutExit
}
$FeedRunning = $false
if ($Action -eq 'feed-up') {
    $feedState = try { "$(& docker inspect -f '{{.State.Running}}' "$($StackEnv.name)-collector" 2>$null)".Trim() } catch { '' }
    $FeedRunning = $feedState -eq 'true'
}
if ($Action -eq 'feed-up' -and $Stack -eq 'prod') {
    # T-2123: the collector changes only outside the change freeze, through `mm deploy collector`; no -AllowInSession
    # override. -StartOnly never changes a running collector (it starts a stopped one from the same image, or does
    # nothing), so it is allowed any time. 4 Nov 08:38 IST: refusing it for a running collector made `mm start` report
    # "collector start FAILED" while the collector ran healthy on its recorded image.
    . (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
    $feedHold = Get-CollectorDeployHold -Now $Now
    if ($feedHold.Held -and -not $StartOnly) {
        throw "T-2123: the collector is not changed $($feedHold.Start)-$($feedHold.End) IST on trading day $($feedHold.Day) (no override); deploy it after $($feedHold.End) IST: scripts\mm.ps1 deploy collector <sha>"
    }
    if ($feedHold.Exception -and -not $StartOnly) { Write-Host $feedHold.Exception -ForegroundColor Yellow }
}
if ($Action -eq 'feed-down' -and $Stack -eq 'prod') {
    # T-2344: the collector is never stopped inside the change freeze (it would lose ticks for good); no override
    . (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
    $feedHold = Get-ChangeFreezeHold -Now $Now
    if ($feedHold.Held) { throw "T-2344: the collector is not stopped $($feedHold.Start)-$($feedHold.End) IST on trading day $($feedHold.Day) (no override)" }
}
if ($Action -in @('up', 'build', 'down') -and $Stack -eq 'prod') {
    . (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
    # T-1487 / T-1521: the session hold from deploy\ops.conf (the window every gate and deploy entry reads).
    # T-3802 (owner 17 Nov 2026: only the collector deploy is blocked in market hours): inside it the named app services
    # restart with a passed gate of this commit (scripts\mm.ps1 deploy picks the services the change reaches);
    # market-data only with the owner's reason; never a whole-stack up/build/down (it would restart market-data and
    # recreate every container); the collector is its own project (refused above).
    $hold = Get-ChangeFreezeHold -Now $Now
    $script:SessionAtStart = [bool]$hold.Held
    if ($hold.Held) {
        $when = "$($hold.Clock) IST on trading day $($hold.Day) ($($hold.Calendar))"
        if (-not $AllowInSession) {
            if ($Action -eq 'down') { throw "T-1130: 'down' refused at ${when}: it would stop market-data capture. Wait for $($hold.End) IST." }
            if ($Service.Count -eq 0) { throw "T-1130: a whole-stack '$Action' refused at ${when}: it would restart market-data. Deploy the changed services: scripts\mm.ps1 deploy <sha> (it restarts only the services the change reaches), or wait for $($hold.End) IST." }
        }
        # T-1487: never a gate-less restart in session (23 Oct: fee655e6 went live through -Service with no gate log)
        $holdSha = Resolve-MmFullSha -Repo (Join-Path $PSScriptRoot '..\..') -Ref $(if ($Ref) { $Ref } else { 'HEAD' })
        $decision = Get-MmInSessionDecision -Service $Service -FullSha $holdSha -ReuseImages:$ReuseImages -AllowInSession:$AllowInSession `
            -Reason $Reason -LocalData $LocalData -When "at $when" -EmergencyReason $EmergencyReason -Repo (Join-Path $PSScriptRoot '..\..')
        if (-not $decision.Allowed) { throw $decision.Message }
        $DeployLane = $decision.Lane; $DeployEvidence = $decision.Evidence
        Write-Host "In session ($when): $($decision.Lane) of $($Service -join ', ') ($($decision.Evidence)); every other service and the collector keep running." -ForegroundColor Yellow
    }
}
$smokeFailed = $false   # T-1133: set by the post-deploy smoke
$skipCompose = $false; $RestartedServices = $null   # T-1707: a full up whose plan recreates nothing runs no compose up
# T-897: a deploy and the nightly snapshot never run in parallel in the one compose project (RunDockerLock.ps1)
. (Join-Path $PSScriptRoot 'RunDockerLock.ps1')
if ($Action -in @('up', 'build', 'down', 'snapshot', 'ai-on', 'ai-off', 'feed-up', 'feed-down')) {
    $lockMinutes = 30
    if ('snapshot' -eq $Action) { $lockMinutes = 20 }   # a deploy waits out a whole snapshot; a snapshot waits less
    if ($LockWaitMinutes -gt 0) { $lockMinutes = $LockWaitMinutes }
    # T-3796: a timed-out wait changed nothing (no image, no container): one plain line and its own exit code, so
    # scripts\mm.ps1 says "never started" and does not roll back
    $lockHolder = if ('snapshot' -eq $Action) { 'the nightly snapshot' } elseif ($Action -in @('feed-up', 'feed-down')) { "a collector deploy or the night rest (Run-Docker $Action)" } else { "a deploy or rollback (Run-Docker $Action$(if ($Ref) { " of $Ref" }))" }
    try { $runDockerLock = Enter-RunDockerLock -Action $Action -WaitMinutes $lockMinutes -Name $LockName -Holder $lockHolder }
    catch [System.TimeoutException] { Write-Host "LOCK WAIT TIMED OUT: $($_.Exception.Message)"; exit $RunDockerLockTimeoutExit }
    if ($Action -in @('up', 'build', 'down', 'feed-up', 'feed-down')) {
        . (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
        Assert-MmSessionUnchanged 'while it waited for the Docker lock'
        if ($Action -in @('up', 'build') -and $Stack -eq 'prod') {
            # second review: what each :<tag> names before any build or retag of this run (put back if it never starts)
            foreach ($svc in $AllServices) {
                # PowerShell 5.1: a native "no such image" on stderr is terminating under ErrorAction Stop (26 Oct): try
                $tagNow = try { "$(& docker image inspect -f '{{.Id}}' "marketmind/${svc}:$($StackEnv.image_tag)" 2>$null)".Trim() } catch { '' }
                $script:TagsBefore[$svc] = $tagNow
            }
        }
    }
}
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$refSpec = if ($Ref) { "$Ref^{commit}" } else { 'HEAD' }
$sha = (& git -C $repoRoot rev-parse --verify $refSpec).Trim()
if ($LASTEXITCODE -ne 0 -or $sha -notmatch '^[0-9a-f]{40}$') {
    throw 'Could not identify the committed source revision. Commit the Docker setup before building.'
}
$sha8 = Get-MmSha8 $sha

# T-2508 R2: core/ (a commit from before the folder rename, a rollback target, has mia/)
$trackedPaths = @(& git -C $repoRoot ls-tree -r --name-only $sha -- core mia)
if ($LASTEXITCODE -ne 0) { throw 'Could not inspect committed source paths' }
$unsafePath = $trackedPaths | Where-Object {
    (($_ -match '(^|/)\.env($|\.)') -and ($_ -notmatch '(^|/)\.env\.example$')) -or
    ($_ -match '\.(sqlite|sqlite3|db|pem|key)$')
} | Select-Object -First 1
if ($unsafePath) { throw 'Refusing to build: committed core source contains a credential or runtime-state file path.' }

$contextBase = Join-Path $PSScriptRoot '.docker-context'
$contextRoot = Join-Path $contextBase $sha
$miaContext = Join-Path $contextRoot 'core'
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
            $spec = @('core', 'ai/src', 'ai/pyproject.toml', 'ai/requirements', 're:^docs/designs/ux-register\.json$',
                're:^docs/designs/[^/]+\.md$', 're:^docs/designs/design-system/tokens\.json$',
                're:^docs/reviews/[^/]+/[^/]*prereg[^/]*\.md$')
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
        $tarExit = $LASTEXITCODE
        # T-2508 R2: a commit from before the folder rename (a rollback or rebuild target) unpacks mia/ and aiad/; its
        # context takes this compose file's folder names (its images keep their own /opt/mia and /opt/aiad code roots)
        foreach ($pair in @(@('mia', 'core'), @('aiad', 'ai'))) {
            $old = Join-Path $contextRoot $pair[0]; $new = Join-Path $contextRoot $pair[1]
            if ((Test-Path -LiteralPath $old) -and -not (Test-Path -LiteralPath $new)) { Rename-Item -LiteralPath $old -NewName $pair[1] }
        }
        if ($tarExit -ne 0 -or -not (Test-Path -LiteralPath $miaContext)) {
            throw 'Could not unpack the committed core build context'
        }
        $miaDocs = Join-Path $miaContext 'docs'
        New-Item -ItemType Directory -Path $miaDocs -Force | Out-Null
        if (Test-Path -LiteralPath (Join-Path $contextRoot 'docs\designs')) {
            Copy-Item -LiteralPath (Join-Path $contextRoot 'docs\designs') -Destination $miaDocs -Recurse -Force
        }
        # T-831 follow-up: the replay jobs refuse a candidate whose pre-registration is missing, so they ship with the code
        if (Test-Path -LiteralPath (Join-Path $contextRoot 'docs\reviews')) {
            Copy-Item -LiteralPath (Join-Path $contextRoot 'docs\reviews') -Destination $miaDocs -Recurse -Force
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
# T-2123: the collector's own build context: only the modules it imports, core/config and the requirements
# (scripts/feed_context.py from the commit's core/ context), so an app change outside them never changes its image
$env:MARKETMIND_FEED_CONTEXT = "./.docker-context/$sha/feed"
if ($Action -eq 'feed-up' -and -not $StartOnly -and -not (Test-Path -LiteralPath (Join-Path $contextRoot 'feed\collector'))) {
    . (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')   # Get-MmPythonCandidates: the host Python
    $feedTool = Join-Path $repoRoot 'scripts\feed_context.py'
    $made = $false
    foreach ($py in (Get-MmPythonCandidates)) {
        $exe = $py[0]; $pre = @($py | Select-Object -Skip 1)
        & $exe @pre $feedTool --mia $miaContext --out (Join-Path $contextRoot 'feed') | Out-Host
        if ($LASTEXITCODE -eq 0) { $made = $true; break }
    }
    if (-not $made) { throw 'T-2123: the collector build context could not be made (scripts/feed_context.py)' }
}
$env:MARKETMIND_BUILD_SHA = $sha.Substring(0, 8)
$dataRoot = Join-Path $repoRoot ($StackEnv.data_dir.Replace('/', '\'))   # T-1137: the dev stack never uses production's data
New-Item -ItemType Directory -Path $dataRoot -Force | Out-Null
$dataRoot = (Resolve-Path -LiteralPath $dataRoot).Path
# T-3313: a further Kite account (core/config/kite_limits.yaml accounts; tracking only) gets its session-file variable in
# the broker from a generated compose override (scripts/kite_accounts_compose.py: a path only, in the folder the broker
# already mounts). With only the primary account registered nothing is written and no file is added: the stack is
# exactly the plain compose file. The collector's project never gets it (it streams on the primary account alone).
function Get-MmKiteAccountsOverride {
    $py = Join-Path $repoRoot '.venv-win\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $py)) { $py = 'python' }
    $out = Join-Path $dataRoot 'compose-kite-accounts.yaml'
    & $py -X utf8 (Join-Path $repoRoot 'scripts\kite_accounts_compose.py') --out $out | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'T-3313: the Kite accounts compose override could not be made' }
    if (Test-Path -LiteralPath $out) { return $out }
    return $null
}
# T-917 (owner 17 Oct: Settings showed "Machine role not set" on the live PC): a container's hostname is its id, so the
# client cannot match local-data/live-machines.txt itself, and a deploy without -MachineRole passed an empty role. The role
# is resolved HERE, on the host, and handed to Compose: -MachineRole (saved under local-data like the Kite redirect URL,
# outside Git) > the saved role > this computer's name listed in local-data/live-machines.txt (live; T-3505: on the
# machine, outside Git) > not set.
$roleFile = Join-Path $dataRoot 'machine-role'
if ($MachineRole) { Set-Content -LiteralPath $roleFile -Value $MachineRole -NoNewline }
$resolvedRole = $MachineRole
if (-not $resolvedRole -and (Test-Path -LiteralPath $roleFile)) {
    $savedRole = (Get-Content -LiteralPath $roleFile -Raw).Trim().ToLowerInvariant()
    if ($savedRole -in @('live', 'dev')) { $resolvedRole = $savedRole }
}
$liveMachinesFile = Join-Path $repoRoot 'local-data\live-machines.txt'
if (-not $resolvedRole -and (Test-Path -LiteralPath $liveMachinesFile)) {
    $listed = @(Get-Content -LiteralPath $liveMachinesFile | ForEach-Object { $_.Trim().ToUpperInvariant() } |
        Where-Object { $_ -and -not $_.StartsWith('#') })
    if ($listed -contains $env:COMPUTERNAME.ToUpperInvariant()) { $resolvedRole = 'live' }
}
$env:MARKETMIND_ROLE = $resolvedRole
# T-1258: the per-host AI mode and the one news writer (refuses on-demand + aiad); the dev stack has no AI, so the server
# writes its news
. (Join-Path $PSScriptRoot 'AiMode.ps1')
$aiHost = if ($Stack -eq 'dev') { [pscustomobject]@{ Mode = 'on-demand' } } else { Resolve-AiHostMode -DataRoot $dataRoot -AiMode $AiMode }
$env:MARKETMIND_AI_MODE = $aiHost.Mode
Write-Host "AI mode: $($aiHost.Mode) (the AI app writes the news while it runs)." -ForegroundColor Cyan
# T-1137: the stack's identity: separate images, port, role and market-data source for the dev stack (T-1575: values
# from deploy/docker/environments.json; T-972: containers <name>-web, -ideas, ...)
$env:MARKETMIND_NAME_PREFIX = $StackEnv.name
$env:MARKETMIND_IMAGE_TAG = $StackEnv.image_tag
$env:MARKETMIND_WEB_PORT = [string]$StackEnv.port
$env:MARKETMIND_MARKET_SOURCE = $StackEnv.market_source
# T-1661: the dev perf capture's one switch, deploy\ops.conf PERF_CAPTURE_ENABLED (missing = off), for web and ideas
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')   # Read-MmOpsConf
$perfCapture = "$((Read-MmOpsConf -Path (Join-Path $PSScriptRoot '..\ops.conf'))['PERF_CAPTURE_ENABLED'])".Trim().ToLowerInvariant()
$env:PERF_CAPTURE_ENABLED = if ($perfCapture -in @('1', 'true', 'yes', 'on')) { '1' } else { '0' }
# T-1392: the change-freeze window (deploy\ops.conf FREEZE_START / FREEZE_END, schedule anchors) for the in-app holds of
# ideas and jobs (shared.session.change_freeze: the Test-a-day runner); empty = the whole trading day is held
$opsConf = Read-MmOpsConf -Path (Join-Path $PSScriptRoot '..\ops.conf')
$env:MIA_FREEZE_START = "$($opsConf['FREEZE_START'])".Trim()
$env:MIA_FREEZE_END = "$($opsConf['FREEZE_END'])".Trim()
$env:MIA_REBUILD_IN_SESSION_ON = "$($opsConf['REBUILD_IN_SESSION_ON'])".Trim()   # owner 18 Nov 2026: a dated in-session rebuild
if (-not $StackEnv.kite_login) { $env:MARKETMIND_ROLE = 'dev' }   # T-490: the server refuses Kite login, keys and token exchange
# T-2508: an up with no -Service is of the project's whole set (Get-MmUpArgs: it removes the project's orphans), also on
# the dev stack, whose whole set is named below
$WholeSetUp = $Service.Count -eq 0
if ($Stack -eq 'dev') {
    if ($Action -in @('up', 'build') -and $Service.Count -eq 0) { $Service = $DevServices }
    if (@($Service | Where-Object { $_ -notin $DevServices })) { throw "T-1137: the dev stack runs only $($DevServices -join ', ')" }
}
# T-946: only the folders compose still bind-mounts (secrets, host-written and hand-edited files); the live data is in
# the named volumes of deploy/docker/data-volumes.json, prepared by Initialize-MmDataVolumes before 'up'.
$requiredDataDirs = @(
    'server-state', 'server-candles\config', 'server-candles\tickers', 'insight-session', 'orchestrator-state\morning-check',
    'aiad-client', 'archive-outbox', 'secrets', 'telemetry', 'watchdog', 'restart-requests',
    'logs',   # T-3477: the whole-day docker logs: log_copy.py writes them on the host, ideas reads them read-only
    '..\bhavcopy-inbox\fo'   # T-3604/T-3606: the NSE F&O bhavcopy inbox: jobs fetches into it (fo_bhavcopy_fetch) and loads it (fo_eod_load)
)
. (Join-Path $PSScriptRoot 'DataVolumes.ps1')
foreach ($name in $requiredDataDirs) {
    $dir = Join-Path $dataRoot $name
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
}
# T-1190: the machine's service token (every write route of ideas, trades and broker needs it; compose mounts the
# secrets folder read-only into web and the core services, not into ai). T-3415: the telemetry token (its own folder,
# mounted into ai and ideas only) opens ideas' events intake for the AI service's own log rows and nothing else.
# Each is created once, only when absent: 32 random bytes as hex, no BOM, never displayed. An existing token file is
# never read or replaced (delete it to rotate, then restart).
function New-MmTokenFile {
    param([Parameter(Mandatory)] [string]$Path, [Parameter(Mandatory)] [string]$Name)
    if ((Test-Path -LiteralPath $Path) -and (Get-Item -LiteralPath $Path).Length -gt 0) { return }
    $tokenBytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($tokenBytes) } finally { $rng.Dispose() }
    $tokenText = -join ($tokenBytes | ForEach-Object { $_.ToString('x2') })
    [System.IO.File]::WriteAllText($Path, $tokenText, (New-Object System.Text.UTF8Encoding($false)))
    $tokenText = $null; $tokenBytes = $null
    Write-Host "$Name created at $Path (not shown)." -ForegroundColor Cyan
}
$serviceTokenFile = Join-Path $dataRoot 'secrets\service-token'
New-MmTokenFile -Path $serviceTokenFile -Name 'T-1190: service token'
New-MmTokenFile -Path (Join-Path $dataRoot 'telemetry\telemetry-token') -Name 'T-3415: telemetry token'
# Compose bind-mounts these folders directly from the Windows checkout (T-946: secrets, host-written and hand-edited
# files only; the live data is in named volumes). Runtime data, candles and the Kite session never live in image layers.
$env:MARKETMIND_DATA_ROOT = $dataRoot.Replace('\', '/')
# T-2358: the server reads the live board from the checkout's docs folder (read-only), never a copy in its image
$env:MARKETMIND_BOARD_DIR = (Join-Path $repoRoot 'docs').Replace('\', '/')
# T-2589: the server reads the deploy log (releases on the Development page) from the host's deploy evidence folder,
# read-only; created here when a fresh machine has none yet, so the bind never makes a root-owned folder
$deployLogDir = Join-Path $LocalData 'deploy-smoke'   # the folder Add-MmDeployRecord writes
New-Item -ItemType Directory -Force -Path $deployLogDir | Out-Null
$deployLogDir = (Resolve-Path -LiteralPath $deployLogDir).Path
$env:MARKETMIND_DEPLOY_LOG_DIR = $deployLogDir.Replace('\', '/')
# MVP 028: ideas reads the research registry (System > Strategies) from the host's local-data/research/registry,
# read-only; created here when a fresh machine has none yet (the research tools write it; MM_RESEARCH_REGISTRY there)
$researchRegistryDir = Join-Path $LocalData 'research\registry'
New-Item -ItemType Directory -Force -Path $researchRegistryDir | Out-Null
$researchRegistryDir = (Resolve-Path -LiteralPath $researchRegistryDir).Path
$env:MARKETMIND_RESEARCH_REGISTRY_DIR = $researchRegistryDir.Replace('\', '/')
# T-3650: the fine-tune round results (the training runs write them), read-only in ai for the AI page's round cards
$modelEvalDir = Join-Path $LocalData 'models\eval'
New-Item -ItemType Directory -Force -Path $modelEvalDir | Out-Null
$modelEvalDir = (Resolve-Path -LiteralPath $modelEvalDir).Path
$env:MARKETMIND_MODEL_EVAL_DIR = $modelEvalDir.Replace('\', '/')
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
# T-1917: the owner's Tailscale login(s) live in a machine-only file (never in git), so every deploy - whatever shell
# starts it - passes the same list; a value already set in the environment wins. Committee review 13 Nov 2026: a release
# of the web app on the live machine is refused without the list (OwnerList.ps1).
. (Join-Path $PSScriptRoot 'OwnerList.ps1')
$env:MIA_OWNER_TAILSCALE_LOGINS = Get-MmOwnerLogins -DataRoot $dataRoot -Current $env:MIA_OWNER_TAILSCALE_LOGINS
$ownerListRefusal = Get-MmOwnerListRefusal -Stack $Stack -Role $env:MARKETMIND_ROLE -Action $Action -Service $Service -Logins $env:MIA_OWNER_TAILSCALE_LOGINS
if ($ownerListRefusal) { throw $ownerListRefusal }
Push-Location $PSScriptRoot
try {
    $dockerArgs = @('compose', '--project-name', $Project, '--file', 'compose.yaml')
    $kiteAccounts = Get-MmKiteAccountsOverride
    if ($kiteAccounts) { $dockerArgs += @('--file', $kiteAccounts) }
    if ($Stack -eq 'dev' -and $Mirror) {
        if (-not (& docker network ls --filter "name=^$($ProdEnv.name)_backend`$" --format '{{.Name}}')) { throw "T-1137: -Mirror needs the production stack running (network $($ProdEnv.name)_backend)" }
        $dockerArgs += @('--file', 'compose.dev-mirror.yaml')
        Write-Host 'Dev stack market data: MIRRORED read-only from production (no Kite key here).' -ForegroundColor Cyan
    }
    if ($DebugPython) {
        if ($Stack -ne 'dev') { throw 'T-2440: -DebugPython is for the dev stack only; production never loads compose.dev-debug.yaml' }
        $dockerArgs += @('--file', 'compose.dev-debug.yaml')
        Write-Host 'Dev stack: Python services under debugpy, debug ports 127.0.0.1:5678-5681 (VS Code: Attach to ...).' -ForegroundColor Cyan
    }
    # T-1258: ai-mode always adds the ai service's egress network and limits; every command then includes the 'ai'
    # profile, so ai is built, started, recreated and stopped with the stack like a tier-1 service
    $aiAlways = $Stack -eq 'prod' -and $aiHost.Mode -eq 'always'
    if ($aiAlways) { $dockerArgs += @('--file', 'compose.ai-always.yaml') }
    # T-1172 (owner 21 Oct, tier 3 on demand): ai sits behind the compose profile 'ai', so a plain 'up' does not start
    # it. Every full build still makes its image from the same gated commit as the rest (ai-on then starts that image,
    # never a build of its own); a deploy or rollback recreates it only when AI is running now. T-1225: the ai-web page
    # container is retired (the AI screens are core pages under /ai); a full deploy's --remove-orphans removes an old one.
    $AiServices = @('ai')
    $aiProfile = @('--profile', 'ai')
    $aiRunning = $Stack -eq 'prod' -and (Test-MmAiRunning -Project $Project -AiServices $AiServices)
    $aiContainerUp = $aiRunning
    if ($aiAlways) { $aiRunning = $true }
    $aiNamed = @($Service | Where-Object { $_ -in $AiServices }).Count -gt 0
    if ($Action -in @('ai-on', 'ai-off')) {
        if ($Stack -ne 'prod') { throw 'T-1172: the dev stack has no AI services' }
        # T-3495: on an always host the container rests with the stack; ai-on / ai-off start / stop it then (AiMode.ps1)
        $stackResting = Test-Path -LiteralPath (Join-Path $dataRoot 'watchdog\resting')
        $aiSwitch = Get-MmAiSwitch -Action $Action -AiAlways $aiAlways -ContainerUp $aiContainerUp -StackResting $stackResting
        if ($aiSwitch -eq 'model') {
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
            [void](Set-MmAiHostFirewall -Project $Project -RepoRoot $repoRoot -AiContainer "$($env:MARKETMIND_NAME_PREFIX)-ai")   # T-3533
            Write-Host 'AI is on: the ai service (its screens are the AI tab of the web app). Stop it with scripts\mm.ps1 ai off.' -ForegroundColor Green
        } else {
            # T-3477: its docker log goes with the container: the whole-day copy takes the last lines first
            Write-MmLogCopy -RepoRoot $repoRoot   # T-3537: one retry, then a loud line; the step goes on
            & docker @dockerArgs @aiProfile rm --stop --force @AiServices
            if ($LASTEXITCODE -ne 0) { throw 'docker compose rm of the AI services failed' }
            Write-Host 'AI is off: the ai service stopped; trading services untouched. Start it with scripts\mm.ps1 ai on.' -ForegroundColor Green
        }
        return
    }
    if ($Action -eq 'snapshot') {
        # T-764 (C-06): an online, consistent snapshot of the data root taken INSIDE the Docker VM (the databases are WAL
        # and their lock files are not shared with Windows), then the restore drill into a scratch folder. Snapshots are
        # kept under local-data\snapshots (copy-only; Copy-BackupToDrive.ps1 copies the newest verified one to an external disk).
        $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
        $snapRoot = Join-Path $repoRoot 'local-data\snapshots'
        New-Item -ItemType Directory -Path $snapRoot -Force | Out-Null
        $snapMount = (Resolve-Path -LiteralPath $snapRoot).Path.Replace('\', '/')
        if (-not $NoBuild) {
            & docker @dockerArgs build ideas
            if ($LASTEXITCODE -ne 0) { throw 'docker compose build failed' }
        }
        # T-946: the live data is in the named volumes: each is laid over its old folder name under /data (the D: copy
        # below it is the pre-migration rollback copy and is hidden), and the host-written morning check over that
        $volumeMounts = @()
        foreach ($v in @(Get-MmDataVolumes -Prefix $env:MARKETMIND_NAME_PREFIX | Where-Object { $_.Copy })) {
            $volumeMounts += @('-v', "$($v.Name):/data/$($v.HostDir)")
        }
        $volumeMounts += @('-v', "${env:MARKETMIND_DATA_ROOT}/orchestrator-state/morning-check:/data/orchestrator-state/morning-check:ro")
        # T-1134: low priority (nice 19, idle I/O) like the after-close copy - a 22-67 min snapshot at normal priority
        # coincided with 2-75 s event-loop lags on 24 Oct 04:29-04:40.
        # owner 16 Nov 2026: the restore drill is refused when it would leave D: under deploy\ops.conf DISK_FREE_FLOOR_GB
        # (data_backup.snapshot restore_room). The value goes in as an environment variable, never a new argument: an
        # image older than the floor (a checkout ahead of the deployed image, a rollback) simply ignores it
        $floorGb = "$($opsConf['DISK_FREE_FLOOR_GB'])".Trim()
        $floorEnv = if ($floorGb -match '^\d+(\.\d+)?$') { @('-e', "MM_DISK_FREE_FLOOR_GB=$floorGb") } else { @() }
        $run = @('run', '--rm', '--no-deps') + $floorEnv + @('-v', "${env:MARKETMIND_DATA_ROOT}:/data") + $volumeMounts + @('-v', "${snapMount}:/snapshots", 'ideas',
                 'nice', '-n', '19', 'ionice', '-c', '3', 'python', '-m', 'data_backup.snapshot')
        # T-3028 (owner 6 Nov 2026): incremental and compressed. The newest snapshot that passed its restore drill is the
        # base: an unchanged file is hard-linked to its verified copy there (same /snapshots mount), so a night costs
        # only what changed and every snapshot is still a full tree for the drill below. An image whose tool has no
        # --base (after a rollback) takes a full copy.
        $incremental = @()
        if (Test-MmSnapshotHasBase -DockerArgs $dockerArgs) {   # T-3240: a docker stderr warning no longer stops the snapshot
            $incremental = @('--compress')
            $baseSnap = Get-MmNewestVerifiedSnapshot -Root $snapRoot
            if ($baseSnap) { $incremental += @('--base', "/snapshots/$baseSnap") }
        }
        & docker @dockerArgs @run snapshot --source /data --dest "/snapshots/$stamp" @incremental
        if ($LASTEXITCODE -ne 0) { throw "snapshot failed; the folder $snapRoot\$stamp is kept for inspection" }
        $drillOut = & docker @dockerArgs @run drill --backup "/snapshots/$stamp" --scratch "/snapshots/restore-drill-$stamp"
        $drillExit = $LASTEXITCODE
        $scratch = Join-Path $snapRoot "restore-drill-$stamp"
        if ($drillExit -ne 0) {
            # a refusal for want of free space wrote nothing: give its plain reason, not a copy that is not there
            $why = ''
            try { $why = [string]@((@($drillOut) | Where-Object { "$_".StartsWith('{') } | Select-Object -Last 1 | ConvertFrom-Json).problems)[0] } catch { $why = '' }
            if ($why -like 'not restored:*') { throw "restore drill FAILED, $why" }
            throw "restore drill FAILED; the restored copy is kept at $scratch"
        }
        Remove-Item -LiteralPath $scratch -Recurse -Force   # only the drill's own temporary restored copy
        # T-814: the success marker, written only after a passed drill (PowerShell 5.1 turns docker's stderr progress into
        # error records, so a caller cannot trust the exit code); it carries the drill's own JSON result.
        Set-Content -LiteralPath (Join-Path $snapRoot "$stamp\DRILL_OK") -Value (@($drillOut) -join "`n") -Encoding utf8
        Write-Host "Snapshot $snapRoot\$stamp verified by a restore drill." -ForegroundColor Green
        return
    }
    if ($Action -eq 'aiad-token') {
        # T-795: create core's ai client once. The token is captured in memory and written only to the machine-local
        # file that Compose mounts read-only into the ideas and broker services; it is never displayed or logged.
        # T-367: core's client may use only the capabilities core calls (no list = every capability, also future ones).
        # tests/ops/test_t367_ai_core_capabilities.py maps every core -> ai call to one of these.
        $aiadMiaCapabilities = @('market/explain_decision', 'market/answer_question', 'market/pullback_read', 'market/second_opinion', 'text/generate', 'knowledge/publish',
            'knowledge/search', 'knowledge/purge', 'knowledge/intake', 'news/read', 'model/warm', 'channel/read', 'channel/ingest')   # T-4238: the channel watch relay (re-run -Action aiad-token to apply the list)
        $capabilityArgs = @($aiadMiaCapabilities | ForEach-Object { '--capability'; $_ })
        $tokenFile = Join-Path $dataRoot 'aiad-client\client-token'
        if (Test-Path -LiteralPath $tokenFile) {
            # the token stays; only the client's allow-list is set (idempotent)
            $null = & docker @dockerArgs @aiProfile run --rm --no-deps ai ai-router client set mia @capabilityArgs
            if ($LASTEXITCODE -ne 0) { throw 'ai client set (capabilities) failed' }
            Write-Host 'ai client token already present (not shown); its capabilities were set. Delete the file to replace it.'
            return
        }
        & docker @dockerArgs @aiProfile build ai
        if ($LASTEXITCODE -ne 0) { throw 'docker compose build ai failed' }
        $null = & docker @dockerArgs @aiProfile run --rm --no-deps ai ai-router client revoke mia
        $created = & docker @dockerArgs @aiProfile run --rm --no-deps ai ai-router client add mia --description 'core in Docker (T-795)' @capabilityArgs
        $token = @($created | Where-Object { $_ -match '^aiad_[A-Za-z0-9_-]{20,}$' }) | Select-Object -First 1
        $created = $null
        if (-not $token) { throw 'ai returned no client token; nothing was written.' }
        [System.IO.File]::WriteAllText($tokenFile, $token)
        $token = $null
        Write-Host "ai client token written to $tokenFile (not shown). Restart ideas and broker to use it." -ForegroundColor Green
        return
    }
    # T-2123 / T-2344: the one stop of the collector's project, run by 'down' (first) and by 'feed-down' (alone)
    $feedDown = @('compose', '--project-name', "$Project-feed", '--file', 'compose.feed.yaml', 'down')
    switch ($Action) {
        'up' {
            # T-2123 cutover guard: a full up runs --remove-orphans, which would remove the collector still created by the
            # old one-project compose (it carries this project's label); it moves to its own project first
            if ($WholeSetUp) {
                $legacyApp = try { Get-MmContainerLabel "$Project-live-signals" 'com.docker.compose.project' } catch { '' }
                if ($legacyApp -eq $Project) { throw "T-2123: $Project-live-signals still runs in the app project: move it to its own project first, off-market: scripts\mm.ps1 deploy collector <sha> (a full up would remove it as an orphan)" }
            }
            # T-765: a deploy recreates containers; the watchdog pauses healing while this flag is fresh (max 2 h).
            $maintenance = Join-Path $dataRoot 'watchdog\maintenance'
            New-Item -ItemType Directory -Path (Split-Path $maintenance) -Force | Out-Null
            Set-Content -LiteralPath $maintenance -Value "deploy $sha" -Encoding utf8
            # T-1172: a full deploy (or a named AI service) also builds the AI images, so they always match the gated commit
            $buildProfile = if ($Stack -eq 'prod' -and ($Service.Count -eq 0 -or $aiNamed)) { $aiProfile } else { @() }
            # T-1416: the images this deploy needs, tagged :<sha8> as well as :prod (DeployImages.ps1)
            $imageServices = if ($Service.Count -gt 0) { $Service } else { $AllServices }
            # T-2442: a start that never builds needs only the images of the services it starts (ai only when it runs)
            if ($NoBuild -and $Service.Count -eq 0) { $imageServices = Get-MmDeployServices -AllServices $AllServices -AiAlways $aiAlways -AiRunning $aiRunning -AiServices $AiServices }
            $reused = $false
            if ($Stack -eq 'prod' -and $ReuseImages) {
                $reused = Restore-MmShaImages -Services $imageServices -Sha8 $sha8 -Tag $env:MARKETMIND_IMAGE_TAG
                if ($reused) { Write-Host "T-1416: ${sha8} from its commit-tagged images (no build): $($imageServices -join ', ')." -ForegroundColor Cyan }
                else {
                    # T-1707: the main merge commit of a deployed develop commit has the same tree: its images, no build
                    $twin = Find-MmSameTreeSha8 -Services $imageServices -Repo $repoRoot -FullSha $sha
                    if ($twin) { $reused = Restore-MmShaImages -Services $imageServices -Sha8 $sha8 -Tag $env:MARKETMIND_IMAGE_TAG -SourceSha8 $twin }
                    if ($reused) { Write-Host "T-1707: ${sha8} has the same tree as $twin; its images reused (no build): $($imageServices -join ', ')." -ForegroundColor Cyan }
                    else { Write-Host "T-1416: not every marketmind/<service>:${sha8} image is present (nor for a commit with the same tree); rebuilding $sha8." -ForegroundColor Yellow }
                }
            }
            if (-not $reused -and $NoBuild) {
                # T-2442: the morning start (start-desired) makes no image: refused with the list, no container touched
                Remove-Item -LiteralPath $maintenance -ErrorAction SilentlyContinue
                $missing = @(Get-MmMissingImages -Groups @(@{ Sha8 = $sha8; Services = @($imageServices) }))
                throw "T-2442: -NoBuild: not every image of $sha8 exists (missing: $($missing -join ', ')); nothing was started or stopped. Deploy a gated commit: scripts\mm.ps1 deploy <sha>"
            }
            if (-not $reused) {
                # T-2633: production builds only the images whose inputs (Get-MmImageInputs: the git blobs each image is
                # built from) changed since the commit the service runs now; the others take that commit's image (same
                # content), so the restart plan below keeps their containers running. The dev stack builds as before.
                $buildServices = @($Service)
                if ($Stack -eq 'prod') {
                    $runs = @{}
                    $desired = Get-MmDesiredMap -LocalData $LocalData -Services $imageServices
                    foreach ($svc in $imageServices) { $runs[$svc] = @($desired[$svc], (Get-MmContainerBuildSha "$Project-$svc")) }
                    $same = Restore-MmUnchangedImages -Services $imageServices -Repo $repoRoot -FullSha $sha -Candidates $runs -Tag $env:MARKETMIND_IMAGE_TAG
                    $buildServices = @($imageServices | Where-Object { $_ -notin $same.Reused })
                    Write-Host (Format-MmInputsLine -Result $same -Build $buildServices) -ForegroundColor Cyan
                }
                if ($buildServices.Count -gt 0 -or $Stack -ne 'prod') {
                    # T-1201: several role images share one recipe (ideas/broker/trades/market-data; jobs). Build
                    # one of each recipe first so the full build reuses the layers instead of running the same pip install
                    # twice in parallel (22 Oct 02:40: the duplicate jobs build failed to reach PyPI while collector built).
                    # Owner, 12 Nov 2026 (release speed): web (its own recipe, the longest build: next build ~75 s) builds
                    # in that first pass beside them instead of after it, and the second pass builds only what is left
                    $firstOfRecipe = @(@('ideas', 'jobs') | Where-Object { $_ -in $buildServices })
                    # Pipeline 17 Nov 2026: ai (its own recipe as well: no shared layer to wait for) builds in that first
                    # pass too, so the second pass is only the three images that reuse the first pass's Python layers
                    $firstPass = @()
                    if ($Service.Count -eq 0 -and $firstOfRecipe.Count -gt 0) {
                        $firstPass = @($firstOfRecipe + @(@('web') | Where-Object { $_ -in $buildServices }) +
                            @(@($AiServices) | Where-Object { $_ -in $buildServices -and $buildProfile.Count -gt 0 }))
                        & docker @dockerArgs @buildProfile build @firstPass
                        if ($LASTEXITCODE -ne 0) { throw 'docker compose build failed' }
                    }
                    $rest = @($buildServices | Where-Object { $_ -notin $firstPass })
                    if ($script:SessionAtStart -and $rest.Count -gt 0) {
                        # T-3802 safety review S4: in session one image at a time beside the live stack (BuildKit takes no
                        # CPU cap; the dependency layers are cached, only the code layer builds; a dependency-lock change
                        # is refused in session by the session plan, scripts/hotfix_plan.py session_blockers)
                        Write-Host "In session: building $($rest -join ', ') one image at a time (cached dependency layers, code layer only)." -ForegroundColor Yellow
                        foreach ($one in $rest) {
                            & docker @dockerArgs @buildProfile build $one
                            if ($LASTEXITCODE -ne 0) { throw "docker compose build of $one failed" }
                        }
                    } elseif ($rest.Count -gt 0 -or -not $firstPass) {
                        & docker @dockerArgs @buildProfile build @rest
                        if ($LASTEXITCODE -ne 0) { throw 'docker compose build failed' }
                    }
                    if ($Stack -eq 'prod') { Save-MmShaTags -Services $buildServices -Sha8 $sha8 -Tag $env:MARKETMIND_IMAGE_TAG }
                }
            }
            # T-946: every data volume exists with its service owner; refused when a volume is still empty while its D:
            # folder holds data (Migrate-ToVolumes.ps1 has not run). The dev stack starts empty volumes (replay seeded below).
            Initialize-MmDataVolumes -Prefix $env:MARKETMIND_NAME_PREFIX -Project $Project -Image "marketmind/ideas:$($env:MARKETMIND_IMAGE_TAG)" -DataRoot $dataRoot -AllowEmpty:($Stack -eq 'dev')
            # T-1137 (owner decision 20 Oct: replay by default): the dev stack gets a COPY of production's recorded sessions on
            # its first start (or with -ReseedReplay): recordings, catalogue, universe, minute history and VIX. Production is
            # only read (mounted read-only); the backtest cache and the AI notes are left out (rebuildable / not market data).
            # T-946: from production's replay volume into the dev stack's own (from the D: folder before the migration).
            if ($Stack -eq 'dev') {
                $devReplay = "$($env:MARKETMIND_NAME_PREFIX)-replay-data"
                $prodVolume = "$($ProdEnv.name)-replay-data"
                $prodSource = if (@(& docker volume ls -q) -contains $prodVolume) { $prodVolume } else { (Join-Path $repoRoot 'local-data\docker\replay-data').Replace('\', '/') }
                $seeded = (& docker run --rm --network none -v "${devReplay}:/dev-replay:ro" "marketmind/ideas:$($env:MARKETMIND_IMAGE_TAG)" sh -c 'test -d /dev-replay/live_sessions && echo yes') -eq 'yes'
                if ($ReseedReplay -or -not $seeded) {
                    $subs = 'live_sessions catalogue universe minute_history vix reconcile'
                    & docker run --rm --network none --user 0 -v "${prodSource}:/prod:ro" -v "${devReplay}:/dev-replay" "marketmind/ideas:$($env:MARKETMIND_IMAGE_TAG)" sh -c "for s in $subs; do if [ -d /prod/`$s ]; then cp -a /prod/`$s /dev-replay/; fi; done; chown -R 10001:10001 /dev-replay"
                    if ($LASTEXITCODE -ne 0) { throw 'T-1137: copying the recorded sessions into the dev replay volume failed' }
                    Write-Host "Dev stack: recorded sessions copied from production into the volume $devReplay (replay data, production untouched)." -ForegroundColor Cyan
                }
                # T-2585: a fresh clone has no production to copy from, so the Desk's TEST lane starts empty. One finished
                # SIMULATED Test-a-day sample run (backtest.sandbox.sample_run, labelled TEST / HISTORICAL REPLAY
                # (SIMULATED)) goes into the dev stack's own volumes; it writes nothing when any run request exists.
                $devOrch = "$($env:MARKETMIND_NAME_PREFIX)-orchestrator-state"
                $devJobs = "$($env:MARKETMIND_NAME_PREFIX)-jobs-state"
                $sample = @(& docker run --rm --network none --user 10001:10001 -v "${devOrch}:/var/lib/mia/orchestrator" -v "${devJobs}:/var/lib/mia/jobs" "marketmind/ideas:$($env:MARKETMIND_IMAGE_TAG)" python -m backtest.sandbox.sample_run --requests /var/lib/mia/orchestrator/test-day/requests --runs /var/lib/mia/jobs/test-day 2>&1)
                if ($LASTEXITCODE -ne 0) { Write-Host "WARN: T-2585 sample Test-a-day run not written: $($sample -join ' ')" -ForegroundColor Yellow }
                else { Write-Host "Dev stack: $($sample -join ' ')" -ForegroundColor Cyan }
                # T-2585: and a few closed SIMULATED trades for the Trades pages (trades.dev_sample, names end
                # "(SIMULATED)"), into the dev stack's own tracker-state volume, only while that file holds no trade
                $devTracker = "$($env:MARKETMIND_NAME_PREFIX)-tracker-state"
                $trades = @(& docker run --rm --network none --user 10001:10001 -v "${devTracker}:/var/lib/mia/tracker" "marketmind/trades:$($env:MARKETMIND_IMAGE_TAG)" python -m trades.dev_sample --dev-stack --db /var/lib/mia/tracker/tracker.sqlite3 2>&1)
                if ($LASTEXITCODE -ne 0) { Write-Host "WARN: T-2585 sample trades not written: $($trades -join ' ')" -ForegroundColor Yellow }
                else { Write-Host "Dev stack: $($trades -join ' ')" -ForegroundColor Cyan }
            }
            # T-1172: AI running now (or named) -> it is redeployed with the rest; AI off stays off (a normal state).
            # T-1550: the one coverage rule (DeployImages.ps1), the same one scripts/mm.ps1 checks after the deploy
            $upServices = Get-MmDeployServices -AllServices $AllServices -Service $Service -AiAlways $aiAlways -AiRunning $aiRunning -AiServices $AiServices
            if (@($upServices | Where-Object { $_ -in $AiServices }).Count -gt 0) { $dockerArgs += $aiProfile }
            elseif ($Stack -eq 'prod' -and $Service.Count -eq 0) { Write-Host 'AI is off (on demand): its images were rebuilt from this commit; start it with scripts\mm.ps1 ai on.' -ForegroundColor Cyan }
            # T-2442 pre-flight (review 30 Oct: 10 NOT DEPLOYED / 9 ROLLBACK rows, mostly "image missing" found by the
            # post-up check after the containers were recreated): every service this up starts has its
            # marketmind/<service>:<sha8> image now (built or reused), or nothing is recreated
            if ($Stack -eq 'prod') {
                $missing = @(Get-MmMissingImages -Groups @(@{ Sha8 = $sha8; Services = @($(if ($Service.Count -gt 0) { $Service } else { $upServices })) }))
                if ($missing) {
                    Remove-Item -LiteralPath $maintenance -ErrorAction SilentlyContinue
                    throw "T-2442: image pre-flight: missing $($missing -join ', ') after the build; no container was recreated or stopped"
                }
            }
            if (-not $WholeSetUp) {
                $dockerArgs += Get-MmUpArgs -Service $Service
                Write-Host "Recreating only: $($Service -join ', '); the other services keep their running version." -ForegroundColor Yellow
            } elseif ($Stack -eq 'prod' -and -not $RestartAll) {
                # T-1707: recreate only the services whose image or compose config changed; the others keep running
                $restart = Get-MmRestartPlan -Services $upServices -Prefix $Project -Tag $env:MARKETMIND_IMAGE_TAG -ComposeArgs $dockerArgs
                $RestartedServices = $restart.Recreate
                Write-Host (Format-MmRestartLine -Plan $restart) -ForegroundColor Cyan
                if ($restart.Recreate) { $dockerArgs += Get-MmUpArgs -Service $restart.Recreate -WholeSet }
                else { $skipCompose = $true }
            } else {
                if ($Stack -eq 'prod') { Write-Host 'T-1707: -RestartAll given: every service is recreated.' -ForegroundColor Cyan }
                $dockerArgs += Get-MmUpArgs -Service $Service -WholeSet   # dev: its whole set ($DevServices)
            }
        }
        # T-1172: down, build, ps and logs include the on-demand AI services (down stops them too; build keeps their images current)
        'down' {
            # T-2123 / owner 29 Oct: the night rest stops both projects (off-market; refused in the freeze above): the
            # collector's project first, then the app (whose network it joins); volumes and images stay
            & docker @feedDown
            if ($LASTEXITCODE -ne 0) { throw "docker compose down of $Project-feed failed with exit code $LASTEXITCODE" }
            # T-3220 (owner 7 Nov 2026: "keep AI up for news"): -Service names what stops; the rest before a day without
            # a session names every app service except ai (rest_cycle.py keep_ai_tonight). Containers are removed like
            # a down; the project network stays for the services left running.
            if ($Service.Count -gt 0) { $dockerArgs += $aiProfile + @('rm', '--stop', '--force') + $Service }
            else { $dockerArgs += $aiProfile + @('down', '--remove-orphans') }
        }
        'feed-down' {
            # T-2344: only the collector's project, the same command 'down' runs first; the app project keeps running
            $dockerArgs = $feedDown
        }
        'feed-up' {
            # T-2123: the collector's own project, the only path that changes it (mm deploy collector) or starts it
            # (-StartOnly: the morning start). It joins the app project's backend network by name.
            $maintenance = Join-Path $dataRoot 'watchdog\maintenance'
            New-Item -ItemType Directory -Path (Split-Path $maintenance) -Force | Out-Null
            Set-Content -LiteralPath $maintenance -Value "deploy collector $sha" -Encoding utf8
            if (-not (& docker network ls -q --filter "name=^$($Project)_backend`$")) { throw "T-2123: the app network $($Project)_backend is missing: start the app project first (Run-Docker -Action up)" }
            $dockerArgs = @('compose', '--project-name', "$Project-feed", '--file', 'compose.feed.yaml')
            # T-1707: JSON read (PS 5.1 quoting); no container = '' (inspect's stderr is terminating under Stop)
            # T-2508 R1: <stack>-live-signals is the collector's container name before the rename (in the app project
            # before T-2123, in the feed project after); a deploy of the collector removes it before collector starts
            $legacy = try { Get-MmContainerLabel "$Project-live-signals" 'com.docker.compose.project' } catch { '' }
            if ($StartOnly) {
                if ($FeedRunning) { Write-Host 'T-2123: the collector is already running: nothing to start.' -ForegroundColor Cyan; $skipCompose = $true }
                elseif (-not (& docker image ls -q "marketmind/collector:$($env:MARKETMIND_IMAGE_TAG)")) { throw "T-2123: no marketmind/collector:$($env:MARKETMIND_IMAGE_TAG) image to start: run scripts\mm.ps1 deploy collector <sha> (off-market)" }
                else { $dockerArgs += @('up', '--detach', '--no-build', '--no-recreate') }
            } else {
                $reusedFeed = $false
                if ($Stack -eq 'prod' -and $ReuseImages) { $reusedFeed = Restore-MmShaImages -Services $FeedServices -Sha8 $sha8 -Tag $env:MARKETMIND_IMAGE_TAG }
                # owner, 12 Nov 2026 (deploy\ops.conf RELEASE_FAST_UNTIL, through 2 Dec): the collector's fingerprint (its
                # build context and recipe); while the switch holds, a running commit with the same fingerprint lends its
                # image (no build), so compose keeps the running collector
                $feedInputs = if ($Stack -eq 'prod') { Get-MmFeedInputs -ContextDir (Join-Path $contextRoot 'feed') -ComposeFile (Join-Path $PSScriptRoot 'compose.feed.yaml') } else { '' }
                if (-not $reusedFeed -and $Stack -eq 'prod' -and $ReuseImages -and $feedInputs) {
                    $fast = Test-MmReleaseFast
                    if ($fast.On) {
                        $runsC = @((Get-MmDesiredMap -LocalData $LocalData -Services $FeedServices -Record collector)[$FeedServices[0]])
                        $from = Restore-MmUnchangedFeedImage -LocalData $LocalData -Sha8 $sha8 -Inputs $feedInputs -Candidates $runsC -Tag $env:MARKETMIND_IMAGE_TAG
                        if ($from) { $reusedFeed = $true; Write-Host "$($fast.Line)`nT-2123: the collector's build context is unchanged since $from; its image reused (no build)." -ForegroundColor Cyan }
                    }
                }
                if (-not $reusedFeed) {
                    & docker @dockerArgs build @FeedServices
                    if ($LASTEXITCODE -ne 0) { throw 'docker compose build of the collector failed' }
                    if ($Stack -eq 'prod') { Save-MmShaTags -Services $FeedServices -Sha8 $sha8 -Tag $env:MARKETMIND_IMAGE_TAG }
                }
                if ($Stack -eq 'prod') { Save-MmFeedInputs -LocalData $LocalData -Sha8 $sha8 -Inputs $feedInputs }
                $dockerArgs += @('up', '--detach', '--no-build')
            }
            # cutover (once): the old collector container (old name, either project) goes only here, off-market: a
            # deploy of the collector (refused in the freeze); a morning start never removes a container
            if (-not $skipCompose -and -not $StartOnly -and $legacy) {
                Write-Host "T-2123: removing the old $Project-live-signals (project $legacy) before its own project starts it." -ForegroundColor Yellow
                & docker rm -f "$Project-live-signals" | Out-Null
            }
            $upServices = $FeedServices
        }
        'build' {
            $dockerArgs += $aiProfile + @('build')
        }
        'ps' { $dockerArgs += $aiProfile + @('ps') }
        'logs' { $dockerArgs += $aiProfile + @('logs', '--follow') }
    }
    $composeExit = 0
    # T-3477: the containers this step recreates or removes take their docker log with them: copy its new lines first
    if ($Stack -eq 'prod' -and -not $skipCompose -and $Action -in @('up', 'down', 'feed-up', 'feed-down')) {
        Write-MmLogCopy -RepoRoot $repoRoot   # T-3537: one retry, then a loud line; the step goes on
    }
    if (-not $skipCompose -and $Action -in @('up', 'down', 'feed-up', 'feed-down')) { Assert-MmSessionUnchanged 'while it built' }   # T-3802 review B1
    if (-not $skipCompose -and $Action -eq 'up' -and $Stack -eq 'prod' -and $NoBuild -and (Get-ChangeFreezeHold -Now $Now).Held) {
        # second review 17 Nov: a start (start-desired, the morning start) inside the session only starts stopped
        # containers; it never recreates a running one, whatever image the record names (market-data included)
        $dockerArgs = @(Add-MmNoRecreate -Words $dockerArgs)
        Write-Host 'In session: the start only starts stopped containers (--no-recreate); a running container is never recreated.' -ForegroundColor Yellow
    }
    if (-not $skipCompose) { & docker @dockerArgs; $composeExit = $LASTEXITCODE }
    if ($Action -in @('up', 'feed-up') -and $maintenance) {
        # T-1883: the watchdog's mark of this finished deploy (watchdog.py DEPLOY_MARK): a container started inside it is
        # this deploy's planned recreation, not an incident, also when no watchdog run saw the maintenance flag
        Set-Content -LiteralPath (Join-Path (Split-Path $maintenance) 'last-deploy') -Value "deploy $sha" -Encoding utf8
        Remove-Item -LiteralPath $maintenance -ErrorAction SilentlyContinue
    }
    if ($composeExit -ne 0) { throw "docker compose $Action failed with exit code $composeExit" }
    # T-3533: every production up (deploy, rollback, start-desired) re-applies the ai host firewall; a skipped
    # compose up too (T-1707), since the VM loses the rule when Docker Desktop restarts
    if ($Action -eq 'up' -and $Stack -eq 'prod') {
        [void](Set-MmAiHostFirewall -Project $Project -RepoRoot $repoRoot -AiContainer "$($env:MARKETMIND_NAME_PREFIX)-ai")
    }
    if ($Action -eq 'up') {
        if ($Stack -eq 'dev') { Write-Host "Docker dev stack URL: $($StackEnv.url) ($(if ($Mirror) { 'live market data mirrored read-only from production' } else { 'replay data' }); Kite login refused; production untouched)" -ForegroundColor Green }
        else {
            Write-Host "Production URL: $($StackEnv.url)" -ForegroundColor Green
            Write-Host "Tailnet URL: run tailscale serve --bg $($StackEnv.url), then tailscale serve status." -ForegroundColor Cyan
        }
        # T-1063 (found live 19 Oct): a deploy can change the backtest gate version; the cache is then stale until it is
        # rebuilt. Check it now and queue the rebuild for the jobs scheduler (T-3413), which runs it outside the change
        # freeze. Inside that window the nightly backtest_run rebuilds it.
        # T-1468: @(...)[0], never "| Select-Object -First 1" on a native command: that stops docker mid-pipe and leaves
        # $LASTEXITCODE = -1, which a caller's "exit $LASTEXITCODE" turned into exit 127 in Git Bash after a good deploy
        $scheduler = @(& docker ps --filter "label=com.docker.compose.project=$Project" --filter 'label=com.docker.compose.service=jobs' --format '{{.Names}}')[0]
        # owner 20 Oct (jobs at 400% CPU): only a deploy that can change the backtest version (a full one, or the
        # ideas / jobs services) checks it; a web-only deploy never starts a rebuild
        # T-1707: and only when ideas or jobs was really recreated (a full up keeps unchanged services running)
        $touched = if ($null -ne $RestartedServices) { @($RestartedServices) } elseif ($Service.Count -gt 0) { @($Service) } else { @($AllServices) }
        $btCovered = @($touched | Where-Object { $_ -in @('ideas', 'jobs') }).Count -gt 0
        # T-3522: a recreated jobs container starts at compose's in-session CPUs; the market-time target first, so a
        # rebuild started below sizes its pool on it (a started pool never resizes)
        if ($Stack -eq 'prod' -and $scheduler -and $touched -contains 'jobs') { Write-MmJobsCpuTarget -RepoRoot $repoRoot }
        $checkExit = 0; $check = ''
        if ($scheduler -and $btCovered) {
            # T-4060: these reads only inform; none of them can end a finished up (Get-MmJobsLine never throws)
            $read = Get-MmJobsLine -Container $scheduler -Words @('python', '-m', 'backtest.core.stale_check')
            $check = $read.Line; $checkExit = $read.Exit
            Write-Host "Backtest: $check" -ForegroundColor Cyan
        }
        Write-Host (Format-MmBacktestLine -Covered $btCovered -HasJobs ([bool]$scheduler) -CheckLine "$check" -CheckExit $checkExit) -ForegroundColor Cyan
        if ($scheduler -and $btCovered) {
            if ($checkExit -eq 3) {
                # T-3413: the deploy only queues the rebuild; the jobs scheduler runs it as backtest_stale_rebuild through
                # the jobs runner (one jobs lock, logged, its timeout, resumable), outside the change freeze, never beside
                # a batch pass. Before, a detached docker exec here competed with the after-close chain for the run lock.
                $queued = Get-MmJobsLine -Container $scheduler -Words @('python', '-m', 'backtest.core.stale_check', '--request')
                Write-Host "Backtest: $($queued.Line) (docker logs of the jobs service)." -ForegroundColor Cyan
                # owner 17 Nov 2026: never right after a deploy; say when it runs (jobs.loop rebuild_plan, loop.stale_rebuild)
                $when = Get-MmJobsLine -Container $scheduler -Words @('python', '-m', 'jobs.cli', 'rebuild-wait')
                Write-Host (Format-MmRebuildWaitLine -Line $when.Line -Exit $when.Exit) -ForegroundColor Cyan
            }
        }
        if (-not $env:MARKETMIND_KITE_REDIRECT_URL) {
            Write-Host 'Kite redirect not set: Settings shows NOT CONFIGURED. Rerun with -KiteRedirectUrl https://<tailnet name>/kite-callback.' -ForegroundColor Yellow
        }
        # T-2123 (owner 28-29 Oct 2026: no browser testing after a deploy): the post-deploy check (each covered container
        # healthy + its key HTTP reads, scripts/post_deploy_check.py). scripts/mm.ps1 runs its own (with rollback) and sets
        # MM_SMOKE_BY_CALLER so it runs once.
        if ($env:MM_SMOKE_BY_CALLER -ne '1') {
            $checkPy = Join-Path $repoRoot '.venv-win\Scripts\python.exe'
            if (-not (Test-Path -LiteralPath $checkPy)) { $checkPy = 'python' }
            $checked = if ($Service.Count -gt 0) { $Service } else { $upServices }
            & $checkPy -X utf8 (Join-Path $repoRoot 'scripts\post_deploy_check.py') --sha $sha.Substring(0, 8) --services ($checked -join ',') `
                --stamp $(if ($Service.Count -eq 0 -or $Service -contains 'web') { $sha.Substring(0, 8) } else { 'none' }) `
                --base "http://127.0.0.1:$($env:MARKETMIND_WEB_PORT)" --prefix $env:MARKETMIND_NAME_PREFIX --root $repoRoot | Out-Host
            $smokeExit = $LASTEXITCODE
            if ($smokeExit -ne 0) { $smokeFailed = $true; Write-Host "POST-DEPLOY SMOKE FAILED for $($sha.Substring(0, 8)): see local-data\deploy-smoke; roll back with scripts\mm.ps1 rollback" -ForegroundColor Red }
            # T-1488: a direct Run-Docker deploy writes the same record as scripts\mm.ps1 (which records its own deploys)
            if ($Stack -eq 'prod') {
                if (-not $DeployEvidence) { $gateLog = Get-MmGateEvidence -LocalData $LocalData -FullSha $sha -Repo $repoRoot; $DeployEvidence = if ($gateLog) { "gate: $gateLog" } else { 'none: no passed gate log' } }
                $latest = Join-Path $LocalData 'deploy-smoke\latest.txt'
                $folder = if (Test-Path -LiteralPath $latest) { ConvertTo-MmWindowsPath (Get-Content -LiteralPath $latest -TotalCount 1) } else { '' }
                $outcome = if ($smokeExit -eq 0) { 'DEPLOYED, smoke passed (Run-Docker direct)' } else { "SMOKE FAILED (smoke exit $smokeExit, Run-Docker direct)" }
                Add-MmDeployRecord -LocalData $LocalData -Sha $sha8 -Services ($Service -join ',') -Outcome $outcome -Folder $folder -Lane $DeployLane -Evidence $DeployEvidence -Repo $repoRoot
            }
        }
    }
} finally {
    Pop-Location
}
if ($smokeFailed) { exit 1 }
exit 0   # T-1468: a finished run says so itself; the last native command's exit code is not the deploy's result
