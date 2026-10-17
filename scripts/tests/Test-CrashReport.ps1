#Requires -Version 5.1
# T-350: unit checks for the pure helpers of scripts/Collect-CrashReport.ps1 (collects nothing, changes nothing).
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\tests\Test-CrashReport.ps1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
foreach ($f in 'Collect-CrashReport', 'MarketMind-Tools') {
  $errors = $null
  [void][System.Management.Automation.Language.Parser]::ParseFile((Join-Path $root "scripts\$f.ps1"), [ref]$null, [ref]$errors)
  if ($errors.Count) { Write-Host "[FAIL] parses: $f.ps1 $($errors[0].Message)" -ForegroundColor Red; exit 1 }
}
. (Join-Path $PSScriptRoot '..\Collect-CrashReport.ps1') -LoadOnly
$failures = 0
function Check([string]$Name, $Actual, $Expected) {
  if ("$Actual" -ceq "$Expected") { Write-Host "[PASS] $Name" }
  else { Write-Host "[FAIL] $Name - expected '$Expected', got '$Actual'" -ForegroundColor Red; $script:failures++ }
}
function Ev($id, $prov, $time, $msg = '') { [pscustomobject]@{ Id = $id; Provider = $prov; Time = [datetime]$time; Message = $msg } }

# secrets
Check 'redacts token=' (Protect-Secrets 'x TELEGRAM_TOKEN=abc123 y') 'x TELEGRAM_TOKEN=[REDACTED] y'
Check 'redacts bearer' (Protect-Secrets 'Authorization: Bearer abcdef') 'Authorization: [REDACTED] abcdef'.Replace('[REDACTED] abcdef', '[REDACTED]')
Check 'redacts long blob' (Protect-Secrets 'key a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6 end') 'key [REDACTED-LONG] end'
Check 'keeps normal text' (Protect-Secrets 'Windows rebooted at 10:15') 'Windows rebooted at 10:15'

# no crash
$v = @(Get-CrashVerdict @() '' @{})
Check 'no evidence verdict' $v.Count 1
Check 'no evidence text' ($v[0].Finding -like 'No crash evidence found*') $true

# kernel power + TDR
$events = @(
  (Ev 41 'Microsoft-Windows-Kernel-Power' '2026-10-06 11:02:10'),
  (Ev 4101 'Display' '2026-10-06 10:58:00'),
  (Ev 1000 'Application Error' '2026-10-06 10:00:00' 'Faulting application name: ollama.exe'),
  (Ev 1000 'Application Error' '2026-10-06 09:00:00' 'Faulting application name: notepad.exe'),
  (Ev 7036 'Service Control Manager' '2026-10-06 09:30:00'))
$sel = @(Select-CrashEvents $events)
Check 'selects only relevant events' $sel.Count 3
Check 'newest first' $sel[0].Id 41
$v = @(Get-CrashVerdict $events '' @{})
Check 'reboot verdict' ($v[0].Finding -like 'Windows rebooted unexpectedly at 11:02 (event 41/6008)*') $true
Check 'TDR verdict' (@($v | Where-Object { $_.Finding -like 'GPU driver reset (TDR) at 10:58*' }).Count) 1
Check 'app crash verdict' (@($v | Where-Object { $_.Finding -like 'A program crashed at 10:00*' }).Count) 1
Check 'every finding has a next step' (@($v | Where-Object { -not $_.Next }).Count) 0
Check 'kernel-power provider needed for 41' (@(Select-CrashEvents @((Ev 41 'Other' '2026-10-06 10:00:00'))).Count) 0
Check 'bugcheck' (@(Get-CrashVerdict @((Ev 1001 'Microsoft-Windows-WER-SystemErrorReporting' '2026-10-06 12:00:00')) '' @{})[0].Finding) 'Windows blue-screened (BugCheck) at 12:00.'
Check 'sleep verdict' (@(Get-CrashVerdict @((Ev 42 'Microsoft-Windows-Kernel-Power' '2026-10-06 12:30:00')) '' @{})[0].Finding) 'Machine slept/hibernated at 12:30.'
Check 'update restart' (@(Get-CrashVerdict @((Ev 19 'Microsoft-Windows-WindowsUpdateClient' '2026-10-06 03:00:00')) '' @{})[0].Finding -like 'Windows restarted or installed updates at 03:00*') $true

# WSL output
$wsl = @'
## uptime
 10:05:00 up 12 min,  0 users,  load average: 1.00, 1.00, 1.00
