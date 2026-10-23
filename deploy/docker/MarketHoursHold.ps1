#Requires -Version 5.1
<#
.SYNOPSIS
  T-989 / T-1003: the ONE market-hours hold for the nightly maintenance scripts (Nightly-Snapshot.ps1 and
  Snapshot-Retention.ps1 dot-source it). Windows runs a missed 04:30 task when the laptop wakes; started inside
  08:45-15:45 IST on a trading day, disk-heavy maintenance would load the live machine during the session, so the
  caller does nothing and the next night's run catches up. Trading days are weekdays that are not a listed holiday in
  mia\config\market_calendar.json; a calendar that is missing, unreadable or for another year counts every weekday as a
  trading day (fail safe: hold more, never less). IST is UTC+05:30 all year (no daylight saving).
  T-946: -Start / -End move the window for a caller with another rule (the volume migration refuses 08:15-15:45, the
  change freeze; the hourly safety copy runs 09:00-16:00); the default stays 08:45-15:45. TradingDay says whether the
  IST day is a trading day at all.
  T-1521: the change freeze itself (08:15-15:45 today) is NOT passed as -Start/-End by its callers any more: every gate
  and deploy entry (scripts\mm.ps1, Run-Docker.ps1, Migrate-ToVolumes.ps1, Volume-Copy.ps1 after-close,
  scripts\Backup-MarketMindData.ps1) calls Get-ChangeFreezeHold, which reads FREEZE_START / FREEZE_END and CALENDAR_FILE
  from deploy\ops.conf, the same file and rules as scripts/market_hours_guard.py (scripts/mm_policy.py load_conf and
  freeze_window). An ops.conf without a valid window holds the whole trading day (fail safe).
  T-1613: a special session in session_schedule.yaml (next to the calendar file) makes its otherwise closed day a
  trading day, held over the session's own session_span (Muhurat Sun 8 Nov 2026: 14:05-15:50) instead of
  Start/End. Only that one line is read here; mia/market_schedule.py checks that it equals the session's windows.
#>

