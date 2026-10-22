#Requires -Version 5.1
<#
.SYNOPSIS
  T-1211: schedule the morning go / no-go (scripts/go_no_go.py) for the Docker stack, Monday-Friday at 08:30 IST,
  before the 09:00 pre-open. The check itself skips exchange holidays (mm_policy.is_trading_day, the exchange calendar),
  reads Docker and the published web origin only, changes nothing, and writes GO / NO-GO to
  local-data\docker\orchestrator-state\morning-check (the Desk pre-market checklist reads it). -Remove unregisters it.
  -WhatIf shows the task only. The trigger time is in this PC's local clock (the live machines run on IST).
#>
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$name = 'MarketMind morning check'
if ($Remove) { if ($PSCmdlet.ShouldProcess($name, 'Unregister')) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }; return }
$python = Join-Path $root '.venv-win\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = (Get-Command py -ErrorAction Stop).Source }
$MorningCheckAt = '08:30'   # IST, before the 09:00 pre-open (tests/ops checks it stays before 09:00)
$script = Join-Path $root 'scripts\go_no_go.py'
# T-1031 pattern: conhost --headless runs the console program without a window on the desktop
$action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless `"$python`" `"$script`"" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $MorningCheckAt
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -StartWhenAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Hidden
if ($PSCmdlet.ShouldProcess($name, "Register (Mon-Fri $MorningCheckAt)")) {
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Host "Registered '$name' Mon-Fri $MorningCheckAt (holidays skip themselves). Result: local-data\docker\orchestrator-state\morning-check\go-no-go-latest.json" -ForegroundColor Green
}
