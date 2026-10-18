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
#>
param(
    [string]$Now = '',
    [string]$SnapshotRoot = '',
    [string]$CalendarFile = '',
    [string]$RunDockerScript = ''
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$snapRoot = if ($SnapshotRoot) { $SnapshotRoot } else { Join-Path $root 'local-data\snapshots' }
if (-not $CalendarFile) { $CalendarFile = Join-Path $root 'mia\config\market_calendar.json' }
if (-not $RunDockerScript) { $RunDockerScript = Join-Path $PSScriptRoot 'Run-Docker.ps1' }
New-Item -ItemType Directory -Path $snapRoot -Force | Out-Null
$log = Join-Path $snapRoot 'nightly.jsonl'
$started = Get-Date

# ── T-989: market-hours hold ──
$nowUtc = if ($Now) { [DateTimeOffset]::Parse($Now, [Globalization.CultureInfo]::InvariantCulture).UtcDateTime } else { [DateTime]::UtcNow }
$ist = $nowUtc.AddMinutes(330)   # IST is UTC+05:30 all year (no daylight saving)
$istDay = $ist.ToString('yyyy-MM-dd')
$weekday = $ist.DayOfWeek -ne [DayOfWeek]::Saturday -and $ist.DayOfWeek -ne [DayOfWeek]::Sunday
$calendarNote = 'calendar verified'
$holiday = $false
try {
    $calendar = Get-Content -LiteralPath $CalendarFile -Raw | ConvertFrom-Json
    if ([int]$calendar.year -ne $ist.Year) { $calendarNote = "calendar is for $($calendar.year), not $($ist.Year): every weekday counts" }
    else { $holiday = @($calendar.holidays) -contains $istDay }
} catch {
    $calendarNote = "calendar unreadable ($($_.Exception.GetType().Name)): every weekday counts"
}
$tradingDay = $weekday -and -not $holiday
$clock = $ist.TimeOfDay
if ($tradingDay -and $clock -ge [TimeSpan]'08:45' -and $clock -lt [TimeSpan]'15:45') {
    $skip = [ordered]@{
        at = $started.ToUniversalTime().ToString('o'); event = 'skipped'; ok = $null; snapshot = ''
        reason = "started at $($ist.ToString('HH:mm')) IST on trading day $istDay, inside the 08:45-15:45 hold; the next night's run takes the snapshot"
        clock_ist = $ist.ToString('yyyy-MM-ddTHH:mm:ss') + '+05:30'; calendar = $calendarNote
    }
    Add-Content -LiteralPath $log -Value ($skip | ConvertTo-Json -Compress) -Encoding utf8
    Write-Host "Nightly snapshot skipped: $($skip.reason)"
    exit 0
}

$before = @(Get-ChildItem -LiteralPath $snapRoot -Directory -ErrorAction SilentlyContinue | ForEach-Object Name)
$exit = 1
$detail = ''
try {
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -Command "& '$RunDockerScript' -Action snapshot -NoBuild" 2>&1 | ForEach-Object { "$_" }
    $exit = $LASTEXITCODE
    $detail = (@($out) | Where-Object { $_ -match 'error|fail|throw' } | Select-Object -Last 3) -join ' | '
} catch {
    $detail = $_.Exception.Message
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
if (-not $entry.ok) { exit 1 }
