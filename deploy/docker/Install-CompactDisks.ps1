<#
.SYNOPSIS
  T-3026 (owner 6 Nov 2026): the compact (daily since 10 Dec 2026) of the Docker and WSL disk files (day and time: data-volumes.json compact). Run once from
  a PowerShell opened AS ADMINISTRATOR (the task needs the highest privileges for diskpart). -Remove unregisters it.
      powershell -NoProfile -ExecutionPolicy Bypass -File D:\MarketMind\deploy\docker\Install-CompactDisks.ps1
  Compact-Disks.ps1 refuses by itself while a deploy, the nightly snapshot or the daily cleanup runs, when any container runs, in the change freeze, or while tests run in WSL, so a
  week with the stack up then (a special session, a deploy) simply skips. Its output goes to
  local-data\compact-disks.log.
#>
[CmdletBinding()]
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$spec = (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'data-volumes.json') -Raw | ConvertFrom-Json).compact
$name = 'MarketMind Compact Disks'
$Day, $At = [string]$spec.day, [string]$spec.time_ist
if ($Remove) { Unregister-ScheduledTask -TaskName $name -Confirm:$false; Write-Host "Removed: $name"; exit 0 }
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$script = Join-Path $PSScriptRoot 'Compact-Disks.ps1'
$log = Join-Path $repo 'local-data\compact-disks.log'
# owner 16 Nov 2026 ("a powershell terminal keeps popping up"): this task tries again every hour, so it runs with no window
# (conhost --headless, as every other MarketMind task: tests/ops/test_t1031_hidden_tasks.py)
$arg = "--headless powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -Command `"& '$script' -IfDue *>> '$log'`""
$action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument $arg
# owner 6 Nov 2026: missed or refused (PC off, stack up, tests running) means tried again when the PC is back: at start, at
# logon and every retry_minutes, and -IfDue makes each of those do nothing once a compact has succeeded within every_days
$repeat = New-ScheduledTaskTrigger -Once -At $At -RepetitionInterval (New-TimeSpan -Minutes ([int]$spec.retry_minutes))
$trigger = @($(if ($Day -eq 'Daily') { New-ScheduledTaskTrigger -Daily -At $At } else { New-ScheduledTaskTrigger -Weekly -DaysOfWeek $Day -At $At }), (New-ScheduledTaskTrigger -AtStartup), (New-ScheduledTaskTrigger -AtLogOn), $repeat)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -Hidden -ExecutionTimeLimit (New-TimeSpan -Hours 3)
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Highest
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Write-Host "Installed: $name, $Day at $At. Log: $log"
