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
  come from core\config\market_calendar.json (the NSE holiday list the batch scheduler uses): a weekday that is not a
  listed holiday. A calendar that is missing, unreadable or for another year counts every weekday as a trading day
  (fail safe, as shared.session's UNKNOWN). -Now, -SnapshotRoot, -CalendarFile and -RunDockerScript exist for the
  fixed-clock test (deploy\docker\tests\Test-NightlySnapshotHold.ps1).

  T-1066 (owner 19 Oct): after the snapshot, Mirror-Archive.ps1 copies the finished Kite-data archive days (the 16:45
  kite_archive batch job's outbox) to the external drive, verifies their checksums and records each verified day with a
  receipt (T-3028: the day stays on D: as the compressed archive), and one "mirror" line is appended to nightly.jsonl.
  T-3028: after a VERIFIED snapshot, Copy-BackupToDrive.ps1 -Kind snapshot copies it to the external drive (one
  "external_copy" line); the separate clean-up step deletes older snapshots on D: only once that copy exists. A missing drive or a failed copy never fails the snapshot (the days
  wait in the outbox for the next night). Runs only for the real snapshot root, or with -MirrorScript (tests).

  T-1649: after a VERIFIED snapshot (ok), Nightly-Compact.ps1 compacts the Operations database (one "compact" line in
  nightly.jsonl; never fails the snapshot). Runs only for the real snapshot root, or with -CompactScript (tests).

  T-2147 (root cause of ok:false on 28 Oct): the PC slept from 27 Oct 19:18 to 28 Oct 06:55 IST, so the missed 04:30 run
  started on wake at 07:01; at 07:18:30 the Docker engine restarted (Docker Desktop opened in the morning) and the
  running `docker compose run` died with "Error waiting for container: ... the client connection is closing: context
  canceled". The night rest was not the cause: the snapshot needs only the engine (29 Oct 04:30, stack resting:
  COMPLETE). A run whose output shows the engine connection dropped now waits until the engine answers again
  (-EngineWaitMinutes, polled with `docker version`; -EngineProbe is the test stub) and takes the snapshot once more,
  unless the market-hours hold has begun by then; the kept folder of the dropped try is named in the result line
  ("kept") and success is judged on the newest try's folder.
#>
param(
    [string]$Now = '',
    [string]$SnapshotRoot = '',
    [string]$CalendarFile = '',
    [string]$RunDockerScript = '',
    [string]$MirrorScript = '',
    [string]$CompactScript = '',  # T-1649: Nightly-Compact.ps1 (tests pass a stub)
    [string]$CopyScript = '',     # T-3028: Copy-BackupToDrive.ps1 (tests pass a stub)
    [string]$DrillCommand = '',   # T-3541: the external restore drill's program (tests pass a stub script)
    [string]$EngineProbe = '',    # T-2147: a script that exits 0 when the Docker engine answers (tests pass a stub)
    [ValidateRange(0, 60)] [int]$EngineWaitMinutes = 10
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$snapRoot = if ($SnapshotRoot) { $SnapshotRoot } else { Join-Path $root 'local-data\snapshots' }
if (-not $CalendarFile) { $CalendarFile = Join-Path $root 'core\config\market_calendar.json' }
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
# T-2147: the docker CLI lost its engine (Docker Desktop or the engine restarted): not a fault of the snapshot itself
$engineDropped = 'context canceled|client connection is closing|error during connect|Cannot connect to the Docker daemon'
function Invoke-SnapshotAttempt {
    # T-1073 (root cause of ok:false on 17, 18 and 19 Oct): docker compose writes progress ("Container ... Creating") to
    # stderr; captured with 2>&1 under 'Stop' the first such line became a terminating error, so this task stopped while
    # the restore drill was starting and no snapshot got DRILL_OK. The child's stderr is only recorded here; success is
    # judged from the files below, never from stderr or the exit code.
    $r = @{ exit = 1; detail = ''; out = @() }
    $eap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $r.out = @(& powershell -NoProfile -ExecutionPolicy Bypass -Command "& '$RunDockerScript' -Action snapshot -NoBuild" 2>&1 | ForEach-Object { "$_" })
        $r.exit = $LASTEXITCODE
        # T-1073 (22/23 Oct): the detail starts with the FIRST error line: the last lines of a PowerShell error are only
        # its stack, which hid the real cause.
        $r.detail = (@($r.out) | Where-Object { $_ -match 'error|fail|throw|Exception' } | Select-Object -First 3) -join ' | '
    } catch {
        $r.detail = $_.Exception.Message
    } finally {
        $ErrorActionPreference = $eap
    }
    return $r
}
function Invoke-NightlyChild {
    # T-3556 (the restore-drill fix 4fe692398, T-1073's pattern, for every after-snapshot step): a child program run with
    # 2>&1 under 'Stop' turned its first stderr line (a warning, a log line, cmd.exe's UNC-folder notice) into a
    # terminating error, so the step was cut off and logged with no exit code. The child runs under 'Continue' (restored
    # in finally); its output is recorded and its EXIT CODE judges it. Fills $Row.exit and $Row.detail (the last line).
    param([Parameter(Mandatory)] $Row, [Parameter(Mandatory)] [string]$Exe, [string[]]$Arguments = @())
    $eap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = @(& $Exe @Arguments 2>&1 | ForEach-Object { "$_" })
        $Row.exit = $LASTEXITCODE
        $Row.detail = (@($out) | Select-Object -Last 1) -join ''
    } catch {
        $Row.detail = $_.Exception.Message
    } finally {
        $ErrorActionPreference = $eap
    }
}
function Test-EngineAnswers {
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        if ($EngineProbe) { & powershell -NoProfile -ExecutionPolicy Bypass -File $EngineProbe *> $null }
        else { & docker version --format '{{.Server.Version}}' *> $null }
        return $LASTEXITCODE -eq 0
    } finally { $ErrorActionPreference = $eap }
}
$attempt = Invoke-SnapshotAttempt
$attempts = 1; $retryNote = ''
if ($attempt.exit -ne 0 -and ((@($attempt.out) -join "`n") -match $engineDropped)) {
    $firstDetail = $attempt.detail
    $deadline = (Get-Date).AddMinutes($EngineWaitMinutes)
    $up = Test-EngineAnswers
    while (-not $up -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 15; $up = Test-EngineAnswers }   # poll the engine
    $holdNow = Get-MarketHoursHold -Now $Now -CalendarFile $CalendarFile
    if (-not $up) {
        $retryNote = "the Docker engine connection dropped and the engine did not answer within $EngineWaitMinutes min: no second try"
    } elseif ($holdNow.Held) {
        $retryNote = "the Docker engine connection dropped; no second try: the market-hours hold began ($($holdNow.Clock) IST)"
    } else {
        $attempt = Invoke-SnapshotAttempt
        $attempts = 2
        $retryNote = "the Docker engine connection dropped in the first try ($firstDetail); the engine answered again and the snapshot was taken once more"
    }
}
@($attempt.out) | Out-File -LiteralPath (Join-Path $snapRoot 'nightly-last.log') -Encoding utf8   # overwritten, never grows
$exit = $attempt.exit
$detail = (@($retryNote, $attempt.detail) | Where-Object { $_ }) -join ' | '
# Success is judged from the files only: the newest new snapshot has COMPLETE (snapshot finished) and DRILL_OK
# (Run-Docker.ps1 writes it only after the restore drill passed), and no restore-drill-<stamp> copy is left. The child's
# exit code is recorded but not trusted: Windows PowerShell 5.1 turns docker compose's stderr progress lines into error
# records and exits 1 although everything succeeded (15 Oct 22:00 run). T-2147: a dropped first try leaves its own
# folder (kept for inspection), so only the newest one is judged and the others are named in "kept".
$new = @(Get-ChildItem -LiteralPath $snapRoot -Directory | Where-Object { $before -notcontains $_.Name -and $_.Name -notlike 'restore-drill-*' } | Sort-Object Name | ForEach-Object Name)
$drillLeft = @(Get-ChildItem -LiteralPath $snapRoot -Directory -Filter 'restore-drill-*' | Where-Object { $before -notcontains $_.Name })
$newest = if ($new.Count) { $new[-1] } else { '' }
$complete = $new.Count -ge 1 -and $new.Count -le $attempts -and (Test-Path -LiteralPath (Join-Path $snapRoot "$newest\COMPLETE")) -and (Test-Path -LiteralPath (Join-Path $snapRoot "$newest\DRILL_OK"))
$files = $null; $databases = $null
if ($complete) {
    $manifest = Get-Content -LiteralPath (Join-Path $snapRoot "$newest\manifest.json") -Raw | ConvertFrom-Json
    $files = @($manifest.files).Count; $databases = $manifest.databases
}
$entry = [ordered]@{
    at = $started.ToUniversalTime().ToString('o'); seconds = [int]((Get-Date) - $started).TotalSeconds
    ok = $complete -and ($drillLeft.Count -eq 0); snapshot = $(if ($complete) { $newest } else { $new -join ',' }); exit = $exit
    attempts = $attempts; kept = @($new | Where-Object { $complete -and $_ -ne $newest })
    files = $files; databases = $databases; detail = $detail
}
Add-Content -LiteralPath $log -Value ($entry | ConvertTo-Json -Compress) -Encoding utf8

