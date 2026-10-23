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

  In the change freeze (08:15-15:45 IST on a trading day) one service may be restarted only with hotfix evidence for that
  SHA and service (scripts/mm.ps1 hotfix) or as a rollback to a good commit; -AllowInSession needs a reason, which the
  deploy record keeps. Root cause (23 Oct, engineering review): fee655e6 was REFUSED by the hotfix lane at 10:56 and went
  live at 11:06 through Run-Docker.ps1 -Service, which in session only printed a yellow notice, with no gate log.

  The record: local-data\deploy-smoke\deploy-log.tsv, one row per deploy attempt, from every deploy path (mm deploy,
  rollback, hotfix, and Run-Docker.ps1 run directly): time, sha, services, outcome, smoke folder, lane, evidence.
#>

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

function Get-MmGateEvidence {
    # the gate log that passed this commit, or '' (run-gate.sh keeps the last 5 runs: an older pass needs a new gate)
    param([Parameter(Mandatory)] [string]$LocalData, [Parameter(Mandatory)] [string]$FullSha)
    $sha8 = $FullSha.Substring(0, 8)
    $log = Join-Path $LocalData "gate-logs\$sha8\gate-$sha8.log"
    if (-not (Test-Path -LiteralPath $log)) { return '' }
    $lines = @(Get-Content -LiteralPath $log | ForEach-Object { "$_".TrimEnd() })
    $passed = @($lines | Where-Object { $_ -match '^RELEASE GATE PASSED for ([0-9a-f]{7,40})\b' -and (Test-MmShaPrefix $Matches[1] $FullSha) })
    $exit0 = @($lines | Where-Object { $_.Trim() -eq 'EXIT=0' })
    if ($passed -and $exit0) { return $log }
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

function Get-MmInSessionDecision {
    # T-1487: may Run-Docker restart these services inside the change freeze? The capture and full-stack refusals (T-1130)
    # run before this; here one service needs hotfix evidence for this SHA, or a reuse rollback to a good commit, or the
    # owner's override with a reason. Returns @{ Allowed; Lane; Evidence; Message }.
    param([string[]]$Service = @(), [string]$FullSha = '', [string]$HotfixEvidence = '', [switch]$ReuseImages,
        [switch]$AllowInSession, [string]$Reason = '', [Parameter(Mandatory)] [string]$LocalData, [string]$When = 'in market hours')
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
    return @{ Allowed = $false; Lane = ''; Evidence = ''; Message = "T-1487: -Service $($Service[0]) refused ${When}: $why. Use $lane, or wait for 15:45 IST" }
}

function Get-MmDeployEvidence {
    # T-1488: may scripts/mm.ps1 deploy this commit? Gate log, or for one service a passed hotfix check. Returns
    # @{ Allowed; Lane; Evidence; Message }.
    param([Parameter(Mandatory)] [string]$LocalData, [string]$FullSha = '', [string]$Service = '', [string]$Ref = '')
    if (-not $FullSha) { return @{ Allowed = $false; Lane = ''; Evidence = ''; Message = "refused: '$Ref' is not a commit of this repository" } }
    $gate = Get-MmGateEvidence -LocalData $LocalData -FullSha $FullSha
    if ($gate) { return @{ Allowed = $true; Lane = 'gate'; Evidence = $gate; Message = '' } }
    if ($Service) {
        $hot = Get-MmHotfixEvidence -LocalData $LocalData -FullSha $FullSha -Service $Service
        if ($hot) { return @{ Allowed = $true; Lane = 'hotfix-checked'; Evidence = $hot; Message = '' } }
    }
    $sha8 = $FullSha.Substring(0, 8)
    return @{ Allowed = $false; Lane = ''; Evidence = ''; Message = "refused: $sha8 has no passed gate (local-data\gate-logs\$sha8\gate-$sha8.log) $(if ($Service) { "and no passed hotfix check for $Service " })- run: mm gate $sha8 (or mm hotfix $sha8 <service>), or deploy with -NoGate '<reason>'" }
}

function Add-MmDeployRecord {
    # T-1459 / T-1488: one append-only row per deploy attempt, from every deploy path
    param([Parameter(Mandatory)] [string]$LocalData, [string]$Sha = '', [string]$Services = '', [string]$Outcome = '',
        [string]$Folder = '', [string]$Lane = '', [string]$Evidence = '')
    $dir = Join-Path $LocalData 'deploy-smoke'
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $svc = if ($Services) { $Services } else { 'all' }
    $cells = @((Get-Date -Format o), $Sha, $svc, $Outcome, $Folder, $Lane, $Evidence) | ForEach-Object { "$_" -replace '[\t\r\n]+', ' ' }
    Add-Content -LiteralPath (Join-Path $dir 'deploy-log.tsv') -Value ($cells -join "`t") -Encoding ascii
}
