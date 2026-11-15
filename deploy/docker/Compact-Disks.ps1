<#
.SYNOPSIS
  T-3026 (owner 6 Nov 2026): give the space freed inside the Docker and WSL disk files back to D:. These .vhdx files grow
  but never shrink by themselves (6 Nov: Docker 115 GB for 54 GB of data, Ubuntu 72 GB for 16 GB); sparseVhd in .wslconfig
  only covers disks created after it was set.

  Deletes nothing inside the disks: it trims free blocks and compacts the file. Run it by hand, from a PowerShell opened
  AS ADMINISTRATOR (diskpart needs it), only with the stack at rest:
      powershell -NoProfile -ExecutionPolicy Bypass -File D:\MarketMind\deploy\docker\Compact-Disks.ps1
  Refuses (exit 2) in the change freeze on a trading day, during a copy to the external drive, while any container runs,
  or without administrator rights.
  WSL and Docker are stopped and stay stopped; `scripts\mm.ps1 start` brings everything back. A .wslconfig change takes
  effect at this restart too. -DryRun prints the checks and sizes and changes nothing.
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    # owner 6 Nov 2026: the scheduled task's way in: a run missed or refused is tried again until one succeeds
    [switch]$IfDue,
    [string]$LastFile = '',
    [string[]]$Disks = @('D:\DockerDesktop\DockerDesktopWSL\disk\docker_data.vhdx', 'D:\WSL\Ubuntu-22.04\ext4.vhdx'),
    [string]$Distro = 'Ubuntu-22.04',
    # tests only: the clock of the freeze check and their own external-copy lock
    [string]$Now = '',
    [string]$ExternalLockName = 'Global\MarketMind-ExternalCopy'
)
$ErrorActionPreference = 'Stop'
if (-not $LastFile) { $LastFile = Join-Path $PSScriptRoot '..\..\local-data\compact-disks-last.txt' }
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
. (Join-Path $PSScriptRoot 'RunDockerLock.ps1')

