# T-897: two Run-Docker actions serialize on the machine-wide lock. Uses a test-only mutex name, so it never blocks a
# real deploy. Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-RunDockerLock.ps1
# T-3796: a timed-out wait is a System.TimeoutException that names the holder from its note (what, since when, process),
# and Run-Docker.ps1 turns it into its own exit code ($RunDockerLockTimeoutExit) with one line, before anything changed.
# Every child starts in a local temp folder (the gate may run this from a UNC working folder: scripts/win-script-tests.sh).
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\RunDockerLock.ps1')
$name = "Global\MarketMind-RunDocker-test-$PID"
$lockFile = (Resolve-Path (Join-Path $PSScriptRoot '..\RunDockerLock.ps1')).Path
$rd = (Resolve-Path (Join-Path $PSScriptRoot '..\Run-Docker.ps1')).Path
$work = Join-Path ([System.IO.Path]::GetTempPath()) "mm-t3796-lock-$PID"
New-Item -ItemType Directory -Force -Path $work | Out-Null
$env:MM_LOCK_NOTE_DIR = Join-Path $work 'notes'   # inherited by the children: the notes stay in this test's folder
$ready = Join-Path $work 'holder.ready'
$failures = @()
# a test-only lock name gets no note unless MM_LOCK_NOTE_DIR says where; the real name has its machine-wide folder
$saved = $env:MM_LOCK_NOTE_DIR; Remove-Item Env:\MM_LOCK_NOTE_DIR
if (Get-RunDockerLockNotePath $name) { $failures += 'a test-only lock name wrote a note outside MM_LOCK_NOTE_DIR' }
if ((Get-RunDockerLockNotePath 'Global\MarketMind-RunDocker') -notlike "$env:ProgramData\MarketMind\locks\*") { $failures += 'the machine-wide lock has no note path under ProgramData' }
$env:MM_LOCK_NOTE_DIR = $saved
$holder = Start-Process powershell -PassThru -WindowStyle Hidden -WorkingDirectory $work -ArgumentList @('-NoProfile', '-Command',
    ". '$lockFile'; `$l = Enter-RunDockerLock -Action snapshot -WaitMinutes 0.05 -Name '$name'; Set-Content -LiteralPath '$ready' -Value ok; Start-Sleep -Seconds 25")
try {
    $deadline = (Get-Date).AddSeconds(20)
    while (-not (Test-Path -LiteralPath $ready) -and (Get-Date) -lt $deadline -and -not $holder.HasExited) { Start-Sleep -Milliseconds 100 }
    if (-not (Test-Path -LiteralPath $ready)) { throw 'the lock holder never took the lock' }
    $h = Get-RunDockerLockHolder -Name $name
    if (-not $h -or $h.Holder -ne 'the nightly snapshot' -or $h.Pid -ne $holder.Id -or -not $h.Running) { $failures += "the holder's note is wrong: $($h | ConvertTo-Json -Compress)" }
    # a second caller times out with a TimeoutException naming the holder; nothing ran in parallel
    try { $null = Enter-RunDockerLock -Action second -WaitMinutes 0.03 -Name $name; $failures += 'a second caller got the lock while the first held it' }
    catch [System.TimeoutException] {
        $m = $_.Exception.Message
        if ($m -notmatch "^T-897: the nightly snapshot \(since \d\d:\d\d, \d+ min ago, process $($holder.Id)\) still holds the Docker lock after 0.03 min; 'second' was never started") { $failures += "the timeout does not name the holder: $m" }
    }
    catch { $failures += "a timed-out wait is not a TimeoutException: $($_.Exception.GetType().FullName) $($_.Exception.Message)" }
    # Run-Docker.ps1 as the deploy runs it (a child process with -File): its own exit code and one line, before any work
    $out = Join-Path $work 'rd.out'
    $p = Start-Process powershell -PassThru -Wait -NoNewWindow -WorkingDirectory $work -RedirectStandardOutput $out -RedirectStandardError (Join-Path $work 'rd.err') -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $rd, '-Action', 'up', '-Now', '2026-10-24T10:00:00+05:30',
        '-Ref', 'not-a-commit-t3796', '-LockName', $name, '-LockWaitMinutes', '0.03')
    $text = Get-Content -LiteralPath $out -Raw -ErrorAction SilentlyContinue
    if ($p.ExitCode -ne $RunDockerLockTimeoutExit) { $failures += "Run-Docker exit $($p.ExitCode), not $RunDockerLockTimeoutExit, on a timed-out lock wait: $text $(Get-Content -LiteralPath (Join-Path $work 'rd.err') -Raw -ErrorAction SilentlyContinue)" }
    if ($text -notmatch "LOCK WAIT TIMED OUT: T-897: the nightly snapshot \(since \d\d:\d\d, \d+ min ago, process $($holder.Id)\) still holds the Docker lock after 0.03 min; 'up' was never started \(nothing was changed\)") { $failures += "Run-Docker's line does not say who holds the lock: $text" }
    if ($text -match 'Could not identify the committed source revision') { $failures += 'Run-Docker went on past the lock wait' }
    # a waiting caller gets the lock once the holder exits, and its own note replaces the holder's
    $third = $null
    try { $third = Enter-RunDockerLock -Action up -WaitMinutes 0.5 -Name $name -Holder 'a deploy, rollback or hotfix (Run-Docker up of abc12345)' } catch { $failures += "a waiting caller did not get the lock after the holder exited: $($_.Exception.Message)" }
    if ($third) {
        $h = Get-RunDockerLockHolder -Name $name
        if ($h.Holder -ne 'a deploy, rollback or hotfix (Run-Docker up of abc12345)' -or $h.Pid -ne $PID) { $failures += "the new holder's note is wrong: $($h | ConvertTo-Json -Compress)" }
        $third.ReleaseMutex(); $third.Dispose()
    }
    # a note whose process is gone names no one
    if ((Format-RunDockerLockHolder @{ Holder = 'x'; Since = (Get-Date); Pid = 1; Running = $false }) -notlike 'another Run-Docker*') { $failures += 'a dead holder is still named' }
} finally {
    if (-not $holder.HasExited) { $holder.Kill() }
    $holder.WaitForExit()
    Remove-Item Env:\MM_LOCK_NOTE_DIR -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: the lock refuses a parallel caller, names its holder on a timeout (Run-Docker exit 75, nothing started) and admits a waiting one after release' -ForegroundColor Green
