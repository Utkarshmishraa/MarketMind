#Requires -Version 5.1
<#
T-1595: replay one recorded session through the CURRENT code on the LOCAL machine (the dev stack's image), labelled
TEST / HISTORICAL REPLAY (never forwarded, never approvable), and write its report.

    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\dev-replay-day.ps1 -Date 2026-10-23
    ... -Date 2026-10-23 -Speed 6        # play the day forward at ~6 simulated seconds per wall second (watch it)
    ... -Date 2026-10-23 -NoWait         # start it and return; follow with: docker logs -f marketmind-dev-replay-day

What it does (no new replay engine: backtest.sandbox.run_day, T-1390, and its report, T-1391):
 1. Needs the dev stack running (`scripts\mm.ps1 dev up`); its name, image tag and URL come from
    deploy/docker/environments.json. Production containers and volumes are never touched.
 2. Input = the day's after-close backup local-data\volume-backup\<date> (a COPY of production), mounted READ-ONLY.
 3. Runs run_day in a one-off container of the dev ideas image (the code the dev stack runs) with no network,
    writing only into the dev replay volume: replay_lab/data/test-a-day/<date>/ (sandbox store, events, manifest).
 4. When the run ends: backtest.sandbox.report writes REPORT.md / report.json (replay vs the live record of that day)
    into the run folder, and the counts are printed.
Refused 08:15-15:45 IST on trading days (run_day's own check). Decision support only: nothing places an order.
#>
param(
    [Parameter(Mandatory = $true)] [ValidatePattern('^\d{4}-\d{2}-\d{2}$')] [string]$Date,
    [double]$Speed = 0,
    [string]$Start = 'CM_CAS.open',    # T-4121: run_day resolves a session anchor for the day's era (shared.session)
    [string]$End = 'FO.close+5m',     # 5 minutes after the F&O close (15:45 today, 15:50 from 7 Dec 2026)
    [string]$BackupDir = '',   # the day's after-close backup folder; default local-data\volume-backup\<date> of this checkout
    [switch]$NoWait
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
. (Join-Path $repo 'deploy\docker\Environments.ps1')
$dev = Get-MmEnvironment dev
if ($dev.kite_login) { throw 'T-1595: the dev environment must have kite_login false' }
$image = "marketmind/ideas:$($dev.image_tag)"
$volume = "$($dev.name)-replay-data"
$runner = "$($dev.name)-replay-day"
$data = '/opt/core/replay_lab/data'
$runRel = "test-a-day/$Date"
$runDir = "$data/$runRel"

function Say([string]$m) { Write-Host "[dev-replay-day] $m" -ForegroundColor Cyan }
function InVolume([string]$cmd) {
    # a short root shell over the dev replay volume only (no network)
    $out = @(& docker run --rm --network none --user 0 -v "${volume}:${data}" $image sh -c $cmd 2>&1)
    if ($LASTEXITCODE -ne 0) { throw "T-1595: dev volume step failed: $($out -join ' ')" }
    return $out
}

$backup = if ($BackupDir) { $BackupDir } else { Join-Path $repo "local-data\volume-backup\$Date" }
if (-not (Test-Path -LiteralPath (Join-Path $backup 'COMPLETE'))) { throw "T-1595: no complete after-close backup at $backup" }
$ideas = "$($dev.name)-ideas"
if ((& docker inspect -f '{{.State.Running}}' $ideas 2>$null) -ne 'true') {
    throw "T-1595: the dev stack is not running ($ideas). Start it: scripts\mm.ps1 dev up"
}

# a previous run of this day (and its runner) goes first; production is never named here
& docker rm -f $runner 2>&1 | Out-Null
InVolume "rm -rf '$runDir'; mkdir -p $data/test-a-day; chown 10001:10001 $data/test-a-day" | Out-Null

Say "replaying $Date ($Start-$End IST, speed $(if ($Speed -gt 0) { $Speed } else { 'flat out' })) with $image; input $backup (read-only)"
$src = $backup.Replace('\', '/')
& docker run -d --name $runner --network none --user 10001:10001 -w /opt/core -e TMPDIR=/tmp -e PYTHONDONTWRITEBYTECODE=1 `
    --memory 2g -v "${volume}:${data}" -v "${src}:/src:ro" $image `
    python -m backtest.sandbox.run_day --date $Date --source /src --out $runDir --start $Start --end $End --speed $Speed | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'T-1595: could not start the replay container' }

# the run has started once its copy is rewound (passes.jsonl is written after the rewind)
$ready = $false
foreach ($i in 1..180) {
    if ((InVolume "if [ -s '$runDir/passes.jsonl' ]; then echo yes; fi") -contains 'yes') { $ready = $true; break }
    if ((& docker inspect -f '{{.State.Running}}' $runner 2>$null) -ne 'true') { break }
    Start-Sleep -Seconds 2
}
if (-not $ready) { & docker logs --tail 30 $runner; throw 'T-1595: the replay stopped before its store was ready' }
# T-1862: the shared TEST store is retired (T-1851); the run keeps its own sandbox store in its folder, linked nowhere
Say "replay of $Date is running; its sandbox store is $runRel/sandbox/orchestrator.sqlite3 in the volume $volume"
if ($NoWait) { Say "running in the background: docker logs -f $runner"; exit 0 }

$last = ''
while ((& docker inspect -f '{{.State.Running}}' $runner 2>$null) -eq 'true') {
    $line = @(InVolume "tail -n 1 '$runDir/passes.jsonl' | cut -c1-60")[0]
    if ($line -ne $last) { Say "at $line"; $last = $line }
    Start-Sleep -Seconds 30
}
$code = [int](& docker inspect -f '{{.State.ExitCode}}' $runner)
& docker logs --tail 15 $runner
& docker rm $runner | Out-Null
if ($code -ne 0) { throw "T-1595: run_day exited $code (log: $runDir/engine.log in $volume)" }

Say 'run finished; writing the report (replay vs the live record of that day, read-only)'
& docker run --rm --network none --user 10001:10001 -w /opt/core -e PYTHONDONTWRITEBYTECODE=1 -v "${volume}:${data}" -v "${src}:/src:ro" $image `
    python -m backtest.sandbox.report --run $runDir
if ($LASTEXITCODE -ne 0) { throw 'T-1595: the report failed' }
Say "report: $runDir/REPORT.md in the volume $volume (read it: docker run --rm -v ${volume}:/d $image cat /d/$runRel/REPORT.md)"
exit 0