uptime_seconds 720

## oom
[ 100.1] Out of memory: Killed process 4321 (ollama) total-vm:1
[ 100.2] oom_reaper: reaped process 4321 (ollama)

## units
UNIT mia-athena.service NRestarts=0 ExecMainStatus=0 ActiveState=active ActiveEnterTimestamp=Tue
UNIT mia-orchestrator.service NRestarts=3 ExecMainStatus=1 ActiveState=active ActiveEnterTimestamp=Tue
UNIT aiad-api.service NRestarts=0 ExecMainStatus=0 ActiveState=failed ActiveEnterTimestamp=Tue

## journal_errors
something
'@
Check 'section parse' (Get-WslSection $wsl 'uptime').Split("`n").Count 2
Check 'missing section is empty' (Get-WslSection $wsl 'nope') ''
$u = @(ConvertFrom-WslUnits (Get-WslSection $wsl 'units'))
Check 'unit rows' $u.Count 3
Check 'unit restarts' $u[1].NRestarts 3
Check 'unit failed flag' $u[2].Failed $true
Check 'oom lines' @(Get-WslOomLines (Get-WslSection $wsl 'oom')).Count 2
$v = @(Get-CrashVerdict @() $wsl @{ WslUptimeSeconds = 720; WindowsUptimeSeconds = 90000 })
Check 'OOM verdict' (@($v | Where-Object { $_.Finding -like 'WSL was killed by memory pressure (OOM)*' }).Count) 1
Check 'restarts verdict' (@($v | Where-Object { $_.Finding -like 'MIA services restarted 3 times: mia-orchestrator.service x3*' }).Count) 1
Check 'WSL restarted verdict' (@($v | Where-Object { $_.Finding -like 'WSL itself restarted recently (up only 12 min*' }).Count) 1
Check 'no "no evidence" when something found' (@($v | Where-Object { $_.Finding -like 'No crash evidence*' }).Count) 0
Check 'garbage wsl output is harmless' (@(Get-CrashVerdict @() 'garbage' @{}).Count) 1

# T-382: market-hours classification from fake journal text (does the stack restart during the session?). T-906: the
# window is the F&O session crash_report_wsl.sh read from the schedule (09:15-15:40 in the closing-auction era).
$wsl2 = @'
## uptime
 19:05:00 up 3:40,  0 users,  load average: 1.00, 1.00, 1.00
uptime_seconds 13200

## wsl_boot
boot_epoch 1759750500
boot_local 2026-10-06 15:25:00
report_date 2026-10-06

## restarts_market_hours
window 2026-10-06 09:15:00 .. 2026-10-06 15:40:00
RESTART mia-orchestrator.service 2026-10-06T11:02:14+0530 Stopped MIA Orchestrator.
RESTART mia-orchestrator.service 2026-10-06T11:02:15+0530 Started MIA Orchestrator.
RESTART mia-athena.service 2026-10-06T13:40:01+0530 Scheduled restart job for mia-athena.service, restart counter is at 1.
RESTART mia-athena.service 2026-10-06T13:40:02+0530 Started MIA Athena API.

