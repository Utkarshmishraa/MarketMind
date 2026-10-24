#Requires -Version 5.1
<#
.SYNOPSIS
  T-946 (owner 22 Oct 2026: "move live data to Docker volumes tonight with a consistent copy"): the ONE-TIME move of
  the live data from the D: bind folders (local-data\docker\<folder>) into the Docker named volumes of
  deploy\docker\data-volumes.json. It does NOT start or deploy anything: after it passes, deploy the commit that has the
  volume compose file (scripts\mm.ps1 deploy <sha>).

  1. Refuses 08:15-15:45 IST on a trading day (the change freeze; MarketHoursHold.ps1, holiday-aware) unless -DryRun.
  2. Refuses before stopping anything when a target volume already holds data (idempotent: a second run changes
     nothing) unless -ForceRecopy (which replaces that volume's content from D:).
  3. Stops every container of the marketmind-prod project (docker stop; nothing is removed) and sets the watchdog's
     maintenance flag, then checks that none is running.
  4. Per volume, a throwaway container (--user 0, no network) mounts the D: folder READ-ONLY at /src and the volume at
     /dest and runs the committed deploy/docker/volume_copy.py (git show of -Ref, never the working tree): SQLite through
     the online backup API, other files with their times, then integrity_check and per-table row counts source vs
     target, the file list and sizes. Folders listed in 'exclude' (the Kite env file, the host-written morning check)
     stay on D:.
  5. Writes local-data\volume-migration\<stamp>\report.json (+ report.txt). Exit 0 all verified, 1 a verification
     failed (do NOT deploy; the D: folders are unchanged), 3 refused.

  The D: folders are never written, renamed or deleted: they are the rollback copy (rollback = put the pre-volume
  compose/runner files back and deploy; docs/COMMANDS.md, Data volumes). A real run marks
  local-data\docker\volumes-migrated.json 'copying' before the first copy and 'verified' only when every volume
  verified; Run-Docker.ps1 refuses to start the volume stack while D: folders hold data and the marker is not
  'verified' (a failed or partial migration can never be started by accident).
  -DryRun stops nothing and writes nothing but the report: it shows per folder what would be copied and each target's state (it reads the D: folders while the stack runs: file names, sizes
  and SQLite headers only, no database is opened). -Now and -CalendarFile exist for the fixed-clock test.
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$ForceRecopy,
    [string[]]$Only = @(),
    [string]$Ref = 'HEAD',
    [string]$Image = 'marketmind/decisions:prod',
    [string]$Project = '',   # T-1575: default = production's name from deploy/docker/environments.json
    [string]$Now = '',
    [string]$CalendarFile = '',
    [string]$DataRoot = '',
    # only with -DryRun: run the working tree's volume_copy.py (before the volume commit exists); a real run always uses
    # the committed copy of -Ref
    [switch]$UseWorkingTreeTool
)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $CalendarFile) { $CalendarFile = Join-Path $repoRoot 'mia\config\market_calendar.json' }
if (-not $DataRoot) { $DataRoot = Join-Path $repoRoot 'local-data\docker' }

# ── 1. the change freeze (the one hold rule, with the freeze window) ──
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
$hold = Get-ChangeFreezeHold -Now $Now -CalendarFile $CalendarFile   # T-1521: the window from deploy\ops.conf
if ($hold.Held -and -not $DryRun) {
    Write-Host "T-946: refused at $($hold.Clock) IST on trading day $($hold.Day) ($($hold.Calendar)): the migration stops the stack; run it after $($hold.End) IST." -ForegroundColor Red
    exit 3
}