function Get-SpecialSessionSpan {
    param([Parameter(Mandatory)] [string]$ScheduleFile, [Parameter(Mandatory)] [string]$Day)
    # the [start, end] of the special_sessions row dated $Day, or $null (no file, no row, no span line)
    try { $text = Get-Content -LiteralPath $ScheduleFile -Raw -ErrorAction Stop } catch { return $null }
    $at = $text.IndexOf("`nspecial_sessions:")
    if ($at -lt 0) { return $null }
    foreach ($row in ($text.Substring($at) -split "`n  - ")) {
        if ($row -match "(?m)^\s*date:\s*`"$([regex]::Escape($Day))`"" -and
            $row -match '(?m)^\s*session_span:\s*\[\s*"(\d{2}:\d{2})"\s*,\s*"(\d{2}:\d{2})"\s*\]') {
            return @($Matches[1], $Matches[2])
        }
    }
    return $null
}

function Read-MmOpsConf {
    # deploy\ops.conf KEY=VALUE lines -> hashtable, the rules of scripts/mm_policy.py load_conf (bash `. file`): a quoted
    # value up to its closing quote, an unquoted one up to a whitespace-started '#' comment; an unreadable file -> @{}
    param([Parameter(Mandatory)] [string]$Path)
    $conf = @{}
    try { $lines = @(Get-Content -LiteralPath $Path -ErrorAction Stop) } catch { return $conf }
    foreach ($line in $lines) {
        if ("$line" -cnotmatch '^\s*([A-Z][A-Z0-9_]*)=(.*)$') { continue }
        $key = $Matches[1]; $raw = $Matches[2].Trim()
        if ($raw.Length -gt 0 -and ($raw[0] -eq '"' -or $raw[0] -eq "'")) {
            $end = $raw.IndexOf($raw[0], 1)
            $value = if ($end -gt 0) { $raw.Substring(1, $end - 1) } else { $raw.Substring(1) }
        } else { $value = ($raw -split '\s+#', 2)[0].Trim() }
        $conf[$key] = $value
    }
    return $conf
}

function Get-ChangeFreezeWindow {
    # @{Start; End; FailSafe}: 'HH:MM' IST of the change freeze from ops.conf. Missing, malformed or start >= end: the whole
    # trading day, 00:00-23:59 (scripts/mm_policy.py FREEZE_FAIL_SAFE), FailSafe = $true
    param([Parameter(Mandatory)] [hashtable]$Conf)
    $start = "$($Conf['FREEZE_START'])".Trim(); $end = "$($Conf['FREEZE_END'])".Trim()
    $hhmm = '^([01]\d|2[0-3]):[0-5]\d$'
    if ($start -match $hhmm -and $end -match $hhmm -and [string]::CompareOrdinal($start, $end) -lt 0) {
        return @{ Start = $start; End = $end; FailSafe = $false }
    }
    return @{ Start = '00:00'; End = '23:59'; FailSafe = $true }
}

function Get-ChangeFreezeHold {
    # T-1521: the change freeze (deploy\ops.conf FREEZE_START/FREEZE_END, holiday-aware on its CALENDAR_FILE) at -Now.
    # The Get-MarketHoursHold result plus Start / End, so a refusal names the window it used. -CalendarFile / -OpsConf
    # replace the repository's files (tests, the volume scripts' own -CalendarFile). Without -Now, MM_NOW (an ISO time,
    # the same test clock scripts/market_hours_guard.py reads) fixes the clock; unset = now.
    param([string]$Now = '', [string]$CalendarFile = '', [string]$OpsConf = '')
    if (-not $Now -and $env:MM_NOW) { $Now = $env:MM_NOW }
    $repo = Join-Path $PSScriptRoot '..\..'
    if (-not $OpsConf) { $OpsConf = Join-Path $repo 'deploy\ops.conf' }
    $conf = Read-MmOpsConf -Path $OpsConf
    if (-not $CalendarFile) {
        $rel = if ($conf['CALENDAR_FILE']) { $conf['CALENDAR_FILE'] } else { 'mia/config/market_calendar.json' }
        $CalendarFile = Join-Path $repo ($rel -replace '/', '\')
    }
    $window = Get-ChangeFreezeWindow -Conf $conf
    $hold = Get-MarketHoursHold -Now $Now -CalendarFile $CalendarFile -Start $window.Start -End $window.End
    if ($window.FailSafe) { $hold.Calendar += '; deploy\ops.conf has no valid FREEZE_START/FREEZE_END: the whole trading day is held' }
    $hold | Add-Member -NotePropertyName Start -NotePropertyValue $window.Start
    $hold | Add-Member -NotePropertyName End -NotePropertyValue $window.End
    return $hold
}

function Get-MarketHoursHold {
    param([string]$Now = '', [Parameter(Mandatory)] [string]$CalendarFile, [string]$Start = '08:45', [string]$End = '15:45',
          [string]$ScheduleFile = '')
    $nowUtc = if ($Now) { [DateTimeOffset]::Parse($Now, [Globalization.CultureInfo]::InvariantCulture).UtcDateTime } else { [DateTime]::UtcNow }
    $ist = $nowUtc.AddMinutes(330)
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
    $clock = $ist.TimeOfDay
    $tradingDay = $weekday -and -not $holiday
    if (-not $ScheduleFile) { $ScheduleFile = Join-Path (Split-Path -Parent $CalendarFile) 'session_schedule.yaml' }
    $span = Get-SpecialSessionSpan -ScheduleFile $ScheduleFile -Day $istDay
    if ($span) {
        $tradingDay = $true
        $Start, $End = $span[0], $span[1]
        $calendarNote = "special session $Start-$End (session_schedule.yaml)"
    }
    $held = $tradingDay -and $clock -ge [TimeSpan]$Start -and $clock -lt [TimeSpan]$End
    return [pscustomobject]@{
        Held     = [bool]$held
        TradingDay = [bool]$tradingDay
        Day      = $istDay
        Clock    = $ist.ToString('HH:mm')
        ClockIst = $ist.ToString('yyyy-MM-ddTHH:mm:ss') + '+05:30'
        Calendar = $calendarNote
    }
}
