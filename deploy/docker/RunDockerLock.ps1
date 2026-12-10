# T-897: one machine-wide lock for every Run-Docker.ps1 action that changes the compose project (up / build / down /
# snapshot). Found 17 Oct 2026: a nightly snapshot's restore drill (docker compose run) was cut off when a deploy
# (Run-Docker -Action up) ran in the same compose project, so the snapshot ended without DRILL_OK. A second caller now
# waits a bounded time, then refuses with a clear message instead of running in parallel. A holder that crashes
# releases the lock (Windows abandons a mutex when its process exits); the next caller treats that as acquired.

#
# T-3796 (17 Nov 2026: a deploy gave up after 30 min on this lock while the nightly snapshot held it, and scripts\mm.ps1
# then started a ROLLBACK that waited on the same lock again, although nothing had changed): a timed-out wait throws a
# System.TimeoutException (callers tell "never started" apart from "failed"; Run-Docker.ps1 exits
# $RunDockerLockTimeoutExit), and every holder leaves a small note (what holds it, since when, its process) that the
# waiter reads to say plainly who holds the lock. The note is information only: the mutex alone decides who runs.
$RunDockerLockTimeoutExit = 75   # Run-Docker.ps1's exit code for "the lock wait timed out: nothing was started"

function Get-RunDockerLockNotePath([string]$Name) {
    # one machine-wide folder every user's process can read, for the real lock names (Global\MarketMind-<word>); a test's
    # own lock name (with a -test- part or a process id) gets a note only under MM_LOCK_NOTE_DIR (tests), never litter
    if ($env:MM_LOCK_NOTE_DIR) { $dir = $env:MM_LOCK_NOTE_DIR }
    elseif ($Name -match '^Global\\MarketMind-[A-Za-z]+$') { $dir = Join-Path $env:ProgramData 'MarketMind\locks' }
    else { return '' }
    return Join-Path $dir (($Name -replace '[^\w.-]', '_') + '.json')
}

function Get-RunDockerLockHolderWords([string]$Action) {
    switch -Regex ($Action) {
        '^snapshot' { return 'the nightly snapshot' }
        '^compact-disks$' { return 'the disk compact (Docker is stopped)' }
        '^compact' { return 'the nightly compaction' }
        '^cleanup$' { return 'the daily cleanup' }
        '^migrate' { return 'the volume migration' }
        '^(up|build|down)$' { return 'another deploy or rollback' }
        '^(feed-up|feed-down)$' { return 'a collector deploy or the night rest' }
        '^(ai-on|ai-off)$' { return 'mm ai on/off' }
        default { return "'$Action'" }
    }
}

function Get-RunDockerLockHolder {
    # the holder's note: @{ Holder; Action; Since (DateTime); Pid; Running (its process still exists) } or $null
    param([string]$Name = 'Global\MarketMind-RunDocker')
    $path = Get-RunDockerLockNotePath $Name
    if (-not $path -or -not (Test-Path -LiteralPath $path)) { return $null }
    try { $n = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json } catch { Write-Host "T-3796: the lock note $path does not parse: $($_.Exception.Message)"; return $null }
    $since = [datetime]::MinValue
    [void][datetime]::TryParse("$($n.since)", [ref]$since)
    $running = [bool](Get-Process -Id ([int]$n.pid) -ErrorAction SilentlyContinue)
    return @{ Holder = "$($n.holder)"; Action = "$($n.action)"; Since = $since; Pid = [int]$n.pid; Running = $running }
}

function Format-RunDockerLockHolder {
    # one plain phrase: "the nightly snapshot (since 06:12, 32 min ago, process 4120)"
    param($Holder, [datetime]$Now = (Get-Date))
    if (-not $Holder -or -not $Holder.Running) { return 'another Run-Docker (a deploy or the nightly snapshot; it left no note naming itself)' }
    $mins = [math]::Max(0, [math]::Floor(($Now - $Holder.Since).TotalMinutes))
    return "$($Holder.Holder) (since $($Holder.Since.ToString('HH:mm')), $mins min ago, process $($Holder.Pid))"
}

