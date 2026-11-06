# T-897: one machine-wide lock for every Run-Docker.ps1 action that changes the compose project (up / build / down /
# snapshot). Found 17 Oct 2026: a nightly snapshot's restore drill (docker compose run) was cut off when a deploy
# (Run-Docker -Action up) ran in the same compose project, so the snapshot ended without DRILL_OK. A second caller now
# waits a bounded time, then refuses with a clear message instead of running in parallel. A holder that crashes
# releases the lock (Windows abandons a mutex when its process exits); the next caller treats that as acquired.

function Enter-RunDockerLock {
    param(
        [Parameter(Mandatory)] [string]$Action,
        [double]$WaitMinutes = 30,
        [string]$Name = 'Global\MarketMind-RunDocker'
    )
    $lock = New-Object System.Threading.Mutex($false, $Name)
    $held = $false
    try { $held = $lock.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $held = $true }
    if (-not $held) {
        Write-Host "T-897: another Run-Docker (a deploy or the nightly snapshot) is running; '$Action' waits up to $WaitMinutes min..." -ForegroundColor Yellow
        try { $held = $lock.WaitOne([TimeSpan]::FromMinutes($WaitMinutes)) } catch [System.Threading.AbandonedMutexException] { $held = $true }
    }
    if (-not $held) {
        $lock.Dispose()
        throw "T-897: another Run-Docker (deploy or nightly snapshot) is still running after $WaitMinutes min; '$Action' was not started in parallel. Run it again when the other one has finished."
    }
    return $lock   # released when this process exits (or by the caller with ReleaseMutex)
}

# T-3084 (6 Nov 2026: a deploy waited 30 min on the Run-Docker lock the after-close copy held while it copied to the
# external drive, and gave up). The copy to the external drive has its own lock: Volume-Copy.ps1 holds it from before its
# day folder is built until its prune has run, Copy-BackupToDrive.ps1 takes it when a caller does not hold it, and
# Compact-Disks.ps1 refuses while it is held. Always taken BEFORE the Run-Docker lock, so the two can never deadlock.
function Enter-MmExternalCopyLock {
    param(
        [Parameter(Mandatory)] [string]$Action,
        [double]$WaitMinutes = 20,
        [string]$Name = 'Global\MarketMind-ExternalCopy'
    )
    $lock = New-Object System.Threading.Mutex($false, $Name)
    $held = $false
    try { $held = $lock.WaitOne([TimeSpan]::FromMinutes($WaitMinutes)) } catch [System.Threading.AbandonedMutexException] { $held = $true }
    if (-not $held) {
        $lock.Dispose()
        throw "T-3084: a copy to the external drive is still running after $WaitMinutes min; '$Action' was not started across it. Run it again when that copy has finished."
    }
    return $lock
}
