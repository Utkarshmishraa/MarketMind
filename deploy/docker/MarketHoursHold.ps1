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
  T-1613: a special session in session_schedule.yaml (next to the calendar file) makes its otherwise closed day a
  trading day, held over the session's own session_span (Muhurat Sun 8 Nov 2026: 14:05-15:50) instead of
  Start/End. Only that one line is read here; mia/market_schedule.py checks that it equals the session's windows.
#>

function Get-SpecialSessionSpan {
    param([Parameter(Mandatory)] [string]$ScheduleFile, [Parameter(Mandatory)] [string]$Day)
    # the [start, end] of the special_sessions row dated $Day, or $null (no file, no row, no span line)
    try { $text = Get-Content -LiteralPath $ScheduleFile -Raw } catch { return $null }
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
