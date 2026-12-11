# T-3796 (17 Nov 2026): a deploy that gave up waiting for the Docker lock (the nightly snapshot held it) was followed by a
# ROLLBACK that waited on the same lock again, although nothing had changed. scripts\mm.ps1's DeployWithSmoke, taken
# from the script itself (its AST) and run on stubs: Run-Docker's lock-timeout exit means "never started": no check, no
# rollback, the desired-stack record put back, a NOT STARTED record row and one line naming the holder and the command to
# run again; any other Run-Docker failure still rolls back as before. And -WaitMinutes is read (and refused when wrong)
# before any verb. Nothing here takes a lock, starts Docker or writes outside a temp folder.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-DeployNotStarted.ps1
$ErrorActionPreference = 'Stop'
$mm = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..\scripts\mm.ps1')).Path
. (Join-Path $PSScriptRoot '..\RunDockerLock.ps1')   # $RunDockerLockTimeoutExit
$ast = [System.Management.Automation.Language.Parser]::ParseFile($mm, [ref]$null, [ref]$null)
foreach ($fn in 'DeployWithSmoke', 'NotStarted', 'LockTimeoutText', 'RerunLine', 'RollbackAlert') {
    $def = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn }, $true)
    if (-not $def) { Write-Host "FAIL: scripts\mm.ps1 has no function $fn"; exit 1 }
    Invoke-Expression $def.Extent.Text
}
$work = Join-Path ([System.IO.Path]::GetTempPath()) "mm-t3796-notstarted-$PID"
New-Item -ItemType Directory -Force -Path $work | Out-Null
$failures = @()

# ---- stubs: every call is recorded in $script:calls
$KnownServices = @('broker', 'ideas', 'web'); $localData = $work; $prodStateDir = $work; $repo = $work
$Command = 'deploy'; $Rest = @('1a2b3c4d'); $script:LockWaitMinutes = 0; $script:Lane = 'deploy/gate'
function Say([string]$m) { $script:said += , $m }
function Test-MmAiRunning { $false }
function Resolve-MmFullSha { '1a2b3c4d' + ('0' * 32) }
function Get-MmSha8($s) { "$s".Substring(0, 8) }
function Read-MmDesiredStack { @{ State = 'running'; Services = @{} } }
function Get-MmDesiredMap { $m = @{}; foreach ($k in $KnownServices) { $m[$k] = '99887766' }; $m }
function Get-MmRestingMark { $null }
function Set-MmDesiredStack { $script:calls += , ('desired ' + $(if ($args -contains '-Restore') { 'restore' } else { ($args | Where-Object { $_ -in @('deploying', 'running', 'rollback-failed') }) -join ' ' })) }
function StartDesired { $script:calls += , 'start-desired'; 0 }
function MarketHours { [bool]$script:inSession }
function DeployHeld { [bool]$script:inSession }
$ProdEnv = @{ name = 'marketmind-prod' }
$script:stamps = @{}
function Get-MmContainerBuildSha($name) { $script:stamps[$name] }
function Get-MmServices { param($Kind) if ($Kind -eq 'session-reason') { @('market-data') } else { @() } }
function Deploy($sha, $svc) {
    $script:calls += , "deploy $sha"
    $script:deploySvc += , "$sha|$svc"
    $script:RunDockerLog = Join-Path $work 'run-docker.log'
    $script:RunDockerExit = $script:nextExit.Dequeue()
    if ($script:RunDockerExit -eq $RunDockerLockTimeoutExit) {
        Set-Content -LiteralPath $script:RunDockerLog -Value @('T-897: the nightly snapshot (since 06:12, 0 min ago, process 4120) holds the Docker lock; ''up'' waits up to 30 min...',
            "LOCK WAIT TIMED OUT: T-897: the nightly snapshot (since 06:12, 30 min ago, process 4120) still holds the Docker lock after 30 min; 'up' was never started (nothing was changed). Run it again when that has finished.")
    } else { Set-Content -LiteralPath $script:RunDockerLog -Value 'docker compose build failed' }
}
function WebStamp { $script:calls += , 'webstamp'; 'none' }
function RunningShaMismatch { $script:calls += , 'mismatch-check'; if ($script:RunDockerExit -ne 0) { 'web does not run marketmind/web:1a2b3c4d' } }
function PostDeployCheck { $script:calls += , 'check'; 0 }
function WatchDecisions { $null }
function Record($sha, $svc, $outcome) { $script:calls += , "record $sha $outcome" }
function LatestSmoke { '' }
function Get-MmDesiredGroups { param($Map, $Order) , @(@{ Sha8 = '99887766'; Services = @($Order | Where-Object { $Map.ContainsKey($_) }) }) }
function Format-MmDesiredLine { '99887766 (all)' }
function Remove-MmGoodSha { }
function Set-MmAwakeAfterDeploy { }

function Run([int[]]$exits) {
    $script:calls = @(); $script:said = @(); $script:deploySvc = @()
    $script:nextExit = [System.Collections.Generic.Queue[int]]::new(); foreach ($e in $exits) { $script:nextExit.Enqueue($e) }
    return (DeployWithSmoke '1a2b3c4d' '' -Reuse)
}

