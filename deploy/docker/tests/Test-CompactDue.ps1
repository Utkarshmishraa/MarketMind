# Owner 6 Nov 2026: a weekly compact that was missed or refused is tried again when the PC is back. -IfDue does nothing once a
# compact succeeded within data-volumes.json compact.every_days, and goes on to the usual checks after that or with no record.
# Run: powershell -ExecutionPolicy Bypass -File deploy\docker\tests\Test-CompactDue.ps1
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
    function Run { $script:out = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $compact -IfDue -LastFile $last -Now $now -ExternalLockName "Global\MarketMind-ExternalCopy-due-$PID" *>&1); $script:code = $LASTEXITCODE }
    Set-Content -LiteralPath $last -Encoding ascii -Value '2026-11-12T04:00:00.0000000Z'
    Run; Check ($code -eq 0 -and -not "$out") 'a compact two days ago: not due, nothing said, nothing done'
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
        $out = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $compact -DryRun -LastFile $last -Now $now -ExternalLockName "Global\MarketMind-ExternalCopy-due-$PID" -RunDockerLockName $rdName *>&1)
        Check ($LASTEXITCODE -eq 2 -and "$out" -match 'Run-Docker lock') "a running deploy or snapshot refuses the compact ($out)"
    } finally { $held.ReleaseMutex(); $held.Dispose() }
    $out = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $compact -DryRun -LastFile $last -Now '2026-11-17T06:30:00+05:30' -ExternalLockName "Global\MarketMind-ExternalCopy-due-$PID" -RunDockerLockName $rdName *>&1)
    Check ($LASTEXITCODE -eq 2 -and "$out" -match "trading morning's start" -and "$out" -match 'Would (compact|skip)') "a trading morning at 06:30 refuses, and the dry run still names the disk plan ($out)"
    $out = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $compact -DryRun -LastFile $last -Now '2026-11-17T01:00:00+05:30' -ExternalLockName "Global\MarketMind-ExternalCopy-due-$PID" -RunDockerLockName $rdName *>&1)
    Check ("$out" -notmatch "trading morning's start|Run-Docker lock") "a trading night at 01:00 is not held by the morning rule ($out)"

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