## units
UNIT mia-athena.service NRestarts=1 ExecMainStatus=0 ActiveState=active ActiveEnterTimestamp=Tue 2026-10-06 13:40:02 IST
'@
$rs = @(ConvertFrom-WslRestarts (Get-WslSection $wsl2 'restarts_market_hours'))
Check 'restart lines parsed' $rs.Count 4
Check 'restart unit' $rs[0].Unit 'mia-orchestrator.service'
Check 'restart time parsed' $rs[0].Time.ToString('HH:mm:ss') '11:02:14'
$info2 = @{ WindowsBootTime = [datetime]'2026-10-06 08:50:00' }
$rep = @(Get-MarketHoursReport @() $wsl2 $info2 '2026-10-06')
Check 'restart block says YES with the count' (@($rep | Where-Object { $_ -like '- Service restarts during market hours: YES, 4 event(s)' }).Count) 1
Check 'per-unit line with times' (@($rep | Where-Object { $_ -like '*mia-orchestrator.service: 2 x (Stopped/Started) at 11:02:14, 11:02:15' }).Count) 1
Check 'WSL boot inside market hours is called out' (@($rep | Where-Object { $_ -like '- WSL restarts: YES, the WSL VM booted at 2026-10-06 15:25 (inside market hours*' }).Count) 1
Check 'no Windows crash in market hours stated explicitly' (@($rep | Where-Object { $_ -like '- No Windows crash in market hours (2026-10-06 09:15-15:40)*' }).Count) 1
Check 'window header from the WSL schedule line' (@($rep | Where-Object { $_ -like 'MARKET HOURS 2026-10-06 09:15-15:40 (F&O session*' }).Count) 1
# evening update restart (18:26, event 19) must NOT count as a market-hours crash; a 11:02 reboot must
$evening = @((Ev 19 'Microsoft-Windows-WindowsUpdateClient' '2026-10-06 18:26:00'))
Check 'evening update is outside market hours' (@(Get-MarketHoursEvents $evening '2026-10-06' $wsl2).Count) 0
$inside = @((Ev 41 'Microsoft-Windows-Kernel-Power' '2026-10-06 11:02:10'))
Check 'reboot at 11:02 is inside market hours' (@(Get-MarketHoursEvents $inside '2026-10-06' $wsl2).Count) 1
# T-906: F&O trades to 15:40, so a 15:35 reboot is a market-hours crash (the old 15:30 literal called it after hours)
$late = @((Ev 41 'Microsoft-Windows-Kernel-Power' '2026-10-06 15:35:00'))
Check 'reboot at 15:35 is inside the F&O session' (@(Get-MarketHoursEvents $late '2026-10-06' $wsl2).Count) 1
Check 'no window from WSL: the whole day is checked, labelled UNKNOWN' (@(Get-MarketHoursEvents $evening '2026-10-06').Count) 1
$src0 = Get-Content (Join-Path $root 'scripts\Collect-CrashReport.ps1') -Raw
Check 'no session-time literal in the PowerShell side' ($src0 -match '15:30|15:40|AddHours\(15\)') $false
Check 'market-hours Windows event reported' (@(Get-MarketHoursReport $inside $wsl2 $info2 '2026-10-06' | Where-Object { $_ -like '- Windows event in market hours: 11:02 id=41*' }).Count) 1
# no restarts, WSL booted with Windows, no events -> three explicit "none" lines
$quiet = "## wsl_boot`nboot_local 2026-10-06 08:52:00`n`n## restarts_market_hours`nwindow 2026-10-06 09:15:00 .. 2026-10-06 15:40:00`n"
$rq = @(Get-MarketHoursReport @() $quiet $info2 '2026-10-06')
Check 'quiet day: service restarts none' (@($rq | Where-Object { $_ -like '- Service restarts during market hours: none*' }).Count) 1
Check 'quiet day: WSL restarts none' (@($rq | Where-Object { $_ -like '- WSL restarts: none since Windows started*' }).Count) 1
Check 'quiet day: no Windows crash' (@($rq | Where-Object { $_ -like '- No Windows crash in market hours*' }).Count) 1
Check 'WSL silent -> UNKNOWN, never a false none' (@(Get-MarketHoursReport @() '' @{} '2026-10-06' | Where-Object { $_ -like '*UNKNOWN*' }).Count) 4

# static guarantees
$src = Get-Content (Join-Path $root 'scripts\Collect-CrashReport.ps1') -Raw
Check 'admin-only powercfg /requests is guarded' ($src -match "'/requests' -and -not \`$isAdmin") $true
Check 'report goes to the shared folder' ($src -match "Get-MmSharedDir 'CrashReports'") $true
$sh = Get-Content (Join-Path $root 'scripts\crash_report_wsl.sh') -Raw
Check 'WSL collector has the market-hours sections' (($sh -match 'sec restarts_market_hours') -and ($sh -match 'sec wsl_boot') -and ($sh -match 'REPORT_DATE')) $true
Check 'no restart/shutdown calls' ($src -match '(?i)wsl(\.exe)?\s+(--shutdown|--update|--terminate)|Restart-Computer|Stop-Service|Start-Service') $false
$cmd = [IO.File]::ReadAllBytes((Join-Path $root 'Crash-Report.cmd'))
Check 'cmd is CRLF' ([Text.Encoding]::ASCII.GetString($cmd).Replace("`r`n", '').Contains("`n")) $false
Check 'menu entry' ((Get-Content (Join-Path $root 'scripts\MarketMind-Tools.ps1') -Raw) -match "'crash'.*Crash-Report\.cmd") $true

if ($failures) { Write-Host "$failures check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'All crash-report helper checks passed.' -ForegroundColor Green
