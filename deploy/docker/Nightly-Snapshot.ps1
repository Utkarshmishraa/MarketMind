#Requires -Version 5.1
<#
.SYNOPSIS
  T-814 (owner approval 15 Oct 2026; T-810 RPO 24 h): the nightly consistent snapshot of the Docker data root.
  Runs Run-Docker.ps1 -Action snapshot -NoBuild (snapshot inside the Docker VM with the running image, then the
  restore drill) and appends one result line to local-data\snapshots\nightly.jsonl. Copy-only: it never deletes or
  prunes a snapshot (owner, 15 Oct: D: keeps everything and is cleaned up by hand; the watchdog's disk guard warns).
  Never touches Kite, orders or secrets (secrets are left out of the snapshot).

  T-989: Windows runs a missed 04:30 task when the laptop wakes (-StartWhenAvailable). Started inside 08:45-15:45 IST
  on a trading day, the snapshot would load the live machine's disk during the session, so the script then takes no
  snapshot, appends a "skipped" line to nightly.jsonl and exits 0; the next night's 04:30 run takes it. Trading days
  come from core\config\market_calendar.json (the NSE holiday list the batch scheduler uses): a weekday that is not a
  listed holiday. A calendar that is missing, unreadable or for another year counts every weekday as a trading day
  (fail safe, as shared.session's UNKNOWN). -Now, -SnapshotRoot, -CalendarFile and -RunDockerScript exist for the
  fixed-clock test (deploy\docker\tests\Test-NightlySnapshotHold.ps1).

  T-1066 (owner 19 Oct): after the snapshot, Mirror-Archive.ps1 copies the finished Kite-data archive days (the 16:45
  kite_archive batch job's outbox) to the external drive, verifies their checksums and records each verified day with a
  receipt (T-3028: the day stays on D: as the compressed archive), and one "mirror" line is appended to nightly.jsonl.
  T-3028: after a VERIFIED snapshot, Copy-BackupToDrive.ps1 -Kind snapshot copies it to the external drive (one
  "external_copy" line); the separate clean-up step deletes older snapshots on D: only once that copy exists. A missing drive or a failed copy never fails the snapshot (the days
  wait in the outbox for the next night). Runs only for the real snapshot root, or with -MirrorScript (tests).

  T-1649: after a VERIFIED snapshot (ok), Nightly-Compact.ps1 compacts the Operations database (one "compact" line in
  nightly.jsonl; never fails the snapshot). Runs only for the real snapshot root, or with -CompactScript (tests).

  T-2147 (root cause of ok:false on 28 Oct): the PC slept from 27 Oct 19:18 to 28 Oct 06:55 IST, so the missed 04:30 run
  started on wake at 07:01; at 07:18:30 the Docker engine restarted (Docker Desktop opened in the morning) and the
  running `docker compose run` died with "Error waiting for container: ... the client connection is closing: context
  canceled". The night rest was not the cause: the snapshot needs only the engine (29 Oct 04:30, stack resting:
  COMPLETE). A run whose output shows the engine connection dropped now waits until the engine answers again
  (-EngineWaitMinutes, polled with `docker version`; -EngineProbe is the test stub) and takes the snapshot once more,
  unless the market-hours hold has begun by then; the kept folder of the dropped try is named in the result line
  ("kept") and success is judged on the newest try's folder.
#>
param(
    [string]$Now = '',
    [string]$SnapshotRoot = '',
    [string]$CalendarFile = '',
    [string]$RunDockerScript = '',
    [string]$MirrorScript = '',
    [string]$CompactScript = '',  # T-1649: Nightly-Compact.ps1 (tests pass a stub)
    [string]$CopyScript = '',     # T-3028: Copy-BackupToDrive.ps1 (tests pass a stub)
    [string]$DrillCommand = '',   # T-3541: the external restore drill's program (tests pass a stub script)
    [string]$EngineProbe = '',    # T-2147: a script that exits 0 when the Docker engine answers (tests pass a stub)
    [ValidateRange(0, 60)] [int]$EngineWaitMinutes = 10,
    [string]$IncidentFile = '',   # 16 Nov 2026: default the watchdog's incidents.jsonl (tests: next to their snapshot root)
    [string]$RestoreRoot = '',    # where the snapshot's own restore drill is repeated (default: MarketMind-restore on the external drive, else the snapshot root)
    # T-3788: no step may hang the night. UNCALIBRATED (17 Nov 2026, first value): the longest step measured is the
    # snapshot with its drill, 90 min (15 Nov, 5389 s); 240 min leaves room for a full external copy. Tests pass seconds.
    [ValidateRange(1, 1440)] [int]$StepMaxMinutes = 240,
    [ValidateRange(0, 86400)] [int]$StepMaxSeconds = 0,
    # review 17 Nov (B1): the scheduled task's time limit in minutes; -1 = read the registered task (real runs only),
    # 0 = no limit (tests pass a value)
    [int]$TaskLimitMinutes = -1,
    # review 17 Nov (2nd): the pause between the 3 tries of the hold rule (tests pass 0)
    [ValidateRange(0, 300)] [int]$HoldRetrySeconds = 30,
    # T-3789 (19 Nov 2026): the restore check of the drive starts when at least this much time is left before the
    # market-hours hold. UNCALIBRATED (first value): on 17 Nov the snapshot part and 3 volumes verified in about 100 min
    [ValidateRange(1, 600)] [int]$DrillMinMinutes = 30
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$snapRoot = if ($SnapshotRoot) { $SnapshotRoot } else { Join-Path $root 'local-data\snapshots' }
if (-not $IncidentFile) { $IncidentFile = if ($SnapshotRoot) { Join-Path $SnapshotRoot 'incidents.jsonl' } else { Join-Path $root 'local-data\docker\watchdog\incidents.jsonl' } }
if (-not $CalendarFile) { $CalendarFile = Join-Path $root 'core\config\market_calendar.json' }
if (-not $RunDockerScript) { $RunDockerScript = Join-Path $PSScriptRoot 'Run-Docker.ps1' }
New-Item -ItemType Directory -Path $snapRoot -Force | Out-Null
$log = Join-Path $snapRoot 'nightly.jsonl'
$started = Get-Date

# ── T-989: market-hours hold (the one rule, MarketHoursHold.ps1) ──
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
function Get-HoldAnswer {
    # review 17 Nov (2nd): the hold rule asked up to 3 times about HoldRetrySeconds apart when no Python answered (a
    # child that could not start, or a hung one stopped after 60 s by MarketHoursHold.ps1) before that counts as failed
    for ($try = 1; $try -le 3; $try++) {
        $answer = Get-MarketHoursHold -Now $Now -CalendarFile $CalendarFile
        if ("$($answer.Calendar)" -notlike 'no Python*') { return $answer }
        if ($try -lt 3 -and $HoldRetrySeconds -gt 0) { Start-Sleep -Seconds $HoldRetrySeconds }
    }
    return $answer
}
$hold = Get-HoldAnswer
if ("$($hold.Calendar)" -like 'no Python*') {
    # Review 17 Nov (S1): no Python answered the hold rule (16 Nov: the PC could not start children at all): never a
    # quiet skip; a failed night with an incident
    $why = "the market hours could not be told: $($hold.Calendar); no snapshot was taken"
    Add-Content -LiteralPath $log -Value ([ordered]@{ at = $started.ToUniversalTime().ToString('o'); event = 'skipped'; ok = $false; snapshot = ''; reason = $why } | ConvertTo-Json -Compress) -Encoding utf8
    try {
        New-Item -ItemType Directory -Path (Split-Path $IncidentFile) -Force | Out-Null
        Add-Content -LiteralPath $IncidentFile -Encoding utf8 -Value ([ordered]@{ at = $started.ToUniversalTime().ToString('yyyyMMddTHHmmssZ'); source = 'nightly-snapshot'; step = 'hold'; level = 'alert'; detail = "Nightly snapshot failed: $why" } | ConvertTo-Json -Compress)
    } catch { Write-Host "could not write the incident: $($_.Exception.Message)" -ForegroundColor Red }
    Write-Host "Nightly snapshot failed: $why" -ForegroundColor Red
    exit 1
}
if ($hold.Held) {
    $skip = [ordered]@{
        at = $started.ToUniversalTime().ToString('o'); event = 'skipped'; ok = $null; snapshot = ''
        reason = "started at $($hold.Clock) IST on trading day $($hold.Day), inside the $($hold.Start)-$($hold.End) hold; the next night's run takes the snapshot"
        clock_ist = $hold.ClockIst; calendar = $hold.Calendar
    }
    Add-Content -LiteralPath $log -Value ($skip | ConvertTo-Json -Compress) -Encoding utf8
    Write-Host "Nightly snapshot skipped: $($skip.reason)"
    exit 0
}

# 10 Dec 2026: held for the whole run (released when this process ends), so Compact-Disks.ps1 and the WSL size switch
# never stop Docker under any of its steps. A test's own snapshot root never takes the machine's lock.
. (Join-Path $PSScriptRoot 'RunDockerLock.ps1')
$snapshotLock = New-MmMutex $(if ($SnapshotRoot) { "Global\MarketMind-NightlySnapshot-test-$PID" } else { 'Global\MarketMind-NightlySnapshot' })
try { [void]$snapshotLock.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { }

$before = @(Get-ChildItem -LiteralPath $snapRoot -Directory -ErrorAction SilentlyContinue | ForEach-Object Name)
# T-2147: the docker CLI lost its engine (Docker Desktop or the engine restarted): not a fault of the snapshot itself
# 10 Dec 2026 04:57: the engine was killed mid-run and the CLI said only 'error waiting for container: unexpected EOF'
$engineDropped = 'context canceled|client connection is closing|error during connect|Cannot connect to the Docker daemon|error waiting for container: unexpected EOF'
function ConvertTo-MmArgument([string]$Value) {
    # one command-line argument, quoted by the Windows rules (backslashes before a quote doubled)
    if ($Value -ne '' -and $Value -notmatch '[\s"]') { return $Value }
    return '"' + (($Value -replace '(\\*)"', '$1$1\"') -replace '(\\+)$', '$1$1') + '"'
}
function Invoke-MmHiddenChild {
    # 16 Nov 2026 root cause (snapshot ok:false; external_drill and mirror exit -1073741502 = 0xC0000142): at 04:42 Windows
    # ran short of system resources (WER LiveKernelEvent 117/116 with STATUS_INSUFFICIENT_RESOURCES; Windows RAM 86-92 %
    # under the backtest rebuild) and the task's headless console host ended about 04:56 ("No process is on the other end
    # of the pipe" 0xE9 while PowerShell set the console title in Run-Docker.ps1, after the snapshot was written and
    # before its restore drill), so the snapshot got no DRILL_OK, and every later child that inherited that dead console
    # could not start at all (0xC0000142: a process whose initialisation failed). Every child now gets its OWN hidden
    # console (CreateNoWindow), never the task's; stdout and stderr are kept apart from the console (never a terminating
    # error: T-1073, T-3556) and the EXIT CODE judges it. Returns @{ exit; out (lines); error (could not start) }.
    # T-3809: -CapMs / -LimitWhy: a shorter limit than the step's own (the time left before the market-hours hold)
    param([Parameter(Mandatory)] [string]$Exe, [string[]]$Arguments = @(), [double]$CapMs = 0, [string]$LimitWhy = '')
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.Arguments = (@($Arguments) | ForEach-Object { ConvertTo-MmArgument "$_" }) -join ' '
    $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true
    # 17 Nov 2026 (release gate): never the caller's folder: run from \\wsl.localhost\... (the gate) cmd.exe printed "UNC
    # paths are not supported" as the child's only line. A local folder: this script's own when it is on a drive, else Windows
    $psi.WorkingDirectory = if ($PSScriptRoot -match '^[A-Za-z]:\\') { $PSScriptRoot } else { $env:SystemRoot }
    try { $p = [System.Diagnostics.Process]::Start($psi) }
    catch { return @{ exit = $null; out = @(); error = "could not start $Exe ($($_.Exception.InnerException.Message))" } }
    $o = $p.StandardOutput.ReadToEndAsync(); $e = $p.StandardError.ReadToEndAsync()
    # T-3788 (review 17 Nov 2026: a hung step held the whole night): each step waits at most its limit; then the step
    # and every process it started are ended (taskkill /T, hidden) and the step reports it plainly
    $limitMs = if ($StepMaxSeconds -gt 0) { $StepMaxSeconds * 1000 } else { $StepMaxMinutes * 60000 }
    $limitText = if ($StepMaxSeconds -gt 0) { "$StepMaxSeconds s" } else { "$StepMaxMinutes min" }
    if ($CapMs -gt 0 -and $CapMs -lt $limitMs) { $limitMs = [int][Math]::Ceiling($CapMs); $limitText = $LimitWhy }
    if (-not $p.WaitForExit($limitMs)) {
        $kill = New-Object System.Diagnostics.ProcessStartInfo
        $kill.FileName = Join-Path $env:SystemRoot 'System32\taskkill.exe'
        $kill.Arguments = "/PID $($p.Id) /T /F"
        $kill.UseShellExecute = $false; $kill.CreateNoWindow = $true
        $kill.RedirectStandardOutput = $true; $kill.RedirectStandardError = $true
        $kill.WorkingDirectory = $psi.WorkingDirectory
        try { $k = [System.Diagnostics.Process]::Start($kill); [void]$k.WaitForExit(30000) } catch { }
        try { if (-not $p.HasExited) { $p.Kill() } } catch { }
        [void]$p.WaitForExit(30000)
        $outLines = @(if ($o.Wait(5000)) { "$($o.Result)" -split "`r?`n" | Where-Object { $_.Trim() } })
        $errLines = @(if ($e.Wait(5000)) { "$($e.Result)" -split "`r?`n" | Where-Object { $_.Trim() } })
        $leaf = Split-Path -Leaf (@(@($Arguments) | Where-Object { "$_" -match '\.(ps1|py)$' }) + @($Exe) | Select-Object -First 1)
        $words = if ($LimitWhy -and $limitText -eq $LimitWhy) { "$leaf was stopped $LimitWhy" } else { "the step hung: $leaf had not finished after $limitText, so it was stopped" }
        return @{ exit = $null; out = @($outLines + $errLines); stdout = $outLines; stderr = $errLines; timed_out = $true
                  error = "$words (its last line: $(@($outLines + $errLines | Select-Object -Last 1) -join ''))" }
    }
    $p.WaitForExit()   # the parameterless wait also lets the redirected output finish
    $outLines = @("$($o.Result)" -split "`r?`n" | Where-Object { $_.Trim() })
    $errLines = @("$($e.Result)" -split "`r?`n" | Where-Object { $_.Trim() })
    return @{ exit = $p.ExitCode; out = @($outLines + $errLines); stdout = $outLines; stderr = $errLines; error = '' }
}
function Get-MmExitWords($Code) {
    # the exit codes a child can end with that say nothing by themselves, in plain words
    switch ($Code) {
        -1073741502 { return 'the program could not start (Windows 0xC0000142: its process failed to initialise; the PC was short of system resources or its console was gone)' }
        -1073741819 { return 'the program crashed (Windows 0xC0000005, access violation)' }
        -1073741510 { return 'the program was stopped (Windows 0xC000013A, Ctrl+C or the PC shutting down)' }
        $null { return 'the program did not run' }
    }
    return "the program ended with exit code $Code and said nothing"
}
function Invoke-SnapshotAttempt {
    # T-1073 (root cause of ok:false on 17, 18 and 19 Oct): docker compose writes progress ("Container ... Creating") to
    # stderr; that must never stop this task. The child's output is only recorded here; success is judged from the
    # files below, never from stderr or the exit code.
    $r = @{ exit = 1; detail = ''; out = @() }
    $c = Invoke-MmHiddenChild -Exe 'powershell' -Arguments (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $RunDockerScript) + ('-Action snapshot -NoBuild' -split ' '))
    $r.out = @($c.out); $r.exit = $c.exit
    # T-1073 (22/23 Oct): the detail starts with the FIRST error line: the last lines of a PowerShell error are only
    # its stack, which hid the real cause.
    $r.detail = (@(@($c.error) + @($r.out) | Where-Object { $_ -match 'error|fail|throw|Exception|could not start|the step hung' } | Select-Object -First 3) -join ' | ')
    return $r
}
# T-3809 (17 Nov 2026): the scheduled task's time limit ended only its console host (conhost --headless, this
# script's parent; task result 0x41306) and the script ran on. The parent is noted here; once it is gone, no further
# step starts.
$taskHost = $null
try {
    $ppid = (Get-CimInstance Win32_Process -Filter "ProcessId=$PID" -ErrorAction Stop).ParentProcessId
    $parent = Get-Process -Id $ppid -ErrorAction Stop
    # review 17 Nov: only the scheduled task's own console host counts (conhost --headless), and it is held by its
    # handle (opened here) so a reused process id can never read as the host still running
    if ($parent.ProcessName -eq 'conhost') { [void]$parent.Handle; $taskHost = $parent }
} catch { Write-Host "the task's console host could not be noted ($($_.Exception.Message)): steps run without that check" }
function Test-TaskHostGone {
    if ($null -eq $taskHost) { return $false }
    try { return $taskHost.HasExited } catch { return $true }
}
function Get-HoldStartMs($Answer) {
    # milliseconds from the answer's clock to its day's hold start, when that day is a trading day and it lies ahead
    if (-not ($Answer.TradingDay -and $Answer.Start -match '^\d\d:\d\d$')) { return 0 }
    try {
        $clock = [DateTimeOffset]::Parse($Answer.ClockIst, [Globalization.CultureInfo]::InvariantCulture)
        $startAt = New-Object DateTimeOffset ($clock.Date.Add([TimeSpan]::Parse($Answer.Start)), $clock.Offset)
        $ms = ($startAt - $clock).TotalMilliseconds
        if ($ms -gt 0) { return $ms }
    } catch { return 0 }   # an unreadable answer: the step's own limit applies
    return 0
}
function Get-StepWindow {
    # T-3809: the time a step may still run before the market-hours hold (the one hold rule; IST from its answer).
    # held: inside the hold now; failed: no Python could answer the hold rule (16 Nov: then children could not start
    # either; never a quiet "waiting"); hostGone: the scheduled task's console host was ended; limitMs: milliseconds
    # left until the next hold begins (today's, or after 15:45 the next morning's; 0 = no hold ahead).
    $h = Get-HoldAnswer
    if ("$($h.Calendar)" -like 'no Python*') {
        return @{ held = $false; failed = $true; why = $h.Calendar; limitMs = 0; limitWhy = ''; hostGone = $false }
    }
    $hostGone = Test-TaskHostGone
    if ($h.Held) { return @{ held = $true; failed = $false; why = "the market-hours hold had begun ($($h.Clock) IST, hold $($h.Start)-$($h.End))"; limitMs = 0; limitWhy = ''; hostGone = $hostGone } }
    $left = Get-HoldStartMs $h
    $start = $h.Start
    if (-not $left) {
        # review 17 Nov: a run started after today's hold (or on a day off) is capped by the next morning's hold
        # review 17 Nov (2nd): asked by --day (the guard honours --now only under the test clock), in IST from the
        # answer's own clock, never the PC's zone
        try {
            $clock = [DateTimeOffset]::Parse($h.ClockIst, [Globalization.CultureInfo]::InvariantCulture)
            $tomorrow = $clock.Date.AddDays(1)
            $next = ConvertTo-MmHold (Invoke-MmHoldRule -Day $tomorrow.ToString('yyyy-MM-dd') -CalendarFile $CalendarFile -Start 'CM_CAS.open-30m' -End 'FO.close+5m')
            if ($next.TradingDay -and "$($next.Calendar)" -notlike 'no Python*' -and $next.Start -match '^\d\d:\d\d$') {
                $startAt = New-Object DateTimeOffset ($tomorrow.Add([TimeSpan]::Parse($next.Start)), $clock.Offset)
                $left = ($startAt - $clock).TotalMilliseconds; $start = $next.Start
            }
        } catch { $left = 0 }
    }
    return @{ held = $false; failed = $false; why = ''; limitMs = $left; hostGone = $hostGone
              limitWhy = "when the market-hours hold began ($start IST); it runs again the next night" }
}
function Invoke-NightlyChild {
    # T-3556: every after-snapshot step runs here (Invoke-MmHiddenChild: its own hidden console, output recorded, the
    # EXIT CODE judges it). Fills $Row.exit and $Row.detail (the last line, or the exit code in plain words).
    # T-3809 (17 Nov 2026: the snapshot ended 06:44, the copy 07:17, and the external restore drill then ran on into the
    # session): a step never starts inside the market-hours hold (state 'waiting', it runs the next night) and is stopped
    # when the hold begins (the time left is its limit).
    # Review 17 Nov: the task host's end stops only a -Long step (the restore drill), never a copy to the external drive
    # (the owner's rule: E: holds a backup at all times); -NeedMs: a -Long step is not started with less time than
    # this before the next hold (T-3789: the restore drill needs DrillMinMinutes; it is done in parts over the nights).
    param([Parameter(Mandatory)] $Row, [Parameter(Mandatory)] [string]$Exe, [string[]]$Arguments = @(), [switch]$Long,
          [double]$NeedMs = 0)
    $window = Get-StepWindow
    $started = Get-Date
    if ($window.failed) {
        $Row.state = 'failed'
        $Row.detail = "not run: $($window.why)"
        return
    }
    if ($window.held -or ($Long -and $window.hostGone)) {
        $Row.state = 'waiting'
        $why = if ($window.held) { $window.why } else { 'the scheduled task was ended by its time limit' }
        $Row.detail = "not run: $why; it runs the next night"
        return
    }
    if ($Long -and $NeedMs -gt 0 -and $window.limitMs -gt 0 -and $window.limitMs -lt $NeedMs) {
        $Row.state = 'waiting'
        $Row.detail = "not started: $([int]($window.limitMs / 60000)) min left before the market-hours hold and it needs at least " +
                      "$([int]($NeedMs / 60000)) min; it runs the next night"
        return
    }
    try { $c = Invoke-MmHiddenChild -Exe $Exe -Arguments $Arguments -CapMs $window.limitMs -LimitWhy $window.limitWhy }
    catch { $c = @{ exit = $null; stdout = @(); stderr = @(); error = "could not run $Exe ($($_.Exception.Message))" } }
    $Row.exit = $c.exit
    $last = @($c.stdout) | Select-Object -Last 1
    if (-not $last) { $last = @($c.stderr) | Select-Object -Last 1 }
    $Row.detail = if ($c.error) { $c.error } else { "$last" }
    if (-not "$($Row.detail)".Trim()) { $Row.detail = Get-MmExitWords $c.exit }
    if ($c.timed_out -and $window.limitWhy -and "$($c.error)".Contains($window.limitWhy)) { $Row.state = 'waiting' }
    $Row.seconds = [int]((Get-Date) - $started).TotalSeconds
}
function Get-NightlyRows([string]$Event) {
    @(Get-Content -LiteralPath $log -ErrorAction SilentlyContinue | ForEach-Object { try { $_ | ConvertFrom-Json } catch { } } |
      Where-Object { $_ -and $_.event -eq $Event })
}
function Test-StepGood($r) { return ($r.exit -eq 0 -and "$($r.state)" -notin @('waiting', 'failed')) }
function Write-StepOverdue([string]$Event, [string]$Name, [double]$MaxHours, [switch]$OnlyAge) {
    # Review 17 Nov (S2): a waiting step never escalated. Act now when the same step waited two nights in a row or its
    # last good result is older than MaxHours (written after this run's row, so this run counts)
    $rows = Get-NightlyRows $Event
    if (-not $rows.Count) { return }
    $last = $rows[-1]
    $good = @($rows | Where-Object { Test-StepGood $_ }) | Select-Object -Last 1
    $goodAt = if ($good) { [DateTimeOffset]::Parse("$($good.at)", [Globalization.CultureInfo]::InvariantCulture) } else { $null }
    $nowAt = if ($Now) { [DateTimeOffset]::Parse($Now, [Globalization.CultureInfo]::InvariantCulture) } else { [DateTimeOffset]::UtcNow }
    # review 17 Nov (2nd): the drill (-OnlyAge) waits by design on most weekday nights: only its age counts
    $twice = (-not $OnlyAge) -and $rows.Count -ge 2 -and "$($last.state)" -eq 'waiting' -and "$($rows[-2].state)" -eq 'waiting'
    $old = (-not (Test-StepGood $last)) -and ($null -eq $goodAt -or ($nowAt - $goodAt).TotalHours -gt $MaxHours)
    if ($twice -or $old) {
        $since = if ($goodAt) { "its last good result is from $($goodAt.ToOffset([TimeSpan]::FromHours(5.5)).ToString('dd MMM HH:mm')) IST" } else { 'it has no good result recorded' }
        Write-NightlyIncident $Event "ACT NOW: the $Name $(if ($twice) { 'waited two nights in a row' } else { 'did not succeed' }); $since (limit $MaxHours h). Last: $($last.detail)" 'alert'
    }
}
function Get-DrillNeedMs {
    # the longest passed drill measured (its row's seconds), else 180 min (UNCALIBRATED first value, 17 Nov 2026: the
    # first full drill on the drive restored 59,355 files / 27 GB in over 2 h)
    $passed = @(Get-NightlyRows 'external_drill' | Where-Object { (Test-StepGood $_) -and $_.seconds -gt 60 })
    if ($passed.Count) { return ([double]($passed | Measure-Object seconds -Maximum).Maximum) * 1000 * 1.25 }
    return 180 * 60000.0
}
function Write-NightlyIncident([string]$Step, [string]$Detail, [string]$Level = 'warn') {
    # 16 Nov 2026: a failed step after the snapshot (external copy, external restore drill, archive mirror) raises one
    # plain incident in the watchdog's incident file, as the after-close copy does
    try {
        New-Item -ItemType Directory -Path (Split-Path $IncidentFile) -Force | Out-Null
        $row = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ'); source = 'nightly-snapshot'; step = $Step; level = $Level; detail = $Detail }
        Add-Content -LiteralPath $IncidentFile -Value ($row | ConvertTo-Json -Compress) -Encoding utf8
    } catch { Write-Host "could not write the incident: $($_.Exception.Message)" -ForegroundColor Red }
}
function Test-EngineAnswers {
    # review 17 Nov (2nd): through the hidden-console helper like every child here (an inline docker inherited the
    # task's console and could not start once its host was ended)
    $c = if ($EngineProbe) { Invoke-MmHiddenChild -Exe 'powershell' -Arguments @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $EngineProbe) -CapMs 60000 -LimitWhy 'after 60 s (the engine probe)' }
         else { Invoke-MmHiddenChild -Exe 'docker' -Arguments @('version', '--format', '{{.Server.Version}}') -CapMs 60000 -LimitWhy 'after 60 s (the engine probe)' }
    return $c.exit -eq 0
}
# Review 17 Nov (B1): the registered task's time limit against what a run needs (the longest of the last snapshots plus
# an hour for the compaction, the copy to the external drive and the archive copy). Too short: one ALERT incident line
# with the command that fixes it; the copy to the external drive still runs (only the long drill waits on the host).
if ($TaskLimitMinutes -lt 0 -and -not $SnapshotRoot) {
    try {
        $limitText = "$((Get-ScheduledTask -TaskName 'MarketMind nightly snapshot' -ErrorAction Stop).Settings.ExecutionTimeLimit)"
        $TaskLimitMinutes = if ($limitText -and $limitText -ne 'PT0S') { [int][System.Xml.XmlConvert]::ToTimeSpan($limitText).TotalMinutes } else { 0 }
    } catch { $TaskLimitMinutes = 0 }
}
if ($TaskLimitMinutes -gt 0) {
    $runs = @(Get-Content -LiteralPath $log -ErrorAction SilentlyContinue | ForEach-Object { try { $_ | ConvertFrom-Json } catch { } } |
              Where-Object { $_ -and $null -eq $_.event -and $_.seconds -gt 0 } | Select-Object -Last 5)
    # review 17 Nov (2nd): a drill night (Saturday) needs the snapshot, an hour for the copies AND the restore drill
    $needMinutes = if ($runs.Count) { [int][math]::Ceiling(($runs | Measure-Object seconds -Maximum).Maximum / 60) + 60 + [int][math]::Ceiling((Get-DrillNeedMs) / 60000) } else { 0 }
    if ($needMinutes -gt $TaskLimitMinutes) {
        Write-NightlyIncident 'task_limit' ("ACT NOW: the scheduled task 'MarketMind nightly snapshot' may run $TaskLimitMinutes min, but a run needs about " +
            "$needMinutes min (the longest of the last $($runs.Count) snapshots, an hour for the copies and the restore drill): Windows ends its console part early. " +
            "The copy to the external drive still runs; re-register the task: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Install-NightlySnapshot.ps1") 'alert'
    }
}
$attempt = Invoke-SnapshotAttempt
$attempts = 1; $retryNote = ''
if ($attempt.exit -ne 0 -and ((@($attempt.out) -join "`n") -match $engineDropped)) {
    $firstDetail = $attempt.detail
    $deadline = (Get-Date).AddMinutes($EngineWaitMinutes)
    $up = Test-EngineAnswers
    while (-not $up -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 15; $up = Test-EngineAnswers }   # poll the engine
    $holdNow = Get-MarketHoursHold -Now $Now -CalendarFile $CalendarFile
    if (-not $up) {
        $retryNote = "the Docker engine connection dropped and the engine did not answer within $EngineWaitMinutes min: no second try"
    } elseif ($holdNow.Held) {
        $retryNote = "the Docker engine connection dropped; no second try: the market-hours hold began ($($holdNow.Clock) IST)"
    } else {
        $attempt = Invoke-SnapshotAttempt
        $attempts = 2
        $retryNote = "the Docker engine connection dropped in the first try ($firstDetail); the engine answered again and the snapshot was taken once more"
    }
}
@($attempt.out) | Out-File -LiteralPath (Join-Path $snapRoot 'nightly-last.log') -Encoding utf8   # overwritten, never grows
$exit = $attempt.exit
$detail = (@($retryNote, $attempt.detail) | Where-Object { $_ }) -join ' | '
# Success is judged from the files only: the newest new snapshot has COMPLETE (snapshot finished) and DRILL_OK
# (Run-Docker.ps1 writes it only after the restore drill passed), and no restore-drill-<stamp> copy is left. The child's
# exit code is recorded but not trusted: Windows PowerShell 5.1 turns docker compose's stderr progress lines into error
# records and exits 1 although everything succeeded (15 Oct 22:00 run). T-2147: a dropped first try leaves its own
# folder (kept for inspection), so only the newest one is judged and the others are named in "kept".
$new = @(Get-ChildItem -LiteralPath $snapRoot -Directory | Where-Object { $before -notcontains $_.Name -and $_.Name -notlike 'restore-drill-*' } | Sort-Object Name | ForEach-Object Name)
$drillLeft = @(Get-ChildItem -LiteralPath $snapRoot -Directory -Filter 'restore-drill-*' | Where-Object { $before -notcontains $_.Name })
$newest = if ($new.Count) { $new[-1] } else { '' }
# the external restore drill's program (python): also repeats the snapshot's own drill below
if (-not $DrillCommand -and -not $SnapshotRoot) {
    $DrillCommand = Join-Path $root '.venv-win\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $DrillCommand)) { $DrillCommand = 'python' }
}
$written = $new.Count -ge 1 -and $new.Count -le $attempts -and (Test-Path -LiteralPath (Join-Path $snapRoot "$newest\COMPLETE"))
$drillRepair = $null
if ($written -and -not (Test-Path -LiteralPath (Join-Path $snapRoot "$newest\DRILL_OK")) -and $drillLeft.Count -eq 0 -and $DrillCommand) {
    # 16 Nov 2026: the snapshot was written (COMPLETE) but its restore drill never ran (the task's console was gone, not a
    # bad copy): the same drill (data_backup.snapshot drill: every file's bytes, every database's integrity and row
    # counts; the free-space floor applies) is run once more here, into a new folder on the external drive when it is
    # attached, and DRILL_OK is written only when it passed. A drill that FAILED in Run-Docker leaves its restored copy
    # (restore-drill-*) and is never repeated: that failure stands.
    $restoreBase = $RestoreRoot
    if (-not $restoreBase) {
        . (Join-Path $PSScriptRoot 'DataVolumes.ps1')
        $ext = [string](Get-MmVolumeSettings).AfterClose.external_copy
        $restoreBase = if ($ext -and (Test-Path -LiteralPath "$(Split-Path -Qualifier $ext)\")) { "$(Split-Path -Qualifier $ext)\MarketMind-restore" } else { $snapRoot }
    }
    $scratch = Join-Path $restoreBase "restore-drill-$newest"
    $repairRow = @{ exit = $null; detail = '' }
    $savedPath = $env:PYTHONPATH
    try {
        $env:PYTHONPATH = Join-Path $root 'core'
        # --mark-ok: the tool itself writes DRILL_OK and removes its restored copy only after a pass (this step stays copy-only)
        $c = Invoke-MmHiddenChild -Exe $DrillCommand -Arguments @('-m', 'data_backup.snapshot', 'drill', '--backup', (Join-Path $snapRoot $newest), '--scratch', $scratch, '--mark-ok')
    } finally { $env:PYTHONPATH = $savedPath }
    $json = @($c.stdout) | Where-Object { "$_".StartsWith('{') } | Select-Object -Last 1
    $result = $null; try { $result = $json | ConvertFrom-Json } catch { }
    if ($c.exit -eq 0 -and $result -and $result.ok -eq $true -and (Test-Path -LiteralPath (Join-Path $snapRoot "$newest\DRILL_OK"))) {
        $drillRepair = "the restore drill did not run in the snapshot step; run again here: passed ($($result.files) files, $($result.databases) databases)"
    } else {
        $why = if ($c.error) { $c.error } elseif ($result) { (@($result.problems) | Select-Object -First 1) -join '' } else { Get-MmExitWords $c.exit }
        $drillRepair = "the restore drill did not run in the snapshot step; run again here: failed: $why"
    }
}
$drilled = $written -and (Test-Path -LiteralPath (Join-Path $snapRoot "$newest\DRILL_OK"))
$complete = $drilled
$files = $null; $databases = $null
if ($complete) {
    $manifest = Get-Content -LiteralPath (Join-Path $snapRoot "$newest\manifest.json") -Raw | ConvertFrom-Json
    $files = @($manifest.files).Count; $databases = $manifest.databases
}
$entry = [ordered]@{
    at = $started.ToUniversalTime().ToString('o'); seconds = [int]((Get-Date) - $started).TotalSeconds
    ok = $complete -and ($drillLeft.Count -eq 0); snapshot = $(if ($complete) { $newest } else { $new -join ',' }); exit = $exit
    attempts = $attempts; kept = @($new | Where-Object { $complete -and $_ -ne $newest })
    files = $files; databases = $databases; detail = $detail
    # 16 Nov 2026: the two parts of the snapshot's own result, apart (the external steps have rows of their own)
    written = [bool]$written; drill_ok = [bool]$drilled; drill_repair = $drillRepair
}
if (-not $entry.ok -and $written -and $drillRepair) { $entry.detail = (@($drillRepair, $detail) | Where-Object { $_ }) -join ' | ' }
Add-Content -LiteralPath $log -Value ($entry | ConvertTo-Json -Compress) -Encoding utf8
if (-not $entry.ok) {
    $what = if ($written) { "snapshot $newest was written but has no passed restore drill" } else { 'no snapshot was written' }
    Write-NightlyIncident 'snapshot' "Nightly snapshot failed: $what. $($entry.detail)"
}

# ── T-1649: compact the Operations database, only right after a verified snapshot (never fails the snapshot) ──
if (-not $CompactScript -and -not $SnapshotRoot) { $CompactScript = Join-Path $PSScriptRoot 'Nightly-Compact.ps1' }
if ($CompactScript -and $entry.ok) {
    $compact = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('o'); event = 'compact'; exit = $null; detail = '' }
    Invoke-NightlyChild -Row $compact -Exe 'powershell' -Arguments @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $CompactScript)
    Add-Content -LiteralPath $log -Value ($compact | ConvertTo-Json -Compress) -Encoding utf8
}

# ── T-3028: copy the verified snapshot to the external drive (Copy-BackupToDrive.ps1 -Kind snapshot; never fails the
# snapshot). The separate clean-up step deletes older snapshots on D: only once this copy exists (owner 6 Nov 2026). ──
if (-not $CopyScript -and -not $SnapshotRoot) { $CopyScript = Join-Path $PSScriptRoot 'Copy-BackupToDrive.ps1' }
if ($CopyScript -and $entry.ok) {
    . (Join-Path $PSScriptRoot 'DataVolumes.ps1')
    $external = [string](Get-MmVolumeSettings).AfterClose.external_copy
    $copy = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('o'); event = 'external_copy'; exit = $null; target = $external; detail = '' }
    $localData = Split-Path -Parent $snapRoot
    Invoke-NightlyChild -Row $copy -Exe 'powershell' -Arguments @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $CopyScript,
        '-Target', $external, '-Kind', 'snapshot', '-LocalData', $localData)
    Add-Content -LiteralPath $log -Value ($copy | ConvertTo-Json -Compress) -Encoding utf8
    Write-StepOverdue 'external_copy' 'copy of the nightly snapshot to the external drive' 48
    if ($copy.state -ne 'waiting' -and $copy.exit -ne 0 -and $copy.exit -ne 2) { Write-NightlyIncident 'external_copy' "External copy of snapshot $newest failed: $($copy.detail). Run it again: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Copy-BackupToDrive.ps1 -Kind snapshot" }
}

