#Requires -Version 5.1
<#
.SYNOPSIS
  T-1487 / T-1488: the one place that decides whether a commit may be deployed, and the one deploy record.
  Dot-sourced by Run-Docker.ps1 and scripts/mm.ps1 (never copy these rules into either).

  Evidence a deploy can carry (all under local-data, outside Git):
    gate     local-data\gate-logs\<sha8>\gate-<sha8>.log (scripts/run-gate.sh) with "RELEASE GATE PASSED for <sha>" and EXIT=0
    hotfix   a local-data\deploy-smoke\hotfix\<stamp>-<sha8>-<service>\gate.log with "HOTFIX CHECK PASSED for <sha8> (<service>)"
             (scripts/hotfix-check.sh); log.tsv lists every check, one row each
    good     a commit whose live smoke passed: local-data\deploy-smoke\last-good.txt or good-history.txt (a rollback target)

  In the change freeze (08:15-15:45 IST on a regular trading day; MarketHoursHold.ps1) one service may be restarted only with hotfix evidence for that
  SHA and service (scripts/mm.ps1 hotfix) or as a rollback to a good commit; -AllowInSession needs a reason, which the
  deploy record keeps. Root cause (23 Oct, engineering review): fee655e6 was REFUSED by the hotfix lane at 10:56 and went
  live at 11:06 through Run-Docker.ps1 -Service, which in session only printed a yellow notice, with no gate log.

  The record: local-data\deploy-smoke\deploy-log.tsv, one row per deploy attempt, from every deploy path (mm deploy,
  rollback, hotfix, and Run-Docker.ps1 run directly): time, sha, services, outcome, smoke folder, lane, evidence.
#>
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')   # G9: Get-ChangeFreezeHold, today's freeze end in a refusal
. (Join-Path $PSScriptRoot 'Services.ps1')          # T-2208: Get-MmServices -Kind emergency (services.json)

function Resolve-MmFullSha {
    # the full commit id of a ref, or '' when it is not a commit of this repository
    param([Parameter(Mandatory)] [string]$Repo, [string]$Ref)
    if (-not "$Ref".Trim()) { return '' }
    $out = @(& git -C $Repo rev-parse -q --verify "$("$Ref".Trim())^{commit}" 2>$null)
    if ($LASTEXITCODE -ne 0 -or -not $out) { return '' }
    $full = "$($out[0])".Trim().ToLowerInvariant()
    if ($full -notmatch '^[0-9a-f]{40}$') { return '' }
    return $full
}

function Test-MmShaPrefix([string]$Short, [string]$FullSha) {
    $s = "$Short".Trim().ToLowerInvariant()
    return ($s -match '^[0-9a-f]{7,40}$') -and $FullSha.StartsWith($s)
}

function Resolve-MmTree {
    # T-1707: the tree id of a commit (what the gate tested: the files, not the commit's history), or ''
    param([Parameter(Mandatory)] [string]$Repo, [string]$Ref)
    if (-not "$Ref".Trim()) { return '' }
    $out = @(& git -C $Repo rev-parse -q --verify "$("$Ref".Trim())^{tree}" 2>$null)
    if ($LASTEXITCODE -ne 0 -or -not $out) { return '' }
    $tree = "$($out[0])".Trim().ToLowerInvariant()
    if ($tree -notmatch '^[0-9a-f]{40}$') { return '' }
    return $tree
}

function Read-MmPassedGateLog {
    # a gate log that PASSED (its "RELEASE GATE PASSED for <sha>" line and EXIT=0): @{ Sha; Tree } (Tree '' when the log
    # has no TREE= line), or $null
    param([Parameter(Mandatory)] [string]$Log)
    if (-not (Test-Path -LiteralPath $Log)) { return $null }
    $lines = @(Get-Content -LiteralPath $Log | ForEach-Object { "$_".TrimEnd() })
    $sha = ''
    foreach ($l in $lines) { if ($l -match '^RELEASE GATE PASSED for ([0-9a-f]{7,40})\b') { $sha = $Matches[1]; break } }
    if (-not $sha -or -not @($lines | Where-Object { $_.Trim() -eq 'EXIT=0' })) { return $null }
    $tree = ''
    foreach ($l in $lines) { if ($l.Trim() -match '^TREE=([0-9a-f]{40})$') { $tree = $Matches[1]; break } }
    return @{ Sha = $sha; Tree = $tree }
}

