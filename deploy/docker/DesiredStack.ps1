#Requires -Version 5.1
<#
.SYNOPSIS
  T-2442 (reliability review 30 Oct, fix A): the ONE record of which commit each service should run, and the one host
  lock every deploy path takes. Dot-sourced by scripts/mm.ps1 (the only writer) and Daily-Cleanup.ps1 (via
  DeployImages.ps1, which keeps the recorded images). deploy/docker/rest_cycle.py and watchdog.py read the same files.

  Root cause it removes: deploy, rollback, hotfix and the morning start each decided on their own which commit should
  run (last-good.txt plus their own checks). A web hotfix moved last-good.txt to a commit that had only a web image, so the
  next morning start asked for every image of that commit and rebuilt (or found an "image missing"); on 30 Oct the
  watchdog's morning start undid a web hotfix 30 s after it went live.

  Files (all under local-data\deploy-smoke, outside Git):
    desired.json            the app project: per service the sha8 that should run now, who set it, when and why.
                            Written ONLY by scripts\mm.ps1 deploy / rollback / hotfix (and their automatic rollback);
                            read by `mm start` (start-desired: the watchdog's morning start) and the cleanup.
    desired-collector.json  the collector's own record (T-2123: its own project, image and last-good-collector.txt),
                            written only by `mm deploy collector`.
    deploy.lock             held open (share: read) by the one deploy, rollback, hotfix, collector deploy, start or night rest that
                            runs; a second one is refused with the holder's name. A crashed holder's handle closes with
                            its process, so a stale file is never a held lock. The watchdog reads it (rest_cycle.py
                            deploy_lock) and starts or rests nothing while it is held.
  last-good.txt stays the evidence of the last PASSED deploy; desired.json is what should run now. They differ only
  during a deploy, and after a one-service hotfix (desired.json then names two commits).
  T-2587: the writer keeps only the services of deploy/docker/services.json (Get-MmServices: app for desired.json, feed
  for desired-collector.json), so a retired or renamed service (decisions / server before the T-2508 rename) is dropped
  at the next write instead of being carried forward for ever.
#>

. (Join-Path $PSScriptRoot 'Services.ps1')   # T-1495: the one service list (functions only)

function Get-MmDesiredFile {
    param([Parameter(Mandatory)] [string]$LocalData, [ValidateSet('app', 'collector')] [string]$Record = 'app')
    $name = if ($Record -eq 'collector') { 'desired-collector.json' } else { 'desired.json' }
    return (Join-Path (Join-Path $LocalData 'deploy-smoke') $name)
}

function Read-MmDesiredStack {
    # the record as @{ Services = @{ <service> = @{ sha8; prev; by; at; why } }; State; Updated } or $null (missing /
    # unreadable). prev = the commit the service ran before the deploy that set state 'deploying' ('' = none known).
    param([Parameter(Mandatory)] [string]$LocalData, [ValidateSet('app', 'collector')] [string]$Record = 'app')
    $f = Get-MmDesiredFile -LocalData $LocalData -Record $Record
    if (-not (Test-Path -LiteralPath $f)) { return $null }
    try { $j = Get-Content -LiteralPath $f -Raw | ConvertFrom-Json } catch { return $null }
    if (-not $j -or -not $j.services) { return $null }
    $svc = @{}
    foreach ($p in $j.services.PSObject.Properties) {
        $s8 = "$($p.Value.sha8)".Trim().ToLowerInvariant()
        if ($s8 -notmatch '^[0-9a-f]{7,40}$') { continue }
        $pv = "$($p.Value.prev)".Trim().ToLowerInvariant()
        if ($pv -notmatch '^[0-9a-f]{7,40}$') { $pv = '' }
        $svc[$p.Name] = @{ sha8 = $s8; prev = $pv; by = "$($p.Value.by)"; at = "$($p.Value.at)"; why = "$($p.Value.why)" }
    }
    if (-not $svc.Count) { return $null }
    return @{ Services = $svc; State = "$($j.state)"; Updated = $j.updated }
}

function Get-MmEffectiveSha {
    # T-2442 review (HIGH 2): what a service should run by the record. While the record says 'deploying' the new commit is
    # not verified yet: a reader (the morning start, the next deploy's rollback target) takes the commit it ran before
    # (prev; '' = none known: the caller fills it from last-good.txt). Only the deploy that wrote 'deploying' and then
    # passed its check makes the new commit the answer (state 'running').
    param([Parameter(Mandatory)] $Rec, [Parameter(Mandatory)] [string]$Service)
    $e = $Rec.Services[$Service]
    if (-not $e) { return '' }
    if ($Rec.State -eq 'deploying') { return "$($e.prev)" }
    return "$($e.sha8)"
}

function Read-MmGoodSha8([string]$GoodFile) {
    if (-not (Test-Path -LiteralPath $GoodFile)) { return '' }
    $line = "$(Get-Content -LiteralPath $GoodFile -TotalCount 1)".Trim().ToLowerInvariant()
    if ($line -notmatch '^[0-9a-f]{7,40}$') { return '' }
    return $line.Substring(0, [Math]::Min(8, $line.Length))
}

function Get-MmDesiredMap {
    # service -> sha8 that should run: the record (Get-MmEffectiveSha: never an unverified 'deploying' commit), and for every
    # service the record does not name (no record yet: the first run after T-2442; a service added later; a deploy
    # interrupted before its first check) last-good.txt (-GoodFile; the collector's is last-good-collector.txt). Only
    # -Services are returned. @{} = nothing known.
    param([Parameter(Mandatory)] [string]$LocalData, [Parameter(Mandatory)] [string[]]$Services,
        [ValidateSet('app', 'collector')] [string]$Record = 'app', [string]$GoodFile = '')
    $map = @{}
    $rec = Read-MmDesiredStack -LocalData $LocalData -Record $Record
    if ($rec) { foreach ($s in $Services) { $e = Get-MmEffectiveSha -Rec $rec -Service $s; if ($e) { $map[$s] = $e } } }
    if (-not $GoodFile) { $GoodFile = Join-Path $LocalData $(if ($Record -eq 'collector') { 'deploy-smoke\last-good-collector.txt' } else { 'deploy-smoke\last-good.txt' }) }
    $good = Read-MmGoodSha8 $GoodFile
    # T-4338 (4 Dec): no record and no readable last-good.txt used to mean "run a deploy first", so a Docker restart could not
    # recover the verified stack. The newest passed commit in good-history.txt (newest first, same folder) is the next best.
    if (-not $good -and $Record -eq 'app') { $good = Read-MmGoodSha8 (Join-Path (Split-Path $GoodFile -Parent) 'good-history.txt') }
    if ($good) { foreach ($s in $Services) { if (-not $map.ContainsKey($s)) { $map[$s] = $good } } }
    return $map
}

function Set-MmDesiredStack {
    # The one writer: -Services now should run -Sha8 (set by -By, because -Why); the other services keep what they run.
    # -State deploying also records, per covered service, the commit it ran before (prev, from -Base: the caller's
    # Get-MmDesiredMap), so a deploy that never finishes (Ctrl+C, a closed window, a reboot) leaves the record answering
    # the previous commit (Get-MmEffectiveSha). Any other write settles the record: every kept service is written with
    # its effective commit. -Restore writes a record read earlier back as it was ($null = remove the file: no record
    # before). T-2587: every write keeps only the record's own services (services.json: app or feed); a name no longer
    # in the list is dropped. Atomic (temp + move), UTF-8 without BOM so Python reads it as plain JSON.
    param([Parameter(Mandatory)] [string]$LocalData, [ValidateSet('app', 'collector')] [string]$Record = 'app',
        [string[]]$Services = @(), [string]$Sha8 = '', [string]$By = '', [string]$Why = '', [string]$State = 'running',
        [switch]$Restore, $From = $null, [hashtable]$Base = $null)
    $f = Get-MmDesiredFile -LocalData $LocalData -Record $Record
    New-Item -ItemType Directory -Force -Path (Split-Path $f) | Out-Null
    if ($Restore -and -not $From) { Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue; return }
    $now = (Get-Date).ToString('o')
    $clean = { param($t) ("$t" -replace '[\t\r\n]+', ' ').Trim() }
    $known = @(Get-MmServices -Kind $(if ($Record -eq 'collector') { 'feed' } else { 'app' }))
    $unknown = @($Services | Where-Object { $_ -notin $known })
    if ($unknown) { throw "T-2587: $($unknown -join ', ') not in deploy/docker/services.json ($Record record)" }
    $svc = [ordered]@{}
    if ($Restore) {
        foreach ($k in @($From.Services.Keys | Where-Object { $_ -in $known } | Sort-Object)) { $e = $From.Services[$k]; $svc[$k] = [ordered]@{ sha8 = $e.sha8; prev = "$($e.prev)"; by = $e.by; at = $e.at; why = $e.why } }
        $State = if ($From.State) { $From.State } else { 'running' }
        $updated = [ordered]@{ at = $now; by = 'restore'; why = & $clean $Why; sha8 = ''; services = '' }
    } else {
        $s8 = (Get-MmSha8Of $Sha8)
        if ($s8 -notmatch '^[0-9a-f]{7,8}$') { throw "T-2442: '$Sha8' is not a commit id for the desired-stack record" }
        $old = Read-MmDesiredStack -LocalData $LocalData -Record $Record
        # what each known service runs now: the old record's effective commit, else the caller's -Base (last-good.txt)
        $eff = @{}; $meta = @{}
        if ($Base) { foreach ($k in $Base.Keys) { $eff[$k] = $Base[$k]; $meta[$k] = @{ by = 'last-good.txt'; at = ''; why = 'the last passed deploy' } } }
        if ($old) {
            foreach ($k in $old.Services.Keys) {
                $e = Get-MmEffectiveSha -Rec $old -Service $k
                if ($e -and -not $eff.ContainsKey($k)) { $eff[$k] = $e }
                $o = $old.Services[$k]
                $meta[$k] = if ($old.State -eq 'deploying' -and $o.sha8 -ne $eff[$k]) { @{ by = 'unfinished deploy'; at = ''; why = "the deploy of $($o.sha8) never finished its check" } } else { $o }
            }
        }
        foreach ($k in @($eff.Keys | Where-Object { $_ -in $known } | Sort-Object)) { if ($k -notin $Services) { $m = $meta[$k]; $svc[$k] = [ordered]@{ sha8 = $eff[$k]; prev = $(if ($State -eq 'deploying') { $eff[$k] } else { '' }); by = "$($m.by)"; at = "$($m.at)"; why = "$($m.why)" } } }   # not changing: before = now
        foreach ($k in $Services) {
            $pv = if ($State -eq 'deploying' -and $eff.ContainsKey($k)) { $eff[$k] } else { '' }
            $svc[$k] = [ordered]@{ sha8 = $s8; prev = $pv; by = & $clean $By; at = $now; why = & $clean $Why }
        }
        $sorted = [ordered]@{}; foreach ($k in @($svc.Keys | Sort-Object)) { $sorted[$k] = $svc[$k] }; $svc = $sorted
        $updated = [ordered]@{ at = $now; by = & $clean $By; why = & $clean $Why; sha8 = $s8; services = ($Services -join ',') }
    }
    $body = [ordered]@{ record = $Record; state = $State; services = $svc; updated = $updated } | ConvertTo-Json -Depth 5
    $tmp = "$f.tmp"
    [System.IO.File]::WriteAllText($tmp, $body, (New-Object System.Text.UTF8Encoding($false)))
    Move-Item -LiteralPath $tmp -Destination $f -Force
}

function Get-MmSha8Of([string]$Sha) { $s = "$Sha".Trim().ToLowerInvariant(); return $s.Substring(0, [Math]::Min(8, $s.Length)) }

function Get-MmDesiredGroups {
    # -Map (service -> sha8) as start groups, one per commit: @( @{ Sha8; Services } ), the commit with most services first
    # (a stack after a one-service hotfix is two groups). Services keep the -Order given (services.json order).
    param([Parameter(Mandatory)] [hashtable]$Map, [string[]]$Order = @())
    $names = @($Order | Where-Object { $Map.ContainsKey($_) }) + @($Map.Keys | Where-Object { $_ -notin $Order } | Sort-Object)
    $by = [ordered]@{}
    foreach ($s in $names) { $k = $Map[$s]; if (-not $by.Contains($k)) { $by[$k] = @() }; $by[$k] += $s }
    $groups = @(); foreach ($k in $by.Keys) { $groups += , @{ Sha8 = $k; Services = @($by[$k]) } }
    return @($groups | Sort-Object -Property @{ Expression = { $_.Services.Count }; Descending = $true }, @{ Expression = { $_.Sha8 } })
}

function Get-MmMissingImages {
    # T-2442 pre-flight: every marketmind/<service>:<sha8> image of the groups, checked BEFORE anything stops or starts.
    # Returns the missing image names (empty = all there).
    param([Parameter(Mandatory)] [object[]]$Groups)
    $miss = @()
    foreach ($g in $Groups) {
        foreach ($s in $g.Services) { if (-not (& docker image ls -q "marketmind/${s}:$($g.Sha8)" 2>$null)) { $miss += "marketmind/${s}:$($g.Sha8)" } }
    }
    return $miss
}

function Format-MmDesiredLine {
    # one plain line for the console: "1234abcd (every service)" or "1234abcd (ideas, ...); ab12cd34 (web)"
    param([Parameter(Mandatory)] [object[]]$Groups)
    if ($Groups.Count -eq 1) { return "$($Groups[0].Sha8) (every service)" }
    return (@($Groups | ForEach-Object { "$($_.Sha8) ($($_.Services -join ', '))" }) -join '; ')
}

# -- the one host lock ---------------------------------------------------------------------------------------------

function Get-MmDeployLockFile { param([Parameter(Mandatory)] [string]$LocalData) return (Join-Path (Join-Path $LocalData 'deploy-smoke') 'deploy.lock') }

function Get-MmDeployLockHolder {
    # the holder's line (action, sha, pid, since) while another process holds the lock, or '' (free or stale)
    param([Parameter(Mandatory)] [string]$LocalData)
    $path = Get-MmDeployLockFile -LocalData $LocalData
    if (-not (Test-Path -LiteralPath $path)) { return '' }
    try { $probe = [System.IO.File]::Open($path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::Read); $probe.Dispose(); return '' } catch { }
    try {
        $r = [System.IO.File]::Open($path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
        try { $text = (New-Object System.IO.StreamReader($r)).ReadToEnd() } finally { $r.Dispose() }
        $j = $text | ConvertFrom-Json
        return "$($j.action) $($j.sha) (process $($j.pid), since $($j.since))"
    } catch { return 'another deploy (holder unreadable)' }
}

function Enter-MmDeployLock {
    # T-2442: one deploy / rollback / hotfix / collector deploy / start at a time on this machine. Waits up to
    # -WaitSeconds, then throws "T-2442: ..." naming the holder. Returns the open stream: the lock lasts until it is
    # disposed (scripts\mm.ps1 disposes it in a finally, also when it runs inside an open console) or this process exits
    # (also a crash), so it can never be left behind. Review 30 Oct: a reader's probe (the watchdog's, every minute, and
    # Get-MmDeployLockHolder) opens the file for writing for a moment, so a caller retries for a few seconds and only
    # refuses when a real holder is named; a deploy is never refused by a probe.
    param([Parameter(Mandatory)] [string]$LocalData, [Parameter(Mandatory)] [string]$Action, [string]$Sha = '',
        [double]$WaitSeconds = 5)
    $path = Get-MmDeployLockFile -LocalData $LocalData
    New-Item -ItemType Directory -Force -Path (Split-Path $path) | Out-Null
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    $extended = $false
    while ($true) {
        $fs = $null
        try { $fs = [System.IO.File]::Open($path, [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::Read) } catch { $fs = $null }
        if ($fs) {
            $body = [ordered]@{ action = $Action; sha = $Sha; pid = $PID; by = "$env:USERNAME"; since = (Get-Date).ToString('o') } | ConvertTo-Json -Compress
            $bytes = (New-Object System.Text.UTF8Encoding($false)).GetBytes($body)
            $fs.SetLength(0); $fs.Write($bytes, 0, $bytes.Length); $fs.Flush()
            return $fs
        }
        if ((Get-Date) -ge $deadline) {
            $holder = Get-MmDeployLockHolder -LocalData $LocalData
            if (-not $holder -and -not $extended) { $extended = $true; $deadline = (Get-Date).AddSeconds(5); continue }   # only a probe
            throw "T-2442: another deploy is running ($holder); '$Action' was not started and nothing was changed. Run it again when that one has finished (local-data\deploy-smoke\deploy-log.tsv)."
        }
        Start-Sleep -Milliseconds 200
    }
}

# -- the night rest marker (deploy/docker/rest_cycle.py writes it; the format is its JSON) ----------------------------

function Get-MmRestingMark {
    # the resting marker of the night rest (rest_cycle.py RESTING_FILE) as @{ session; since } or $null
    param([Parameter(Mandatory)] [string]$StateDir)
    $f = Join-Path $StateDir 'resting'
    if (-not (Test-Path -LiteralPath $f)) { return $null }
    try { $j = Get-Content -LiteralPath $f -Raw | ConvertFrom-Json } catch { return @{ session = ''; since = '' } }
    return @{ session = "$($j.session)"; since = "$($j.since)" }
}

function Set-MmAwakeAfterDeploy {
    # T-2442: a deploy that started a resting stack leaves the markers as `mm start` does: no resting marker (the stack
    # runs), the awake marker for that session (no automatic rest for its chain), one rest-log row saying who woke it
    param([Parameter(Mandatory)] [string]$StateDir, [Parameter(Mandatory)] $Resting, [string]$By = 'mm deploy')
    $enc = New-Object System.Text.UTF8Encoding($false)
    $now = (Get-Date).ToUniversalTime().ToString('o')
    New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
    $awake = [ordered]@{ session = "$($Resting.session)"; since = $now; by = $By } | ConvertTo-Json -Compress
    [System.IO.File]::WriteAllText((Join-Path $StateDir 'awake.tmp'), $awake, $enc)
    Move-Item -LiteralPath (Join-Path $StateDir 'awake.tmp') -Destination (Join-Path $StateDir 'awake') -Force
    Remove-Item -LiteralPath (Join-Path $StateDir 'resting') -Force -ErrorAction SilentlyContinue
    $row = [ordered]@{ at = $now; event = 'deploy_woke'; session = "$($Resting.session)"; by = $By } | ConvertTo-Json -Compress
    [System.IO.File]::AppendAllText((Join-Path $StateDir 'rest-log.jsonl'), "$row`n", $enc)
}
