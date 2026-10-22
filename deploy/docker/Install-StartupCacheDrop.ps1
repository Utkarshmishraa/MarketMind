#Requires -Version 5.1
<#
.SYNOPSIS
  T-1279 (owner 22 Oct: "on machine startup only my usage is crossing 70%"): 10 minutes after logon, drop the WSL VM's
  clean page cache once, so Windows gets back the memory the Docker stack's start-up reads left behind. -Remove unregisters it.
.NOTES
  .wslconfig autoMemoryReclaim=dropCache returns cache only while the VM is idle; right after a boot the stack is busy,
  so the cache stayed (measured 22 Oct 07:32: vmmemWSL 8.0 GB -> 5.4 GB, host 67% -> 62% after one drop). All WSL2
  distros share one kernel, so dropping in Ubuntu-22.04 frees the Docker distro's cache too. drop_caches=1 frees clean
  page cache only (no data loss; later reads come from disk once).
#>
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$name = 'MarketMind WSL cache drop at startup'
if ($Remove) { if ($PSCmdlet.ShouldProcess($name, 'Unregister')) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }; return }
$action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument '--headless wsl.exe -d Ubuntu-22.04 -u root -- sh -c "sync; echo 1 > /proc/sys/vm/drop_caches"'
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$trigger.Delay = 'PT10M'
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -Hidden
if ($PSCmdlet.ShouldProcess($name, 'Register (10 min after logon)')) {
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Host "Registered '$name' (10 min after logon)." -ForegroundColor Green
}