function Test-MmOwnGateFailed {
    # T-3378: $true when $Log holds a verdict for exactly this commit that is not a pass ("RELEASE GATE FAILED for <sha>",
    # or "RELEASE GATE PASSED for <sha>" without EXIT=0); $false when the log is missing or names no verdict for it
    param([Parameter(Mandatory)] [string]$Log, [Parameter(Mandatory)] [string]$FullSha)
    if (-not (Test-Path -LiteralPath $Log)) { return $false }
    foreach ($l in @(Get-Content -LiteralPath $Log | ForEach-Object { "$_".TrimEnd() })) {
        if ($l -match '^RELEASE GATE (PASSED|FAILED) for ([0-9a-f]{7,40})\b' -and (Test-MmShaPrefix $Matches[2] $FullSha)) {
            return -not (Read-MmPassedGateLog -Log $Log)
        }
    }
    return $false
}

function Get-MmGateEvidence {
    # the gate log that passed this commit, or '' (run-gate.sh keeps the last 5 change-impact runs and 3 full-suite runs: an older pass needs a new gate).
    # T-1707 (architect rec 4): the gate tests a commit's TREE, so a commit with the same tree is the same release: the
    # develop -> main merge commit of a gated develop needs no second gate. With -Repo, any passed gate log whose commit
    # has this commit's tree is accepted: the log's TREE=<git rev-parse <sha>^{tree}> line, or (a log written before
    # run-gate.sh recorded it) the tree of the commit its PASSED line names, resolved in -Repo (that answer wins).
    param([Parameter(Mandatory)] [string]$LocalData, [Parameter(Mandatory)] [string]$FullSha, [string]$Repo = '')
    $sha8 = $FullSha.Substring(0, 8)
    $own = Join-Path $LocalData "gate-logs\$sha8\gate-$sha8.log"
    $gate = Read-MmPassedGateLog -Log $own
    if ($gate -and (Test-MmShaPrefix $gate.Sha $FullSha)) { return $own }
    # T-3378: this exact commit's own change-impact gate ran and did not pass (a FAILED line for it, or its PASSED line
    # with a non-zero EXIT): that verdict stands; a passed log of another commit with the same tree never overrides it
    if (Test-MmOwnGateFailed -Log $own -FullSha $FullSha) { return '' }
    if (-not $Repo) { return '' }
    $tree = Resolve-MmTree -Repo $Repo -Ref $FullSha
    if (-not $tree) { return '' }
    $logs = @(Get-ChildItem -LiteralPath (Join-Path $LocalData 'gate-logs') -Filter 'gate-*.log' -Recurse -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending)
    foreach ($f in $logs) {
        $g = Read-MmPassedGateLog -Log $f.FullName
        if (-not $g) { continue }
        $gTree = Resolve-MmTree -Repo $Repo -Ref $g.Sha   # the repository's answer first; the log's line when it lacks the commit
        if (-not $gTree) { $gTree = $g.Tree }
        if ($gTree -eq $tree) { return $f.FullName }
    }
    return ''
}

function ConvertTo-MmWindowsPath([string]$Path) { return ("$Path".Trim() -replace '^/mnt/([a-z])/', '$1:/') }

function Test-MmHotfixFolder {
    # T-1487: a hotfix-check.sh evidence folder that PASSED for exactly this SHA and service
    param([string]$Folder, [Parameter(Mandatory)] [string]$FullSha, [Parameter(Mandatory)] [string]$Service)
    if (-not "$Folder".Trim()) { return $false }
    $log = Join-Path (ConvertTo-MmWindowsPath $Folder) 'gate.log'
    if (-not (Test-Path -LiteralPath $log)) { return $false }
    $want = "HOTFIX CHECK PASSED for $($FullSha.Substring(0, 8)) ($Service)"
    return [bool](@(Get-Content -LiteralPath $log | Where-Object { $_.StartsWith($want) }).Count)
}

