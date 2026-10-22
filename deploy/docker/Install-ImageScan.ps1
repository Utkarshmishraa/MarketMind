#Requires -Version 5.1
<#
.SYNOPSIS
  Register the weekly Docker Scout image scan (T-1419, owner 22 Oct 2026: "weekly Docker Scout scan") as a Windows
  scheduled task for the current user: every Sunday at -At (default 10:00 local = IST on this PC) it runs
  deploy/docker/Scan-Images.ps1 (read-only; results in local-data\image-scan). A missed run starts when the PC is next
  available; the script itself skips market hours (MarketHoursHold.ps1) and a running release gate. -Remove unregisters
  it. -WhatIf shows it only.
#>
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Remove, [string]$At = '10:00', [string]$Day = 'Sunday')
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$name = 'MarketMind weekly image scan'
if ($Remove) {
    if ($PSCmdlet.ShouldProcess($name, 'Unregister')) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }
    return
}
$script = Join-Path $root 'deploy\docker\Scan-Images.ps1'
$action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`"" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $Day -At $At
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 1) -StartWhenAvailable -Hidden
if ($PSCmdlet.ShouldProcess($name, "Register (every $Day at $At)")) {
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Host "Registered '$name' every $Day at $At. Results: local-data\image-scan\scans.jsonl" -ForegroundColor Green
}