# ── T-1649: compact the Operations database, only right after a verified snapshot (never fails the snapshot) ──
if (-not $CompactScript -and -not $SnapshotRoot) { $CompactScript = Join-Path $PSScriptRoot 'Nightly-Compact.ps1' }
if ($CompactScript -and $entry.ok) {
    $compact = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('o'); event = 'compact'; exit = $null; detail = '' }
    Invoke-NightlyChild -Row $compact -Exe 'powershell' -Arguments @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $CompactScript)
    Add-Content -LiteralPath $log -Value ($compact | ConvertTo-Json -Compress) -Encoding utf8
}

# ── T-3028: copy the verified snapshot to the external drive (Copy-BackupToDrive.ps1 -Kind snapshot; never fails the
# snapshot). The separate clean-up step deletes older snapshots on D: only once this copy exists (owner 6 Nov 2026). ──
if (-not $CopyScript -and -not $SnapshotRoot) { $CopyScript = Join-Path $PSScriptRoot 'Copy-BackupToDrive.ps1' }
if ($CopyScript -and $entry.ok) {
    . (Join-Path $PSScriptRoot 'DataVolumes.ps1')
    $external = [string](Get-MmVolumeSettings).AfterClose.external_copy
    $copy = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('o'); event = 'external_copy'; exit = $null; target = $external; detail = '' }
    $localData = Split-Path -Parent $snapRoot
    Invoke-NightlyChild -Row $copy -Exe 'powershell' -Arguments @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $CopyScript,
        '-Target', $external, '-Kind', 'snapshot', '-LocalData', $localData)
    Add-Content -LiteralPath $log -Value ($copy | ConvertTo-Json -Compress) -Encoding utf8
}