function Get-MmHotfixEvidence {
    # the newest hotfix evidence folder that PASSED for this SHA and service (from hotfix\log.tsv), or ''
    param([Parameter(Mandatory)] [string]$LocalData, [Parameter(Mandatory)] [string]$FullSha, [Parameter(Mandatory)] [string]$Service)
    $tsv = Join-Path $LocalData 'deploy-smoke\hotfix\log.tsv'
    if (-not (Test-Path -LiteralPath $tsv)) { return '' }
    $lines = @(Get-Content -LiteralPath $tsv)
    for ($i = $lines.Count - 1; $i -ge 0; $i--) {   # newest row first
        $r = "$($lines[$i])" -split "`t"
        if ($r.Count -lt 7 -or $r[4] -ne 'PASSED' -or $r[2] -ne $Service -or -not (Test-MmShaPrefix $r[1] $FullSha)) { continue }
        if (Test-MmHotfixFolder -Folder $r[6] -FullSha $FullSha -Service $Service) { return (ConvertTo-MmWindowsPath $r[6]) }
    }
    return ''
}

function Test-MmGoodSha {
    # a rollback target: a commit whose live smoke passed (last-good.txt or good-history.txt)
    param([Parameter(Mandatory)] [string]$LocalData, [Parameter(Mandatory)] [string]$FullSha)
    $dir = Join-Path $LocalData 'deploy-smoke'
    $known = @()
    foreach ($f in @('last-good.txt', 'good-history.txt')) {
        $p = Join-Path $dir $f
        if (Test-Path -LiteralPath $p) { $known += @(Get-Content -LiteralPath $p | ForEach-Object { $_.Trim() } | Where-Object { $_ }) }
    }
    return [bool](@($known | Where-Object { Test-MmShaPrefix $_ $FullSha }).Count)
}

function Get-MmRollbackSha {
    # T-2355 (KT-4 draft 30 Oct): a bare `rollback` started last-good.txt, which a deploy has already moved to the release
    # being rolled back, so it restarted the SAME build. The target is the newest smoke-passed commit before the current
    # one: good-history.txt (newest first, written by the post-deploy check) minus the last-good commit.
    param([Parameter(Mandatory)] [string]$LocalData)
    $dir = Join-Path $LocalData 'deploy-smoke'
    $read = { param($f) $p = Join-Path $dir $f; if (Test-Path -LiteralPath $p) { @(Get-Content -LiteralPath $p | ForEach-Object { $_.Trim() } | Where-Object { $_ }) } else { @() } }
    $current = @(& $read 'last-good.txt') | Select-Object -First 1
    foreach ($s in @(& $read 'good-history.txt')) {
        if (-not $current -or -not ($s.StartsWith($current.Substring(0, [Math]::Min(8, $current.Length))) -or $current.StartsWith($s))) { return $s }
    }
    return ''
}

function Remove-MmGoodSha {
    # T-1493: a commit the post-deploy watch rolled back is no rollback target: out of good-history.txt and last-good.txt
    param([Parameter(Mandatory)] [string]$LocalData, [Parameter(Mandatory)] [string]$FullSha)
    foreach ($f in @('last-good.txt', 'good-history.txt')) {
        $p = Join-Path (Join-Path $LocalData 'deploy-smoke') $f
        if (-not (Test-Path -LiteralPath $p)) { continue }
        $keep = @(Get-Content -LiteralPath $p | ForEach-Object { $_.Trim() } | Where-Object { $_ -and -not (Test-MmShaPrefix $_ $FullSha) })
        if ($keep) { Set-Content -LiteralPath $p -Value $keep -Encoding ascii } else { Remove-Item -LiteralPath $p }
    }
}

