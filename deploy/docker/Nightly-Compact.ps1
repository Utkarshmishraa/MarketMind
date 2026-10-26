#Requires -Version 5.1
<#
.SYNOPSIS
  T-1649: compact the Operations database (orchestrator-observability.sqlite3) once the hourly prune has freed space.
  Nightly-Snapshot.ps1 runs it right after a VERIFIED snapshot (so a fresh restore-drilled copy exists before the file
  is rewritten). A throwaway container of the running decisions image (no network, the service user 10001, lowest
  CPU/I/O priority, one CPU) mounts the orchestrator-state volume and runs market_observability.compaction with the
  thresholds of deploy\docker\data-volumes.json "compaction": below them it does nothing; the first time above them
  one full VACUUM that switches the file to incremental auto_vacuum; afterwards only PRAGMA incremental_vacuum. The
  decisions service keeps running (WAL; its writers wait their busy_timeout).

  Refused inside the trading-day hold (MarketHoursHold.ps1, holiday-aware) and never in parallel with a deploy (the
  Run-Docker lock). Prints the tool's one JSON line last. -DryRun prints the docker command instead of running it;
  -Image, -Now, -CalendarFile and -LockName exist for deploy\docker\tests\Test-NightlyCompact.ps1.
#>
param(
    [string]$Prefix = '',
    [string]$Image = '',
    [string]$Now = '',
    [string]$CalendarFile = '',
    [string]$LockName = 'Global\MarketMind-RunDocker',
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $CalendarFile) { $CalendarFile = Join-Path $repoRoot 'mia\config\market_calendar.json' }
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
. (Join-Path $PSScriptRoot 'Environments.ps1')
. (Join-Path $PSScriptRoot 'RunDockerLock.ps1')
if (-not $Prefix) { $Prefix = (Get-MmEnvironment prod).name }
$spec = (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'data-volumes.json') -Raw | ConvertFrom-Json).compaction

$hold = Get-MarketHoursHold -Now $Now -CalendarFile $CalendarFile
if ($hold.Held) {
    Write-Output (@{ ok = $true; action = 'skip'; reason = "market hours ($($hold.Clock) IST on trading day $($hold.Day)): compaction runs only after the close" } | ConvertTo-Json -Compress)
    exit 0
}
if (-not $Image) {
    $Image = (& docker inspect --format '{{.Config.Image}}' "$Prefix-decisions" 2>$null)
    if (-not $Image) {
        # T-2063: while the stack rests after the after-close chain there is no decisions container; the stack's own
        # decisions image (the one the next start runs) compacts the same volume
        $stackEnv = @(Get-MmEnvironment prod) | Where-Object { $_.name -eq $Prefix }
        if ($stackEnv) {
            $tagged = "marketmind/decisions:$($stackEnv.image_tag)"
            if (& docker image inspect --format '{{.Id}}' $tagged 2>$null) { $Image = $tagged }
        }
    }
    if (-not $Image) { Write-Output (@{ ok = $false; action = 'failed'; reason = "container $Prefix-decisions is not there: no image to compact with" } | ConvertTo-Json -Compress); exit 1 }
}
$mount = '/v'
$db = "$mount/$($spec.database)"
$tmp = "$mount/$($spec.tmp)"
$run = @('run', '--rm', '--network', 'none', '--user', '10001:10001', '--cpus', '1', '-v', "$Prefix-$($spec.volume):$mount", $Image,
         'nice', '-n', '19', 'ionice', '-c', '3', 'python', '-m', 'market_observability.compaction',
         '--db', $db, '--tmp', $tmp, '--min-free-mb', "$($spec.min_free_mb)", '--min-free-ratio', "$($spec.min_free_ratio)")
if ($DryRun) { Write-Output ("docker " + ($run -join ' ')); exit 0 }

$lock = Enter-RunDockerLock -Action 'compact-observability' -WaitMinutes 20 -Name $LockName
try {
    $out = @(& docker @run 2>&1 | ForEach-Object { "$_" })
    $code = $LASTEXITCODE
} finally {
    $lock.ReleaseMutex(); $lock.Dispose()
}
$json = @($out | Where-Object { $_.StartsWith('{') })
if ($json.Count) { Write-Output $json[-1] } else { Write-Output (@{ ok = $false; action = 'failed'; reason = ($out -join ' ') } | ConvertTo-Json -Compress) }
exit $code
