#Requires -Version 5.1
# G9 (time-awareness audit, 24 Oct 2026): Windows scheduled-task times are IST, converted to this PC's clock
# (ConvertTo-HostTriggerTime, MarketHoursHold.ps1), and the morning check gets a one-time trigger for every upcoming
# special session in core\config\session_days.json with the same 45 min lead before its cash open (Muhurat Sun 8 Nov 2026:
# 13:35). Fails on the old installers: Mon-Fri 08:30 only, so the Sunday Muhurat check never ran, and every -At was the
# IST digits in the PC's local clock. Registers nothing: the installer's function is read from its source.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-TaskTimes.ps1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
. (Join-Path $root 'deploy\docker\MarketHoursHold.ps1')
$failures = @()
function Check([bool]$Condition, [string]$Message) { if (-not $Condition) { $script:failures += $Message } }

# IST -> this PC: the same instant (whatever the PC's zone)
$ist = [TimeZoneInfo]::FindSystemTimeZoneById('India Standard Time')
foreach ($clock in @('04:30', '08:30', '16:10', '23:30')) {
    $local = ConvertTo-HostTriggerTime -Clock $clock
    $back = [TimeZoneInfo]::ConvertTimeFromUtc($local.ToUniversalTime(), $ist).ToString('HH:mm')
    Check ($back -eq $clock) "ConvertTo-HostTriggerTime $clock is $back IST again"
}
$bad = $false; try { [void](ConvertTo-HostTriggerTime -Clock '25:00') } catch { $bad = $true }
Check $bad 'a time that is not HH:MM is refused'

# the installer's special-session triggers, from its own source (nothing registered)
$src = Get-Content -LiteralPath (Join-Path $root 'deploy\docker\Install-MorningCheck.ps1') -Raw
$ast = [Management.Automation.Language.Parser]::ParseInput($src, [ref]$null, [ref]$null)
$fn = $ast.Find({ param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Get-SpecialSessionChecks' }, $true)
Check ($null -ne $fn) 'Install-MorningCheck.ps1 defines Get-SpecialSessionChecks'
$MorningCheckLeadMinutes = [int]([regex]::Match($src, '\$MorningCheckLeadMinutes = (\d+)').Groups[1].Value)
Invoke-Expression $fn.Extent.Text
$days = Join-Path $root 'core\config\session_days.json'
$checks = @(Get-SpecialSessionChecks -SessionDays $days -From '2026-10-24')
Check (@($checks | Where-Object { $_.Day -eq '2026-11-08' -and $_.At -eq '13:35' }).Count -eq 1) "Muhurat 8 Nov 2026 check at 13:35 IST (got $(($checks | ForEach-Object { "$($_.Day) $($_.At)" }) -join ', '))"
Check (@($checks | Where-Object { $_.Day -eq '2026-02-01' }).Count -eq 0) 'a past special session gets no trigger'
Check ($src -match 'ConvertTo-HostTriggerTime -Clock \$MorningCheckAt -SameDay') 'the weekday trigger is converted from IST'

# every installer converts its IST times
foreach ($f in @('Install-NightlySnapshot.ps1', 'Install-DailyCleanup.ps1', 'Install-ImageScan.ps1', 'Install-VolumeCopies.ps1', 'Install-MorningCheck.ps1')) {
    $text = Get-Content -LiteralPath (Join-Path $root "deploy\docker\$f") -Raw
    Check ($text -match 'ConvertTo-HostTriggerTime') "$f converts its IST times to this PC's clock"
    Check ($text -notmatch 'AddHours\(9\)') "$f has no local-clock 09:00"
}
if ($failures) { $failures | ForEach-Object { Write-Output "FAIL $_" }; Write-Output "G9 task times: $($failures.Count) check(s) wrong"; exit 1 }
Write-Output 'G9 task times: all checks right'
