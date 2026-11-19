# T-1649: the Operations database is compacted only right after a VERIFIED nightly snapshot, never inside market hours,
# and with the safe container shape (no network, service user, the orchestrator-state volume, the data-volumes.json
# thresholds). Stub Run-Docker and stub compaction scripts, temp folders only; no docker runs.
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-NightlyCompact.ps1
$env:MM_TEST_CLOCK = '1'   # T-3802 review S1: -Now (and --now) is a test clock, honoured only under MM_TEST_CLOCK=1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$nightly = Join-Path $root 'deploy\docker\Nightly-Snapshot.ps1'
$compact = Join-Path $root 'deploy\docker\Nightly-Compact.ps1'
$calendar = Join-Path $root 'core\config\market_calendar.json'
$base = Join-Path ([System.IO.Path]::GetTempPath()) ("mm-t1649-" + [guid]::NewGuid().ToString('N'))
$failures = @()
function Check([bool]$Condition, [string]$Message) { if (-not $Condition) { $script:failures += $Message } }
$weekend = '2026-10-24T23:00:00Z'      # Sunday 04:30 IST: outside every hold
$session = '2026-10-23T05:00:00Z'      # Friday 10:30 IST, a trading day

function New-Stubs([string]$Dir, [bool]$Drilled) {
    $snap = Join-Path $Dir 'snapshots'
    New-Item -ItemType Directory -Path $snap -Force | Out-Null
    $drill = if ($Drilled) { "Set-Content -LiteralPath (Join-Path `$dir 'DRILL_OK') -Value '{}'" } else { '' }
    Set-Content -LiteralPath (Join-Path $Dir 'rd.ps1') -Encoding utf8 -Value @"
param([string]`$Action, [switch]`$NoBuild)
`$dir = Join-Path '$snap' '20261025-043000'
New-Item -ItemType Directory -Path `$dir -Force | Out-Null
Set-Content -LiteralPath (Join-Path `$dir 'COMPLETE') -Value 'done'
$drill
Set-Content -LiteralPath (Join-Path `$dir 'manifest.json') -Value '{"files": [{"path": "a"}], "databases": 1}'
exit 0
"@
    $marker = Join-Path $Dir 'compact-ran'
    # T-3556: the compaction and the external copy also write a stderr line first (as the drill stub below): under the old
    # 'Stop' + 2>&1 the step was cut off and logged with no exit code; now it runs on and its exit code judges it
    Set-Content -LiteralPath (Join-Path $Dir 'compact.ps1') -Encoding utf8 -Value @"
[Console]::Error.WriteLine('a warning on stderr')
Set-Content -LiteralPath '$marker' -Value 'ran'
Write-Output '{"ok": true, "action": "skip", "reason": "stub"}'
exit 0
"@
    # T-3028: the external-drive copy of the snapshot (Copy-BackupToDrive.ps1 stub): records its arguments
    $copyMarker = Join-Path $Dir 'copy-args'
    Set-Content -LiteralPath (Join-Path $Dir 'copy.ps1') -Encoding utf8 -Value @"
[Console]::Error.WriteLine('a warning on stderr')
Set-Content -LiteralPath '$copyMarker' -Value (`$args -join ' ')
Write-Output 'Copied and verified (stub)'
exit 0
"@
    # T-3541: the external restore drill's program (python stub): records its arguments, answers a receipt line.
    # 14 Nov 2026: it first writes a line to stderr, as Python's warnings and log lines do (and cmd.exe's UNC-folder
    # notice did in the gate): the drill must still run and be judged by its exit code, never stopped by that line
    $drillMarker = Join-Path $Dir 'drill-args'
    Set-Content -LiteralPath (Join-Path $Dir 'drill.cmd') -Encoding ascii -Value "@echo off`r`necho a warning on stderr 1>&2`r`necho %* > `"$drillMarker`"`r`nif `"%3`"==`"drill`" if not defined STUB_DRILL_PASS ( echo {`"ok`": false, `"problems`": [`"stub: not restored`"]} & exit /b 1 )`r`nif `"%3`"==`"drill`" ( echo {} > `"%~5\DRILL_OK`" & echo {`"ok`": true, `"files`": 2, `"databases`": 1} & exit /b 0 )`r`necho {`"ok`": true, `"copy`": `"stub`"}`r`nexit /b 0"
    return $snap
}
function Invoke-Nightly([string]$Dir, [string]$Snap, [string]$Drill = '', [string]$When = $weekend, [string]$Mirror = '', [string[]]$Extra = @()) {
    if (-not $Drill) { $Drill = Join-Path $Dir 'drill.cmd' }
    $more = @($Extra); if ($Mirror) { $more += @('-MirrorScript', $Mirror) }
    $null = & powershell -NoProfile -ExecutionPolicy Bypass -File $nightly -Now $When -SnapshotRoot $Snap -CalendarFile $calendar `
        -RunDockerScript (Join-Path $Dir 'rd.ps1') -CompactScript (Join-Path $Dir 'compact.ps1') -CopyScript (Join-Path $Dir 'copy.ps1') `
        -DrillCommand $Drill -RestoreRoot (Join-Path $Dir 'restore') @more 2>&1
    @(Get-Content -LiteralPath (Join-Path $Snap 'nightly.jsonl') | ForEach-Object { $_ | ConvertFrom-Json })
}

try {
    # 1. a verified snapshot -> the compaction runs and its JSON line is logged as a 'compact' event
    $d = Join-Path $base 'ok'; $s = New-Stubs $d $true
    $lines = Invoke-Nightly $d $s
    $c = @($lines | Where-Object { $_.event -eq 'compact' })
    Check (Test-Path -LiteralPath (Join-Path $d 'compact-ran')) 'verified snapshot: the compaction did not run'
    # T-3556: one place runs every after-snapshot child (Invoke-NightlyChild: 'Continue', restored in finally); no step
    # captures a child's 2>&1 on its own
    $ns = Get-Content -LiteralPath $nightly -Raw
    # 16 Nov 2026: every child gets its own hidden console (Invoke-MmHiddenChild), never the task's (0xC0000142 that night)
    Check (([regex]::Matches($ns, 'Invoke-NightlyChild -Row')).Count -eq 4 -and ([regex]::Matches($ns, '2>&1')).Count -eq 0 -and ([regex]::Matches($ns, 'Invoke-MmHiddenChild -Exe')).Count -eq 6) 'Nightly-Snapshot: a step starts a child outside Invoke-MmHiddenChild'
    Check ($c.Count -eq 1 -and $c[0].exit -eq 0 -and $c[0].detail -match '"action": "skip"') "compact line: $($c | ConvertTo-Json -Compress)"
    # T-3028: a verified snapshot is copied to the external drive (-Kind snapshot) and the run logs it
    $x = @($lines | Where-Object { $_.event -eq 'external_copy' })
    $copyArgs = if (Test-Path -LiteralPath (Join-Path $d 'copy-args')) { Get-Content -LiteralPath (Join-Path $d 'copy-args') -Raw } else { '' }
    Check ($copyArgs -match '-Kind snapshot' -and $copyArgs -match '-Target') "external copy args: $copyArgs"
    Check ($x.Count -eq 1 -and $x[0].exit -eq 0) "external_copy line: $($x | ConvertTo-Json -Compress)"
    # T-3541: then the restore drill of the copy on the external drive, every EXTERNAL_DRILL_EVERY_DAYS (ops.conf), logged
    $dr = @($lines | Where-Object { $_.event -eq 'external_drill' })
    $drillArgs = if (Test-Path -LiteralPath (Join-Path $d 'drill-args')) { Get-Content -LiteralPath (Join-Path $d 'drill-args') -Raw } else { '' }
    $every = ((Get-Content -LiteralPath (Join-Path $root 'deploy\ops.conf')) -match '^EXTERNAL_DRILL_EVERY_DAYS=') -replace '^EXTERNAL_DRILL_EVERY_DAYS=', ''
    Check ($drillArgs -match '-m data_backup.snapshot external-drill --target \S+ --every-days (\d+)' -and $Matches[1] -eq "$every") "external drill args: $drillArgs (every $every)"
    Check ($dr.Count -eq 1 -and $dr[0].exit -eq 0 -and $dr[0].detail -match '^restore drill passed: stub') "external_drill line: $($dr | ConvertTo-Json -Compress)"

    # 2. no DRILL_OK (snapshot not verified) -> no compaction: never rewrite the file without a fresh verified copy
    $d = Join-Path $base 'undrilled'; $s = New-Stubs $d $false
    $lines = Invoke-Nightly $d $s
    Check (-not (Test-Path -LiteralPath (Join-Path $d 'compact-ran'))) 'unverified snapshot: the compaction ran anyway'
    Check (@($lines | Where-Object { $_.event -eq 'compact' }).Count -eq 0) 'unverified snapshot: a compact line was logged'
    Check (-not (Test-Path -LiteralPath (Join-Path $d 'copy-args'))) 'unverified snapshot: it was copied to the external drive'

    $s2 = @($lines | Where-Object { $null -eq $_.event })[-1]
    Check ($s2.ok -eq $false -and $s2.written -eq $true -and $s2.drill_ok -eq $false -and $s2.drill_repair -match 'failed: stub: not restored') "a written snapshot whose drill fails again is recorded apart ($($s2 | ConvertTo-Json -Compress))"
    $inc = @(Get-Content -LiteralPath (Join-Path $s 'incidents.jsonl') -ErrorAction SilentlyContinue | ForEach-Object { $_ | ConvertFrom-Json })
    Check (@($inc | Where-Object { $_.step -eq 'snapshot' -and $_.detail -match 'was written but has no passed restore drill' }).Count -eq 1) 'a failed snapshot raises a plain incident'

    # 2b. 16 Nov 2026: the snapshot was written but its drill never ran (the task's console was gone): the drill is run
    # again here and, passed, the snapshot counts (old code: ok false, no compaction, no external copy)
    $d = Join-Path $base 'repaired'; $s = New-Stubs $d $false
    $env:STUB_DRILL_PASS = '1'
    try { $lines = Invoke-Nightly $d $s } finally { Remove-Item Env:\STUB_DRILL_PASS }
    $s3 = @($lines | Where-Object { $null -eq $_.event })[-1]
    Check ($s3.ok -eq $true -and $s3.drill_ok -eq $true -and $s3.drill_repair -match 'passed' -and (Test-Path -LiteralPath (Join-Path $s '20261025-043000\DRILL_OK'))) "a written snapshot gets its drill run again and passes ($($s3 | ConvertTo-Json -Compress))"
    Check (Test-Path -LiteralPath (Join-Path $d 'copy-args')) 'the repaired snapshot is copied to the external drive'

    # 2c. a step that cannot start (0xC0000142 on 16 Nov, an empty detail in the log): plain words and an incident
    $d = Join-Path $base 'nostart'; $s = New-Stubs $d $true
    $dead = Join-Path $d 'dead.cmd'; Set-Content -LiteralPath $dead -Encoding ascii -Value "@echo off`r`nexit /b -1073741502"
    $lines = Invoke-Nightly $d $s $dead
    $x2 = @($lines | Where-Object { $_.event -eq 'external_drill' })[-1]
    Check ($x2.exit -eq -1073741502 -and $x2.detail -match 'could not start') "a drill that cannot start is named in plain words ($($x2 | ConvertTo-Json -Compress))"
    $inc = @(Get-Content -LiteralPath (Join-Path $s 'incidents.jsonl') -ErrorAction SilentlyContinue | ForEach-Object { $_ | ConvertFrom-Json })
    Check (@($inc | Where-Object { $_.step -eq 'external_drill' -and $_.detail -match 'could not start' }).Count -eq 1) 'a failed external drill raises a plain incident'
    Check (@($lines | Where-Object { $null -eq $_.event })[-1].ok -eq $true) 'a failed drill of the external copy never fails the snapshot'
    # 2d. T-3809 (17 Nov 2026: the snapshot ended 06:44 IST, the external restore drill started 07:17 and ran on into the
    # session): every after-snapshot step is stopped when the market-hours hold begins (08:45 IST on a trading day) and
    # is recorded as waiting for the next night, not failed; the archive copy runs BEFORE the long drill, and the drill
    # is not even started when it cannot finish before the hold (review 17 Nov, S2).
    # Friday 23 Oct 2026 08:44:52 IST: 8 s before the hold; the archive-copy stub takes about 30 s (old code: 240 min limit)
    $d = Join-Path $base 'hold'; $s = New-Stubs $d $true
    $mirrorStub = Join-Path $d 'mirror.ps1'; Set-Content -LiteralPath $mirrorStub -Encoding utf8 -Value "ping -n 31 127.0.0.1 | Out-Null; Write-Output 'mirrored (stub)'; exit 0"
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $lines = Invoke-Nightly $d $s '' '2026-10-23T03:14:52Z' $mirrorStub
    $clock.Stop()
    $events = @($lines | Where-Object { $_.event } | ForEach-Object { $_.event })
    Check (($events -join ',') -eq 'compact,external_copy,mirror,external_drill') "the archive copy runs before the restore drill ($($events -join ','))"
    $held = @($lines | Where-Object { $_.event -eq 'mirror' })[-1]
    Check ($held.state -eq 'waiting' -and $held.detail -match 'market-hours hold began \(08:45 IST\)') "a step reaching the hold is stopped and waits for the next night ($($held | ConvertTo-Json -Compress))"
    Check ($clock.Elapsed.TotalSeconds -lt 28) "the step was not stopped at the hold (the run took $([int]$clock.Elapsed.TotalSeconds) s)"
    $dr = @($lines | Where-Object { $_.event -eq 'external_drill' })[-1]
    Check ($dr.state -eq 'waiting' -and $dr.detail -match '^not started: 0 min left .* needs at least 30 min; it runs the next night') "a drill with no time before the hold is not started ($($dr | ConvertTo-Json -Compress))"
    # the stub records the arguments of its last call: only the due check (--check) ran, never the restore
    Check ((Get-Content -LiteralPath (Join-Path $d 'drill-args') -Raw) -match '--check') 'the drill was started although it could not finish'
    $inc = @(Get-Content -LiteralPath (Join-Path $s 'incidents.jsonl') -ErrorAction SilentlyContinue | ForEach-Object { $_ | ConvertFrom-Json })
    Check (@($inc | Where-Object { $_.step -in 'external_drill', 'mirror' -and $_.level -ne 'alert' }).Count -eq 0) 'a step stopped at the hold raised a failure incident'
    # 2d'. S2: the same step waiting two nights in a row is act now (an ALERT incident), not a quiet wait
    Add-Content -LiteralPath (Join-Path $s 'nightly.jsonl') -Value '{"at":"2026-10-22T01:30:00Z","event":"mirror","exit":null,"state":"waiting","detail":"not run: hold"}' -Encoding utf8
    $null = Invoke-Nightly $d $s '' '2026-10-23T03:14:52Z' $mirrorStub
    $inc = @(Get-Content -LiteralPath (Join-Path $s 'incidents.jsonl') -ErrorAction SilentlyContinue | ForEach-Object { $_ | ConvertFrom-Json })
    Check (@($inc | Where-Object { $_.step -eq 'mirror' -and $_.level -eq 'alert' -and $_.detail -match '^ACT NOW: the market-data archive copy .* waited two nights in a row' }).Count -ge 1) "two nights waiting raised no act-now incident ($($inc | ConvertTo-Json -Compress))"
    # 2e. T-3809 / review B1: the task's time limit ends only its console host (conhost --headless, the script's parent;
    # 0x41306 on 17 Nov). The copies to the external drive still run; only the long drill waits for the next night.
    $d = Join-Path $base 'ended'; $s = New-Stubs $d $true
    $mirrorStub = Join-Path $d 'mirror.ps1'; Set-Content -LiteralPath $mirrorStub -Encoding utf8 -Value "Set-Content -LiteralPath '$(Join-Path $d 'mirror-ran')' -Value ran; Write-Output 'mirrored (stub)'; exit 0"
    $evName = 'mm-t3809-' + [guid]::NewGuid().ToString('N')
    $rd = Get-Content -LiteralPath (Join-Path $d 'rd.ps1') -Raw
    $rd = $rd.Replace('exit 0', "`$me = Get-CimInstance Win32_Process -Filter `"ProcessId=`$PID`"; `$nightlyPid = `$me.ParentProcessId`r`n`$hostPid = (Get-CimInstance Win32_Process -Filter `"ProcessId=`$nightlyPid`").ParentProcessId`r`n[Threading.EventWaitHandle]::OpenExisting('$evName').Set() | Out-Null`r`nWait-Process -Id `$hostPid -ErrorAction SilentlyContinue`r`nexit 0")
    Set-Content -LiteralPath (Join-Path $d 'rd-ended.ps1') -Encoding utf8 -Value $rd
    $ev = New-Object Threading.EventWaitHandle($false, 'ManualReset', $evName)
    $a = "--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$nightly`" -Now $weekend -SnapshotRoot `"$s`" -CalendarFile `"$calendar`" -RunDockerScript `"$(Join-Path $d 'rd-ended.ps1')`" -CompactScript `"$(Join-Path $d 'compact.ps1')`" -CopyScript `"$(Join-Path $d 'copy.ps1')`" -DrillCommand `"$(Join-Path $d 'drill.cmd')`" -RestoreRoot `"$(Join-Path $d 'restore')`" -MirrorScript `"$mirrorStub`""
    $hostProc = Start-Process -FilePath 'conhost.exe' -ArgumentList $a -PassThru
    $signalled = $ev.WaitOne(120000)
    $nightlyProc = @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { "$($_.CommandLine)".Contains($s) -and "$($_.CommandLine)".Contains('Nightly-Snapshot') })
    Stop-Process -Id $hostProc.Id -Force   # what the task's time limit does
    foreach ($o in $nightlyProc) { try { [void](Get-Process -Id $o.ProcessId -ErrorAction Stop).WaitForExit(120000) } catch { } }   # ended already: nothing to wait for
    $lines = @(Get-Content -LiteralPath (Join-Path $s 'nightly.jsonl') | ForEach-Object { $_ | ConvertFrom-Json })
    $byEvent = @{}; foreach ($l in @($lines | Where-Object { $_.event })) { $byEvent[$l.event] = $l }
    Check ($signalled -and $nightlyProc.Count -eq 1) "the ended-host run did not start (signalled $signalled, $($nightlyProc.Count) process)"
    Check ((Test-Path -LiteralPath (Join-Path $d 'copy-args')) -and $byEvent['external_copy'].exit -eq 0) "the copy to the external drive must run after the console host is gone ($($byEvent['external_copy'] | ConvertTo-Json -Compress))"
    Check ((Test-Path -LiteralPath (Join-Path $d 'mirror-ran')) -and $byEvent['mirror'].exit -eq 0) 'the archive copy must run after the console host is gone'
    Check ($byEvent['external_drill'].state -eq 'waiting' -and $byEvent['external_drill'].detail -match 'scheduled task was ended') "only the long drill waits once the task was ended ($($byEvent['external_drill'] | ConvertTo-Json -Compress))"
    # 2f. Review S1: no Python answers the hold rule (16 Nov: children could not start): a failed night with an ALERT
    # incident, never a quiet "skipped" (old code: exit 0 and a skipped line, no incident)
    $d = Join-Path $base 'nopython'; $s = New-Stubs $d $true
    $env:MM_HOLD_PYTHON = 'none'
    try { $null = & powershell -NoProfile -ExecutionPolicy Bypass -File $nightly -Now $weekend -SnapshotRoot $s -CalendarFile $calendar -RunDockerScript (Join-Path $d 'rd.ps1') -HoldRetrySeconds 0 2>&1; $code = $LASTEXITCODE }
    finally { Remove-Item Env:\MM_HOLD_PYTHON }
    $row = @(Get-Content -LiteralPath (Join-Path $s 'nightly.jsonl') | ForEach-Object { $_ | ConvertFrom-Json })[-1]
    $inc = @(Get-Content -LiteralPath (Join-Path $s 'incidents.jsonl') -ErrorAction SilentlyContinue | ForEach-Object { $_ | ConvertFrom-Json })
    Check ($code -eq 1 -and $row.ok -eq $false -and $row.reason -match 'market hours could not be told') "no Python: not a failed night ($code, $($row | ConvertTo-Json -Compress))"
    Check (@($inc | Where-Object { $_.step -eq 'hold' -and $_.level -eq 'alert' }).Count -eq 1) 'no Python: no alert incident'
    # 2f'. Review (2nd): the MM_HOLD_PYTHON hook works only under the test clock (old code: in production too), and a
    # hold answer that hangs is stopped after 60 s and read as "no Python could answer" (old code: waited for ever)
    $mmh = Join-Path $root 'deploy\docker\MarketHoursHold.ps1'
    $probe = "`$env:MM_HOLD_PYTHON = 'none'; Remove-Item Env:\MM_TEST_CLOCK -ErrorAction SilentlyContinue; . '$mmh'; (Get-MmPythonCandidates).Count"
    $count = [int](& powershell -NoProfile -ExecutionPolicy Bypass -Command $probe | Select-Object -Last 1)
    Check ($count -ge 1) "MM_HOLD_PYTHON was honoured without MM_TEST_CLOCK=1 ($count candidates)"
    $hang = Join-Path $base 'hang.cmd'; Set-Content -LiteralPath $hang -Encoding ascii -Value "@echo off`r`nping -n 120 127.0.0.1 >nul`r`necho {}"
    $env:MM_HOLD_PYTHON = $hang
    $clock = [Diagnostics.Stopwatch]::StartNew()
    try { $hold = & powershell -NoProfile -ExecutionPolicy Bypass -Command ". '$mmh'; (Get-MarketHoursHold -CalendarFile '$calendar').Calendar" | Select-Object -Last 1 }
    finally { Remove-Item Env:\MM_HOLD_PYTHON }
    $clock.Stop()
    Check ("$hold" -like 'no Python*' -and $clock.Elapsed.TotalSeconds -lt 100) "a hung hold answer was not stopped after 60 s ($hold, $([int]$clock.Elapsed.TotalSeconds) s)"
    # 2g. Review B1: the registered task's limit shorter than a run needs (the last snapshots' length + an hour): one
    # ALERT incident with the command that fixes it; the copy to the external drive still runs
    $d = Join-Path $base 'limit'; $s = New-Stubs $d $true
    Set-Content -LiteralPath (Join-Path $s 'nightly.jsonl') -Encoding utf8 -Value '{"at":"2026-10-20T23:00:00Z","seconds":8048,"ok":true,"snapshot":"x","exit":0}'
    $lines = Invoke-Nightly $d $s '' $weekend '' @('-TaskLimitMinutes', '120')
    $inc = @(Get-Content -LiteralPath (Join-Path $s 'incidents.jsonl') -ErrorAction SilentlyContinue | ForEach-Object { $_ | ConvertFrom-Json })
    Check (@($inc | Where-Object { $_.step -eq 'task_limit' -and $_.level -eq 'alert' -and $_.detail -match 'may run 120 min, but a run needs about 375 min' -and $_.detail -match 'Install-NightlySnapshot.ps1' }).Count -eq 1) "a short task limit raised no alert ($($inc | ConvertTo-Json -Compress))"
    Check (@($lines | Where-Object { $_.event -eq 'external_copy' -and $_.exit -eq 0 }).Count -eq 1) 'a short task limit stopped the copy to the external drive'
    $d = Join-Path $base 'limit-ok'; $s = New-Stubs $d $true
    Set-Content -LiteralPath (Join-Path $s 'nightly.jsonl') -Encoding utf8 -Value '{"at":"2026-10-20T23:00:00Z","seconds":8048,"ok":true,"snapshot":"x","exit":0}'
    $null = Invoke-Nightly $d $s '' $weekend '' @('-TaskLimitMinutes', '480')
    Check (-not (Test-Path -LiteralPath (Join-Path $s 'incidents.jsonl'))) 'a long enough task limit raised an incident'
    # 2h. Review 17 Nov (2nd): a drill that is not due is a good night, asked BEFORE the time-left check (old code: "not
    # started" every weekday night, then a false two-nights ALERT); Friday 23 Oct 08:44:52 IST, 8 s before the hold
    $d = Join-Path $base 'notdue'; $s = New-Stubs $d $true
    $ran = Join-Path $d 'drill-ran'
    $notDue = Join-Path $d 'notdue.cmd'
    Set-Content -LiteralPath $notDue -Encoding ascii -Value "@echo off`r`necho %* | findstr /C:`"--check`" >nul && (echo {`"ok`": null, `"skipped`": `"the last drill passed on 2026-10-21; the next one is due after 7 days`"} & exit /b 0)`r`necho ran > `"$ran`"`r`nexit /b 0"
    Add-Content -LiteralPath (Join-Path $s 'nightly.jsonl') -Encoding utf8 -Value '{"at":"2026-10-21T01:30:00Z","event":"external_drill","exit":null,"state":"waiting","detail":"not started: 75 min left"}'
    Add-Content -LiteralPath (Join-Path $s 'nightly.jsonl') -Encoding utf8 -Value '{"at":"2026-10-22T01:30:00Z","event":"external_drill","exit":null,"state":"waiting","detail":"not started: 75 min left"}'
    $lines = Invoke-Nightly $d $s $notDue '2026-10-23T03:14:52Z'
    $dr = @($lines | Where-Object { $_.event -eq 'external_drill' })[-1]
    Check ($dr.exit -eq 0 -and $dr.detail -match '^not run: the last drill passed' -and -not (Test-Path -LiteralPath $ran)) "a drill that is not due is not a good night ($($dr | ConvertTo-Json -Compress))"
    $inc = @(Get-Content -LiteralPath (Join-Path $s 'incidents.jsonl') -ErrorAction SilentlyContinue | ForEach-Object { $_ | ConvertFrom-Json })
    Check (@($inc | Where-Object { $_.step -eq 'external_drill' }).Count -eq 0) "a not-due drill after two waiting nights raised an alert ($($inc | ConvertTo-Json -Compress))"
    # 2i. the drive not connected is never good: with the last passed drill 12 days old it is an ALERT
    $d = Join-Path $base 'unplugged'; $s = New-Stubs $d $true
    $gone = Join-Path $d 'gone.cmd'
    Set-Content -LiteralPath $gone -Encoding ascii -Value "@echo off`r`necho {`"ok`": null, `"skipped`": `"E:\\MarketMind-Backups is not connected`"}`r`nexit /b 0"
    Add-Content -LiteralPath (Join-Path $s 'nightly.jsonl') -Encoding utf8 -Value '{"at":"2026-10-12T23:00:00Z","event":"external_drill","exit":0,"detail":"restore drill passed: stub"}'
    $lines = Invoke-Nightly $d $s $gone
    $dr = @($lines | Where-Object { $_.event -eq 'external_drill' })[-1]
    Check ($dr.state -eq 'waiting' -and $dr.detail -match 'is not connected') "an unplugged drive read as a good drill night ($($dr | ConvertTo-Json -Compress))"
    $inc = @(Get-Content -LiteralPath (Join-Path $s 'incidents.jsonl') -ErrorAction SilentlyContinue | ForEach-Object { $_ | ConvertFrom-Json })
    Check (@($inc | Where-Object { $_.step -eq 'external_drill' -and $_.level -eq 'alert' -and $_.detail -match 'did not succeed' }).Count -eq 1) "an unplugged drive for 12 days raised no drill alert ($($inc | ConvertTo-Json -Compress))"
    # 2j. T-3789 (19 Nov 2026: "not started: 113 min left ... it needs about 180 min" every weekday night, so the restore
    # from the drive was never proven): the drill is done in parts. It starts with the time there is (a run after the
    # day's hold is capped by the NEXT morning's hold, asked by --day: Thursday 22 Oct 23:55 IST, the next hold Fri
    # 08:45, 8 h 50 min), is told that time less 10 min, and a drill "in progress" waits: never failed, never good
    $d = Join-Path $base 'nextmorning'; $s = New-Stubs $d $true
    Add-Content -LiteralPath (Join-Path $s 'nightly.jsonl') -Encoding utf8 -Value '{"at":"2026-10-17T23:00:00Z","event":"external_drill","exit":0,"seconds":39600,"detail":"restore drill passed: stub"}'
    $lines = Invoke-Nightly $d $s '' '2026-10-22T18:25:00Z'
    $dr = @($lines | Where-Object { $_.event -eq 'external_drill' })[-1]
    $drillArgs = Get-Content -LiteralPath (Join-Path $d 'drill-args') -Raw
    Check ($dr.exit -eq 0 -and $dr.detail -match '^restore drill passed' -and $drillArgs -match '--budget-minutes 5[12]\d\b') "the drill did not start with the time before the next hold as its budget ($drillArgs; $($dr | ConvertTo-Json -Compress))"
    $d = Join-Path $base 'inprogress'; $s = New-Stubs $d $true
    $part = Join-Path $d 'part.cmd'
    Set-Content -LiteralPath $part -Encoding ascii -Value "@echo off`r`necho %* | findstr /C:`"--check`" >nul && (echo {`"due`": true} & exit /b 0)`r`necho {`"ok`": null, `"skipped`": `"in progress: 4 of 10 parts restored and verified; stopped before jobs-state: market hours; the next run continues with the same copies`", `"continues`": {`"copies`": [`"x`"], `"done`": []}}`r`nexit /b 0"
    $lines = Invoke-Nightly $d $s $part
    $dr = @($lines | Where-Object { $_.event -eq 'external_drill' })[-1]
    Check ($dr.state -eq 'waiting' -and $null -eq $dr.exit -and $dr.detail -match '^restore drill in progress: 4 of 10 parts') "a drill in progress is not a waiting row in plain words ($($dr | ConvertTo-Json -Compress))"
    $inc = @(Get-Content -LiteralPath (Join-Path $s 'incidents.jsonl') -ErrorAction SilentlyContinue | ForEach-Object { $_ | ConvertFrom-Json })
    Check (@($inc | Where-Object { $_.step -eq 'external_drill' -and $_.detail -match 'failed' }).Count -eq 0) "a drill in progress raised a failure incident ($($inc | ConvertTo-Json -Compress))"
    # 3. Nightly-Compact refuses inside market hours and runs no docker
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $compact -Now $session -CalendarFile $calendar -Image 'stub:never' 2>&1 | ForEach-Object { "$_" }
    Check ($LASTEXITCODE -eq 0 -and (($out -join ' ') -match 'market hours')) "in session: $($out -join ' ')"

    # 4. the container shape and thresholds (dry run: the command, not docker)
    $spec = (Get-Content -LiteralPath (Join-Path $root 'deploy\docker\data-volumes.json') -Raw | ConvertFrom-Json).compaction
    $cmd = (& powershell -NoProfile -ExecutionPolicy Bypass -File $compact -Now $weekend -CalendarFile $calendar -Image 'stub:img' -Prefix 'mm-test' -DryRun 2>&1 | ForEach-Object { "$_" }) -join ' '
    foreach ($want in @('--network none', '--user 10001:10001', "-v mm-test-$($spec.volume):/v stub:img", 'nice -n 19 ionice -c 3',
                        'python -m shared.observability.compaction', "--db /v/$($spec.database)", "--tmp /v/$($spec.tmp)",
                        "--min-free-mb $($spec.min_free_mb)", "--min-free-ratio $($spec.min_free_ratio)")) {
        Check ($cmd.Contains($want)) "dry run lacks '$want': $cmd"
    }
    # T-3028: each extra database of "compaction".also gets the same container shape on its own volume
    foreach ($extra in @($spec.also)) {
        Check ($cmd.Contains("-v mm-test-$($extra.volume):/v stub:img") -and $cmd.Contains("--db /v/$($extra.database)")) "dry run lacks $($extra.database): $cmd"
    }
    Check (@($spec.also | Where-Object { $_.database -eq 'snapshots.db' -and $_.volume -eq 'insight-data-state' }).Count -eq 1) 'snapshots.db is compacted after its 5-session prune'
} finally {
    if (Test-Path -LiteralPath $base) { Remove-Item -LiteralPath $base -Recurse -Force }   # this test's own temp folder
}
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: the Operations database is compacted only after a verified snapshot, off-market, in the safe container shape'
exit 0
