#Requires -Version 5.1
<#
.SYNOPSIS
  Registers the scheduled task "MarketMind WSL Watchdog" (live machines only, T-255 / ADR-13): every
  WIN_WATCHDOG_INTERVAL_MINUTES (deploy/ops.conf) it runs Watch-MarketMindWsl.ps1, which starts WSL and the services
  if they are down in market hours. Idempotent; run by Update MarketMind. On a machine that is not listed in
  deploy\live-machines.txt the task is removed. -Remove removes it. Runs as the signed-in user (no stored password).
#>
[CmdletBinding()]
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$name = 'MarketMind WSL Watchdog'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
. (Join-Path $PSScriptRoot 'MarketMind-Policy.ps1')
if ($Remove) { Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue; Write-Host "[OK] removed $name"; exit 0 }
if (-not (Test-MmLiveMachine $root)) {
  Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
  Write-Host "[--] $name not installed: $env:COMPUTERNAME is not listed in deploy\live-machines.txt" -ForegroundColor Gray
  exit 0
}
$minutes = [int](Get-MmConf $root).WIN_WATCHDOG_INTERVAL_MINUTES
$script = Join-Path $root 'scripts\Watch-MarketMindWsl.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $root -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes $minutes)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force `
  -Description 'Starts WSL and the MarketMind services if they are down in market hours. Never shuts WSL down (T-255).' | Out-Null
Write-Host "[OK] ${name}: every $minutes minute(s), acts only in market hours on this live machine" -ForegroundColor Green
