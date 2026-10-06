#Requires -Version 5.1
<#
.SYNOPSIS
  Registers the Windows scheduled task "MarketMind Evening Study" for the signed-in user: weekdays at 19:45 IST (after the nightly session bundle of T-251; configurable) it
  runs Study-MarketMindSession.ps1 -Yes -Publish (export today's session, import it into a study folder in WSL,
  build the aggregate report, commit ONLY evidence/sessions/<date>-<host>/ and push it to develop through the
  release gate). Idempotent; run by Update MarketMind. Remove with -Remove.
  Runs only while this Windows user is signed in (no stored password): register it from the account that runs the stack.
  T-382: the session export goes to C:\ProgramData\MarketMind\Sessions\ and a copy of the report to
  C:\ProgramData\MarketMind\Reports\sessions\<date>-<host>\, readable by every Windows account on the PC.
#>
[CmdletBinding()]
param([switch]$Remove, [string]$At = '19:45', [string]$RerunAt = '08:00')
$ErrorActionPreference = 'Stop'
$name = 'MarketMind Evening Study'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if ($Remove) { Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue; Write-Host "[OK] removed $name"; exit 0 }
# Only the live machine(s) listed in deploy/live-machines.txt publish a study; anywhere else the task is removed.
$live = @(Get-Content (Join-Path $root 'deploy\live-machines.txt') -ErrorAction SilentlyContinue |
          Where-Object { $_ -and -not $_.StartsWith('#') } | ForEach-Object { $_.Trim().ToUpper() })
if ($live -notcontains $env:COMPUTERNAME.ToUpper()) {
  Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
  Write-Host "[--] $name not installed: $env:COMPUTERNAME is not listed in deploy\live-machines.txt" -ForegroundColor Gray
  exit 0
}
# The trigger is in local time: convert the IST times to this machine's clock.
$ist = [TimeZoneInfo]::FindSystemTimeZoneById('India Standard Time')
$istAt = [DateTime]::ParseExact($At, 'HH:mm', $null)
$local = [TimeZoneInfo]::ConvertTime([DateTime]::SpecifyKind($istAt, 'Unspecified'), $ist, [TimeZoneInfo]::Local)
$script = Join-Path $root 'scripts\Study-MarketMindSession.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $root `
  -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File `"$script`" -Yes -Publish"
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $local
# Next-morning rerun (Tue-Sat): Study-MarketMindSession.ps1 treats a run before noon IST as the rerun of the previous
# trading day and only republishes when that day's report still says its outcome labels are missing.
$rerunIst = [DateTime]::ParseExact($RerunAt, 'HH:mm', $null)
$rerunLocal = [TimeZoneInfo]::ConvertTime([DateTime]::SpecifyKind($rerunIst, 'Unspecified'), $ist, [TimeZoneInfo]::Local)
$trigger2 = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Tuesday, Wednesday, Thursday, Friday, Saturday -At $rerunLocal
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger @($trigger, $trigger2) -Settings $settings -Principal $principal `
  -Description 'Export today''s MarketMind session, build the aggregate study report and publish only that report (T-230).' -Force | Out-Null
Write-Host "[OK] ${name}: weekdays $At IST ($($local.ToString('HH:mm')) local) + rerun $RerunAt IST next morning, runs Study-MarketMindSession.ps1 -Publish" -ForegroundColor Green