# ── T-1066: copy the market-data archive to the external drive (never fails the snapshot). T-3809: before the long
# restore drill, so a drill stopped at the market-hours hold never leaves the archive days uncopied ──
if (-not $MirrorScript -and -not $SnapshotRoot) { $MirrorScript = Join-Path $PSScriptRoot 'Mirror-Archive.ps1' }
if ($MirrorScript) {
    $mirror = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('o'); event = 'mirror'; exit = $null; detail = '' }
    Invoke-NightlyChild -Row $mirror -Exe 'powershell' -Arguments @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $MirrorScript)
    Add-Content -LiteralPath $log -Value ($mirror | ConvertTo-Json -Compress) -Encoding utf8
    Write-StepOverdue 'mirror' 'market-data archive copy to the external drive' 48
    if ($mirror.state -ne 'waiting' -and $mirror.exit -ne 0) { Write-NightlyIncident 'mirror' "The market-data archive copy to the external drive failed: $($mirror.detail). Run it again: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Mirror-Archive.ps1" }
}

# ── T-3541: the restore drill of the newest copy ON the external drive (data_backup.snapshot external-drill: off-market
# only by shared.session, every EXTERNAL_DRILL_EVERY_DAYS after a passed one, its own receipt on that drive; never
# touches live data; never fails the snapshot). Runs after the copy step, for the real snapshot root or a test stub. ──
if ($DrillCommand -and $CopyScript) {
    . (Join-Path $PSScriptRoot 'DataVolumes.ps1')
    $external = [string](Get-MmVolumeSettings).AfterClose.external_copy
    $every = 7
    $opsConf = Join-Path $root 'deploy\ops.conf'
    if (Test-Path -LiteralPath $opsConf) {
        $row = Select-String -LiteralPath $opsConf -Pattern '^EXTERNAL_DRILL_EVERY_DAYS=(\d+)\s*$' | Select-Object -First 1
        if ($row) { $every = [int]$row.Matches[0].Groups[1].Value }
    }
    $drillRow = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('o'); event = 'external_drill'; exit = $null; target = $external; detail = '' }
    $savedPath = $env:PYTHONPATH
    # 14 Nov 2026 (gate 384818ec): under 'Stop' the drill's first stderr line (a Python warning or log line; cmd.exe's
    # UNC-folder notice when started from a \\wsl.localhost folder) cut the drill off; Invoke-NightlyChild judges it by
    # its exit code (T-3556: the same for every step here)
    try {
        $env:PYTHONPATH = Join-Path $root 'core'
        # 16 Nov 2026: the restore goes into MarketMind-restore on the drive (never the backups folder itself)
        $drillArgs = @('-m', 'data_backup.snapshot', 'external-drill', '--target', $external, '--every-days', "$every")
        if ($external -match '^[A-Za-z]:') { $drillArgs += @('--scratch-root', "$($external.Substring(0, 2))\MarketMind-restore") }
        # Review 17 Nov (2nd): first ask the drill's own rule whether it is due (not due: a good night; the drive not
        # connected: not good), and only a due drill is checked against the time left before the hold
        $check = Invoke-MmHiddenChild -Exe $DrillCommand -Arguments (@($drillArgs) + '--check') -CapMs 120000 -LimitWhy 'after 2 min (the due check)'
        $due = $null; try { $due = (@($check.stdout) | Where-Object { "$_".StartsWith('{') } | Select-Object -Last 1) | ConvertFrom-Json } catch { }
        if ($due -and $null -eq $due.ok -and "$($due.skipped)") {
            $drillRow.detail = "not run: $($due.skipped)"
            if ("$($due.skipped)" -match 'not connected') { $drillRow.state = 'waiting' } else { $drillRow.exit = 0 }
        } else {
            # T-3789 (19 Nov 2026: "not started: 113 min left ... it needs about 180 min" every weekday night, so the
            # restore from the drive stayed unproven): the drill is done in parts over the nights it needs. It starts
            # whenever DrillMinMinutes are left before the hold, is told that time (it starts no further part after
            # it, 10 min kept for the part in hand) and keeps every verified part; the next night continues.
            $drillWindow = Get-StepWindow
            if ($drillWindow.limitMs -gt 0) { $drillArgs += @('--budget-minutes', "$([int][Math]::Max(1, $drillWindow.limitMs / 60000 - 10))") }
            Invoke-NightlyChild -Row $drillRow -Exe $DrillCommand -Arguments $drillArgs -Long -NeedMs ($DrillMinMinutes * 60000.0)
        }
    } finally {
        $env:PYTHONPATH = $savedPath
    }
    # the receipt line in plain words: passed / skipped (why) / failed (the first problem and where the receipt is)
    $receipt = $null; if ("$($drillRow.detail)".StartsWith('{')) { try { $receipt = $drillRow.detail | ConvertFrom-Json } catch { } }
    if ($receipt) {
        $drillRow.detail = if ($receipt.ok -eq $true) { "restore drill passed: $($receipt.copy): $($receipt.files) files, $($receipt.databases) databases, $($receipt.rows) rows" }
                           elseif ($null -eq $receipt.ok -and $receipt.continues) { "restore drill $($receipt.skipped)" }
                           elseif ($null -eq $receipt.ok) { "not run: $($receipt.skipped)" }
                           else { "restore drill FAILED on $($receipt.copy): $((@($receipt.problems) | Select-Object -First 2) -join '; ') (receipt $external\restore-drill.json)" }
    }
    # the drive not connected is never a good night (the same rule as storage_survey: "not connected" waits)
    if ($receipt -and $null -eq $receipt.ok -and "$($receipt.skipped)" -match 'not connected') { $drillRow.state = 'waiting'; $drillRow.exit = $null }
    # T-3789: a drill in progress is not a passed night either: it waits (its age alone escalates, Write-StepOverdue)
    if ($receipt -and $null -eq $receipt.ok -and $receipt.continues) { $drillRow.state = 'waiting'; $drillRow.exit = $null }
    Add-Content -LiteralPath $log -Value ($drillRow | ConvertTo-Json -Compress) -Encoding utf8
    Write-StepOverdue 'external_drill' 'restore check of the copies on the external drive' (($every + 3) * 24) -OnlyAge
    if ($drillRow.state -ne 'waiting' -and $drillRow.exit -ne 0) { Write-NightlyIncident 'external_drill' "The restore check of the backups on the external drive failed: $($drillRow.detail). Run it again (off-market): python -m data_backup.snapshot external-drill --target $external --scratch-root E:\MarketMind-restore --force" }
}
if (-not $entry.ok) { exit 1 }