function Get-MmWatchVerdict {
    # T-1493 (engineering review P7; lead 24 Oct: roll back on errors only, never on slowness): the rule over the
    # post-deploy watch's samples of ideas, oldest first. A sample: @{ Http = status of GET $MmIdeasStatusPath
    # (0 = no answer); TimedOut = the read got no answer within its timeout (slow, not refused); Health = the container's
    # health ('healthy', 'starting', 'unhealthy', '' = missing or stopped); FastFailures = ideas state fast_pass_failures
    # (failed fast passes in a row); Error = state.error; LastPass }.
    # Rollback when, in a row, $ErrorReads status reads answered 4xx/5xx or nothing (refused), or the container was unhealthy
    # or gone $ErrorReads times, or one read shows $FastFailures (or more) failed fast passes in a row. A timed-out read
    # (review 24 Oct: three reads slower than 15 s used to roll back) neither counts toward nor breaks the error run: it is
    # only a note, as are no completed pass and 'starting'. Returns @{ Rollback; Reason; Notes }.
    param([object[]]$Samples = @(), [int]$ErrorReads = 3, [int]$FastFailures = 2)
    $httpRun = 0; $healthRun = 0
    foreach ($s in $Samples) {
        # T-2629: a 4xx is an error read too (the 31 Oct address change left the watch reading a 404, unseen)
        if (-not $s.TimedOut) { $httpRun = if ([int]$s.Http -eq 0 -or [int]$s.Http -ge 400) { $httpRun + 1 } else { 0 } }
        $healthRun = if ("$($s.Health)" -in @('unhealthy', '')) { $healthRun + 1 } else { 0 }
        if ($httpRun -ge $ErrorReads) { return @{ Rollback = $true; Reason = "ideas' ideas status answered $(if ([int]$s.Http) { $s.Http } else { 'nothing' }) in $httpRun reads in a row"; Notes = @() } }
        if ($healthRun -ge $ErrorReads) { return @{ Rollback = $true; Reason = "the ideas container was $(if ($s.Health) { $s.Health } else { 'not running' }) in $healthRun checks in a row"; Notes = @() } }
        if ([int]$s.FastFailures -ge $FastFailures) {
            return @{ Rollback = $true; Reason = "$($s.FastFailures) fast passes in a row failed$(if ($s.Error) { " ($("$($s.Error)" -replace '[\t\r\n]+', ' '))" })"; Notes = @() }
        }
    }
    $notes = @()
    $passes = @($Samples | Where-Object { $_.LastPass } | ForEach-Object { "$($_.LastPass)" } | Select-Object -Unique)
    if ($Samples.Count -gt 1 -and $passes.Count -lt 2) { $notes += 'no new fast pass completed during the watch (off-session or slow: a note, not a rollback)' }
    $slow = @($Samples | Where-Object { $_.TimedOut }).Count
    if ($slow) { $notes += "$slow status read(s) timed out (slow, not refused: a note, not a rollback)" }
    return @{ Rollback = $false; Reason = ''; Notes = $notes }
}

# T-2629: the ideas status through the web front door (front-door-routes.json: /api/ideas -> the ideas service, whose
# route is /api/ideas/list/status). Test-DeployEvidence.ps1 checks it is a read the front door serves (T-2508 list).
$MmIdeasStatusPath = '/api/ideas/list/status'

function Read-MmDecisionsSample {
    # T-1493: one read-only sample for Get-MmWatchVerdict: GET <base>$MmIdeasStatusPath through the web front
    # door and the container's health (docker inspect). Nothing is written. A read that times out is TimedOut (slowness),
    # not Http 0 (refused). -Get / -Inspect are for the stubbed test (no HTTP, no Docker).
    param([Parameter(Mandatory)] [string]$BaseUrl, [Parameter(Mandatory)] [string]$Container,
        [scriptblock]$Get = { param($uri) Invoke-WebRequest -UseBasicParsing -TimeoutSec 15 -Uri $uri },
        [scriptblock]$Inspect = { param($name) & docker inspect -f '{{if .State.Running}}{{if .State.Health}}{{.State.Health.Status}}{{else}}healthy{{end}}{{end}}' $name 2>$null })
    $s = @{ Http = 0; TimedOut = $false; Health = ''; FastFailures = 0; Error = ''; LastPass = '' }
    $s.Health = "$(& $Inspect $Container)".Trim()
    try {
        $r = & $Get "$BaseUrl$MmIdeasStatusPath"
        $s.Http = [int]$r.StatusCode
        $state = $r.Content | ConvertFrom-Json
        $s.FastFailures = [int]$state.fast_pass_failures
        $s.Error = "$($state.error)"
        $s.LastPass = "$($state.last_intraday_pass)"
    } catch {
        $resp = $_.Exception.Response
        if ($resp) { $s.Http = [int]$resp.StatusCode } else { $s.TimedOut = Test-MmTimeoutError $_.Exception }
    }
    return $s
}

