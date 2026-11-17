# T-946: the volume migration refuses inside the change freeze (08:15-15:45 IST on a trading day) and the two volume
# copies keep to their windows: the hourly safety copy does nothing outside 09:00-16:00 IST on trading days, the
# after-close copy refuses before 15:45 IST on a trading day. Fixed clock (-Now); every case here stops BEFORE the first
# docker call, so it never touches Docker, the volumes or local-data (a temp folder is the backup root).
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-VolumeMigrationHold.ps1
$env:MM_TEST_CLOCK = '1'   # T-3802 review S1: -Now (and --now) is a test clock, honoured only under MM_TEST_CLOCK=1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$migrate = Join-Path $root 'deploy\docker\Migrate-ToVolumes.ps1'
$copy = Join-Path $root 'deploy\docker\Volume-Copy.ps1'
$calendar = Join-Path $root 'core\config\market_calendar.json'
$base = Join-Path ([System.IO.Path]::GetTempPath()) ("mm-t946-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $base -Force | Out-Null
$failures = @()
function Check([bool]$Condition, [string]$Message) { if (-not $Condition) { $script:failures += $Message } }
function Run([string]$Script, [string[]]$ArgList) {
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $Script @ArgList 2>&1 | ForEach-Object { "$_" }
    return [pscustomobject]@{ Code = $LASTEXITCODE; Out = (@($out) -join "`n") }
}

# Thursday 22 Oct 2026 (a trading day), times in IST
$inFreeze = '2026-10-22T10:00:00+05:30'
$freezeStart = '2026-10-22T08:15:00+05:30'
$r = Run $migrate @('-Now', $inFreeze, '-CalendarFile', $calendar)
Check ($r.Code -eq 3 -and $r.Out -match 'refused at 10:00 IST') "migration in the session must exit 3 (got $($r.Code)): $($r.Out)"
$r = Run $migrate @('-Now', $freezeStart, '-CalendarFile', $calendar)
Check ($r.Code -eq 3) "migration at 08:15 IST (freeze start) must be refused (got $($r.Code))"

$r = Run $copy @('-Mode', 'safety', '-Now', '2026-10-22T08:30:00+05:30', '-CalendarFile', $calendar, '-BackupRoot', $base)
Check ($r.Code -eq 0 -and -not (Test-Path -LiteralPath (Join-Path $base 'copies.jsonl'))) "safety copy before 09:00 must do nothing (got $($r.Code))"
$r = Run $copy @('-Mode', 'safety', '-Now', '2026-10-22T16:05:00+05:30', '-CalendarFile', $calendar, '-BackupRoot', $base)
Check ($r.Code -eq 0 -and -not (Test-Path -LiteralPath (Join-Path $base 'copies.jsonl'))) "safety copy after 16:00 must do nothing (got $($r.Code))"
$r = Run $copy @('-Mode', 'safety', '-Now', '2026-10-24T11:00:00+05:30', '-CalendarFile', $calendar, '-BackupRoot', $base)
Check ($r.Code -eq 0 -and -not (Test-Path -LiteralPath (Join-Path $base 'copies.jsonl'))) "safety copy on a Saturday must do nothing (got $($r.Code))"

$r = Run $copy @('-Mode', 'after-close', '-Now', '2026-10-22T15:30:00+05:30', '-CalendarFile', $calendar, '-BackupRoot', $base)
Check ($r.Code -eq 3 -and $r.Out -match 'after 15:45') "after-close copy at 15:30 IST must be refused (got $($r.Code)): $($r.Out)"
Check (-not (Test-Path -LiteralPath (Join-Path $base 'copies.jsonl'))) 'a refused after-close copy writes nothing'
# G9: no second identical copy on a day without a session (Saturday 24 Oct, holiday Tuesday 10 Nov 2026)
foreach ($closed in @('2026-10-24T16:10:00+05:30', '2026-11-10T16:10:00+05:30')) {
    $r = Run $copy @('-Mode', 'after-close', '-Now', $closed, '-CalendarFile', $calendar, '-BackupRoot', $base)
    Check ($r.Code -eq 0 -and $r.Out -match 'not a session day' -and -not (Test-Path -LiteralPath (Join-Path $base 'copies.jsonl'))) "after-close copy on $closed must be skipped (got $($r.Code)): $($r.Out)"
}

. (Join-Path $root 'deploy\docker\MarketHoursHold.ps1')
$h = Get-MarketHoursHold -Now '2026-10-22T09:00:00+05:30' -CalendarFile $calendar -Start '09:00' -End '16:00'
Check ($h.Held -and $h.TradingDay) '09:00 IST on a trading day is inside the safety window'
$h = Get-MarketHoursHold -Now '2026-10-22T08:50:00+05:30' -CalendarFile $calendar
Check ($h.Held -and $h.Start -eq '08:45' -and $h.End -eq '15:45') 'the default window (08:45-15:45 on a regular day) is unchanged for the old callers'
# G9: the same default on Muhurat Sun 8 Nov 2026 is 13:50 (14:20 open - 30 min) to 15:50 (the session's end), not 08:45
$h = Get-MarketHoursHold -Now '2026-11-08T13:49:00+05:30' -CalendarFile $calendar
Check (-not $h.Held -and $h.Start -eq '13:50' -and $h.End -eq '15:50') "Muhurat maintenance hold must be 13:50-15:50 (got $($h.Start)-$($h.End) held $($h.Held))"
Check ((Get-MarketHoursHold -Now '2026-11-08T15:49:00+05:30' -CalendarFile $calendar).Held) 'Muhurat 15:49 is inside the hold'

Remove-Item -LiteralPath $base -Recurse -Force   # the test's own temp folder only
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'Test-VolumeMigrationHold: all checks passed' -ForegroundColor Green