# 10 Dec 2026: Compact-Disks.ps1 runs elevated and now HOLDS locks the others (not elevated) open: every lock grants the
# current user full control, so an elevated creator never locks them out (they wait, as for any holder)
function New-MmMutex([string]$Name) {
    $rights = New-Object System.Security.AccessControl.MutexSecurity
    $user = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $rights.AddAccessRule((New-Object System.Security.AccessControl.MutexAccessRule($user, 'FullControl', 'Allow')))
    $created = $false
    return New-Object System.Threading.Mutex($false, $Name, [ref]$created, $rights)
}

function Test-MmMutexHeld([string]$Name) {
    # is it held now? Asked without keeping it (rest_cycle.py mutex_busy's question)
    $m = $null
    try {
        if (-not [System.Threading.Mutex]::TryOpenExisting($Name, [ref]$m)) { return $false }
        $got = $false
        try { $got = $m.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $got = $true }
        if ($got) { $m.ReleaseMutex() }
        return (-not $got)
    } catch { return $true }   # it exists but cannot be opened: treated as held
    finally { if ($m) { $m.Dispose() } }
}

# a gate, the nightly suite, a study or an AI training / scoring run in WSL (rest_cycle.py WSL_BUSY_PATTERN is the same)
$MmWslBusyPattern = '[r]un-gate.sh|[p]ytest|[v]itest|[p]laywright|[b]acktest.tools|[l]ora-venv|[a]iad.intelligence'

function Enter-RunDockerLock {
    param(
        [Parameter(Mandatory)] [string]$Action,
        [double]$WaitMinutes = 30,
        [string]$Name = 'Global\MarketMind-RunDocker',
        [string]$Holder = ''   # T-3796: how a waiter names this holder (default from -Action)
    )
    $lock = New-MmMutex $Name
    $held = $false
    try { $held = $lock.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $held = $true }
    if (-not $held) {
        $who = Format-RunDockerLockHolder (Get-RunDockerLockHolder -Name $Name)
        Write-Host "T-897: $who holds the Docker lock; '$Action' waits up to $WaitMinutes min..." -ForegroundColor Yellow
        try { $held = $lock.WaitOne([TimeSpan]::FromMinutes($WaitMinutes)) } catch [System.Threading.AbandonedMutexException] { $held = $true }
    }
    if (-not $held) {
        $lock.Dispose()
        $who = Format-RunDockerLockHolder (Get-RunDockerLockHolder -Name $Name)
        throw [System.TimeoutException]::new("T-897: $who still holds the Docker lock after $WaitMinutes min; '$Action' was never started (nothing was changed). Run it again when that has finished.")
    }
    if (-not $Holder) { $Holder = Get-RunDockerLockHolderWords $Action }
    $note = Get-RunDockerLockNotePath $Name
    if ($note) { try {
        New-Item -ItemType Directory -Force -Path (Split-Path $note -Parent) | Out-Null
        @{ holder = $Holder; action = $Action; since = (Get-Date).ToString('o'); pid = $PID } | ConvertTo-Json -Compress |
            Set-Content -LiteralPath $note -Encoding ascii
    } catch { Write-Host "T-3796: could not write the lock note $note ($($_.Exception.Message)); a waiter will not see who holds the lock" -ForegroundColor Yellow } }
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
    $lock = New-MmMutex $Name
    $held = $false
    try { $held = $lock.WaitOne([TimeSpan]::FromMinutes($WaitMinutes)) } catch [System.Threading.AbandonedMutexException] { $held = $true }
    if (-not $held) {
        $lock.Dispose()
        throw "T-3084: a copy to the external drive is still running after $WaitMinutes min; '$Action' was not started across it. Run it again when that copy has finished."
    }
    return $lock
}