function Test-MmTimeoutError([System.Exception]$Exception) {
    # True when a web read failed by running out of time (Windows PowerShell: WebException Status Timeout; PowerShell 7:
    # TaskCanceled / Timeout exceptions), anywhere in the inner-exception chain. A refused or reset connection is false.
    for ($e = $Exception; $e; $e = $e.InnerException) {
        if ($e -is [System.TimeoutException] -or $e -is [System.OperationCanceledException]) { return $true }
        if ($e -is [System.Net.WebException] -and $e.Status -eq [System.Net.WebExceptionStatus]::Timeout) { return $true }
    }
    return $false
}

function Test-MmCleanSample($S) {
    # T-2309: a sample with nothing to note: status answered 2xx in time, the container healthy, no failed fast pass
    return ([int]$S.Http -ge 200 -and [int]$S.Http -lt 300 -and -not $S.TimedOut -and "$($S.Health)" -eq 'healthy' -and [int]$S.FastFailures -eq 0)
}

function Get-MmWatchEarlyStop {
    # T-2309 (T-2308 review: 15 reads x 20 s on every ideas deploy, never failed): may the watch stop before its window?
    # -Session 'off' (off-session by the market schedule: ideas runs no fast pass, nothing can change): once the
    # trailing run of clean samples spans $OffCleanSeconds. -Session 'in': once every sample so far is clean and
    # $InPasses new fast passes (last_intraday_pass values after the first sample's) completed. -Session '' (unknown): never.
    # The rollback rule (Get-MmWatchVerdict) runs first on every sample and is unchanged. Returns the reason or ''.
    param([object[]]$Samples = @(), [string]$Session = '', [int]$EverySeconds = 20, [int]$OffCleanSeconds = 60,
        [int]$InPasses = 2)
    if (-not $Samples.Count) { return '' }
    if ($Session -eq 'off') {
        $run = 0
        for ($i = $Samples.Count - 1; $i -ge 0 -and (Test-MmCleanSample $Samples[$i]); $i--) { $run++ }
        if ($run -ge 2 -and ($run - 1) * $EverySeconds -ge $OffCleanSeconds) { return "off-session: $run clean reads over $(($run - 1) * $EverySeconds) s" }
        return ''
    }
    if ($Session -eq 'in') {
        if (@($Samples | Where-Object { -not (Test-MmCleanSample $_) }).Count) { return '' }
        $first = "$($Samples[0].LastPass)"
        $new = @($Samples | ForEach-Object { "$($_.LastPass)" } | Where-Object { $_ -and $_ -ne $first } | Select-Object -Unique)
        if ($new.Count -ge $InPasses) { return "in session: $($new.Count) new fast passes completed, every read clean" }
    }
    return ''
}

