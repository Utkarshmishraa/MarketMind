#Requires -Version 5.1
<#
.SYNOPSIS
  T-1416 (owner 22 Oct 2026: "commit-tagged images for instant rollback"): the one place that knows the commit tags.
  Every image a production deploy builds is tagged marketmind/<service>:<sha8> as well as :prod, so a rollback to the
  last good commit only retags those images :prod and recreates the containers (no build, no pip, no npm). When any
  of them is missing, the caller builds as before. Dot-sourced by Run-Docker.ps1, scripts/mm.ps1 and Daily-Cleanup.ps1.

  The history of commits whose post-deploy smoke passed is local-data\deploy-smoke\good-history.txt (newest first, one
  sha8 per line; scripts/post-deploy-smoke.sh writes it on every passed live smoke). Daily-Cleanup keeps the commit-tagged images of the newest
  -Count of them (default 3: the deployed one, the last good one and the one before) regardless of age.
#>

function Get-MmSha8([string]$Sha) { return ("$Sha".Trim()).Substring(0, [Math]::Min(8, ("$Sha".Trim()).Length)).ToLowerInvariant() }

function Test-MmShaImages {
    # $true when every service's marketmind/<service>:<sha8> image exists locally
    param([Parameter(Mandatory)] [string[]]$Services, [Parameter(Mandatory)] [string]$Sha8)
    foreach ($svc in $Services) {
        if (-not (& docker image ls -q "marketmind/${svc}:$Sha8" 2>$null)) { return $false }
    }
    return $true
}

. (Join-Path $PSScriptRoot 'DeployEvidence.ps1')   # T-1707: Resolve-MmTree (functions only)
. (Join-Path $PSScriptRoot 'DesiredStack.ps1')     # T-2442: the desired-stack records (functions only)

function Restore-MmShaImages {
    # Rollback without a build: retag marketmind/<service>:<sha8> as :<Tag> for every service. Returns $false (and
    # changes nothing) when any commit-tagged image is missing, so the caller builds instead.
    # T-1707: -SourceSha8 = another commit with the same tree (Find-MmSameTreeSha8): its images are also tagged :<Sha8>,
    # so the post-deploy check, the rollback history and the cleanup see this commit's images like built ones.
    param([Parameter(Mandatory)] [string[]]$Services, [Parameter(Mandatory)] [string]$Sha8, [string]$Tag = 'prod',
        [string]$SourceSha8 = '')
    $from = if ($SourceSha8) { $SourceSha8 } else { $Sha8 }
    if (-not (Test-MmShaImages -Services $Services -Sha8 $from)) { return $false }
    foreach ($svc in $Services) {
        foreach ($to in @(@($Sha8, $Tag) | Where-Object { $_ -ne $from } | Select-Object -Unique)) {
            & docker tag "marketmind/${svc}:$from" "marketmind/${svc}:$to"
            if ($LASTEXITCODE -ne 0) { throw "T-1416: docker tag marketmind/${svc}:$from -> :$to failed" }
        }
    }
    return $true
}

function Find-MmSameTreeSha8 {
    # T-1707 (architect rec 7): the develop -> main merge commit has the same tree as the develop commit that was gated
    # and deployed, so its images are already built. Returns the sha8 of another commit whose tree equals this commit's
    # and whose marketmind/<service>:<sha8> images all exist (newest image first), or ''.
    param([Parameter(Mandatory)] [string[]]$Services, [Parameter(Mandatory)] [string]$Repo, [Parameter(Mandatory)] [string]$FullSha)
    $tree = Resolve-MmTree -Repo $Repo -Ref $FullSha
    if (-not $tree) { return '' }
    $own = Get-MmSha8 $FullSha
    $pattern = "^marketmind/$([regex]::Escape($Services[0])):([0-9a-f]{8})$"
    $tags = @()
    foreach ($row in @(& docker images --format '{{.Repository}}:{{.Tag}}' 2>$null)) {
        if ("$row".Trim() -match $pattern -and $Matches[1] -ne $own) { $tags += $Matches[1] }
    }
    foreach ($t in @($tags | Select-Object -Unique)) {
        if ((Resolve-MmTree -Repo $Repo -Ref $t) -eq $tree -and (Test-MmShaImages -Services $Services -Sha8 $t)) { return $t }
    }
    return ''
}

