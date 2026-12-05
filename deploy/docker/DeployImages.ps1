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

$script:MmInputsCache = @{}
function Get-MmImageInputs {
    # T-2633: the content fingerprint of what ONE service's image is built from at a commit (git blob ids, never a guess).
    # It mirrors the build contexts of compose.yaml and how Run-Docker.ps1 makes them (context-paths.txt of that commit):
    #   web     core/web/ and core/config/ (its two COPY lines)
    #   ai      the ai/ paths of context-paths.txt (its context is ai/), plus what it copies from core (T-3415):
    #           core/shared/__init__.py, core/shared/observability/ (no tests) and core/config/logging.yaml
    #   Python  every other service: core/ without core/web/, any tests or __pycache__ folder and core/docs/BOARD.md (the
    #           source stage deletes them), plus the docs/ files the context copies into core/docs (context-paths re: lines)
    # and for every image the files that define the recipe and the context: compose.yaml, context-paths.txt and
    # Run-Docker.ps1 (a superset is safe: it can only build more, never reuse a different image). '' = cannot tell (build).
    param([Parameter(Mandatory)] [string]$Service, [Parameter(Mandatory)] [string]$Repo, [Parameter(Mandatory)] [string]$FullSha)
    $recipe = if ($Service -eq 'web') { 'web' } elseif ($Service -eq 'ai') { 'ai' } else { 'python' }
    $key = "$FullSha|$recipe"
    if ($script:MmInputsCache.ContainsKey($key)) { return $script:MmInputsCache[$key] }
    $recipeFiles = @('deploy/docker/compose.yaml', 'deploy/docker/context-paths.txt', 'deploy/docker/Run-Docker.ps1')
    $spec = @(& git -C $Repo show "${FullSha}:deploy/docker/context-paths.txt" 2>$null)
    if ($LASTEXITCODE -ne 0 -or -not $spec) { return '' }
    $spec = @($spec | ForEach-Object { "$_".Trim() } | Where-Object { $_ -and -not $_.StartsWith('#') })
    $docRe = @($spec | Where-Object { $_.StartsWith('re:') } | ForEach-Object { $_.Substring(3) })
    $aiPaths = @($spec | Where-Object { $_ -eq 'ai' -or $_.StartsWith('ai/') })
    $rows = @(& git -C $Repo -c core.quotePath=false ls-tree -r $FullSha -- core ai docs @recipeFiles 2>$null)
    if ($LASTEXITCODE -ne 0 -or -not $rows) { return '' }
    $take = New-Object System.Collections.Generic.List[string]
    $take.Add("recipe $recipe")
    foreach ($row in $rows) {
        $tab = $row.IndexOf("`t"); if ($tab -lt 0) { continue }
        $path = $row.Substring($tab + 1)
        $in = $false
        if ($recipeFiles -contains $path) { $in = $true }
        elseif ($recipe -eq 'web') { $in = $path.StartsWith('core/web/') -or $path.StartsWith('core/config/') }
        elseif ($recipe -eq 'ai') {
            foreach ($p in $aiPaths) { if ($path -eq $p -or $path.StartsWith("$p/")) { $in = $true; break } }
            if ($path -in @('core/shared/__init__.py', 'core/config/logging.yaml') -or
                ($path.StartsWith('core/shared/observability/') -and $path -notmatch '/(tests|__pycache__)/')) { $in = $true }
        }
        elseif ($path.StartsWith('core/')) {
            $in = -not $path.StartsWith('core/web/') -and $path -ne 'core/docs/BOARD.md' -and $path -notmatch '/(tests|__pycache__)/'
        } elseif ($path.StartsWith('docs/')) { foreach ($re in $docRe) { if ($path -match $re) { $in = $true; break } } }
        if ($in) { $take.Add($row) }
    }
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try { $digest = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes(($take -join "`n"))) } finally { $sha.Dispose() }
    $hex = -join ($digest | ForEach-Object { $_.ToString('x2') })
    $script:MmInputsCache[$key] = $hex
    return $hex
}