function SizeGb([string]$path) { if (Test-Path -LiteralPath $path) { [math]::Round((Get-Item -LiteralPath $path).Length / 1GB, 1) } else { $null } }
function Test-SparseFile([string]$path) { [bool]((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::SparseFile) }
# T-3648 root cause (15 Nov 2026): this script made Ubuntu's ext4.vhdx an NTFS sparse file on its first run (6 Nov,
# `wsl --manage --set-sparse true` below; fsutil sparse queryflag: set; Docker's disk: not set). The virtual disk service
# refuses a sparse VHDX, so diskpart's 'attach vdisk' fails with -2147024809 (0x80070057, the parameter is incorrect),
# every run; a disk in use would be 0x80070020 (sharing violation) instead. Making it non-sparse again would allocate the
# whole file (56 GB) unattended, so a sparse disk is a recorded skip, never a failure: it gives freed blocks back to D:
# itself after the fstrim above. The other disks are compacted and the run counts as done.
function Get-CompactSkip([string]$path) {   # -> '' = compact it; else why this disk is skipped (recorded, not a failure)
    if (-not (Test-Path -LiteralPath $path)) { return 'not found' }
    if (Test-SparseFile $path) { return 'sparse file (diskpart cannot attach a sparse VHDX: -2147024809; it gives freed space back by itself after fstrim)' }
    return ''
}

# T-3648 (15 Nov 2026: a compact whose diskpart step failed wrote no record, so -IfDue ran it every hour and each run shut
# WSL down, killing a training run): a failed attempt is recorded beside the record and waits a day before the next try
$AttemptFile = "$LastFile.attempt"
if ($IfDue -and (Test-Path -LiteralPath $AttemptFile)) {
    $tried = [datetime]::Parse((Get-Content -LiteralPath $AttemptFile -Raw).Trim(), [Globalization.CultureInfo]::InvariantCulture, 'RoundtripKind')
    $at = if ($Now) { [datetimeoffset]::Parse($Now).UtcDateTime } else { [datetime]::UtcNow }
    if (($at - $tried.ToUniversalTime()).TotalHours -lt 24) { exit 0 }   # tried within a day and failed: wait, never hourly
}
if ($IfDue -and (Test-Path -LiteralPath $LastFile)) {
    $every = [int](Get-Content -LiteralPath (Join-Path $PSScriptRoot 'data-volumes.json') -Raw | ConvertFrom-Json).compact.every_days
    $last = [datetime]::Parse((Get-Content -LiteralPath $LastFile -Raw).Trim(), [Globalization.CultureInfo]::InvariantCulture, 'RoundtripKind')
    $since = if ($Now) { [datetimeoffset]::Parse($Now).UtcDateTime } else { [datetime]::UtcNow }
    if (($since - $last.ToUniversalTime()).TotalDays -lt $every) { exit 0 }   # done this week: nothing to say, the task asks hourly
}
$freeze = Get-ChangeFreezeHold -Now $Now
if ($freeze.Held) { Write-Host "Refused: the change freeze holds until $($freeze.End) IST."; exit 2 }
# T-3084: never across a copy to the external drive (which no longer holds the Run-Docker lock); held until this run ends
try { $externalLock = Enter-MmExternalCopyLock -Action 'Compact-Disks' -WaitMinutes 0 -Name $ExternalLockName }
catch { Write-Host "Refused: a copy to the external drive is running. Try again when it finishes."; exit 2 }
$running = @(& docker ps -q 2>$null)
if ($running.Count) { Write-Host "Refused: $($running.Count) container(s) still run. Compact only at rest (scripts\mm.ps1 rest, or after the night rest)."; exit 2 }
# A gate, the nightly suite, a study or an AI training / scoring run (T-3648) in WSL would die at the shutdown: skip this run instead.
$busy = "$(& wsl.exe -d $Distro -u root -- bash -c "pgrep -fc '[r]un-gate.sh|[p]ytest|[v]itest|[p]laywright|[b]acktest.tools|[l]ora-venv|[a]iad.intelligence'" 2>$null)".Trim()
if ($busy -and $busy -ne '0') { Write-Host "Refused: $busy test or study process(es) run in WSL. Try again when they finish."; exit 2 }
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$before = @{}; foreach ($d in $Disks) { $before[$d] = SizeGb $d; Write-Host "$d : $($before[$d]) GB" }
$free = [math]::Round((Get-PSDrive D).Free / 1GB, 1); Write-Host "D: free $free GB"
if ($DryRun) { Write-Host "Dry run: administrator=$admin; nothing changed."; exit 0 }
if (-not $admin) { Write-Host 'Refused: open PowerShell as administrator (diskpart needs it).'; exit 2 }

# Trim first, so the free blocks inside ext4 are known to the disk file; a failed trim only compacts less.
& wsl.exe -d $Distro -u root -- fstrim -a 2>&1 | Out-Host
$attemptAt = if ($Now) { [datetimeoffset]::Parse($Now).UtcDateTime } else { [datetime]::UtcNow }
Set-Content -LiteralPath $AttemptFile -Encoding ascii -Value ($attemptAt.ToString('o'))
& wsl.exe --shutdown
$failed = 0
# Docker Desktop restarts itself after a WSL shutdown and then errors on its held disk ('no sd* disk ... wwid', 6 Nov):
# quit it first and start it again at the end. That error is harmless, but never answer it with Reset or Purge.
& docker desktop stop 2>&1 | Out-Host
foreach ($d in $Disks) {
    $skip = Get-CompactSkip $d
    if ($skip) { Write-Host "Skipped, ${skip}: $d"; continue }
    $script = Join-Path $env:TEMP ("compact-" + [guid]::NewGuid().ToString('N') + '.txt')
    Set-Content -LiteralPath $script -Encoding ascii -Value @("select vdisk file=`"$d`"", 'attach vdisk readonly', 'compact vdisk', 'detach vdisk')
    & diskpart /s $script | Out-Host
    if ($LASTEXITCODE -ne 0) { $failed++; Write-Host "diskpart failed for $d (exit $LASTEXITCODE)" }
    Remove-Item -LiteralPath $script -Force
    Write-Host "$d : $($before[$d]) GB -> $(SizeGb $d) GB"
}
# Owner 6 Nov 2026: from now on Ubuntu's disk gives freed space back by itself (sparseVhd only covers new disks).
# Docker's own disk has no such switch here, so it is compacted by this script about monthly. A refusal only warns.
# T-3648: only when it is not sparse yet (asking again failed with exit -1 on every run since)
$distroDisk = @($Disks | Where-Object { $_ -like '*\ext4.vhdx' -and (Test-Path -LiteralPath $_) })[0]
if ($distroDisk -and (Test-SparseFile $distroDisk)) { Write-Host "$Distro's disk is sparse already: nothing to set." }
else {
    & wsl.exe --manage $Distro --set-sparse true 2>&1 | Out-Host
    if ($LASTEXITCODE -ne 0) { Write-Host "Note: could not make $Distro's disk sparse (exit $LASTEXITCODE); compacting still worked." }
}
& docker desktop start 2>&1 | Out-Host
Write-Host "D: free $free GB -> $([math]::Round((Get-PSDrive D).Free / 1GB, 1)) GB. Start again with: scripts\mm.ps1 start"
if (-not $failed) { Set-Content -LiteralPath $LastFile -Encoding ascii -Value ([datetime]::UtcNow.ToString('o')); Remove-Item -LiteralPath $AttemptFile -ErrorAction SilentlyContinue }
exit $(if ($failed) { 1 } else { 0 })