. (Join-Path $PSScriptRoot 'DataVolumes.ps1')
. (Join-Path $PSScriptRoot 'Environments.ps1')
if (-not $Project) { $Project = (Get-MmEnvironment prod).name }
$volumes = @(Get-MmDataVolumes -Prefix $Project | Where-Object { $_.Copy })
$Only = @($Only | ForEach-Object { "$_" -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })   # -File passes "a,b" as one string
if ($Only.Count -gt 0) {
    $unknown = @($Only | Where-Object { $_ -notin $volumes.Key })
    if ($unknown) { throw "T-946: unknown volume key(s): $($unknown -join ', ') (known: $($volumes.Key -join ', '))" }
    $volumes = @($volumes | Where-Object { $_.Key -in $Only })
}
$stamp = (ConvertTo-IstTime).ToString('yyyyMMdd-HHmmss')   # G9: IST from the system zone (MarketHoursHold.ps1)
$reportDir = Join-Path $repoRoot "local-data\volume-migration\$stamp$(if ($DryRun) { '-dry-run' })"
New-Item -ItemType Directory -Path $reportDir -Force | Out-Null
$report = [ordered]@{ at_ist = $hold.ClockIst; dry_run = [bool]$DryRun; force_recopy = [bool]$ForceRecopy; ref = $Ref; image = $Image
                      project = $Project; stopped = @(); volumes = [ordered]@{}; ok = $false; verdict = '' }
function Save-Report {
    $report | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath (Join-Path $reportDir 'report.json') -Encoding utf8
    $lines = @("T-946 volume migration $stamp ($(if ($DryRun) { 'DRY RUN: nothing stopped or copied' } else { 'real run' }))", "verdict: $($report.verdict)", '')
    foreach ($k in $report.volumes.Keys) {
        $r = $report.volumes[$k]
        $plan = $r.result.plan
        if (-not $plan) { $lines += "{0,-20} {1}" -f $k, $r.status; continue }
        $line = "{0,-20} {1,-8} files {2,6}  dbs {3,3}  {4,10:N1} MB  target entries {5}" -f $k, $r.status, $plan.files, @($plan.databases).Count, ($plan.bytes / 1MB), $r.result.target_entries_before
        $lines += $line
        if ($r.result.verify) { $lines += "    verify: ok=$($r.result.verify.ok) databases $($r.result.verify.databases) rows $($r.result.verify.rows) problems $(@($r.result.verify.problems).Count)" }
        foreach ($p in @($r.result.verify.problems)) { if ($p) { $lines += "      ! $p" } }
        if ($r.result.refused) { $lines += "    refused: $($r.result.refused)" }
        if (@($plan.left_on_source).Count) { $lines += "    stays on D: $(@($plan.left_on_source) -join ', ')" }
        if ($r.error) { $lines += "    error: $($r.error)" }
    }
    Set-Content -LiteralPath (Join-Path $reportDir 'report.txt') -Value $lines -Encoding utf8
    $lines | ForEach-Object { Write-Host $_ }
    Write-Host "Report: $reportDir" -ForegroundColor Cyan
}

if (-not (& docker image ls -q $Image)) { throw "T-946: image $Image is missing (it runs the copy); deploy once first." }
if ($UseWorkingTreeTool -and -not $DryRun) { throw 'T-946: -UseWorkingTreeTool is only for -DryRun; a real run uses the committed tool.' }
$tool = if ($UseWorkingTreeTool) { ConvertTo-MmDockerPath $PSScriptRoot } else { ConvertTo-MmDockerPath (Get-MmVolumeTool -RepoRoot $repoRoot -Ref $Ref) }
$state = Get-MmVolumeState -Volumes $volumes -Image $Image

# ── 2. idempotency: refuse before anything is stopped ──
$full = @($volumes | Where-Object { $state[$_.Key].Entries -gt 0 })
if ($full -and -not $ForceRecopy -and -not $DryRun) {
    foreach ($v in $volumes) { $report.volumes[$v.Key] = [ordered]@{ volume = $v.Name; status = $(if ($state[$v.Key].Entries -gt 0) { 'HAS DATA' } else { 'empty' }); result = @{} } }
    $report.verdict = "REFUSED: $(@($full.Name) -join ', ') already hold data; nothing was stopped or copied (rerun with -ForceRecopy only to replace their content from D:)"
    Save-Report
    exit 3
}