# 1. the lock wait timed out: never started, no rollback
$rc = Run @($RunDockerLockTimeoutExit, 0)
$deploys = @($script:calls | Where-Object { $_ -like 'deploy *' })
if ($rc -ne $RunDockerLockTimeoutExit) { $failures += "a never-started deploy returned $rc, not $RunDockerLockTimeoutExit" }
if ($deploys.Count -ne 1) { $failures += "a never-started deploy ran Run-Docker $($deploys.Count) times (a rollback started): $($script:calls -join ' | ')" }
if ($script:calls -contains 'check' -or $script:calls -contains 'webstamp' -or $script:calls -contains 'mismatch-check') { $failures += "a never-started deploy was checked: $($script:calls -join ' | ')" }
if (($script:calls | Select-Object -Last 2)[0] -ne 'desired restore') { $failures += "the desired-stack record was not put back: $($script:calls -join ' | ')" }
$row = @($script:calls | Where-Object { $_ -like 'record *' })
if ($row.Count -ne 1 -or $row[0] -notlike "record 1a2b3c4d NOT STARTED: the nightly snapshot (since 06:12, 30 min ago, process 4120) still holds the Docker lock after 30 min*") { $failures += "the deploy record row is wrong: $($row -join ' | ')" }
$text = $script:said -join "`n"
if ($text -notmatch "the deploy/gate of 1a2b3c4d NEVER STARTED: the nightly snapshot \(since 06:12, 30 min ago, process 4120\) still holds the Docker lock") { $failures += "no plain line naming the holder: $text" }
if ($text -notmatch 'no rollback') { $failures += "the lines do not say there is no rollback: $text" }
if ($text -notmatch [regex]::Escape('run it again when that has finished: scripts\mm.ps1 deploy 1a2b3c4d -WaitMinutes 60')) { $failures += "no command to run it again: $text" }
if ($text -match 'rolling back') { $failures += "a never-started deploy said it rolls back: $text" }

# 2. a longer wait asked for: the rerun line doubles it
$script:LockWaitMinutes = 45
if ((RerunLine) -ne 'scripts\mm.ps1 deploy 1a2b3c4d -WaitMinutes 90') { $failures += "the rerun line with -WaitMinutes 45 is '$(RerunLine)'" }
$script:LockWaitMinutes = 0

# 3. any other Run-Docker failure is a failed deploy: it still rolls back (unchanged behaviour)
$rc = Run @(1, 0)
$deploys = @($script:calls | Where-Object { $_ -like 'deploy *' })
if ($rc -ne 1 -or $deploys.Count -ne 2 -or $deploys[1] -ne 'deploy 99887766') { $failures += "a failed deploy did not roll back: rc $rc, $($script:calls -join ' | ')" }
if (($script:said -join "`n") -notmatch 'rolling back') { $failures += 'a failed deploy did not say it rolls back' }

# 3b. second review 17 Nov: a deploy started off-market that fails its check inside the session rolls back only the
# services it recreated (their build stamp), by the session rules: never market-data without the owner's reason, which
# becomes an alert (rollback-failed.json) instead of leaving the whole rollback refused and the failed build live
$KnownServices = @('broker', 'ideas', 'web', 'market-data')
$script:inSession = $true
$script:stamps = @{ 'marketmind-prod-broker' = '99887766aaaa'; 'marketmind-prod-ideas' = '1a2b3c4dbbbb'; 'marketmind-prod-web' = '1a2b3c4dcccc'; 'marketmind-prod-market-data' = '1a2b3c4ddddd' }
$rc = Run @(1, 0)
if ($rc -ne 1 -or (@($script:deploySvc) -join ' / ') -ne '1a2b3c4d| / 99887766|ideas,web') { $failures += "in session the rollback was not limited to the recreated services: $(@($script:deploySvc) -join ' / ')" }
$alert = Join-Path $work 'deploy-smoke\rollback-failed.json'
$a = try { Get-Content -LiteralPath $alert -Raw | ConvertFrom-Json } catch { $null }
if (-not $a -or (@($a.services) -join ',') -ne 'market-data' -or ($script:said -join ' ') -notmatch 'ALERT: market-data still run the failed build 1a2b3c4d') { $failures += "market-data left on the failed build raised no alert: $($script:said -join ' | ')" }
$script:inSession = $false; $KnownServices = @('broker', 'ideas', 'web'); $script:stamps = @{}
Remove-Item -LiteralPath $alert -ErrorAction SilentlyContinue

# 4. -WaitMinutes is taken out of the arguments before any verb, and a wrong value is refused
# (a child in a local temp folder: the gate may run this from a UNC working folder, scripts/win-script-tests.sh)
function MmChild([string[]]$a) {
    $o = Join-Path $work 'mm.out'
    $p = Start-Process powershell -PassThru -Wait -NoNewWindow -WorkingDirectory $work -RedirectStandardOutput $o -RedirectStandardError (Join-Path $work 'mm.err') `
        -ArgumentList (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$mm`"") + $a)
    return @{ Exit = $p.ExitCode; Out = "$(Get-Content -LiteralPath $o -Raw -ErrorAction SilentlyContinue)$(Get-Content -LiteralPath (Join-Path $work 'mm.err') -Raw -ErrorAction SilentlyContinue)" }
}
$r = MmChild @('deploy', '-WaitMinutes', 'abc')
if ($r.Exit -ne 2 -or $r.Out -notmatch 'refused: -WaitMinutes needs a number of minutes') { $failures += "-WaitMinutes abc was not refused (exit $($r.Exit)): $($r.Out)" }
$r = MmChild @('deploy', '-WaitMinutes', '45')
if ($r.Exit -ne 2 -or $r.Out -notmatch 'usage: deploy <gated sha>') { $failures += "-WaitMinutes 45 was read as the commit (exit $($r.Exit)): $($r.Out)" }

Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: a deploy whose Docker lock wait timed out never started: no check, no rollback, the record put back, one line naming the holder and the rerun command; a failed deploy still rolls back; -WaitMinutes is read before the verb' -ForegroundColor Green
