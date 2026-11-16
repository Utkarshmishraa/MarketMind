#Requires -Version 5.1
<#
.SYNOPSIS
  Owner, 12 Nov 2026: "one gate (about 5 min), deploy the app (about 10 min), then deploy the collector (about 5 min).
  Can these times also be optimised until 2 Dec?" The pieces of `scripts\mm.ps1 release <sha>` (the gate, the app
  deploy and the collector deploy in one command that stops at the first failure and prints one timing table) and the
  PowerShell reader of the dated switch deploy\ops.conf RELEASE_FAST_UNTIL (the bash reader is scripts/heavy-run.sh
  heavy_release_fast; the same rule: an IST date, inclusive; empty or malformed = off; MM_NOW only under MM_TEST_CLOCK=1).
  Functions only; dot-sourced by scripts\mm.ps1 and Run-Docker.ps1. Test: deploy\docker\tests\Test-ReleaseSteps.ps1.
#>

function Test-MmReleaseFast {
    # @{ On = $true while today (IST) is on or before RELEASE_FAST_UNTIL; Line = the one line saying so ('' when off) }
    param([string]$ConfPath = '')
    if (-not $ConfPath) { $ConfPath = if ($env:MM_OPS_CONF) { $env:MM_OPS_CONF } else { Join-Path $PSScriptRoot '..\ops.conf' } }
    if (-not (Get-Command Read-MmOpsConf -ErrorAction SilentlyContinue)) { . (Join-Path $PSScriptRoot 'MarketHoursHold.ps1') }
    $conf = Read-MmOpsConf -Path $ConfPath
    $until = "$($conf['RELEASE_FAST_UNTIL'])".Trim()
    $off = @{ On = $false; Line = '' }
    if ($until -notmatch '^\d{4}-\d{2}-\d{2}$') { return $off }
    $now = [DateTimeOffset]::UtcNow
    if ("$env:MM_TEST_CLOCK" -eq '1' -and $env:MM_NOW) {
        try { $now = [DateTimeOffset]::Parse($env:MM_NOW, [Globalization.CultureInfo]::InvariantCulture) } catch { return $off }
    }
    $today = $now.ToUniversalTime().AddMinutes(330).ToString('yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture)
    if ([string]::CompareOrdinal($today, $until) -gt 0) { return $off }
    $why = if ("$($conf['RELEASE_FAST_WHY'])".Trim()) { "$($conf['RELEASE_FAST_WHY'])".Trim() } else { "the owner's decision" }
    return @{ On = $true; Line = "[FAST] release reuse on until $until inclusive ($why): work already done on the same content is not done again (deploy/ops.conf RELEASE_FAST_UNTIL)" }
}

function Invoke-MmReleaseSteps {
    # Runs the steps in order (each @{ Name; Run = { ... exit code } }), times each, and stops at the first one that does
    # not return 0: the rest are 'not run'. Returns @{ Rows = @(@{ Name; Seconds; Exit; Status }); Exit = the first
    # failure's exit code or 0 }. A step that throws counts as exit 1.
    # Pipeline 17 Nov 2026: a step may carry When = { '' to run it, or the reason it is not needed }: that step is
    # 'skipped' (exit 0, the release goes on, the reason in the row's Note). -Progress prints one plain line per step
    # (step i/n, then its result and seconds), so a long release shows where it is.
    param([Parameter(Mandatory)] [object[]]$Steps, [scriptblock]$Clock = { [DateTime]::UtcNow }, [switch]$Progress)
    $rows = @(); $exit = 0; $i = 0
    foreach ($s in $Steps) {
        $i++
        if ($exit -ne 0) { $rows += @{ Name = $s.Name; Seconds = $null; Exit = $null; Status = 'not run'; Note = '' }; continue }
        $why = ''
        if ($s.When) { try { $why = "$(& $s.When)".Trim() } catch { $why = '' } }   # cannot tell = run it
        if ($why) {
            $rows += @{ Name = $s.Name; Seconds = 0; Exit = 0; Status = 'skipped'; Note = $why }
            if ($Progress) { Write-Host "[mm] release step $i/$($Steps.Count) $($s.Name): skipped, $why" }
            continue
        }
        if ($Progress) { Write-Host "[mm] release step $i/$($Steps.Count) $($s.Name): running" }
        $t0 = & $Clock
        try { $code = & $s.Run; $code = @($code)[-1] } catch { Write-Host "[mm] $($s.Name): $($_.Exception.Message)"; $code = 1 }
        if ($null -eq $code -or "$code" -notmatch '^-?\d+$') { $code = 1 }
        $code = [int]$code
        $secs = [int][Math]::Round(((& $Clock) - $t0).TotalSeconds)
        $rows += @{ Name = $s.Name; Seconds = $secs; Exit = $code; Status = $(if ($code -eq 0) { 'passed' } else { 'FAILED' }); Note = '' }
        if ($Progress) { Write-Host "[mm] release step $i/$($Steps.Count) $($s.Name): $($rows[-1].Status) in $secs s" }
        if ($code -ne 0) { $exit = $code }
    }
    return @{ Rows = $rows; Exit = $exit }
}

function Get-MmCollectorReleaseSkip {
    # Pipeline 17 Nov 2026: the release deploys the collector only when something its image or project is made from
    # changed since the commit it runs (last-good-collector.txt): any core/ file outside the web app, the docs and the
    # tests (its import closure is a part of core/, so this can only deploy more, never less), compose.feed.yaml,
    # Run-Docker.ps1 and scripts/feed_context.py. Returns the reason it is not needed, or '' (deploy it), also when it
    # cannot tell (no running commit recorded, git failed).
    param([Parameter(Mandatory)] [string]$Repo, [Parameter(Mandatory)] [string]$FullSha, [string]$Running = '')
    if (-not "$Running".Trim()) { return '' }
    $names = @(& git -C $Repo diff --name-only "$Running".Trim() $FullSha 2>$null)
    if ($LASTEXITCODE -ne 0) { return '' }
    $hit = @($names | Where-Object {
            ($_ -like 'core/*' -and $_ -notlike 'core/web/*' -and $_ -notlike 'core/docs/*' -and $_ -notmatch '/tests/') -or
            $_ -in @('deploy/docker/compose.feed.yaml', 'deploy/docker/Run-Docker.ps1', 'scripts/feed_context.py') })
    if ($hit.Count) { return '' }
    return "nothing the collector is built from changed since $("$Running".Trim().Substring(0, [Math]::Min(8, "$Running".Trim().Length))); it keeps running"
}

function Format-MmReleaseTable {
    # The one timing table of a release: step, result, seconds, and the measured time before the 12 Nov work (-Before:
    # step name -> text), then the total.
    param([Parameter(Mandatory)] [object[]]$Rows, [hashtable]$Before = @{})
    $fmt = { param($s) if ($null -eq $s) { '-' } elseif ($s -ge 60) { '{0}m {1:00}s' -f [int][Math]::Floor($s / 60), ($s % 60) } else { "${s}s" } }
    $lines = @(('{0,-18} {1,-8} {2,9}   {3}' -f 'step', 'result', 'took', 'before (measured)'))
    $total = 0
    foreach ($r in $Rows) {
        if ($null -ne $r.Seconds) { $total += $r.Seconds }
        $note = if ($r.Note) { $r.Note } elseif ($Before.ContainsKey($r.Name)) { $Before[$r.Name] } else { '' }
        $lines += ('{0,-18} {1,-8} {2,9}   {3}' -f $r.Name, $r.Status, (& $fmt $r.Seconds), $note)
    }
    $lines += ('{0,-18} {1,-8} {2,9}' -f 'total', '', (& $fmt $total))
    return $lines
}

function Add-MmReleaseTimings {
    # one row per step in local-data\deploy-smoke\release-timings.tsv (at, sha, step, seconds, exit), so the next change
    # to the release path is measured against real runs
    param([Parameter(Mandatory)] [string]$LocalData, [Parameter(Mandatory)] [string]$Sha, [Parameter(Mandatory)] [object[]]$Rows)
    $f = Join-Path $LocalData 'deploy-smoke\release-timings.tsv'
    New-Item -ItemType Directory -Force -Path (Split-Path $f) | Out-Null
    if (-not (Test-Path -LiteralPath $f)) { Add-Content -LiteralPath $f -Value "at`tsha`tstep`tseconds`texit" -Encoding utf8 }
    $at = (Get-Date).ToString('o')
    foreach ($r in $Rows) { Add-Content -LiteralPath $f -Value "$at`t$Sha`t$($r.Name)`t$($r.Seconds)`t$($r.Exit)" -Encoding utf8 }
}