function Get-MmContainerBuildSha {
    # T-1707 / T-1810: the commit stamp a container was created with (its MARKETMIND_BUILD_SHA environment; the web app
    # shows it as the build stamp), or '' when it has none. Images carry no stamp: a container kept by the restart plan
    # keeps the stamp it was created with.
    param([Parameter(Mandatory)] [string]$Name)
    foreach ($line in @(& docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' $Name 2>$null)) {
        if ("$line".Trim() -match '^MARKETMIND_BUILD_SHA=(.*)$') { return $Matches[1] }
    }
    return ''
}

function Get-MmRestartPlan {
    # T-1707 (architect rec 7): which services a full up must recreate. Recreate = not running, running other image
    # content than marketmind/<service>:<Tag> (T-1550's content rule), or a compose config that differs from the
    # container's: compose's own config hash (`docker compose config --hash`), computed with the container's
    # MARKETMIND_BUILD_SHA, because that commit stamp changes on every deploy and alone made every container restart.
    # Anything that cannot be compared is recreated. Returns @{ Recreate; Keep; Why } (service names in the given order;
    # Why = service -> the reason it is recreated, printed by Format-MmRestartLine).
    param([Parameter(Mandatory)] [string[]]$Services, [Parameter(Mandatory)] [string]$Prefix, [string]$Tag = 'prod',
        [Parameter(Mandatory)] [string[]]$ComposeArgs)
    $recreate = @(); $candidates = @(); $why = @{}
    foreach ($svc in $Services) {
        $n = "$Prefix-$svc"
        # A container that does not exist (after `mm rest`: Run-Docker -Action down) is "not running"; in Windows PowerShell
        # 5.1 inspect's "no such object" on stderr is a terminating NativeCommandError under ErrorAction Stop (26 Oct start)
        $running = try { "$(& docker inspect -f '{{if .State.Running}}{{.Image}}{{end}}' $n 2>$null)".Trim() } catch { '' }
        $want = Get-MmImageContentId "marketmind/${svc}:$Tag"
        if (-not $running) { $recreate += $svc; $why[$svc] = 'not running'; continue }
        if (-not $want) { $recreate += $svc; $why[$svc] = 'no image to compare'; continue }
        if ((Get-MmImageContentId $running) -ne $want) { $recreate += $svc; $why[$svc] = 'new image'; continue }
        $candidates += $svc
    }
    $keep = @()
    $byStamp = @{}
    foreach ($svc in $candidates) {
        $stamp = Get-MmContainerBuildSha "$Prefix-$svc"
        # 24 Oct (deploy of 14f9eebe failed): a container with no MARKETMIND_BUILD_SHA (the ai service carries none) cannot
        # be compared - and setting $env:X to '' DELETES the variable, so compose stopped the whole deploy with "required
        # variable MARKETMIND_BUILD_SHA is missing". Not comparable = recreate (never keep on doubt).
        if (-not $stamp) { $recreate += $svc; $why[$svc] = 'no build stamp to compare'; continue }
        if (-not $byStamp.ContainsKey($stamp)) { $byStamp[$stamp] = @() }
        $byStamp[$stamp] += $svc
    }
    $saved = $env:MARKETMIND_BUILD_SHA
    $savedPref = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'   # a compose error here means "cannot compare" (recreate), never a failed deploy
        foreach ($stamp in $byStamp.Keys) {
            $env:MARKETMIND_BUILD_SHA = $stamp
            $hash = @{}
            foreach ($line in @(& docker @ComposeArgs config --hash ($byStamp[$stamp] -join ',') 2>$null)) {
                $cells = "$line".Trim() -split '\s+'
                if ($cells.Count -eq 2) { $hash[$cells[0]] = $cells[1] }
            }
            foreach ($svc in $byStamp[$stamp]) {
                $label = Get-MmContainerLabel "$Prefix-$svc" 'com.docker.compose.config-hash'
                if ($label -and $hash[$svc] -eq $label) { $keep += $svc } else { $recreate += $svc; $why[$svc] = 'compose config changed' }
            }
        }
    } finally { $env:MARKETMIND_BUILD_SHA = $saved; $ErrorActionPreference = $savedPref }
    return @{ Recreate = @($Services | Where-Object { $_ -in $recreate }); Keep = @($Services | Where-Object { $_ -in $keep }); Why = $why }
}

function Format-MmRestartLine {
    # T-1707 follow-up (24 Oct: a normal `mm deploy` printed "-RestartAll recreates every service" and recreated all,
    # read as if -RestartAll had been passed; it had not: that was a hint printed on every planned deploy). The one line
    # a full deploy prints: each recreated service with its reason, and the kept ones. When every service gets a new
    # image it says why that is the normal case: each Python image holds the core/ code and the web image bakes in the
    # commit stamp, so only a commit that leaves core/ alone keeps services running (T-2358: the board is no longer in
    # any image; the server reads it from the read-only docs bind).
    param([Parameter(Mandatory)] $Plan)
    $re = @($Plan.Recreate | ForEach-Object { "$_ ($($Plan.Why[$_]))" })
    $line = "T-1707: recreate $(if ($re) { $re -join ', ' } else { 'nothing' }); kept running (same image and config): $(if ($Plan.Keep) { @($Plan.Keep) -join ', ' } else { 'none' })."
    if (-not $Plan.Keep -and @($Plan.Recreate).Count -gt 1 -and @($Plan.Recreate | Where-Object { $Plan.Why[$_] -ne 'new image' }).Count -eq 0) {
        $line += ' Every image is new: each Python image holds the core/ code and web carries the commit stamp.'
    }
    return $line
}

