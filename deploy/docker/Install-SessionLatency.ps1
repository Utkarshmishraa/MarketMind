#Requires -Version 5.1
<#
.SYNOPSIS
  T-1134: schedule deploy/docker/Session-Latency.ps1 every 5 minutes (it measures only inside the session on trading
  days and exits at once otherwise). -Remove unregisters it.
#>
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$name = 'MarketMind session latency'
if ($Remove) { if ($PSCmdlet.ShouldProcess($name, 'Unregister')) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }; return }
$script = Join-Path $root 'deploy\docker\Session-Latency.ps1'
$action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`"" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddHours(9).AddMinutes(15) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 4) -Hidden
if ($PSCmdlet.ShouldProcess($name, 'Register (every 5 min)')) {
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Host "Registered '$name' every 5 min (measures in the trading-day window only). Results: local-data\latency\<date>.jsonl" -ForegroundColor Green
}
