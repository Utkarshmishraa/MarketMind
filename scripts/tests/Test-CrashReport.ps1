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

# static guarantees
$src = Get-Content (Join-Path $root 'scripts\Collect-CrashReport.ps1') -Raw
Check 'no restart/shutdown calls' ($src -match '(?i)wsl(\.exe)?\s+(--shutdown|--update|--terminate)|Restart-Computer|Stop-Service|Start-Service') $false
$cmd = [IO.File]::ReadAllBytes((Join-Path $root 'Crash-Report.cmd'))
Check 'cmd is CRLF' ([Text.Encoding]::ASCII.GetString($cmd).Replace("`r`n", '').Contains("`n")) $false
Check 'menu entry' ((Get-Content (Join-Path $root 'scripts\MarketMind-Tools.ps1') -Raw) -match "'crash'.*Crash-Report\.cmd") $true

if ($failures) { Write-Host "$failures check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'All crash-report helper checks passed.' -ForegroundColor Green