# ── 3. stop the stack (real run only) ──
if (-not $DryRun) {
    . (Join-Path $PSScriptRoot 'RunDockerLock.ps1')
    $lock = Enter-RunDockerLock -Action 'migrate-to-volumes' -WaitMinutes 30
    $maintenance = Join-Path $DataRoot 'watchdog\maintenance'
    New-Item -ItemType Directory -Path (Split-Path $maintenance) -Force | Out-Null
    Set-Content -LiteralPath $maintenance -Value "T-946 volume migration $stamp" -Encoding utf8   # the watchdog does not heal meanwhile
    $running = @(& docker ps -q --filter "label=com.docker.compose.project=$Project")
    $report.stopped = @(& docker ps --filter "label=com.docker.compose.project=$Project" --format '{{.Names}}')
    if ($running) {
        & docker stop --time 30 @running | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'T-946: docker stop failed; nothing was copied.' }
    }
    if (@(& docker ps -q --filter "label=com.docker.compose.project=$Project")) { throw 'T-946: containers of the project are still running; nothing was copied.' }
}

# ── 4. copy and verify, one throwaway container per volume ──
$markerFile = Join-Path $DataRoot 'volumes-migrated.json'
if (-not $DryRun) {   # from here until every volume verified, the stack must not start on the volumes
    [ordered]@{ state = 'copying'; stamp = $stamp; report = $reportDir } | ConvertTo-Json | Set-Content -LiteralPath $markerFile -Encoding utf8
}
$allOk = $true
foreach ($v in $volumes) {
    $src = Join-Path $DataRoot $v.HostDir
    $entry = [ordered]@{ volume = $v.Name; source = $src; status = ''; result = @{} }
    $report.volumes[$v.Key] = $entry
    if (-not (Test-Path -LiteralPath $src)) { $entry.status = 'NO SOURCE'; $entry.error = "$src does not exist (the volume starts empty)"; continue }
    if (-not $DryRun -and -not $state[$v.Key].Exists) {
        & docker volume create --label "com.docker.compose.project=$Project" --label "com.docker.compose.volume=$($v.Key)" $v.Name | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "T-946: docker volume create $($v.Name) failed" }
    }
    $mounts = @('-v', "$(ConvertTo-MmDockerPath $src):/src:ro", '-v', "${tool}:/tool:ro")
    $destMount = if ($DryRun) { if ($state[$v.Key].Exists) { @('-v', "$($v.Name):/dest:ro") } else { @() } } else { @('-v', "$($v.Name):/dest") }
    $toolArgs = @('migrate', '--src', '/src', '--dest', '/dest', '--owner', $v.Owner)
    foreach ($x in $v.Exclude) { $toolArgs += @('--exclude', $x) }
    if ($DryRun) { $toolArgs += '--dry-run' }
    if ($ForceRecopy) { $toolArgs += '--force-recopy' }
    $out = & docker run --rm --network none --user 0 @mounts @destMount $Image python /tool/volume_copy.py @toolArgs
    $code = $LASTEXITCODE
    $json = @($out) | Where-Object { "$_".StartsWith('{') } | Select-Object -Last 1
    try { $entry.result = $json | ConvertFrom-Json } catch { $entry.error = "no report from the copy tool: $(@($out) -join ' ')" }
    $entry.status = switch ($code) { 0 { if ($DryRun) { 'PLAN' } else { 'VERIFIED' } } 1 { 'MISMATCH' } 3 { 'HAS DATA' } default { 'ERROR' } }
    if ($code -ne 0 -and -not ($DryRun -and $code -eq 3)) { $allOk = $false }
}

$report.ok = $allOk
if ($allOk -and -not $DryRun) {
    $marker = [ordered]@{ state = 'verified'; at_ist = $hold.ClockIst; stamp = $stamp; ref = $Ref; volumes = @($volumes.Name); report = $reportDir }
    $marker | ConvertTo-Json | Set-Content -LiteralPath $markerFile -Encoding utf8
}
$report.verdict = if ($DryRun) { "DRY RUN: nothing was stopped or copied$(if (-not $allOk) { '; at least one folder could not be planned' })" }
                  elseif ($allOk) { "ALL VERIFIED: deploy the volume commit now (scripts\mm.ps1 deploy <sha>); the D: folders are the untouched rollback copy" }
                  else { "FAILED: do NOT deploy the volume commit (Run-Docker refuses it: volumes-migrated.json is not 'verified'); start the stopped containers again with docker start $(@($report.stopped) -join ' ') (they still use the D: folders, unchanged)" }
Save-Report
if ($DryRun -or $allOk) { exit 0 }
exit 1