function Format-MmBacktestLine {
    # T-1707: the deploy's one summary line on the backtest cache (stale_check's last line and exit code: 3 = the code now
    # computes another backtest version, so the cache is rebuilt). Covered = the deploy recreated ideas or jobs.
    param([bool]$Covered, [bool]$HasJobs = $true, [string]$CheckLine = '', [int]$CheckExit = 0)
    if (-not $Covered) { return 'backtest fingerprint changes: no (neither ideas nor jobs was restarted)' }
    if (-not $HasJobs) { return 'backtest fingerprint changes: unknown (the jobs service is not running)' }
    if ($CheckExit -eq 3) { return "backtest fingerprint changes: yes ($("$CheckLine".Trim()))" }
    if ($CheckExit -eq 0 -and "$CheckLine" -match 'CURRENT') { return "backtest fingerprint changes: no ($("$CheckLine".Trim()))" }
    return "backtest fingerprint changes: unknown (check exit $CheckExit`: $("$CheckLine".Trim()))"
}

function Save-MmShaTags {
    # After a build: tag each freshly built marketmind/<service>:<Tag> image as :<sha8> too
    param([Parameter(Mandatory)] [string[]]$Services, [Parameter(Mandatory)] [string]$Sha8, [string]$Tag = 'prod')
    foreach ($svc in $Services) {
        if (-not (& docker image ls -q "marketmind/${svc}:$Tag" 2>$null)) { continue }   # not built by this run (e.g. a profile left out)
        & docker tag "marketmind/${svc}:$Tag" "marketmind/${svc}:$Sha8"
        if ($LASTEXITCODE -ne 0) { throw "T-1416: docker tag marketmind/${svc}:$Tag -> :$Sha8 failed" }
    }
}

function Get-MmImageContentId {
    # T-1550 (23 Oct: four deploys of 7aa6bd1a rolled back for "ai does not run marketmind/ai:7aa6bd1a"): Docker's
    # containerd image store wraps every build in an OCI index whose digest (the image "Id", and a container's .Image)
    # changes on each build because of the build attestation, even when the image itself is byte-identical. Compose
    # decides "recreate or keep" on the platform manifest (its com.docker.compose.image label), so an unchanged ai was
    # rightly kept while the old Id comparison called it a failed deploy. This returns that platform manifest id
    # (the plain Id on the classic store, where there is no index).
    param([Parameter(Mandatory)] [string]$Ref)
    $platform = "$(& docker version -f '{{.Server.Os}}/{{.Server.Arch}}' 2>$null)".Trim()
    if ($platform) {
        $id = "$(& docker image inspect --platform $platform -f '{{.Id}}' $Ref 2>$null)".Trim()
        if ($LASTEXITCODE -eq 0 -and $id) { return $id }
    }
    return "$(& docker image inspect -f '{{.Id}}' $Ref 2>$null)".Trim()
}

function Get-MmContainerLabel {
    # one label of a container, or ''. T-1707: read as JSON because PowerShell 5.1 drops the inner double quotes of
    # '{{index .Config.Labels "com.docker.compose.image"}}' on the way to docker.exe ("function "com" not defined"), so that
    # template never worked from these scripts (live check 24 Oct on marketmind-prod-ideas)
    param([Parameter(Mandatory)] [string]$Name, [Parameter(Mandatory)] [string]$Label)
    $json = "$(& docker inspect -f '{{json .Config.Labels}}' $Name 2>$null)".Trim()
    if (-not $json -or $json -eq 'null') { return '' }
    return "$(($json | ConvertFrom-Json).$Label)".Trim()
}

function Test-MmAiRunning {
    # T-1172: is an AI service of this compose project running now (the on-demand rule: running -> redeployed)
    param([Parameter(Mandatory)] [string]$Project, [string[]]$AiServices = @('ai'))
    foreach ($ai in $AiServices) {
        if (& docker ps -q --filter "label=com.docker.compose.project=$Project" --filter "label=com.docker.compose.service=$ai") { return $true }
    }
    return $false
}

