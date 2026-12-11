# T-897: two Run-Docker actions serialize on the machine-wide lock. Uses a test-only mutex name, so it never blocks a
# real deploy. Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-RunDockerLock.ps1
# T-3796: a timed-out wait is a System.TimeoutException that names the holder from its note (what, since when, process),
# and Run-Docker.ps1 turns it into its own exit code ($RunDockerLockTimeoutExit) with one line, before anything changed.
# Every child starts in a local temp folder (the gate may run this from a UNC working folder: scripts/win-script-tests.sh).
$env:MM_TEST_CLOCK = '1'   # T-3802 review S1: -Now (and --now) is a test clock, honoured only under MM_TEST_CLOCK=1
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
    try { $third = Enter-RunDockerLock -Action up -WaitMinutes 0.5 -Name $name -Holder 'a deploy or rollback (Run-Docker up of abc12345)' } catch { $failures += "a waiting caller did not get the lock after the holder exited: $($_.Exception.Message)" }
    if ($third) {
        $h = Get-RunDockerLockHolder -Name $name
        if ($h.Holder -ne 'a deploy or rollback (Run-Docker up of abc12345)' -or $h.Pid -ne $PID) { $failures += "the new holder's note is wrong: $($h | ConvertTo-Json -Compress)" }
        $third.ReleaseMutex(); $third.Dispose()
    }
    # a note whose process is gone names no one
    if ((Format-RunDockerLockHolder @{ Holder = 'x'; Since = (Get-Date); Pid = 1; Running = $false }) -notlike 'another Run-Docker*') { $failures += 'a dead holder is still named' }

    # T-3802 review B1: the session hold is read again after the lock wait. A deploy (or a collector deploy) started at
    # 08:10 on a trading day behind a holder that lets go at 08:20 never starts (exit 75, nothing changed); with the clock
    # still before 08:15 it goes on. The clock is a file the holder moves while Run-Docker waits (MM_NOW_FILE, tests only).
    $clock = Join-Path $work 'clock.txt'
    $env:MM_NOW_FILE = $clock
    # (the collector under a test clock is refused outright, second review: its re-check is the probe below)
    foreach ($case in @(@('up', '2026-10-23T08:20:00+05:30', $true), @('up', '2026-10-23T08:12:00+05:30', $false))) {
        $act, $after, $opens = $case
        Set-Content -LiteralPath $clock -Value '2026-10-23T08:10:00+05:30' -Encoding ascii
        $name2 = "Global\MarketMind-RunDocker-t3802-$PID-$act-$($after.Substring(11, 5) -replace ':', '')"
        $ready2 = Join-Path $work "ready2-$act.txt"; Remove-Item -LiteralPath $ready2 -ErrorAction SilentlyContinue
        $h2 = Start-Process powershell -PassThru -WindowStyle Hidden -WorkingDirectory $work -ArgumentList @('-NoProfile', '-Command',
            ". '$lockFile'; `$l = Enter-RunDockerLock -Action snapshot -WaitMinutes 0.05 -Name '$name2'; Set-Content -LiteralPath '$ready2' -Value ok; Start-Sleep -Seconds 6; Set-Content -LiteralPath '$clock' -Value '$after' -Encoding ascii; Start-Sleep -Milliseconds 300")
        $deadline = (Get-Date).AddSeconds(20)
        while (-not (Test-Path -LiteralPath $ready2) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 100 }
        $out2 = Join-Path $work "rd2-$act.out"
        $p2 = Start-Process powershell -PassThru -Wait -NoNewWindow -WorkingDirectory $work -RedirectStandardOutput $out2 -RedirectStandardError (Join-Path $work "rd2-$act.err") -ArgumentList @(
            '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $rd, '-Action', $act, '-Ref', 'not-a-commit-t3802', '-LockName', $name2, '-LockWaitMinutes', '0.5')
        $h2.WaitForExit()
        $t2 = "$(Get-Content -LiteralPath $out2 -Raw -ErrorAction SilentlyContinue)$(Get-Content -LiteralPath (Join-Path $work "rd2-$act.err") -Raw -ErrorAction SilentlyContinue)"
        if ($opens) {
            if ($p2.ExitCode -ne $RunDockerLockTimeoutExit -or $t2 -notmatch "SESSION OPENED: the session hold began \(08:20 IST.*while it waited for the Docker lock; '$act' was never started \(nothing was changed\)") { $failures += "$act crossing 08:15 during the lock wait: exit $($p2.ExitCode), $t2" }
            if ($act -eq 'feed-up' -and $t2 -notmatch 'The collector changes after') { $failures += "the collector's never-started line does not say when it may change: $t2" }
        } elseif ($p2.ExitCode -eq $RunDockerLockTimeoutExit -or $t2 -match 'SESSION OPENED' -or $t2 -notmatch 'Needed a single revision') {
            $failures += "$act still before 08:15 after the wait must go on (to the fake commit's refusal): exit $($p2.ExitCode), $t2"
        }
    }
    Remove-Item Env:\MM_NOW_FILE -ErrorAction SilentlyContinue

    # ... and once more right before the containers change (after a long build): the same function, on a held hold
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($rd, [ref]$null, [ref]$null)
    $fn = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Assert-MmSessionUnchanged' }, $true)
    $probe = Join-Path $work 'probe.ps1'
    Set-Content -LiteralPath $probe -Encoding utf8 -Value @(
        '$Stack = ''prod''; $StartOnly = $false; $AllowInSession = $false; $Now = ''''; $RunDockerLockTimeoutExit = 75; $maintenance = $null'
        '$script:SessionAtStart = $false; $Action = $args[0]; $StackEnv = @{ image_tag = ''prod'' }'
        '$script:TagsBefore = @{ web = ''sha256:aaa''; ideas = '''' }'
        'function docker { Add-Content -LiteralPath $env:MM_PROBE_DOCKER -Value ($args -join '' '') }'
        'function Get-ChangeFreezeHold { [pscustomobject]@{ Held = $true; Clock = ''09:40''; Start = ''08:15''; End = ''15:45''; Day = ''2026-10-23'' } }'
        'function Get-CollectorDeployHold { Get-ChangeFreezeHold }'
        'function Get-DeployHold { Get-ChangeFreezeHold }'
        $fn.Extent.Text
        'Assert-MmSessionUnchanged ''while it built''; exit 0')
    foreach ($act in @('up', 'feed-up', 'down')) {
        $env:MM_PROBE_DOCKER = Join-Path $work "probe-docker-$act.txt"
        $o = & powershell -NoProfile -ExecutionPolicy Bypass -File $probe $act 2>&1 | Out-String
        if ($LASTEXITCODE -ne 75 -or $o -notmatch "while it built; '$act' was never started") { $failures += "a session that opened during the build did not stop $act ($LASTEXITCODE): $o" }
        # second review: the :prod tag a build or reuse moved is put back, so "nothing was changed" is true
        $dockerCalls = @(Get-Content -LiteralPath $env:MM_PROBE_DOCKER -ErrorAction SilentlyContinue)
        if (($dockerCalls -join ' | ') -ne 'tag sha256:aaa marketmind/web:prod') { $failures += "the image tags were not put back on $act ($($dockerCalls -join ' | '))" }
    }
    Remove-Item Env:\MM_PROBE_DOCKER -ErrorAction SilentlyContinue
    # second review: the collector is never changed under a test clock, whatever lock name the caller passes
    $out3 = Join-Path $work 'rd3.out'
    $p3 = Start-Process powershell -PassThru -Wait -NoNewWindow -WorkingDirectory $work -RedirectStandardOutput $out3 -RedirectStandardError (Join-Path $work 'rd3.err') -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $rd, '-Action', 'feed-up', '-Ref', 'not-a-commit-t3802', '-LockName', "$name-feed", '-LockWaitMinutes', '0.02')
    $t3 = "$(Get-Content -LiteralPath $out3 -Raw -ErrorAction SilentlyContinue)$(Get-Content -LiteralPath (Join-Path $work 'rd3.err') -Raw -ErrorAction SilentlyContinue)"
    if ($p3.ExitCode -eq 0 -or $t3 -notmatch 'the collector is never changed under a test clock') { $failures += "feed-up under MM_TEST_CLOCK=1 with a test lock was not refused ($($p3.ExitCode)): $t3" }
    $rdText = Get-Content -LiteralPath $rd -Raw
    $atUp = $rdText.IndexOf("Assert-MmSessionUnchanged 'while it built'")
    if ($atUp -lt 0 -or $atUp -gt $rdText.IndexOf('if (-not $skipCompose) { & docker @dockerArgs; $composeExit = $LASTEXITCODE }')) { $failures += 'the build-time check is not right before compose up' }
} finally {
    if (-not $holder.HasExited) { $holder.Kill() }
    $holder.WaitForExit()
    Remove-Item Env:\MM_LOCK_NOTE_DIR -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: the lock refuses a parallel caller, names its holder on a timeout (Run-Docker exit 75, nothing started) and admits a waiting one after release' -ForegroundColor Green
