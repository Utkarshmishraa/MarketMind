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
#>

function Get-MarketHoursHold {
    param([string]$Now = '', [Parameter(Mandatory)] [string]$CalendarFile, [string]$Start = '08:45', [string]$End = '15:45')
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