# ── T-3541: the restore drill of the newest copy ON the external drive (data_backup.snapshot external-drill: off-market
# only by shared.session, every EXTERNAL_DRILL_EVERY_DAYS after a passed one, its own receipt on that drive; never
# touches live data; never fails the snapshot). Runs after the copy step, for the real snapshot root or a test stub. ──
if (-not $DrillCommand -and -not $SnapshotRoot) {
    $DrillCommand = Join-Path $root '.venv-win\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $DrillCommand)) { $DrillCommand = 'python' }
}
if ($DrillCommand -and $CopyScript) {
    . (Join-Path $PSScriptRoot 'DataVolumes.ps1')
    $external = [string](Get-MmVolumeSettings).AfterClose.external_copy
    $every = 7
    $opsConf = Join-Path $root 'deploy\ops.conf'
    if (Test-Path -LiteralPath $opsConf) {
        $row = Select-String -LiteralPath $opsConf -Pattern '^EXTERNAL_DRILL_EVERY_DAYS=(\d+)\s*$' | Select-Object -First 1
        if ($row) { $every = [int]$row.Matches[0].Groups[1].Value }
    }
    $drillRow = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('o'); event = 'external_drill'; exit = $null; target = $external; detail = '' }
    $savedPath = $env:PYTHONPATH
    # 14 Nov 2026 (gate 384818ec): under 'Stop' the drill's first stderr line (a Python warning or log line; cmd.exe's
    # UNC-folder notice when started from a \\wsl.localhost folder) cut the drill off; Invoke-NightlyChild judges it by
    # its exit code (T-3556: the same for every step here)
    try {
        $env:PYTHONPATH = Join-Path $root 'core'
        Invoke-NightlyChild -Row $drillRow -Exe $DrillCommand -Arguments @('-m', 'data_backup.snapshot', 'external-drill', '--target', $external, '--every-days', "$every")
    } finally {
        $env:PYTHONPATH = $savedPath
    }
    Add-Content -LiteralPath $log -Value ($drillRow | ConvertTo-Json -Compress) -Encoding utf8
}

# ── T-1066: copy the market-data archive to the external drive (never fails the snapshot) ──
if (-not $MirrorScript -and -not $SnapshotRoot) { $MirrorScript = Join-Path $PSScriptRoot 'Mirror-Archive.ps1' }
if ($MirrorScript) {
    $mirror = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('o'); event = 'mirror'; exit = $null; detail = '' }
    Invoke-NightlyChild -Row $mirror -Exe 'powershell' -Arguments @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $MirrorScript)
    Add-Content -LiteralPath $log -Value ($mirror | ConvertTo-Json -Compress) -Encoding utf8
}
if (-not $entry.ok) { exit 1 }