function Get-MmDeployServices {
    # T-1550: the ONE rule for which services an 'up' covers, read by Run-Docker.ps1 (the compose profile it passes)
    # and scripts/mm.ps1 (which running images it checks). Named services: exactly those. A full deploy: every service,
    # the AI services only on an ai-mode always host (T-1258) or when AI was running before the deploy (T-1172).
    param([Parameter(Mandatory)] [string[]]$AllServices, [string[]]$Service = @(), [bool]$AiAlways = $false,
        [bool]$AiRunning = $false, [string[]]$AiServices = @('ai'))
    $named = @($Service | Where-Object { $_ })
    if ($named.Count -gt 0) { return $named }
    if ($AiAlways -or $AiRunning) { return @($AllServices) }
    return @($AllServices | Where-Object { $_ -notin $AiServices })
}

function Get-MmUpArgs {
    # T-2508: the compose words of an app 'up', the one rule for orphans. An up of the project's whole set (a full deploy,
    # the restart plan of one, the local copy's whole dev set) removes the containers of services the compose file no
    # longer has (a renamed service's old container: 31 Oct, marketmind-dev-decisions and -server kept running after the
    # rename because the local copy's up named its services and so never ran --remove-orphans). An up of named services
    # (a hotfix, -Service) never does. Only this project's containers: the collector's own project (<stack>-feed) is
    # another project, never an orphan of this one.
    param([string[]]$Service = @(), [switch]$WholeSet)
    $named = @($Service | Where-Object { $_ })
    $words = @('up', '--detach', '--no-build')
    if ($named.Count -gt 0) { $words += '--no-deps' }
    if ($WholeSet) { $words += '--remove-orphans' }
    return @($words + $named)
}

function Get-MmShaMismatch {
    # T-1422 / T-1550: every service the deploy covers must run, and run the image content this SHA built
    # (marketmind/<service>:<sha8>, T-1416). Returns one line per problem; empty = deployed.
    param([Parameter(Mandatory)] [string]$Sha8, [Parameter(Mandatory)] [string[]]$Services, [Parameter(Mandatory)] [string]$Prefix)
    $bad = @()
    foreach ($svc in $Services) {
        $n = "$Prefix-$svc"
        # A container that does not exist (after `mm rest`: Run-Docker -Action down) is "not running"; in Windows PowerShell
        # 5.1 inspect's "no such object" on stderr is a terminating NativeCommandError under ErrorAction Stop (26 Oct start)
        $running = try { "$(& docker inspect -f '{{if .State.Running}}{{.Image}}{{end}}' $n 2>$null)".Trim() } catch { '' }
        if (-not $running) { $bad += "$n is not running (the deploy covers $svc)"; continue }
        $built = Get-MmImageContentId "marketmind/${svc}:$Sha8"
        if (-not $built) { $bad += "$n`: image marketmind/${svc}:$Sha8 is missing"; continue }
        $have = Get-MmImageContentId $running
        if (-not $have) { $have = Get-MmContainerLabel $n 'com.docker.compose.image' }
        if ($have -ne $built) { $bad += "$n does not run marketmind/${svc}:$Sha8" }
    }
    return $bad
}

function Get-MmKeepShas {
    # The sha8 tags the cleanup keeps: last-good.txt plus the newest -Count entries of good-history.txt
    param([Parameter(Mandatory)] [string]$SmokeDir, [int]$Count = 3)
    $keep = @()
    $lastGood = Join-Path $SmokeDir 'last-good.txt'
    if (Test-Path -LiteralPath $lastGood) { $line = (Get-Content -LiteralPath $lastGood -TotalCount 1); if ($line) { $keep += Get-MmSha8 $line } }
    $history = Join-Path $SmokeDir 'good-history.txt'
    if (Test-Path -LiteralPath $history) {
        $keep += @(Get-Content -LiteralPath $history | ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^[0-9a-f]{7,40}$' } |
            Select-Object -First $Count | ForEach-Object { Get-MmSha8 $_ })
    }
    # T-2442: every commit the desired-stack records name (after a rest no container runs, so "running" keeps nothing;
    # after a one-service hotfix the rest of the stack runs an older commit than last-good.txt): the morning start needs them
    foreach ($rec in @('app', 'collector')) {
        $d = Read-MmDesiredStack -LocalData (Split-Path $SmokeDir -Parent) -Record $rec
        if ($d) { $keep += @($d.Services.Values | ForEach-Object { $_.sha8; $_.prev } | Where-Object { $_ } | ForEach-Object { Get-MmSha8 $_ }) }   # prev: a deploy not finished yet
    }
    return @($keep | Select-Object -Unique)
}