function Restore-MmUnchangedImages {
    # T-2633 (1 Nov / 5 Nov: every full deploy built every image): a service whose image inputs (Get-MmImageInputs) are the
    # same as those of a commit it runs now is not built: that commit's marketmind/<service>:<sha8> image is tagged
    # :<Sha8> and :<Tag> (Restore-MmShaImages -SourceSha8), so the restart plan (same image content) keeps its container
    # running. -Candidates = service -> the commits it runs (desired-stack record, container build stamp), first match
    # wins. Returns @{ Reused = services; From = service -> source sha8 }; a service with no match is left to the build.
    param([Parameter(Mandatory)] [string[]]$Services, [Parameter(Mandatory)] [string]$Repo, [Parameter(Mandatory)] [string]$FullSha,
        [hashtable]$Candidates = @{}, [string]$Tag = 'prod')
    $sha8 = Get-MmSha8 $FullSha
    $reused = @(); $from = @{}
    foreach ($svc in $Services) {
        $want = Get-MmImageInputs -Service $svc -Repo $Repo -FullSha $FullSha
        if (-not $want) { continue }
        foreach ($c in @(@($Candidates[$svc]) | Where-Object { "$_".Trim() } | ForEach-Object { Get-MmSha8 $_ } | Select-Object -Unique)) {
            if ($c -eq $sha8 -or -not (Test-MmShaImages -Services @($svc) -Sha8 $c)) { continue }
            $cFull = Resolve-MmFullSha -Repo $Repo -Ref $c
            if (-not $cFull -or (Get-MmImageInputs -Service $svc -Repo $Repo -FullSha $cFull) -ne $want) { continue }
            if (Restore-MmShaImages -Services @($svc) -Sha8 $sha8 -Tag $Tag -SourceSha8 $c) { $reused += $svc; $from[$svc] = $c; break }
        }
    }
    return @{ Reused = $reused; From = $from }
}

function Format-MmInputsLine {
    # T-2633: the deploy's one line on which images were reused for unchanged inputs and which are built
    param([Parameter(Mandatory)] $Result, [string[]]$Build = @())
    $re = @($Result.Reused | ForEach-Object { "$_ (from $($Result.From[$_]))" })
    return "T-2633: image inputs unchanged, image reused (no build): $(if ($re) { $re -join ', ' } else { 'none' }); building: $(if ($Build) { $Build -join ', ' } else { 'nothing' })."
}

