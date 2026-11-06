<#
.SYNOPSIS
  T-3026 (owner 6 Nov 2026): the weekly compact of the Docker and WSL disk files (day and time: deploy\ops.conf COMPACT_DAY, COMPACT_AT). Run once from
  a PowerShell opened AS ADMINISTRATOR (the task needs the highest privileges for diskpart). -Remove unregisters it.
      powershell -NoProfile -ExecutionPolicy Bypass -File D:\MarketMind\deploy\docker\Install-CompactDisks.ps1
  Compact-Disks.ps1 refuses by itself when any container runs, in the change freeze, or while tests run in WSL, so a
  week with the stack up then (a special session, a deploy) simply skips. Its output goes to
  local-data\compact-disks.log.
#>
[CmdletBinding()]
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')   # Read-MmOpsConf
$conf = Read-MmOpsConf -Path (Join-Path $PSScriptRoot '..\ops.conf')
$Day, $At = "$($conf['COMPACT_DAY'])".Trim(), "$($conf['COMPACT_AT'])".Trim()
$name = 'MarketMind Compact Disks'
if ($Remove) { Unregister-ScheduledTask -TaskName $name -Confirm:$false; Write-Host "Removed: $name"; exit 0 }
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$script = Join-Path $PSScriptRoot 'Compact-Disks.ps1'
$log = Join-Path $repo 'local-data\compact-disks.log'
$arg = "-NoProfile -ExecutionPolicy Bypass -Command `"& '$script' *>> '$log'`""
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arg
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $Day -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 3)
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Highest
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Write-Host "Installed: $name, $Day at $At. Log: $log"
