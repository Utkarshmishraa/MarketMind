#Requires -Version 5.1
<#
.SYNOPSIS
  T-1279 (owner 22 Oct: "on machine startup only my usage is crossing 70%"; 11:27 Docker screenshot): drop the WSL VM's
  caches when they hold memory WSL cannot hand back - 10 minutes after logon, then every 30 minutes. -Remove unregisters it.
.NOTES
  .wslconfig autoMemoryReclaim=dropCache returns cache only while the VM is idle; the trading stack never idles, so the
  cache stayed (07:32: vmmemWSL 8.0 GB with 4 GB cache; 11:30: 11.0 GB with 7.2 GB cache from test and data reads, host
  83%). All WSL2 distros share one kernel, so dropping in Ubuntu-22.04 frees the Docker distro's cache too.
  deploy/docker/wsl-cache-drop.sh (the one reclaim step, T-1671) drops clean page cache and reclaimable slab, then
  compacts so WSL can hand the free memory back (no data loss); it does nothing while the cache and the stranded
  free memory are small, so it costs nothing on a quiet machine.
#>
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$name = 'MarketMind WSL cache drop'
foreach ($old in @('MarketMind WSL cache drop at startup')) {   # the 07:35 version (logon only)
    if (Get-ScheduledTask -TaskName $old -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $old -Confirm:$false }
}
if ($Remove) { if ($PSCmdlet.ShouldProcess($name, 'Unregister')) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }; return }
$drive = $root.Substring(0, 1).ToLower()
$script = '/mnt/' + $drive + ($root.Substring(2) -replace '\\', '/') + '/deploy/docker/wsl-cache-drop.sh'
$action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless wsl.exe -d Ubuntu-22.04 -u root -- sh $script"
$atLogon = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$atLogon.Delay = 'PT10M'
$every = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddMinutes(5) -RepetitionInterval (New-TimeSpan -Minutes 30) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -Hidden
if ($PSCmdlet.ShouldProcess($name, 'Register (10 min after logon, then every 30 min)')) {
    Register-ScheduledTask -TaskName $name -Action $action -Trigger @($atLogon, $every) -Settings $settings -Force | Out-Null
    Write-Host "Registered '$name' (10 min after logon, then every 30 min; drops only above 3 GB of cache)." -ForegroundColor Green
}
