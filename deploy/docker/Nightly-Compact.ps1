#Requires -Version 5.1
<#
.SYNOPSIS
  T-1649: compact the Operations database (orchestrator-observability.sqlite3) once the hourly prune has freed space.
  Nightly-Snapshot.ps1 runs it right after a VERIFIED snapshot (so a fresh restore-drilled copy exists before the file
  is rewritten). A throwaway container of the running ideas image (no network, the service user 10001, lowest
  CPU/I/O priority, one CPU) mounts the orchestrator-state volume and runs shared.observability.compaction with the
  thresholds of deploy\docker\data-volumes.json "compaction": below them it does nothing; the first time above them
  one full VACUUM that switches the file to incremental auto_vacuum; afterwards only PRAGMA incremental_vacuum. The
  ideas service keeps running (WAL; its writers wait their busy_timeout).

  T-3028 (owner 6 Nov 2026: option-chain snapshots stay 5 trading days in snapshots.db): the same tool, thresholds and
  container shape then compact each database of "compaction".also (snapshots.db on insight-data-state: its prune frees
  most of the file once, and a file keeps its peak size without a VACUUM); one JSON line per database, then one summary
  line last (ok only when every database was ok).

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
if (-not $CalendarFile) { $CalendarFile = Join-Path $repoRoot 'core\config\market_calendar.json' }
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
    $Image = (& docker inspect --format '{{.Config.Image}}' "$Prefix-ideas" 2>$null)
    if (-not $Image) {
        # T-2063: while the stack rests after the after-close chain there is no ideas container; the stack's own
        # ideas image (the one the next start runs) compacts the same volume
        $stackEnv = @(Get-MmEnvironment prod) | Where-Object { $_.name -eq $Prefix }
        if ($stackEnv) {
            $tagged = "marketmind/ideas:$($stackEnv.image_tag)"
            if (& docker image inspect --format '{{.Id}}' $tagged 2>$null) { $Image = $tagged }
        }
    }
    if (-not $Image) { Write-Output (@{ ok = $false; action = 'failed'; reason = "container $Prefix-ideas is not there: no image to compact with" } | ConvertTo-Json -Compress); exit 1 }
}
$mount = '/v'
$targets = @([pscustomobject]@{ volume = $spec.volume; database = $spec.database }) + @($spec.also | Where-Object { $_ })
$runs = @()
foreach ($t in $targets) {
    $runs += ,@('run', '--rm', '--network', 'none', '--user', '10001:10001', '--cpus', '1', '-v', "$Prefix-$($t.volume):$mount", $Image,
        'nice', '-n', '19', 'ionice', '-c', '3', 'python', '-m', 'shared.observability.compaction',
        '--db', "$mount/$($t.database)", '--tmp', "$mount/$($spec.tmp)", '--min-free-mb', "$($spec.min_free_mb)", '--min-free-ratio', "$($spec.min_free_ratio)")
}
if ($DryRun) { foreach ($run in $runs) { Write-Output ("docker " + ($run -join ' ')) }; exit 0 }

$results = @(); $code = 0
$lock = Enter-RunDockerLock -Action 'compact-observability' -WaitMinutes 20 -Name $LockName
try {
    foreach ($run in $runs) {
        $out = @(& docker @run 2>&1 | ForEach-Object { "$_" })
        if ($LASTEXITCODE -ne 0) { $code = $LASTEXITCODE }
        $json = @($out | Where-Object { $_.StartsWith('{') })
        $line = if ($json.Count) { $json[-1] } else { (@{ ok = $false; action = 'failed'; reason = ($out -join ' ') } | ConvertTo-Json -Compress) }
        $results += [pscustomobject]@{ Database = $run[$run.IndexOf('--db') + 1]; Line = $line }
    }
} finally {
    $lock.ReleaseMutex(); $lock.Dispose()
}
if ($results.Count -eq 1) { Write-Output $results[0].Line; exit $code }
$parts = @()
foreach ($r in $results) {
    Write-Output $r.Line
    $body = $null; try { $body = $r.Line | ConvertFrom-Json } catch { }
    $parts += [ordered]@{ db = $r.Database; ok = ($body -and $body.ok -eq $true); action = $(if ($body) { $body.action } else { 'failed' })
        reason = $(if ($body) { $body.reason } else { $r.Line }); bytes_before = $(if ($body) { $body.bytes_before }); bytes_after = $(if ($body) { $body.bytes_after }) }
}
Write-Output ([ordered]@{ ok = (@($parts | Where-Object { -not $_.ok }).Count -eq 0)
    action = (@($parts | ForEach-Object { "$($_.db): $($_.action)" }) -join '; '); databases = $parts } | ConvertTo-Json -Compress -Depth 5)
exit $code
