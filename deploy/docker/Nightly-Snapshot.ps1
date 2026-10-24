#Requires -Version 5.1
<#
.SYNOPSIS
  T-814 (owner approval 15 Oct 2026; T-810 RPO 24 h): the nightly consistent snapshot of the Docker data root.
  Runs Run-Docker.ps1 -Action snapshot -NoBuild (snapshot inside the Docker VM with the running image, then the
  restore drill) and appends one result line to local-data\snapshots\nightly.jsonl. Copy-only: it never deletes or
  prunes a snapshot (owner, 15 Oct: D: keeps everything and is cleaned up by hand; the watchdog's disk guard warns).
  Never touches Kite, orders or secrets (secrets are left out of the snapshot).

  T-989: Windows runs a missed 04:30 task when the laptop wakes (-StartWhenAvailable). Started inside 08:45-15:45 IST
  on a trading day, the snapshot would load the live machine's disk during the session, so the script then takes no
  snapshot, appends a "skipped" line to nightly.jsonl and exits 0; the next night's 04:30 run takes it. Trading days
  come from mia\config\market_calendar.json (the NSE holiday list the batch scheduler uses): a weekday that is not a
  listed holiday. A calendar that is missing, unreadable or for another year counts every weekday as a trading day
  (fail safe, as market_schedule's UNKNOWN). -Now, -SnapshotRoot, -CalendarFile and -RunDockerScript exist for the
  fixed-clock test (deploy\docker\tests\Test-NightlySnapshotHold.ps1).

  T-1066 (owner 19 Oct): after the snapshot, Mirror-Archive.ps1 copies the finished Kite-data archive days (the 16:45
  kite_archive batch job's outbox) to the external drive, verifies their checksums and clears them from the outbox, and
  one "mirror" line is appended to nightly.jsonl. A missing drive or a failed copy never fails the snapshot (the days
  wait in the outbox for the next night). Runs only for the real snapshot root, or with -MirrorScript (tests).

  T-1649: after a VERIFIED snapshot (ok), Nightly-Compact.ps1 compacts the Operations database (one "compact" line in
  nightly.jsonl; never fails the snapshot). Runs only for the real snapshot root, or with -CompactScript (tests).
#>
param(
    [string]$Now = '',
    [string]$SnapshotRoot = '',
    [string]$CalendarFile = '',
    [string]$RunDockerScript = '',
    [string]$MirrorScript = '',
    [string]$CompactScript = ''   # T-1649: Nightly-Compact.ps1 (tests pass a stub)
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$snapRoot = if ($SnapshotRoot) { $SnapshotRoot } else { Join-Path $root 'local-data\snapshots' }
if (-not $CalendarFile) { $CalendarFile = Join-Path $root 'mia\config\market_calendar.json' }
if (-not $RunDockerScript) { $RunDockerScript = Join-Path $PSScriptRoot 'Run-Docker.ps1' }
New-Item -ItemType Directory -Path $snapRoot -Force | Out-Null
$log = Join-Path $snapRoot 'nightly.jsonl'
$started = Get-Date

# ── T-989: market-hours hold (the one rule, MarketHoursHold.ps1) ──
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
$hold = Get-MarketHoursHold -Now $Now -CalendarFile $CalendarFile
if ($hold.Held) {
    $skip = [ordered]@{
        at = $started.ToUniversalTime().ToString('o'); event = 'skipped'; ok = $null; snapshot = ''
        reason = "started at $($hold.Clock) IST on trading day $($hold.Day), inside the $($hold.Start)-$($hold.End) hold; the next night's run takes the snapshot"
        clock_ist = $hold.ClockIst; calendar = $hold.Calendar
    }
    Add-Content -LiteralPath $log -Value ($skip | ConvertTo-Json -Compress) -Encoding utf8
    Write-Host "Nightly snapshot skipped: $($skip.reason)"
    exit 0
}

$before = @(Get-ChildItem -LiteralPath $snapRoot -Directory -ErrorAction SilentlyContinue | ForEach-Object Name)
$exit = 1
$detail = ''
# T-1073 (root cause of ok:false on 17, 18 and 19 Oct): docker compose writes progress ("Container ... Creating") to
# stderr; captured with 2>&1 under 'Stop' the first such line became a terminating error, so this task stopped while
# the restore drill was starting and no snapshot got DRILL_OK. The child's stderr is only recorded here; success is
# judged from the files below, never from stderr or the exit code.
$eap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
try {
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -Command "& '$RunDockerScript' -Action snapshot -NoBuild" 2>&1 | ForEach-Object { "$_" }
    $exit = $LASTEXITCODE
    # T-1073 (22/23 Oct): the whole output is kept in nightly-last.log (overwritten, never grows) and the detail starts
    # with the FIRST error line: the last lines of a PowerShell error are only its stack, which hid the real cause.
    @($out) | Out-File -LiteralPath (Join-Path $snapRoot 'nightly-last.log') -Encoding utf8
    $detail = (@($out) | Where-Object { $_ -match 'error|fail|throw|Exception' } | Select-Object -First 3) -join ' | '
} catch {
    $detail = $_.Exception.Message
} finally {
    $ErrorActionPreference = $eap
}
# Success is judged from the files only: the new snapshot has COMPLETE (snapshot finished) and DRILL_OK (Run-Docker.ps1
# writes it only after the restore drill passed), and no restore-drill-<stamp> copy is left. The child's exit code is
# recorded but not trusted: Windows PowerShell 5.1 turns docker compose's stderr progress lines into error records and
# exits 1 although everything succeeded (15 Oct 22:00 run).
$new = @(Get-ChildItem -LiteralPath $snapRoot -Directory | Where-Object { $before -notcontains $_.Name -and $_.Name -notlike 'restore-drill-*' } | ForEach-Object Name)
$drillLeft = @(Get-ChildItem -LiteralPath $snapRoot -Directory -Filter 'restore-drill-*' | Where-Object { $before -notcontains $_.Name })
$complete = $new.Count -eq 1 -and (Test-Path -LiteralPath (Join-Path $snapRoot "$($new[0])\COMPLETE")) -and (Test-Path -LiteralPath (Join-Path $snapRoot "$($new[0])\DRILL_OK"))
$files = $null; $databases = $null
if ($complete) {
    $manifest = Get-Content -LiteralPath (Join-Path $snapRoot "$($new[0])\manifest.json") -Raw | ConvertFrom-Json
    $files = @($manifest.files).Count; $databases = $manifest.databases
}
$entry = [ordered]@{
    at = $started.ToUniversalTime().ToString('o'); seconds = [int]((Get-Date) - $started).TotalSeconds
    ok = $complete -and ($drillLeft.Count -eq 0); snapshot = ($new -join ','); exit = $exit
    files = $files; databases = $databases; detail = $detail
}
Add-Content -LiteralPath $log -Value ($entry | ConvertTo-Json -Compress) -Encoding utf8

# ── T-1649: compact the Operations database, only right after a verified snapshot (never fails the snapshot) ──
if (-not $CompactScript -and -not $SnapshotRoot) { $CompactScript = Join-Path $PSScriptRoot 'Nightly-Compact.ps1' }
if ($CompactScript -and $entry.ok) {
    $compact = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('o'); event = 'compact'; exit = $null; detail = '' }
    try {
        $cout = & powershell -NoProfile -ExecutionPolicy Bypass -File $CompactScript 2>&1 | ForEach-Object { "$_" }
        $compact.exit = $LASTEXITCODE
        $compact.detail = (@($cout) | Select-Object -Last 1) -join ''
    } catch {
        $compact.detail = $_.Exception.Message
    }
    Add-Content -LiteralPath $log -Value ($compact | ConvertTo-Json -Compress) -Encoding utf8
}

# ── T-1066: copy the market-data archive to the external drive (never fails the snapshot) ──
if (-not $MirrorScript -and -not $SnapshotRoot) { $MirrorScript = Join-Path $PSScriptRoot 'Mirror-Archive.ps1' }
if ($MirrorScript) {
    $mirror = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('o'); event = 'mirror'; exit = $null; detail = '' }
    try {
        $mout = & powershell -NoProfile -ExecutionPolicy Bypass -File $MirrorScript 2>&1 | ForEach-Object { "$_" }
        $mirror.exit = $LASTEXITCODE
        $mirror.detail = (@($mout) | Select-Object -Last 1) -join ''
    } catch {
        $mirror.detail = $_.Exception.Message
    }
    Add-Content -LiteralPath $log -Value ($mirror | ConvertTo-Json -Compress) -Encoding utf8
}
if (-not $entry.ok) { exit 1 }
