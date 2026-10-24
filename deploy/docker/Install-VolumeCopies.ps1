#Requires -Version 5.1
<#
.SYNOPSIS
  T-946: register the two copies of the Docker data volumes (deploy/docker/Volume-Copy.ps1) as Windows scheduled tasks
  for the current user (no elevation), like the nightly snapshot:
    'MarketMind safety copy'       every 60 min from 09:00 IST (data-volumes.json safety.window_ist; G9: task times converted to this PC's clock);
                                   the script copies only inside 09:00-16:00 IST on session days
                                   (it exits at once otherwise), into the Docker volume marketmind-prod-safety (newest 3).
    'MarketMind after-close copy'  daily at 16:10 (data-volumes.json after_close.times_ist; owner 24 Oct: one copy); a
                                   consistent, verified copy of every volume to local-data\volume-backup\<date>\ (newest 2 days).
  Results: local-data\volume-backup\copies.jsonl; failures also in local-data\docker\watchdog\incidents.jsonl.
  -Remove unregisters both. -WhatIf shows the tasks only.
#>
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
. (Join-Path $PSScriptRoot 'DataVolumes.ps1')
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')   # G9: ConvertTo-HostTriggerTime (task times are IST)
$settings = Get-MmVolumeSettings
$script = Join-Path $root 'deploy\docker\Volume-Copy.ps1'
$tasks = @(
    @{ Name = 'MarketMind safety copy'; Mode = 'safety'; Limit = (New-TimeSpan -Minutes 30)
       Triggers = @(New-ScheduledTaskTrigger -Once -At (ConvertTo-HostTriggerTime -Clock $settings.Safety.window_ist[0]) -RepetitionInterval (New-TimeSpan -Minutes ([int]$settings.Safety.interval_minutes)) -RepetitionDuration (New-TimeSpan -Days 3650)) },
    @{ Name = 'MarketMind after-close copy'; Mode = 'after-close'; Limit = (New-TimeSpan -Hours 2)
       Triggers = @($settings.AfterClose.times_ist | ForEach-Object { New-ScheduledTaskTrigger -Daily -At (ConvertTo-HostTriggerTime -Clock $_) }) }
)
foreach ($t in $tasks) {
    if ($Remove) {
        if ($PSCmdlet.ShouldProcess($t.Name, 'Unregister')) { Unregister-ScheduledTask -TaskName $t.Name -Confirm:$false -ErrorAction SilentlyContinue }
        continue
    }
    $action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`" -Mode $($t.Mode)" -WorkingDirectory $root
    $taskSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit $t.Limit -Hidden
    if ($PSCmdlet.ShouldProcess($t.Name, 'Register')) {
        Register-ScheduledTask -TaskName $t.Name -Action $action -Trigger $t.Triggers -Settings $taskSettings -Force | Out-Null
        Write-Host "Registered '$($t.Name)'. Results: local-data\volume-backup\copies.jsonl" -ForegroundColor Green
    }
}
