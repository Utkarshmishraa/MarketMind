#Requires -Version 5.1
<#
.SYNOPSIS
  Register the nightly data-root snapshot (T-814, owner approval 15 Oct 2026) as a Windows scheduled task for the
  current user: every day at -At (default 22:00 local = IST on this PC, after the close and the 16:00 batches) it runs
  deploy/docker/Nightly-Snapshot.ps1 (consistent snapshot + restore drill, result in local-data\snapshots\nightly.jsonl).
  A missed run (PC asleep/off) starts when the PC is next available. -Remove unregisters it. -WhatIf shows the task only.
#>
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Remove, [string]$At = '22:00')
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$name = 'MarketMind nightly snapshot'
if ($Remove) {
    if ($PSCmdlet.ShouldProcess($name, 'Unregister')) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }
    return
}
$script = Join-Path $root 'deploy\docker\Nightly-Snapshot.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$script`"" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2) -StartWhenAvailable
if ($PSCmdlet.ShouldProcess($name, "Register (daily at $At)")) {
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Host "Registered '$name' daily at $At. Results: local-data\snapshots\nightly.jsonl" -ForegroundColor Green
}