function Get-MmFeedInputs {
    # Owner, 12 Nov 2026 (release speed until 2 Dec): the content fingerprint of the collector's image, read from what it is
    # built from: every file of its build context (scripts/feed_context.py's folder: the collector's import closure,
    # core/config and the requirements; relative path + SHA-256 of the bytes) and the compose file that holds its recipe
    # (compose.feed.yaml's dockerfile_inline). The same fingerprint = the same image. '' = cannot tell (build).
    param([Parameter(Mandatory)] [string]$ContextDir, [Parameter(Mandatory)] [string]$ComposeFile)
    if (-not (Test-Path -LiteralPath $ContextDir -PathType Container) -or -not (Test-Path -LiteralPath $ComposeFile)) { return '' }
    $root = (Resolve-Path -LiteralPath $ContextDir).Path.TrimEnd('\')
    $rows = New-Object System.Collections.Generic.List[string]
    $rows.Add("recipe $((Get-FileHash -LiteralPath $ComposeFile -Algorithm SHA256).Hash)")
    foreach ($f in @(Get-ChildItem -LiteralPath $root -Recurse -File -Force | Sort-Object { $_.FullName.Substring($root.Length).Replace('\', '/') } -CaseSensitive)) {
        $rows.Add("$($f.FullName.Substring($root.Length + 1).Replace('\', '/')) $((Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash)")
    }
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try { $digest = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes(($rows -join "`n"))) } finally { $sha.Dispose() }
    return (-join ($digest | ForEach-Object { $_.ToString('x2') }))
}

function Save-MmFeedInputs {
    # the fingerprint of the collector image marketmind/collector:<Sha8> (built or reused), local-data\deploy-smoke\
    # feed-inputs\<sha8>.txt; the newest 30 stay
    param([Parameter(Mandatory)] [string]$LocalData, [Parameter(Mandatory)] [string]$Sha8, [string]$Inputs = '')
    if (-not $Inputs) { return }
    $dir = Join-Path $LocalData 'deploy-smoke\feed-inputs'
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    Set-Content -LiteralPath (Join-Path $dir "$Sha8.txt") -Value $Inputs -Encoding ascii
    Get-ChildItem -LiteralPath $dir -File | Sort-Object LastWriteTime -Descending | Select-Object -Skip 30 |
        ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force -ErrorAction SilentlyContinue }
}

function Restore-MmUnchangedFeedImage {
    # Owner, 12 Nov 2026 (release speed until 2 Dec, the caller asks Test-MmReleaseFast): the collector image is not
    # rebuilt when a commit it runs (-Candidates: the desired-collector record, last-good-collector.txt) has the same
    # fingerprint (Get-MmFeedInputs, saved per commit by Save-MmFeedInputs) and its marketmind/collector:<sha8> image
    # exists: that image is tagged :<Sha8> and :<Tag>, so compose keeps the running collector (same image, same config).
    # Returns the source sha8, or '' (build as before). An unknown fingerprint never matches.
    param([Parameter(Mandatory)] [string]$LocalData, [Parameter(Mandatory)] [string]$Sha8, [string]$Inputs = '',
        [string[]]$Candidates = @(), [string]$Tag = 'prod')
    if (-not $Inputs) { return '' }
    foreach ($c in @($Candidates | Where-Object { "$_".Trim() } | ForEach-Object { Get-MmSha8 $_ } | Select-Object -Unique)) {
        if ($c -eq $Sha8) { continue }
        $f = Join-Path $LocalData "deploy-smoke\feed-inputs\$c.txt"
        if (-not (Test-Path -LiteralPath $f)) { continue }
        if ("$(Get-Content -LiteralPath $f -TotalCount 1)".Trim() -ne $Inputs) { continue }
        if (Restore-MmShaImages -Services @('collector') -Sha8 $Sha8 -Tag $Tag -SourceSha8 $c) { return $c }
    }
    return ''
}

function Test-MmKeptRunning {
    # Owner, 12 Nov 2026 (release speed until 2 Dec): $true when the container runs and was started before -Since (the
    # deploy kept it: same image and config, T-1707), so a watch of a change it never received is not needed. Any doubt
    # (no container, not running, an unreadable start time) = $false: watched as before.
    param([Parameter(Mandatory)] [string]$Name, [Parameter(Mandatory)] [datetime]$Since)
    $ErrorActionPreference = 'Continue'   # T-3521: see Get-MmContainerLabel
    $out ="$(& docker inspect -f '{{.State.Running}} {{.State.StartedAt}}' $Name 2>$null)".Trim()
    if ($LASTEXITCODE -ne 0 -or $out -notmatch '^true (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?(Z|[+-]\d\d:\d\d)$') { return $false }
    # docker writes nanoseconds (9 digits); .NET reads at most 7
    $text = "$($Matches[1])$(if ($Matches[2]) { $Matches[2].Substring(0, [Math]::Min(8, $Matches[2].Length)) })$($Matches[3])"
    $started = [datetime]::MinValue
    if (-not [datetime]::TryParse($text,[Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AdjustToUniversal -bor [Globalization.DateTimeStyles]::AssumeUniversal, [ref]$started)) { return $false }
    return $started -lt $Since.ToUniversalTime()
}

function Get-MmContainerBuildSha {
    # T-1707 / T-1810: the commit stamp a container was created with (its MARKETMIND_BUILD_SHA environment; the web app
    # shows it as the build stamp), or '' when it has none. Images carry no stamp: a container kept by the restart plan
    # keeps the stamp it was created with.
    param([Parameter(Mandatory)] [string]$Name)
    $ErrorActionPreference = 'Continue'   # T-3521: see Get-MmContainerLabel
    foreach ($line in @(& docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' $Name 2>$null)) {
        if ("$line".Trim() -match '^MARKETMIND_BUILD_SHA=(.*)$') { return $Matches[1] }
    }
    return ''
}

function Get-MmComposeNanoCpus {
    # T-3521: each service's CPU limit as compose would create it (`docker compose config --format json`, services.<s>.cpus;
    # none = 0, as Docker reports HostConfig.NanoCpus), in nano CPUs. $null when compose cannot say for every service.
    param([Parameter(Mandatory)] [string[]]$ComposeArgs, [Parameter(Mandatory)] [string[]]$Services)
    $ErrorActionPreference = 'Continue'   # a compose error here means "cannot compare", never a failed deploy
    $text = (@(& docker @ComposeArgs config --format json @Services 2>$null) -join "`n").Trim()
    if ($LASTEXITCODE -ne 0 -or -not $text) { return $null }
    try { $cfg = $text | ConvertFrom-Json } catch { return $null }
    $out = @{}
    foreach ($svc in $Services) {
        $s = $cfg.services.$svc
        if (-not $s) { return $null }
        $cpus = 0.0
        if ($null -ne $s.cpus -and -not [double]::TryParse("$($s.cpus)", [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$cpus)) { return $null }
        $out[$svc] = [long][math]::Round($cpus * 1e9)
    }
    return $out
}

function Get-MmRestartPlan {
    # T-1707 (architect rec 7): which services a full up must recreate. Recreate = not running, running other image
    # content than marketmind/<service>:<Tag> (T-1550's content rule), or a compose config that differs from the
    # container's: compose's own config hash (`docker compose config --hash`), computed with the container's
    # MARKETMIND_BUILD_SHA, because that commit stamp changes on every deploy and alone made every container restart.
    # T-3521: or a CPU limit changed by hand (`docker update`) on a service whose limit compose owns.
    # Anything that cannot be compared is recreated. Returns @{ Recreate; Keep; Why } (service names in the given order;
    # Why = service -> the reason it is recreated, printed by Format-MmRestartLine).
    param([Parameter(Mandatory)] [string[]]$Services, [Parameter(Mandatory)] [string]$Prefix, [string]$Tag = 'prod',
        [Parameter(Mandatory)] [string[]]$ComposeArgs, [string[]]$WatchdogCpus = @('jobs'))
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
    $deployStamp = "$env:MARKETMIND_BUILD_SHA"
    foreach ($svc in $candidates) {
        $stamp = Get-MmContainerBuildSha "$Prefix-$svc"
        # 24 Oct (deploy of 14f9eebe failed): a container with no MARKETMIND_BUILD_SHA cannot take '' for the hash - setting
        # $env:X to '' DELETES the variable, so compose stopped the whole deploy with "required variable
        # MARKETMIND_BUILD_SHA is missing". T-2633: the ai service carries no stamp because its config never names it, so
        # its config hash is the same under any stamp: it is compared under this deploy's own stamp (a config that did
        # use the stamp would hash differently and be recreated). No deploy stamp either = recreate (never keep on doubt).
        if (-not $stamp) { $stamp = $deployStamp }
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
            $same = @()
            foreach ($svc in $byStamp[$stamp]) {
                $label = Get-MmContainerLabel "$Prefix-$svc" 'com.docker.compose.config-hash'
                if ($label -and $hash[$svc] -eq $label) { $same += $svc } else { $recreate += $svc; $why[$svc] = 'compose config changed' }
            }
            # T-3521: `docker update --cpus` (by hand during the rest, e.g. 1 CPU) changes no config hash, so a kept container
            # kept that limit after the deploy. Its CPU limit must be compose's; -WatchdogCpus (jobs: the watchdog sets its
            # market-time limit, T-3134/T-3522) are left to their owner. Unreadable = recreate (never keep on doubt).
            $cpuCheck = @($same | Where-Object { $_ -notin $WatchdogCpus })
            $wantCpu = if ($cpuCheck) { Get-MmComposeNanoCpus -ComposeArgs $ComposeArgs -Services $cpuCheck } else { @{} }
            foreach ($svc in $same) {
                if ($svc -notin $cpuCheck) { $keep += $svc; continue }
                $have = "$(& docker inspect -f '{{.HostConfig.NanoCpus}}' "$Prefix-$svc" 2>$null)".Trim()
                if ($null -eq $wantCpu -or $have -notmatch '^\d+$') { $recreate += $svc; $why[$svc] = 'CPU limit not comparable'; continue }
                if ([long]$have -ne [long]$wantCpu[$svc]) {
                    $recreate += $svc; $why[$svc] = "CPU limit $([long]$have / 1e9) set by hand, compose says $([long]$wantCpu[$svc] / 1e9)"; continue
                }
                $keep += $svc
            }
        }
    } finally { $env:MARKETMIND_BUILD_SHA = $saved; $ErrorActionPreference = $savedPref }
    return @{ Recreate = @($Services | Where-Object { $_ -in $recreate }); Keep = @($Services | Where-Object { $_ -in $keep }); Why = $why }
}

function Format-MmRestartLine {
    # T-1707 follow-up (24 Oct: a normal `mm deploy` printed "-RestartAll recreates every service" and recreated all,
    # read as if -RestartAll had been passed; it had not: that was a hint printed on every planned deploy). The one line
    # a full deploy prints: each recreated service with its reason, and the kept ones. When every service gets a new
    # image it says why: each Python image holds the core/ code and the web image is rebuilt only when core/web/ or
    # core/config/ changed (T-2634: the stamp is read at run time, T-1810), so only a commit that leaves core/ alone keeps services running (T-2358: the board is no longer in
    # any image; the server reads it from the read-only docs bind).
    param([Parameter(Mandatory)] $Plan)
    $re = @($Plan.Recreate | ForEach-Object { "$_ ($($Plan.Why[$_]))" })
    $line = "T-1707: recreate $(if ($re) { $re -join ', ' } else { 'nothing' }); kept running (same image and config): $(if ($Plan.Keep) { @($Plan.Keep) -join ', ' } else { 'none' })."
    if (-not $Plan.Keep -and @($Plan.Recreate).Count -gt 1 -and @($Plan.Recreate | Where-Object { $Plan.Why[$_] -ne 'new image' }).Count -eq 0) {
        # T-2634: the web image no longer carries the commit stamp (T-1810: MARKETMIND_BUILD_SHA at run time); it is new
        # only when core/web/ or core/config/ changed (T-2633 image inputs)
        $line += ' Every image is new: each Python image holds the core/ code, and web changed (core/web/ or core/config/).'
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

function Get-MmJobsLine {
    # T-4060 (17 Nov 16:18, 19:30 and 19:33 IST: a deploy and two starts ended "FAILED (Run-Docker exit 1)" with every
    # service healthy): the reads Run-Docker makes in the jobs container AFTER the up (the backtest cache check, the
    # rebuild request, when the rebuild starts) only inform. Under Run-Docker's ErrorAction Stop, Windows PowerShell 5.1
    # turns any stderr line of `docker exec ... 2>&1` into a terminating error, so one such line ended a finished up
    # with exit 1 (that day: a Python SyntaxError, because the quotes of an inline `python -c "..."` are dropped on the
    # way to docker.exe). Here the command is plain words (no shell, no quotes; -w sets the folder), the read never
    # throws, and the caller gets the last line and the exit code and says what it could not read.
    # Returns @{ Line = last non-empty output line or ''; Exit = docker's exit code }.
    param([Parameter(Mandatory)] [string]$Container, [Parameter(Mandatory)] [string[]]$Words, [string]$WorkDir = '/opt/core')
    $ErrorActionPreference = 'Continue'   # local to this function (as Get-MmContainerLabel)
    $out = @(& docker exec -w $WorkDir $Container @Words 2>&1 | ForEach-Object { "$_".Trim() } | Where-Object { $_ })
    $code = $LASTEXITCODE
    return @{ Line = $(if ($out.Count) { $out[-1] } else { '' }); Exit = $code }
}

function Format-MmRebuildWaitLine {
    # T-4060: the deploy's line on when the queued rebuild starts; a read that failed is said, never an error
    param([string]$Line = '', [int]$Exit = 0)
    if ($Exit -eq 0 -and "$Line".Trim()) { return "Backtest: $("$Line".Trim())." }
    return "Backtest: when the rebuild starts could not be read from the jobs service (exit $Exit); its log says it (docker logs of the jobs service)."
}

function Get-MmFailureReason {
    # T-4154 (19 Nov 2026): a start that failed printed only "FAILED (Run-Docker exit 1)": mm.ps1 shows Run-Docker's
    # lines through a word filter, and the line that said why did not always carry one of its words (17 Nov: the
    # reason was in mm-start.log's neighbour, the Run-Docker transcript). From ALL of a failed child's lines: the first
    # line that names the failure (a PowerShell error's first line; its '+ ...', 'At ...:line' and CategoryInfo lines
    # are only its stack), else the last line that is not such a stack line; '' when it printed nothing.
    param([string[]]$Lines = @())
    $plain = @($Lines | ForEach-Object { "$_".Trim() } | Where-Object { $_ -and $_ -notmatch '^(\+|At line|At .*\.ps1:\d+|CategoryInfo|FullyQualifiedErrorId|~+$)' })
    if (-not $plain.Count) { return '' }
    $named = @($plain | Where-Object { $_ -match 'error|fail|refus|could not|cannot|exception|denied|not found|no such|missing|timed out|is not ' })
    $line = if ($named.Count) { $named[0] } else { $plain[-1] }
    if ($line.Length -gt 300) { $line = $line.Substring(0, 300) }
    return $line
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
    $ErrorActionPreference = 'Continue'   # T-3521: see Get-MmContainerLabel (an image that does not exist = '')
    $platform ="$(& docker version -f '{{.Server.Os}}/{{.Server.Arch}}' 2>$null)".Trim()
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
    # T-3521 (13 Nov 23:20, a deploy while the stack rested: NOT DEPLOYED, every service "not running", rolled back): these
    # docker reads run under Run-Docker.ps1's ErrorAction Stop, where Windows PowerShell 5.1 turns docker's "no such
    # object" on stderr into a terminating error even with 2>$null, so a container that does not exist (after `mm rest`)
    # stopped the deploy before its up. A read here answers '' (or $false) for "no container / no image", never throws;
    # this assignment is local to the function, the caller's preference stays as it was.
    $ErrorActionPreference = 'Continue'
    $json ="$(& docker inspect -f '{{json .Config.Labels}}' $Name 2>$null)".Trim()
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

function Add-MmNoRecreate {
    # second review 17 Nov (T-3802): the compose words of an up with --no-recreate right after 'up' (a start in session
    # starts stopped containers only); words without an 'up' come back unchanged
    param([string[]]$Words = @())
    $i = [array]::IndexOf([string[]]$Words, 'up')
    if ($i -lt 0 -or $Words -contains '--no-recreate') { return @($Words) }
    return @(@($Words | Select-Object -First ($i + 1)) + @('--no-recreate') + @($Words | Select-Object -Skip ($i + 1)))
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

function Get-MmPinnedBaseIds {
    # Pipeline 17 Nov 2026: the base images the recipes pin by digest (compose.yaml, compose.feed.yaml: FROM name@sha256:..),
    # as the 12-character image IDs `docker images` shows (with the containerd image store the ID is that digest). The
    # cleanup keeps them: removing an unused base made the next build pull it again, and every dependency layer above a
    # base re-runs when its cache record went with it (16 Nov, fc2185c7: every package installed again in two images).
    param([string[]]$ComposeFiles = @((Join-Path $PSScriptRoot 'compose.yaml'), (Join-Path $PSScriptRoot 'compose.feed.yaml')))
    $ids = @()
    foreach ($f in $ComposeFiles) {
        if (-not (Test-Path -LiteralPath $f)) { continue }
        foreach ($m in [regex]::Matches((Get-Content -LiteralPath $f -Raw), 'FROM\s+\S+@sha256:([0-9a-f]{64})')) { $ids += $m.Groups[1].Value.Substring(0, 12) }
    }
    return @($ids | Select-Object -Unique)
}

function Test-MmImageOlderThanLastGood {
    # Owner 16 Nov 2026 (5.5 GB of unused images were pruned by hand: the cleanup's image loop only named marketmind/*
    # and gate-* images, so an unused image of any other name stayed for good): was this image built before the last
    # good deploy (the time of last-good.txt)? $false when either time is unknown (no good deploy yet, a CreatedAt
    # that could not be read), so nothing goes on a guess.
    param($Created, [string]$SmokeDir)
    if ($null -eq $Created -or -not $SmokeDir) { return $false }
    $lastGood = Join-Path $SmokeDir 'last-good.txt'
    if (-not (Test-Path -LiteralPath $lastGood)) { return $false }
    return ([DateTime]$Created) -lt (Get-Item -LiteralPath $lastGood).LastWriteTime
}
