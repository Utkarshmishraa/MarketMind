#Requires -Version 5.1
<#
.SYNOPSIS
  Register the nightly data-root snapshot (T-814, owner approval 15 Oct 2026) as a Windows scheduled task for the
  current user: every day at -At IST (default 04:30; G9: converted to this PC's clock by ConvertTo-HostTriggerTime; T-978, owner 17 Oct 2026: after the night
  backtest jobs; T-2063: they now end with the after-close chain, so 04:30 still holds the fresh results, and the
  snapshot needs only the Docker engine, so it also runs while the stack rests) it runs
  deploy/docker/Nightly-Snapshot.ps1 (consistent snapshot + restore drill, result in local-data\snapshots\nightly.jsonl).
  A missed run (PC asleep/off) starts when the PC is next available. -Remove unregisters it. -WhatIf shows the task only.
  T-907 (owner 17 Oct 2026: keep one backup copy): the task's SECOND action runs deploy/docker/Snapshot-Retention.ps1
  after the snapshot (actions run one after the other): older snapshot folders are deleted only when the newest one has
  COMPLETE + DRILL_OK; the newest -RetentionKeep verified copies (default 1) stay. -NoRetention registers the snapshot only.
#>
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Remove, [string]$At = '04:30', [ValidateRange(1, 365)] [int]$RetentionKeep = 1, [switch]$NoRetention)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$name = 'MarketMind nightly snapshot'
if ($Remove) {
    if ($PSCmdlet.ShouldProcess($name, 'Unregister')) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }
    return
}
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')   # G9: ConvertTo-HostTriggerTime (task times are IST)
$script = Join-Path $root 'deploy\docker\Nightly-Snapshot.ps1'
$action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`"" -WorkingDirectory $root
$actions = @($action)
if (-not $NoRetention) {
    $retention = Join-Path $root 'deploy\docker\Snapshot-Retention.ps1'
    $actions += New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$retention`" -Keep $RetentionKeep" -WorkingDirectory $root
}
$trigger = New-ScheduledTaskTrigger -Daily -At (ConvertTo-HostTriggerTime -Clock $At)
# T-3809 (17 Nov 2026): the 2 h limit stopped the task at 06:30 while the snapshot (2 h 14 min that night) still ran: the
# console host was ended, the script ran on without it (task result 0x41306), and a stopped task skips its retention
# action. The script itself now stops
# every after-snapshot step at the market-hours hold (08:45 IST); this limit is only the backstop beyond it. Review 17 Nov
# (2nd): 8 h, so a Saturday run (snapshot ~2 h 14 min, the copies, a restore drill of 2 h or more; no hold that morning)
# ends by itself and the retention action still runs.
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 8) -StartWhenAvailable -Hidden   # T-1031
if ($PSCmdlet.ShouldProcess($name, "Register (daily at $At IST)")) {
    Register-ScheduledTask -TaskName $name -Action $actions -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Host "Registered '$name' daily at $At. Results: local-data\snapshots\nightly.jsonl" -ForegroundColor Green
}
