#Requires -Version 5.1
<#
.SYNOPSIS
  Register the Docker watchdog (T-765) as a Windows scheduled task for the current user: every
  WIN_WATCHDOG_INTERVAL_MINUTES (deploy/ops.conf, default 2) it runs deploy/docker/watchdog.py once.
  The watchdog restarts an unhealthy container (bounded budget, stack dump first for the Orchestrator), reports disk
  space, never deletes anything and never touches Kite or orders. -Remove unregisters it. -WhatIf shows the task only.
#>
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$name = 'MarketMind Docker watchdog'
if ($Remove) {
    if ($PSCmdlet.ShouldProcess($name, 'Unregister')) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }
    return
}
# T-1031 (owner 18 Oct): python.exe is a console program, so the 2-minute task flashed a console window on the desktop
# every run. pythonw.exe has no console (print() output is discarded; the watchdog's record is its incidents file).
$python = Join-Path $root '.venv-win\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = Join-Path $root '.venv-win\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $python)) { $python = (Get-Command pyw -ErrorAction SilentlyContinue).Source }
if (-not $python) { $python = (Get-Command py -ErrorAction Stop).Source }
$minutes = 2
$conf = Join-Path $root 'deploy\ops.conf'
$line = Select-String -LiteralPath $conf -Pattern '^WIN_WATCHDOG_INTERVAL_MINUTES=(\d+)' -ErrorAction SilentlyContinue | Select-Object -First 1
if ($line) { $minutes = [int]$line.Matches[0].Groups[1].Value }
$action = New-ScheduledTaskAction -Execute $python -Argument "`"$root\deploy\docker\watchdog.py`"" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $minutes)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -StartWhenAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Hidden   # T-490 / F-02: battery keeps it; T-1031: hidden task
if ($PSCmdlet.ShouldProcess($name, "Register (every $minutes min)")) {
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Host "Registered '$name' every $minutes min. Incidents: local-data\docker\watchdog\incidents.jsonl" -ForegroundColor Green
}
