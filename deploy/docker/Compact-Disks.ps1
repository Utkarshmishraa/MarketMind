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
    [string]$ExternalLockName = 'Global\MarketMind-ExternalCopy',
    [string]$RunDockerLockName = 'Global\MarketMind-RunDocker',
    [string]$SnapshotLockName = 'Global\MarketMind-NightlySnapshot',   # Nightly-Snapshot.ps1 holds it for its whole run
    [string]$CompactLockName = 'Global\MarketMind-CompactDisks',       # held while Docker is stopped here (rest_cycle.py)
    # 16 Nov 2026: no compact this close before the nightly snapshot's next start (Docker is stopped meanwhile). T-3788:
    # -1 = deploy\ops.conf COMPACT_SNAPSHOT_GAP_MINUTES (settings registry), raised to the measured longest run (below)
    [int]$SnapshotGapMinutes = -1,
    [string]$NextSnapshotAt = ''   # tests only: the nightly snapshot task's next start (else the task's own NextRunTime)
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
# Every check refuses at once in a real run; -DryRun (16 Nov 2026) runs them all and then says what a run at rest would do
$refusals = @()
function Refuse([string]$Why) { if (-not $DryRun) { Write-Host "Refused: $Why"; exit 2 }; $script:refusals += $Why; Write-Host "Would refuse now: $Why" }
$freeze = Get-ChangeFreezeHold -Now $Now
if ($freeze.Held) { Refuse "the change freeze holds until $($freeze.End) IST." }
# T-3084: never across a copy to the external drive (which no longer holds the Run-Docker lock); held until this run ends
try { $externalLock = Enter-MmExternalCopyLock -Action 'Compact-Disks' -WaitMinutes 0 -Name $ExternalLockName }
catch { Refuse 'a copy to the external drive is running. Try again when it finishes.' }
# 16 Nov 2026: Docker is stopped for the compact, so never while a deploy or the nightly snapshot runs, nor so close to
# the nightly snapshot that it would start with Docker stopped (the snapshot task's own next start, never a clock time).
# 10 Dec 2026: the Run-Docker lock is HELD to the end of this run, not only asked once: a deploy, a snapshot step, the
# daily cleanup or a WSL size switch that begins during the compact waits or skips instead of running without Docker
try { $rdLock = Enter-RunDockerLock -Action 'compact-disks' -WaitMinutes 0 -Name $RunDockerLockName }
catch { Refuse 'a deploy, the nightly snapshot or the daily cleanup is running (Run-Docker lock). Try again when it finishes.' }
# the snapshot's later steps (copy, restore drill) hold no Run-Docker lock
if (Test-MmMutexHeld $SnapshotLockName) { Refuse 'the nightly snapshot is still running (its copy or restore drill). Try again when it finishes.' }
# T-3788 (review 17 Nov 2026: a compact of the 106 GB Docker disk started about 02:25 could still run at the 04:30
# snapshot): the gap is the conservative COMPACT_SNAPSHOT_GAP_MINUTES (deploy\ops.conf, settings registry) or, when
# longer, the longest of the last measured runs (<LastFile>.minutes, one line per run) with a quarter more and 15 min
$RunsFile = "$LastFile.minutes"
$gapWhy = ''
if ($SnapshotGapMinutes -lt 0) {
    $SnapshotGapMinutes = [int](Get-MmOpsNumber -Key 'COMPACT_SNAPSHOT_GAP_MINUTES' -Default 180)
    $gapWhy = 'COMPACT_SNAPSHOT_GAP_MINUTES'
}
$measured = @(Get-Content -LiteralPath $RunsFile -ErrorAction SilentlyContinue | ForEach-Object { $m = 0.0; if ([double]::TryParse("$_".Trim(), [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$m)) { $m } } | Select-Object -Last 5)
if ($measured.Count) {
    $longest = ($measured | Measure-Object -Maximum).Maximum
    $fromRuns = [int][math]::Ceiling($longest * 1.25 + 15)
    if ($fromRuns -gt $SnapshotGapMinutes) { $SnapshotGapMinutes = $fromRuns; $gapWhy = "the longest of the last $($measured.Count) compact run(s) took $([math]::Round($longest)) min" }
}
$gapText = if ($gapWhy) { "$SnapshotGapMinutes min ($gapWhy)" } else { "$SnapshotGapMinutes min" }
$next = $null
if ($NextSnapshotAt) { $next = [datetimeoffset]::Parse($NextSnapshotAt).LocalDateTime }
elseif (-not $Now) {
    $snapTask = Get-ScheduledTask -TaskName 'MarketMind nightly snapshot' -ErrorAction SilentlyContinue
    $next = if ($snapTask) { (Get-ScheduledTaskInfo -TaskName 'MarketMind nightly snapshot' -ErrorAction SilentlyContinue).NextRunTime } else { $null }
}
$clock = if ($Now) { [datetimeoffset]::Parse($Now).LocalDateTime } else { Get-Date }
if ($next -and $next -gt $clock -and ($next - $clock).TotalMinutes -lt $SnapshotGapMinutes) { Refuse "the nightly snapshot starts at $($next.ToString('HH:mm')), within $gapText; the compact could still run then, so it runs after it." }
# ...nor so close to the trading morning's start (deploy\ops.conf MORNING_START, an anchor of the one session rule) that
# the host watchdog would start the stack while Docker is stopped: from that anchor minus the same gap to the session end
$morning = "$((Select-String -LiteralPath (Join-Path $PSScriptRoot '..\ops.conf') -Pattern '^MORNING_START=(\S+)' | Select-Object -First 1).Matches.Groups[1].Value)".Trim('"')
if ($morning -match '^(.+?)([-+]\d+)m$') {
    $early = "$($Matches[1])$('{0:+0;-0;+0}' -f ([int]$Matches[2] - $SnapshotGapMinutes))m"
    $morningHold = Get-MarketHoursHold -Now $Now -CalendarFile (Join-Path $PSScriptRoot '..\..\core\config\market_calendar.json') -Start $early -End 'FO.close+5m'
    if ($morningHold.Held) { Refuse "the trading morning's start ($morning) is within $gapText or the session runs (hold $($morningHold.Start)-$($morningHold.End) IST)." }
}
$running = @(& docker ps -q 2>$null)
if ($running.Count) { Refuse "$($running.Count) container(s) still run. Compact only at rest (scripts\mm.ps1 rest, or after the night rest)." }
# A gate, the nightly suite, a study or an AI training / scoring run (T-3648) in WSL would die at the shutdown: skip this run instead.
$busy = "$(& wsl.exe -d $Distro -u root -- bash -c "pgrep -fc '$MmWslBusyPattern'" 2>$null)".Trim()
if ($busy -and $busy -ne '0') { Refuse "$busy test or study process(es) run in WSL. Try again when they finish." }
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$before = @{}; foreach ($d in $Disks) { $before[$d] = SizeGb $d; Write-Host "$d : $($before[$d]) GB" }
$free = [math]::Round((Get-PSDrive D).Free / 1GB, 1); Write-Host "D: free $free GB"
if ($DryRun) {
    foreach ($d in $Disks) { $skip = Get-CompactSkip $d; Write-Host $(if ($skip) { "Would skip ${d}: $skip" } else { "Would compact $d ($($before[$d]) GB)" }) }
    Write-Host "Result recorded in $LastFile (only after a compact that succeeded; the System page reads it as 'Disk file compact'); a failed try in $AttemptFile."
    Write-Host 'Afterwards: Docker Desktop is started again; WSL starts on first use; the containers stay at rest until scripts\mm.ps1 start or the morning start.'
    Write-Host "Dry run: administrator=$admin (the scheduled task runs elevated); nothing changed."
    exit $(if ($refusals.Count) { 2 } else { 0 })
}
if (-not $admin) { Write-Host 'Refused: open PowerShell as administrator (diskpart needs it).'; exit 2 }

# Trim first, so the free blocks inside ext4 are known to the disk file; a failed trim only compacts less.
& wsl.exe -d $Distro -u root -- fstrim -a 2>&1 | Out-Host
$attemptAt = if ($Now) { [datetimeoffset]::Parse($Now).UtcDateTime } else { [datetime]::UtcNow }
Set-Content -LiteralPath $AttemptFile -Encoding ascii -Value ($attemptAt.ToString('o'))
$runStarted = Get-Date
$compactLock = New-MmMutex $CompactLockName
try { [void]$compactLock.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { }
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
# 10 Dec 2026: never `docker desktop start` here: Docker Desktop would be a child of whoever ran this script and die
# with it (rest_cycle.py desktop_start_argv). The one engine start rule starts it through the Windows shell.
$compactLock.ReleaseMutex()
$py = @(Get-MmPythonCandidates) | Select-Object -First 1
if ($py) { $pre = @($py | Select-Object -Skip 1); & $py[0] @pre (Join-Path $PSScriptRoot 'rest_cycle.py') engine | Out-Host }
if (-not $py -or $LASTEXITCODE -ne 0) { Write-Host 'Docker Desktop is not answering: open it from the Start menu.' }
Write-Host "D: free $free GB -> $([math]::Round((Get-PSDrive D).Free / 1GB, 1)) GB. Start again with: scripts\mm.ps1 start"
# T-3788: every run's length (a failed one took its time too) feeds the gap before the next snapshot; the last 10 kept
$runs = @(Get-Content -LiteralPath $RunsFile -ErrorAction SilentlyContinue) + @(([math]::Round(((Get-Date) - $runStarted).TotalMinutes, 1)).ToString([Globalization.CultureInfo]::InvariantCulture))
Set-Content -LiteralPath $RunsFile -Encoding ascii -Value @($runs | Select-Object -Last 10)
if (-not $failed) { Set-Content -LiteralPath $LastFile -Encoding ascii -Value ([datetime]::UtcNow.ToString('o')); Remove-Item -LiteralPath $AttemptFile -ErrorAction SilentlyContinue }
exit $(if ($failed) { 1 } else { 0 })