function Invoke-MmDecisionsWatch {
    # T-1493: sample ideas every $EverySeconds for $Seconds after a deploy that covers it; stops at the first rollback
    # verdict. T-2309: also stops early when Get-MmWatchEarlyStop says the watch has seen enough for -Session ('in' / 'off'
    # from the market schedule, '' = the full window). -Sample / -Wait are for the stubbed test (no HTTP, no Docker, no
    # sleeping). Returns the verdict + Samples (+ Stopped: the early-stop reason or '').
    param([string]$BaseUrl = '', [string]$Container = '', [int]$Seconds = 300, [int]$EverySeconds = 20,
        [int]$ErrorReads = 3, [int]$FastFailures = 2, [ValidateSet('', 'in', 'off')] [string]$Session = '',
        [int]$OffCleanSeconds = 60, [int]$InPasses = 2, [scriptblock]$Sample = $null, [scriptblock]$Wait = $null)
    if (-not $Sample) { $Sample = { Read-MmDecisionsSample -BaseUrl $BaseUrl -Container $Container } }
    if (-not $Wait) { $Wait = { param($s) Start-Sleep -Seconds $s } }
    $reads = [Math]::Max(1, [int][Math]::Ceiling($Seconds / [Math]::Max(1, $EverySeconds)))
    $samples = @()
    $stopped = ''
    for ($i = 0; $i -lt $reads; $i++) {
        if ($i -gt 0) { & $Wait $EverySeconds }
        $samples += , (& $Sample)
        $v = Get-MmWatchVerdict -Samples $samples -ErrorReads $ErrorReads -FastFailures $FastFailures
        if ($v.Rollback) { $v.Samples = $samples; $v.Stopped = ''; return $v }
        $stopped = Get-MmWatchEarlyStop -Samples $samples -Session $Session -EverySeconds $EverySeconds `
            -OffCleanSeconds $OffCleanSeconds -InPasses $InPasses
        if ($stopped) { break }
    }
    if ($stopped) { $v.Notes = @(@($v.Notes) | Where-Object { $_ -notlike 'no new fast pass*' }) }
    $v.Samples = $samples
    $v.Stopped = $stopped
    return $v
}

function Get-MmEmergencyHotfix {
    # T-2208 (owner 30 Oct 17:20: "an owner-approved emergency path for a market-data fix in session ... only when trading
    # data is wrong"): `scripts\mm.ps1 hotfix <sha> <service> -OwnerReason '<why>'`. -Found = the flag was given. Without
    # it: the normal lane (Lane ''). With it: the reason must be non-empty and the service one of services.json's
    # emergency_hotfix capture services (market-data; never the collector, never jobs). Returns
    # @{ Allowed; Lane ('' or 'emergency'); Reason (one line, safe to pass on); Evidence ('reason: ...; by: ...'); Message }.
    param([string]$Service = '', [switch]$Found, [string]$Reason = '', [string]$By = $env:USERNAME)
    if (-not $Found) { return @{ Allowed = $true; Lane = ''; Reason = ''; Evidence = ''; Message = '' } }
    $why = ("$Reason" -replace '[\t\r\n]+', ' ' -replace '"', "'").Trim()
    $allowed = @(Get-MmServices -Kind emergency)
    if (-not $why) { return @{ Allowed = $false; Lane = ''; Reason = ''; Evidence = ''; Message = "refused: -OwnerReason needs the owner's reason, e.g. -OwnerReason 'option chain OI frozen since the open' (T-2208; it goes into deploy-log.tsv)" } }
    if ($Service -notin $allowed) {
        return @{ Allowed = $false; Lane = ''; Reason = ''; Evidence = ''; Message = "refused: -OwnerReason is for $($allowed -join ', ') only (T-2208); '$Service' has no owner-approved in-session path (the collector changes only off-market through deploy collector; jobs waits for the change-freeze end; the other services use the normal hotfix lane without it)" }
    }
    $who = if ("$By".Trim()) { "$By".Trim() } else { 'unknown' }
    return @{ Allowed = $true; Lane = 'emergency'; Reason = $why; Evidence = "reason: $why; by: $who"; Message = '' }
}

function Get-MmInSessionDecision {
    # T-1487: may Run-Docker restart these services inside the change freeze? The capture and full-stack refusals (T-1130)
    # run before this; here one service needs hotfix evidence for this SHA, or a reuse rollback to a good commit, or the
    # owner's override with a reason. Returns @{ Allowed; Lane; Evidence; Message }.
    # T-2208: -EmergencyReason (scripts\mm.ps1 hotfix ... -OwnerReason) = market-data only: its passed hotfix evidence
    # (lane 'emergency') or, for the automatic rollback, a reuse rollback to a good commit (lane 'emergency-rollback').
    param([string[]]$Service = @(), [string]$FullSha = '', [string]$HotfixEvidence = '', [switch]$ReuseImages,
        [switch]$AllowInSession, [string]$Reason = '', [Parameter(Mandatory)] [string]$LocalData, [string]$When = 'in market hours',
        [string]$EmergencyReason = '', [string]$By = $env:USERNAME)
    if ("$EmergencyReason".Trim()) {
        $em = Get-MmEmergencyHotfix -Service $(if (@($Service).Count -eq 1) { $Service[0] } else { "$($Service -join ',')" }) -Found -Reason $EmergencyReason -By $By
        if (-not $em.Allowed) { return @{ Allowed = $false; Lane = ''; Evidence = ''; Message = "T-2208: $($em.Message)" } }
        if (-not $FullSha) { return @{ Allowed = $false; Lane = ''; Evidence = ''; Message = "T-2208: -Service $($Service[0]) refused ${When}: the commit is not known, so no hotfix evidence can match it" } }
        if ($HotfixEvidence -and (Test-MmHotfixFolder -Folder $HotfixEvidence -FullSha $FullSha -Service $Service[0])) {
            return @{ Allowed = $true; Lane = 'emergency'; Evidence = "$(ConvertTo-MmWindowsPath $HotfixEvidence); $($em.Evidence)"; Message = '' }
        }
        if ($ReuseImages -and (Test-MmGoodSha -LocalData $LocalData -FullSha $FullSha)) {
            return @{ Allowed = $true; Lane = 'emergency-rollback'; Evidence = "good-history; $($em.Evidence)"; Message = '' }
        }
        return @{ Allowed = $false; Lane = ''; Evidence = ''; Message = "T-2208: -Service $($Service[0]) refused ${When}: the owner's reason needs a passed hotfix check of $($FullSha.Substring(0, 8)) ($($Service[0])) (scripts\mm.ps1 hotfix <sha> $($Service[0]) -OwnerReason '<why>')" }
    }
    if ($AllowInSession) {
        if (-not "$Reason".Trim()) { return @{ Allowed = $false; Lane = ''; Evidence = ''; Message = "T-1487: -AllowInSession $When needs -Reason '<why the owner asked for it>' (it goes into local-data\deploy-smoke\deploy-log.tsv)" } }
        return @{ Allowed = $true; Lane = 'allow-in-session'; Evidence = "reason: $("$Reason".Trim() -replace '[\t\r\n]+', ' ')"; Message = '' }
    }
    $lane = 'scripts\mm.ps1 hotfix <sha> <service> (it runs the changed-area checks and passes their evidence)'
    if (@($Service).Count -ne 1) { return @{ Allowed = $false; Lane = ''; Evidence = ''; Message = "T-1487: -Service $($Service -join ', ') refused ${When}: one service at a time, through $lane" } }
    if (-not $FullSha) { return @{ Allowed = $false; Lane = ''; Evidence = ''; Message = "T-1487: -Service $($Service[0]) refused ${When}: the commit is not known, so no hotfix evidence can match it. Use $lane" } }
    if ($HotfixEvidence -and (Test-MmHotfixFolder -Folder $HotfixEvidence -FullSha $FullSha -Service $Service[0])) {
        return @{ Allowed = $true; Lane = 'hotfix'; Evidence = (ConvertTo-MmWindowsPath $HotfixEvidence); Message = '' }
    }
    if ($ReuseImages -and (Test-MmGoodSha -LocalData $LocalData -FullSha $FullSha)) {
        return @{ Allowed = $true; Lane = 'rollback'; Evidence = 'good-history'; Message = '' }
    }
    $why = if ($HotfixEvidence) { "the hotfix evidence $HotfixEvidence did not pass for $($FullSha.Substring(0, 8)) ($($Service[0]))" } else { 'no hotfix evidence' }
    return @{ Allowed = $false; Lane = ''; Evidence = ''; Message = "T-1487: -Service $($Service[0]) refused ${When}: $why. Use $lane, or wait for the change-freeze end ($((Get-ChangeFreezeHold).End) IST)" }
}

function Get-MmDeployEvidence {
    # T-1488: may scripts/mm.ps1 deploy this commit? Gate log, or for one service a passed hotfix check. Returns
    # @{ Allowed; Lane; Evidence; Message }.
    param([Parameter(Mandatory)] [string]$LocalData, [string]$FullSha = '', [string]$Service = '', [string]$Ref = '',
        [string]$Repo = '')
    if (-not $FullSha) { return @{ Allowed = $false; Lane = ''; Evidence = ''; Message = "refused: '$Ref' is not a commit of this repository" } }
    $gate = Get-MmGateEvidence -LocalData $LocalData -FullSha $FullSha -Repo $Repo
    if ($gate) { return @{ Allowed = $true; Lane = 'gate'; Evidence = $gate; Message = '' } }
    if ($Service) {
        $hot = Get-MmHotfixEvidence -LocalData $LocalData -FullSha $FullSha -Service $Service
        if ($hot) { return @{ Allowed = $true; Lane = 'hotfix-checked'; Evidence = $hot; Message = '' } }
    }
    $sha8 = $FullSha.Substring(0, 8)
    return @{ Allowed = $false; Lane = ''; Evidence = ''; Message = "refused: $sha8 has no passed gate (local-data\gate-logs\$sha8\gate-$sha8.log) $(if ($Service) { "and no passed hotfix check for $Service " })- run: mm gate $sha8 (or mm hotfix $sha8 <service>), or deploy with -NoGate '<reason>'" }
}

function Get-MmAiadLockDigest {
    # T-1791 (T-1772 follow-up): 'sha256:<hex>' of the AIAD dependency lock (ai/requirements/runtime.lock.txt) as
    # committed at $Ref - the exact bytes the ai image installs from - or 'none' when the commit has no lock / no repo.
    param([string]$Repo = '', [string]$Ref = '')
    if (-not $Repo -or -not $Ref) { return 'none' }
    $psi = New-Object System.Diagnostics.ProcessStartInfo 'git', "-C `"$Repo`" cat-file blob ${Ref}:ai/requirements/runtime.lock.txt"
    $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true; $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
    try {
        $p = [System.Diagnostics.Process]::Start($psi)
        $hash = [System.Security.Cryptography.SHA256]::Create().ComputeHash($p.StandardOutput.BaseStream)
        $null = $p.StandardError.ReadToEnd(); $p.WaitForExit()
        if ($p.ExitCode -ne 0) { return 'none' }
        return 'sha256:' + (($hash | ForEach-Object { $_.ToString('x2') }) -join '')
    } catch { return 'none' }
}

function Get-MmReleaseCommits {
    # T-2589: 'commits <sha8>,<sha8>,...' = the commits in $Ref that the previous passed release ($Previous) did not
    # have (git rev-list, newest first, at most 300), so the Development page can say which tickets shipped without git
    # in a container; 'commits none' when there is no repo, no previous release or git fails.
    param([string]$Repo = '', [string]$Ref = '', [string]$Previous = '')
    if (-not $Repo -or -not $Ref -or -not $Previous) { return 'commits none' }
    try {
        $out = @(& git -C $Repo rev-list --max-count=300 "$Previous..$Ref" 2>$null)
        if ($LASTEXITCODE -ne 0) { return 'commits none' }
        $list = @($out | Where-Object { $_ -match '^[0-9a-f]{40}$' } | ForEach-Object { $_.Substring(0, 8) })
        if ($list.Count -eq 0) { return 'commits none' }
        return 'commits ' + ($list -join ',')
    } catch { return 'commits none' }
}

function Get-MmPreviousRelease {
    # T-2589: the commit of the newest passed deploy in deploy-log.tsv (an outcome that starts DEPLOYED), or ''
    param([string]$LogFile)
    if (-not (Test-Path -LiteralPath $LogFile)) { return '' }
    $rows = @(Get-Content -LiteralPath $LogFile | Where-Object { ($_ -split "`t").Count -ge 4 -and ($_ -split "`t")[3] -like 'DEPLOYED*' })
    if ($rows.Count -eq 0) { return '' }
    return (($rows[-1] -split "`t")[1]).Trim()
}

function Add-MmDeployRecord {
    # T-1459 / T-1488: one append-only row per deploy attempt, from every deploy path; T-1791: with the AIAD lock digest
    # of the deployed commit (8th column), so the ai image's dependency set is on record; T-2589: the commits since the
    # previous passed release (9th column, 'commits ...'), read by the Development page's Releases section
    param([Parameter(Mandatory)] [string]$LocalData, [string]$Sha = '', [string]$Services = '', [string]$Outcome = '',
        [string]$Folder = '', [string]$Lane = '', [string]$Evidence = '', [string]$Repo = '')
    $dir = Join-Path $LocalData 'deploy-smoke'
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $svc = if ($Services) { $Services } else { 'all' }
    $lock = "aiad-lock $(Get-MmAiadLockDigest -Repo $Repo -Ref $Sha)"
    $commits = Get-MmReleaseCommits -Repo $Repo -Ref $Sha -Previous (Get-MmPreviousRelease -LogFile (Join-Path $dir 'deploy-log.tsv'))
    $cells = @((Get-Date -Format o), $Sha, $svc, $Outcome, $Folder, $Lane, $Evidence, $lock, $commits) | ForEach-Object { "$_" -replace '[\t\r\n]+', ' ' }
    Add-Content -LiteralPath (Join-Path $dir 'deploy-log.tsv') -Value ($cells -join "`t") -Encoding ascii
}
