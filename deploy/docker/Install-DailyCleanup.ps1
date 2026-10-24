#Requires -Version 5.1
<#
.SYNOPSIS
  Register the daily cleanup (T-1135, owner approval 20 Oct 2026: "schedule the daily cleanup at 16:30 every day") as a
  Windows scheduled task for the current user: every day at -At IST (default 16:30; G9: converted to this PC's clock, after the 15:40
  F&O close) it runs deploy/docker/Daily-Cleanup.ps1 (result in local-data\cleanup\cleanup.jsonl). A missed run starts
  when the PC is next available; the script itself skips market hours. -Remove unregisters it. -WhatIf shows it only.
#>
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Remove, [string]$At = '16:30', [string]$AtNight = '23:30')
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$name = 'MarketMind daily cleanup'
if ($Remove) {
    if ($PSCmdlet.ShouldProcess($name, 'Unregister')) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }
    return
}
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')   # G9: ConvertTo-HostTriggerTime (task times are IST)
$script = Join-Path $root 'deploy\docker\Daily-Cleanup.ps1'
$action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`"" -WorkingDirectory $root
# owner 22 Oct: a second run at night removes what the evening builds and gates left behind
$trigger = @((New-ScheduledTaskTrigger -Daily -At (ConvertTo-HostTriggerTime -Clock $At)),
             (New-ScheduledTaskTrigger -Daily -At (ConvertTo-HostTriggerTime -Clock $AtNight)))
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 1) -StartWhenAvailable -Hidden
if ($PSCmdlet.ShouldProcess($name, "Register (daily at $At and $AtNight)")) {
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Host "Registered '$name' daily at $At and $AtNight. Results: local-data\cleanup\cleanup.jsonl" -ForegroundColor Green
}
