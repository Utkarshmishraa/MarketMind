# Owner 6 Nov 2026: a weekly compact that was missed or refused is tried again when the PC is back. -IfDue does nothing once a
# compact succeeded within data-volumes.json compact.every_days, and goes on to the usual checks after that or with no record.
# Run: powershell -ExecutionPolicy Bypass -File deploy\docker\tests\Test-CompactDue.ps1
$env:MM_TEST_CLOCK = '1'   # T-3802 review S1: -Now (and --now) is a test clock, honoured only under MM_TEST_CLOCK=1
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $env:TEMP
$work = Join-Path ([IO.Path]::GetTempPath()) ("compact-due-" + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $work
$failures = 0
function Check($ok, $what) { if ($ok) { Write-Host "ok   $what" } else { Write-Host "FAIL $what"; $script:failures++ } }
$savedPath = $env:PATH
try {
    Set-Content -LiteralPath (Join-Path $work 'docker.cmd') -Encoding ascii -Value @('@echo off', 'if "%~1"=="ps" ( echo abc123 & exit /b 0 )', 'exit /b 0')
    $env:PATH = "$work;$env:PATH"
    $last = Join-Path $work 'last.txt'
    $compact = Join-Path $PSScriptRoot '..\Compact-Disks.ps1'
    $now = '2026-11-14T10:00:00+05:30'
    function Run { $script:out = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $compact -IfDue -LastFile $last -Now $now -ExternalLockName "Global\MarketMind-ExternalCopy-due-$PID" -SnapshotLockName "Global\MarketMind-NightlySnapshot-due-$PID" -RunDockerLockName "Global\MarketMind-RunDocker-due-$PID" *>&1); $script:code = $LASTEXITCODE }   # T-3788: never the machine's own lock (the 04:30 snapshot holds it)
    Set-Content -LiteralPath $last -Encoding ascii -Value '2026-11-13T16:00:00.0000000Z'
    Run; Check ($code -eq 0 -and -not "$out") 'a compact 12 hours ago: not due (daily since 10 Dec 2026), nothing said, nothing done'
    Set-Content -LiteralPath $last -Encoding ascii -Value '2026-11-01T04:00:00.0000000Z'
    Run; Check ($code -eq 2 -and "$out" -match 'container') 'a compact 13 days ago: due, goes on to its checks (the stub docker reports a container)'
    Remove-Item -LiteralPath $last
    Run; Check ($code -eq 2 -and "$out" -match 'container') 'no record yet: due'
    Check (-not (Test-Path -LiteralPath $last)) 'a refused run writes no record, so it is tried again'
    # T-3648: a failed attempt 2 hours ago (old record) is not retried hourly; one 25 hours ago is
    Set-Content -LiteralPath $last -Encoding ascii -Value '2026-11-01T04:00:00.0000000Z'
    Set-Content -LiteralPath "$last.attempt" -Encoding ascii -Value '2026-11-14T02:30:00.0000000Z'
    Run; Check ($code -eq 0 -and -not "$out") 'a failed attempt 2 hours ago: not due, nothing done (no hourly WSL shutdown)'
    Set-Content -LiteralPath "$last.attempt" -Encoding ascii -Value '2026-11-13T03:00:00.0000000Z'
    Run; Check ($code -eq 2 -and "$out" -match 'container') 'a failed attempt 25 hours ago: due again'
    Check ((Get-Content -LiteralPath "$last.attempt" -Raw).Trim() -eq '2026-11-13T03:00:00.0000000Z') 'a refused run does not move the attempt record'
    # 16 Nov 2026: Docker is stopped for the compact, so never while a deploy or the nightly snapshot holds the Run-Docker
    # lock, nor near the trading morning's start (MORNING_START); a dry run names every check and the disk plan
    $rdName = "Global\MarketMind-RunDocker-due-$PID"
    $held = New-Object System.Threading.Mutex($true, $rdName)
    try {
        $out = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $compact -DryRun -LastFile $last -Now $now -ExternalLockName "Global\MarketMind-ExternalCopy-due-$PID" -SnapshotLockName "Global\MarketMind-NightlySnapshot-due-$PID" -RunDockerLockName $rdName *>&1)
        Check ($LASTEXITCODE -eq 2 -and "$out" -match 'Run-Docker lock') "a running deploy or snapshot refuses the compact ($out)"
    } finally { $held.ReleaseMutex(); $held.Dispose() }
    $out = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $compact -DryRun -LastFile $last -Now '2026-11-17T06:30:00+05:30' -ExternalLockName "Global\MarketMind-ExternalCopy-due-$PID" -SnapshotLockName "Global\MarketMind-NightlySnapshot-due-$PID" -RunDockerLockName $rdName *>&1)
    Check ($LASTEXITCODE -eq 2 -and "$out" -match "trading morning's start" -and "$out" -match 'Would (compact|skip)') "a trading morning at 06:30 refuses, and the dry run still names the disk plan ($out)"
    $out = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $compact -DryRun -LastFile $last -Now '2026-11-17T01:00:00+05:30' -ExternalLockName "Global\MarketMind-ExternalCopy-due-$PID" -SnapshotLockName "Global\MarketMind-NightlySnapshot-due-$PID" -RunDockerLockName $rdName *>&1)
    Check ("$out" -notmatch "trading morning's start|Run-Docker lock") "a trading night at 01:00 is not held by the morning rule ($out)"
    # 10 Dec 2026: never across the nightly snapshot's own later steps, and the locks are held, not only asked
    $snapName = "Global\MarketMind-NightlySnapshot-due-$PID"
    $held = New-Object System.Threading.Mutex($true, $snapName)
    try {
        $out = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $compact -DryRun -LastFile $last -Now $now -ExternalLockName "Global\MarketMind-ExternalCopy-due-$PID" -SnapshotLockName "Global\MarketMind-NightlySnapshot-due-$PID" -RunDockerLockName $rdName *>&1)
        Check ($LASTEXITCODE -eq 2 -and "$out" -match 'nightly snapshot is still running') "a running nightly snapshot refuses the compact ($out)"
        . (Join-Path $PSScriptRoot '..\RunDockerLock.ps1')
        Check (-not (Test-MmMutexHeld "Global\MarketMind-nobody-$PID")) 'a lock nobody made is not held'
    } finally { $held.ReleaseMutex(); $held.Dispose() }
    $text = Get-Content -LiteralPath $compact -Raw
    Check ($text.IndexOf("Enter-RunDockerLock -Action 'compact-disks'") -gt 0 -and $text.IndexOf("Enter-RunDockerLock -Action 'compact-disks'") -lt $text.IndexOf('& wsl.exe --shutdown')) 'the Run-Docker lock is taken before WSL is shut down'
    Check ($text -notmatch '(?m)^\s*& docker desktop start' -and $text -match "'rest_cycle\.py'\) engine") 'Docker comes back through the shell start rule, never as a child of this script'

    # 10 Dec 2026: the daily cleanup empties the safety copy only behind TODAY's verified after-close copy on the drive
    # (its own function, parsed; the cleanup itself is never run here)
    $cleanup = Join-Path $PSScriptRoot '..\Daily-Cleanup.ps1'
    $cast = [System.Management.Automation.Language.Parser]::ParseFile((Resolve-Path $cleanup).Path, [ref]$null, [ref]$null)
    $covered = @($cast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Test-MmSafetyCopyCovered' }, $true))
    Check ($covered.Count -eq 1) 'Daily-Cleanup.ps1 has its safety copy rule (Test-MmSafetyCopyCovered)'
    if ($covered.Count -eq 1) {
        . ([scriptblock]::Create($covered[0].Extent.Text))
        $drive = Join-Path $work 'drive'
        $null = New-Item -ItemType Directory -Path (Join-Path $drive 'PC-volume-backup-2026-12-10.partial'), (Join-Path $drive 'PC-volume-backup-2026-12-09')
        Set-Content -LiteralPath (Join-Path $drive 'copy_status.json') -Value '{"state": "NO_SPACE"}'
        Set-Content -LiteralPath (Join-Path $drive 'PC-volume-backup-2026-12-10.partial\COPIED_FROM') -Value 'x'
        Set-Content -LiteralPath (Join-Path $drive 'PC-volume-backup-2026-12-09\COPIED_FROM') -Value 'x'
        Check (-not (Test-MmSafetyCopyCovered $drive '2026-12-10' 'PC')) 'a status file written today, yesterday''s copy and a partial copy keep the safety copy'
        $null = New-Item -ItemType Directory -Path (Join-Path $drive 'PC-volume-backup-2026-12-10')
        Check (-not (Test-MmSafetyCopyCovered $drive '2026-12-10' 'PC')) 'a folder without COPIED_FROM keeps it'
        Set-Content -LiteralPath (Join-Path $drive 'PC-volume-backup-2026-12-10\COPIED_FROM') -Value 'x'
        Check (Test-MmSafetyCopyCovered $drive '2026-12-10' 'PC') 'today''s verified copy lets it be emptied'
    }

    # T-3788 (d) (review 17 Nov 2026: a compact started 02:25 could still run at the 04:30 snapshot with a fixed 120 min
    # gap): the gap is COMPACT_SNAPSHOT_GAP_MINUTES (ops.conf), raised by the longest measured run
    function Dry([string]$at) { @(& powershell -NoProfile -ExecutionPolicy Bypass -File $compact -DryRun -LastFile $last -Now $at -NextSnapshotAt '2026-11-15T04:30:00+05:30' -ExternalLockName "Global\MarketMind-ExternalCopy-due-$PID" -SnapshotLockName "Global\MarketMind-NightlySnapshot-due-$PID" -RunDockerLockName $rdName *>&1) }
    $out = Dry '2026-11-15T02:25:00+05:30'
    Check ("$out" -match 'nightly snapshot starts at 04:30, within 180 min \(COMPACT_SNAPSHOT_GAP_MINUTES\)') "the committed gap refuses a 02:25 compact before the 04:30 snapshot (old code: 120 min let it start) ($out)"
    $out = Dry '2026-11-15T00:30:00+05:30'
    Check ("$out" -notmatch 'nightly snapshot starts') "four hours before the snapshot it may start ($out)"
    Set-Content -LiteralPath "$last.minutes" -Encoding ascii -Value @('40', '190.5')
    $out = Dry '2026-11-15T00:30:00+05:30'
    Check ("$out" -match 'within 254 min \(the longest of the last 2 compact run\(s\) took 190 min\)') "a long measured run raises the gap ($out)"
    Remove-Item -LiteralPath "$last.minutes"
    Check ((Select-String -LiteralPath (Join-Path $PSScriptRoot '..\..\..\core\config\settings_registry.yaml') -Pattern '^\s+key: COMPACT_SNAPSHOT_GAP_MINUTES$').Count -eq 1) 'the gap has its settings registry entry'

    # T-3648 root cause: diskpart cannot attach a sparse VHDX (-2147024809); Ubuntu's disk is sparse since 6 Nov. The script's
    # own functions (parsed, never run as a whole: no diskpart, no WSL shutdown) skip it with a reason; other disks compact.
    $ast = [System.Management.Automation.Language.Parser]::ParseFile((Resolve-Path $compact).Path, [ref]$null, [ref]$null)
    $fns = @($ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in 'Test-SparseFile', 'Get-CompactSkip' }, $true))
    Check ($fns.Count -eq 2) 'Compact-Disks.ps1 has its skip rule (Test-SparseFile, Get-CompactSkip)'
    foreach ($f in $fns) { . ([scriptblock]::Create($f.Extent.Text)) }
    if ($fns.Count -eq 2) {
        $plain = Join-Path $work 'plain.vhdx'; Set-Content -LiteralPath $plain -Value 'x'
        $sparse = Join-Path $work 'ext4.vhdx'; Set-Content -LiteralPath $sparse -Value 'x'
        & fsutil sparse setflag $sparse | Out-Null
        Check ((Get-CompactSkip $plain) -eq '') 'a plain disk file is compacted'
        Check ((Get-CompactSkip $sparse) -match '^sparse file') 'a sparse disk file is a recorded skip, never sent to diskpart'
        Check ((Get-CompactSkip (Join-Path $work 'gone.vhdx')) -eq 'not found') 'a missing disk file is skipped'
    }
    $loop = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.ForEachStatementAst] -and $n.Extent.Text -match 'diskpart' }, $true) | Select-Object -First 1
    $body = "$($loop.Body.Extent.Text)"
    Check ($body -match 'Get-CompactSkip' -and $body.IndexOf('Get-CompactSkip') -lt $body.IndexOf('diskpart')) 'every disk is asked the skip rule before diskpart'
    Check ($body -match '(?m)^\s*if \(\$skip\) \{ Write-Host [^\r\n;]*; continue \}\s*$') 'a skip is recorded and continues: it never counts as a failure'
} finally {
    $env:PATH = $savedPath
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
if ($failures) { Write-Host "$failures FAILED"; exit 1 } else { Write-Host 'Test-CompactDue: all checks passed'; exit 0 }
