<#
.SYNOPSIS
  The one way to run MarketMind's routine jobs (owner, 20 Oct 2026: "a unified way of doing things, updated as and when we
  encounter problems"). Works the same from PowerShell and from Git Bash:
      PowerShell:  .\scripts\mm.ps1 <command> [args]
      Git Bash:    powershell -NoProfile -ExecutionPolicy Bypass -File scripts/mm.ps1 <command> [args]
  It picks the right shell for each job (WSL for tests and the gate, Windows for Docker and git push) and carries the
  fixes for every trap we hit (docs/COMMANDS.md "Known problems"). When a command here fails for an environment reason,
  fix it HERE and add a line to Known problems, in the same commit.

  Commands
    gate [sha] [-Full]        T-2123: THE release gate, change-impact (scripts/impact-gate.sh: guards + syntax + the tests the
                              change reaches since what runs live; ~30-70 s; any time, low priority in the session hold).
                              -Full = the full suite with Playwright (the nightly report; refused in the session hold)
    nightly [sha]             T-2123: the full suite on develop as a report (never a blocker): each failed suite becomes or
                              updates a board ticket (scripts/nightly_report.py). The night rest starts it. Off-market only.
    guards [worktree|sha]     the guard manifest tests/guards.txt (every repo-wide check, ~1 min) on a commit's LF archive in
                              /var/tmp (T-1704; tests temp in /dev/shm); prints GUARDS PASSED <sha8>, the line agents hand back with. Any time.
    precheck <area>           scripts/precheck.sh client|python|ops|all (WSL)
    impact [worktree|sha] [-Base <sha>]
                              T-4049: THE pre-gate check of a branch before hand-back or merge: the release gate's own
                              runner (impact-gate.sh: guards, syntax, the change-impact selection, a time limit per test)
                              on the committed head, against what runs live; no gate evidence. Ends PRECHECK PASSED <sha8>.
    test-js                   Desk/dashboard node tests: node --test core/tests/*.js (WSL)
    deploy <sha> [service ...] [-OwnerReason '<why>']
                              T-3802 (owner 17 Nov 2026: only the collector deploy is blocked in market hours): any time.
                              In session it restarts only the app services the change reaches (scripts/hotfix_plan.py
                              session), says which restart and which keep running, never market-data without the owner's
                              written reason (-OwnerReason: a restart drops the live quote stream), never the collector
                              (a change that reaches it waits for deploy collector after the session); an ideas restart
                              pauses alerts for about a minute. Refused in session (exit 3, nothing restarted): a schema
                              change, a dependency lock, a change that would leave market-data or the collector on old
                              code beside the others (unless -OwnerReason restarts market-data, or -PartialDeploy '<why>'
                              accepts it, logged with the Windows user), a jobs restart over a running backtest, and
                              (T-4082) a deploy that leaves the collector waiting while shared code or config files
                              differ from the commit it runs (scripts/collector_drift.py; unknown counts as drift;
                              -PartialDeploy '<why>' accepts it and the files go into the deploy-log row). Exit 4 =
                              nothing restarted, 5 = partial (services wait; the watchdog reminds after the session).
                              Otherwise:
                              Docker deploy of a gated SHA, then the post-deploy check (T-2123, scripts/post_deploy_check.py:
                              each covered container healthy + its key HTTP reads, seconds; the "smoke" of the records
                              below); a failed check redeploys the last good SHA
                              from its commit-tagged images (T-1416: no rebuild when marketmind/<service>:<sha8> exist).
                              T-1488: refused without local-data\gate-logs\<sha8> RELEASE GATE PASSED; [-NoGate '<reason>']
                              deploys anyway and records why. Every deploy and rollback adds a
                              local-data\deploy-smoke\deploy-log.tsv row with its lane and evidence.
                              T-2442: deploy, rollback and deploy collector each take the one deploy lock
                              (local-data\deploy-smoke\deploy.lock: a second one is refused, naming the first) and write
                              the desired-stack record (desired.json) that the morning start reads; Run-Docker refuses
                              before recreating anything when an image of the commit is missing (image pre-flight).
                              A deploy while the stack rests for the night says so, starts the app stack (the rest of
                              it from the record first, for one service) and clears the resting mark.
                              T-1707: a passed gate of a commit with the same tree counts (the main merge commit of a
                              gated develop); the deploy reuses existing commit-tagged images (also a same-tree commit's)
                              and recreates only the services whose image or config changed ([-RestartAll]: every one);
                              it prints "backtest fingerprint changes: yes/no". T-1493: a deploy covering ideas then
                              watches it (ops.conf DEPLOY_WATCH_*, 5 min): errors roll back, slowness never does.
                              T-3796: a deploy waits up to 30 min for the Docker lock (the nightly snapshot, another
                              deploy); when the wait times out it NEVER STARTED: no rollback, one line naming the holder
                              and since when, and the command to run again. [-WaitMinutes <n>] (deploy, deploy
                              collector, rollback) lets it wait longer on purpose.
    release <sha>             owner 12 Nov 2026: gate + app deploy + collector deploy in ONE command, in that order, each the
                              very command above (its own lock, evidence, checks and rollback); stops at the first failure
                              and prints one timing table (also local-data\deploy-smoke\release-timings.tsv). Any time
                              (T-3802: in session the app deploy restarts only what the change reaches and the collector
                              step waits for its window). A passed gate of the same tree is not run again (T-1707).
    release <sha> [-NoPush]   Pipeline 17 Nov 2026: THE normal release, one plain progress line per step with seconds:
                              gate, deploy app, deploy collector (skipped when nothing it is built from changed since the
                              commit it runs, or outside its window), push-develop, pr-develop (-NoPush: not those two).
    push-develop <sha>        develop to GitHub when <sha> is on it (the pre-push hook's dev gate as always)
    pr-develop <sha>          the develop -> main pull request: says the open one, or raises it (the owner merges)
    deploy collector <sha>    T-2123: THE only way to change the collector (its own compose project <prod>-feed and
                              image): refused 08:15-15:45 IST on trading days (shared.session), no override; a gated SHA;
                              then its post-deploy check, a failure puts last-good-collector.txt back. No other deploy,
                              rollback, rest of the app or watchdog restart touches it.
    rollback [sha] [service]  start the last good SHA (or <sha>) from its commit-tagged images, no build (T-1416); rebuilds
                              only when a tag is missing; then the smoke. -DryRun says REUSE or BUILD and changes nothing.
                              T-1488: only to a smoke-passed commit (last-good.txt / good-history.txt)
    smoke [sha]               on demand only (T-2123: never part of a deploy): Playwright smoke of the live stack (T-1133):
                              pages read-only + one no-op write probe (T-1275)
    cleanup [-DryRun]         daily cleanup (T-1135); skips market hours
    dev up|down [-Mirror] [-Debug]
                              the local copy (T-1137, T-1575: its one URL is in deploy/docker/environments.json): own
                              containers/data/images, Kite login refused; replay data, or -Mirror = production's live
                              market data read-only. Prints the URL; exit 0 only when the stack came up. Any time.
                              -Debug (T-2440): broker, ideas, trades and market-data start under debugpy
                              (compose.dev-debug.yaml), debug ports 127.0.0.1:5678-5681 for VS Code's "Attach to ..."
                              entries; never production. Without -Debug the dev up is unchanged.
    ai on|off|status          the AI service (T-1172, T-1258). ai-mode on-demand: start/stop only the ai container
                              (its screens are the web app's AI tab, T-1225), from the image the last full deploy built.
                              ai-mode always (this PC): the container stays up (it writes the news); on/off only load or
                              unload the model in Ollama; status shows the container and whether a model is loaded (Run-Docker -Action ai-on|ai-off); off is a normal state. Any time.
                              off also stops the watchdog's market-hours reload for the rest of today (T-1271).
    start (or morning)        T-2063: THE morning command. Starts the local AI (Ollama) and the production stack from the
                              last good release (no build), waits until every service is healthy, runs the readiness
                              checks (settings_overview --verify-live, the morning go/no-go), says what to do next (log in
                              to Kite) and waits for that login; then the instrument list / warm-up, the go/no-go again
                              and the backtest state follow by themselves. [-NoWait] stops after the readiness checks.
    start-desired             T-2442: start the app stack exactly as the desired-stack record says (local-data\deploy-smoke\
                              desired.json: per service the commit that should run; written only by deploy, rollback and
                              rollback), from the commit-tagged images, never a build: a missing image refuses with the
                              list before anything starts. `start` runs it; under the one deploy lock.
    rest [session]            T-2063: stop the production stack and the local AI for the night (the watchdog runs it by
                              itself once the after-close chain's summary is done; refused inside the session hold).
    rest-collector [session]  T-2344: stop only the collector (its own project) once its after-close work is done (tick
                              tape compacted, the collector jobs of config/batches.yaml succeeded); the watchdog runs it by
                              itself; refused from the morning start of a trading day until the session hold ends
                              (T-4154, as rest). The app stack still rests after the chain.
    vm-size                   T-3804: with the stack at rest, bring the WSL VM to the size of the part of the day
                              (deploy/ops.conf WSL_VM_*); never inside the session window.
    vm-align                  T-3804: shortly before a session morning, stop a stack that runs on another size, set the
                              session size and start it again (the watchdog runs it by itself); refused at any other time.
#>
param([Parameter(Position = 0)][string]$Command = 'help', [Parameter(Position = 1, ValueFromRemainingArguments = $true)][string[]]$Rest)
$ErrorActionPreference = 'Continue'
$repo = Split-Path $PSScriptRoot -Parent
$wslRepo = '/mnt/' + $repo.Substring(0, 1).ToLower() + ($repo.Substring(2) -replace '\\', '/')
# Known problem 1: launched from Git Bash, PATH starts with Git's /usr/bin, whose tar reads "D:" as a remote host.
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot;" + $env:PATH

function Say([string]$m) { Write-Host "[mm] $m" }   # Write-Host: a function's Write-Output becomes its return value
function InWsl([string]$script, [string[]]$scriptArgs = @()) {
    # Known problem 2: never pass pipes, $ or quotes through wsl.exe bash -c; always run a script file.
    Say "wsl: bash $script $($scriptArgs -join ' ')"
    # Known problem 9: every WSL script goes through wsl-run.sh, which strips Windows line endings first
    & wsl.exe -d Ubuntu-22.04 -u root -- bash "$wslRepo/scripts/wsl-run.sh" "$wslRepo/$script" @scriptArgs | Out-Host
    return $LASTEXITCODE
}
function MarketHours {
    # Known problem 8: a plain weekday check treated NSE holidays as trading days; use the one holiday-aware rule
    . (Join-Path $repo 'deploy\docker\MarketHoursHold.ps1')
    # T-1494 / T-1521: the session hold from deploy\ops.conf (FREEZE_START/FREEZE_END), the same window and file
    # scripts/market_hours_guard.py holds inside release-gate.sh; $script:Freeze keeps it for the refusal texts
    $script:Freeze = Get-ChangeFreezeHold
    return $script:Freeze.Held
}
function FreezeEnd {
    # G9: today's freeze end from the one hold rule (15:45 on a regular day, 15:50 on Muhurat), never a typed time
    if (-not $script:Freeze) { [void](MarketHours) }
    if ($script:Freeze.End) { return "$($script:Freeze.End) IST" }
    return 'the change-freeze end'
}
# T-1488: MM_EVIDENCE_ONLY_ROOT (tests only) reads the deploy evidence from that folder and stops right after the
# evidence check of deploy/rollback, so a test can never start a real deploy
$localData = if ($env:MM_EVIDENCE_ONLY_ROOT) { $env:MM_EVIDENCE_ONLY_ROOT } else { Join-Path $repo 'local-data' }
$lastGood = Join-Path $localData 'deploy-smoke\last-good.txt'
. (Join-Path $repo 'deploy\docker\DeployEvidence.ps1')   # T-1487/T-1488: the evidence rules and the deploy record
$script:Lane = ''; $script:LaneEvidence = ''; $script:EmergencyReason = ''
function TakeOption([string[]]$items, [string]$name) {
    # '<name> <value>' out of the positional arguments: @{ Found; Value; Rest }
    $items = @($items | Where-Object { $_ -ne $null })
    $i = [array]::IndexOf([string[]]$items, $name)
    if ($i -lt 0) { return @{ Found = $false; Value = ''; Rest = $items } }
    $value = if ($i + 1 -lt $items.Count) { "$($items[$i + 1])".Trim() } else { '' }
    return @{ Found = $true; Value = $value; Rest = @(@($items | Select-Object -First $i) + @($items | Select-Object -Skip ($i + 2))) }
}
# T-3796: -WaitMinutes <n> (deploy, deploy collector, rollback): how long the Run-Docker lock wait may last before
# the deploy gives up without starting (default 30 min, deploy/docker/Run-Docker.ps1); the lead lets a deploy wait out a
# long nightly snapshot on purpose. Taken out of the arguments before the verbs read them.
$script:LockWaitMinutes = 0
$waitOpt = TakeOption $Rest '-WaitMinutes'
if ($waitOpt.Found) {
    $wm = 0.0
    if (-not [double]::TryParse($waitOpt.Value, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$wm) -or $wm -le 0 -or $wm -gt 600) {
        Say "refused: -WaitMinutes needs a number of minutes above 0 and at most 600, e.g. -WaitMinutes 60"; exit 2
    }
    $script:LockWaitMinutes = $wm; $Rest = @($waitOpt.Rest)
}
. (Join-Path $repo 'deploy\docker\RunDockerLock.ps1')   # T-3796: $RunDockerLockTimeoutExit, the "never started" exit
function LockTimeoutText([string]$rdLog) {
    # Run-Docker's own line (who holds the lock, since when), without its prefix
    $line = @(Get-Content -LiteralPath $rdLog -ErrorAction SilentlyContinue | Where-Object { $_ -match 'LOCK WAIT TIMED OUT: |SESSION OPENED: ' } | Select-Object -Last 1)
    if ($line) { return ($line[0] -replace '^.*(LOCK WAIT TIMED OUT|SESSION OPENED): (T-897: )?', '') }
    return 'another Run-Docker held the Docker lock for the whole wait'
}
function NotStarted([string]$what, [string]$rdLog) {
    Say "the $what NEVER STARTED: $(LockTimeoutText $rdLog)"
    Say 'nothing changed (no image built, no container replaced), so there is no rollback'
    Say "run it again when that has finished: $(RerunLine)"
}
function RerunLine {
    # the command that was run, for "run it again": this verb and its arguments, with a longer lock wait
    $wait = [math]::Max(60, [math]::Ceiling(2 * $(if ($script:LockWaitMinutes -gt 0) { $script:LockWaitMinutes } else { 30 })))
    return "scripts\mm.ps1 $Command $(@($Rest | Where-Object { $_ }) -join ' ') -WaitMinutes $wait".Replace('  ', ' ')
}
function EvidenceOnly([hashtable]$ev) {
    if (-not $env:MM_EVIDENCE_ONLY_ROOT) { return }
    Say "evidence OK ($($ev.Lane): $($ev.Evidence)); MM_EVIDENCE_ONLY_ROOT is set, nothing deployed"; exit 0
}
. (Join-Path $repo 'deploy\docker\Environments.ps1')   # T-1575: the one list of environments (prod, dev)
$ProdEnv = Get-MmEnvironment prod
$DevEnv = Get-MmEnvironment dev
function LatestSmoke {
    # T-1459: post-deploy-smoke.sh keeps one folder per attempt (<UTC stamp>-<sha8>) and names the newest in latest.txt
    $f = Join-Path (Split-Path $lastGood) 'latest.txt'
    if (Test-Path -LiteralPath $f) { return ((Get-Content -LiteralPath $f -TotalCount 1).Trim() -replace '^/mnt/([a-z])/', '$1:/') }
    return ''
}
function Record([string]$sha, [string]$service, [string]$outcome, [string]$folder = '', [string]$lane = $script:Lane, [string]$evidence = $script:LaneEvidence) {
    # T-1459: one append-only row per deploy attempt, so a self-rollback is always explainable afterwards;
    # T-1488: with the lane and the evidence it was allowed on (DeployEvidence.ps1, the one writer)
    Add-MmDeployRecord -LocalData $localData -Sha $sha -Services $service -Outcome $outcome -Folder $folder -Lane $lane -Evidence $evidence -Repo $repo
}
. (Join-Path $repo 'deploy\docker\DeployImages.ps1')   # T-1416: commit-tagged images and the good-commit history
. (Join-Path $repo 'deploy\docker\DesiredStack.ps1')   # T-2442: the desired-stack record, the deploy lock, the pre-flight
. (Join-Path $repo 'deploy\docker\ReleaseSteps.ps1')   # owner 12 Nov 2026: mm release, Test-MmReleaseFast (RELEASE_FAST_UNTIL)
# T-2442: the night rest's markers (deploy/docker/rest_cycle.py, the watchdog's state folder of the production data root)
$prodStateDir = Join-Path (Join-Path $repo ($ProdEnv.data_dir -replace '/', '\')) 'watchdog'
$script:DeployLock = $null
function TakeDeployLock([string]$action, [string]$sha) {
    # T-2442: one deploy, rollback, collector deploy or start at a time; a second one is refused (exit 2)
    try { $script:DeployLock = Enter-MmDeployLock -LocalData $localData -Action $action -Sha $sha } catch { Say $_.Exception.Message; exit 2 }
}
function StartDesired([string[]]$Except = @(), [string]$Why = 'mm start-desired: the stopped stack from the desired-stack record (same images)') {
    # T-2442: start the app stack as the desired-stack record says (per service its commit; last-good.txt for every service
    # while no record exists yet), from the commit-tagged images, never a build. Pre-flight first: every image of every
    # group exists, otherwise refused (3) with the list and nothing started. One Run-Docker up per commit (one group = the
    # whole stack as before; a stack deployed in parts = two groups, each -Service). Returns 0 / 1 (a start failed) / 2 / 3.
    $map = Get-MmDesiredMap -LocalData $localData -Services $KnownServices
    if (-not $map.Count) { Say 'no desired-stack record and no last good release (local-data\deploy-smoke): run a deploy first'; return 2 }
    $aiHost = AiHostMode
    $want = @(Get-MmDeployServices -AllServices $KnownServices -AiAlways ($aiHost -and $aiHost.Mode -eq 'always') -AiRunning (Test-MmAiRunning -Project $ProdEnv.name) |
        Where-Object { $_ -notin $Except -and $map.ContainsKey($_) })
    if (-not $want) { Say 'start-desired: nothing to start'; return 0 }
    $sub = @{}; foreach ($s in $want) { $sub[$s] = $map[$s] }
    $groups = @(Get-MmDesiredGroups -Map $sub -Order $KnownServices)
    $missing = @(Get-MmMissingImages -Groups $groups)
    if ($missing) { Say "refused (T-2442 image pre-flight): missing $($missing -join ', '); nothing was started or stopped. Deploy a gated commit: deploy <sha>"; return 3 }
    Say "starting from the desired-stack record: $(Format-MmDesiredLine -Groups $groups) (no build)"
    foreach ($g in $groups) {
        $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo 'deploy\docker\Run-Docker.ps1'), '-Action', 'up', '-Ref', $g.Sha8,
            '-ReuseImages', '-NoBuild', '-AllowInSession', '-Reason', $Why)
        if ($groups.Count -gt 1 -or $Except) { $a += @('-Service', ($g.Services -join ',')) }
        $env:MM_SMOKE_BY_CALLER = '1'   # the caller checks health (mm start waits for every service; a deploy runs its own check)
        $all = New-Object System.Collections.Generic.List[string]
        & powershell.exe @a 2>&1 | ForEach-Object { $all.Add("$_"); "$_" } | Where-Object { $_ -match 'Started|Healthy|Error|error:|refus|Could not|FAIL|Exception|T-1416|T-1707|T-2442|Recreating only' } | ForEach-Object { Write-Host "  $_" }
        if ($LASTEXITCODE -ne 0) {
            # T-4154: the line that says why, from all of Run-Docker's lines (the filter above may not have shown it)
            $code = $LASTEXITCODE; $why = Get-MmFailureReason -Lines $all.ToArray()
            Say "start of $($g.Sha8) ($($g.Services -join ', ')) FAILED (Run-Docker exit $code)$(if ($why) { ": $why" })"; return 1
        }
    }
    return 0
}
function BrowserSmoke([string]$sha) {
    # T-1133 / T-2123: the Playwright smoke of the live pages, ON DEMAND only (`mm smoke`); never part of a deploy
    return (InWsl 'scripts/post-deploy-smoke.sh' @($sha, $ProdEnv.url, $sha))
}
function PostDeployCheck([string]$sha, [string]$service, [string]$stamp, [bool]$aiWasRunning, [string[]]$Services = @(), [string]$GoodFile = $lastGood) {
    # T-2123 (owner 28-29 Oct 2026: no browser testing after a deploy): every covered service's container healthy and
    # its key reads (services.json health_reads) answering over HTTP, in seconds (scripts/post_deploy_check.py, Windows
    # Python). Pass = this commit is the last good one (and tops good-history.txt, written by the check).
    if (-not $stamp) { $stamp = $sha }   # 'none': the web app was not part of this deploy, its stamp is not checked
    $aiHost = AiHostMode
    $covered = if ($Services) { $Services } else { Get-MmDeployServices -AllServices $KnownServices -Service @("$service" -split ',' | Where-Object { $_ }) -AiAlways ($aiHost -and $aiHost.Mode -eq 'always') -AiRunning $aiWasRunning }
    $py = Join-Path $repo '.venv-win\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $py)) { $py = 'python' }
    & $py -X utf8 (Join-Path $repo 'scripts\post_deploy_check.py') --sha $sha --services ($covered -join ',') --stamp $stamp `
        --base $ProdEnv.url --prefix $ProdEnv.name --root $repo | Out-Host
    $code = $LASTEXITCODE
    if ($code -eq 0 -and $sha) {
        New-Item -ItemType Directory -Force -Path (Split-Path $GoodFile) | Out-Null; Set-Content -LiteralPath $GoodFile -Value $sha -Encoding ascii
    }
    return $code
}
function BacktestFingerprint([string]$full) {
    # T-2269: does the change since the last good deploy touch a backtest fingerprint file? The list is gate_store.py's
    # own (scripts/hotfix_plan.py backtest_inputs). T-3802: a note in session too (the deploy only queues the rebuild).
    $base = if (Test-Path -LiteralPath $lastGood) { (Get-Content -LiteralPath $lastGood -TotalCount 1).Trim() } else { '' }
    if (-not $base -or -not $full) { Say 'backtest fingerprint: no last good deploy recorded, not checked'; return 0 }
    $py = Join-Path $repo '.venv-win\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $py)) { $py = 'python' }
    $a = @('-X', 'utf8', (Join-Path $repo 'scripts\hotfix_plan.py'), 'backtest', '--repo', $repo, '--base', $base, '--sha', $full)
    & $py @a 2>&1 | ForEach-Object { Say ('backtest fingerprint: ' + ("$_" -replace '^(REFUSED|NOTE|ERROR)\t', '')) }
    return $LASTEXITCODE
}
function SessionPlan([string]$full, [string[]]$named = @(), [switch]$OwnerReason, [switch]$Partial) {
    # T-3802 (owner 17 Nov 2026: "Only collector deployment should be blocked in market hours ... Fix and optimize it"):
    # inside the session hold a deploy or rollback restarts only the app services the change reaches, each against the
    # commit it runs now (desired-stack record); market-data only with -OwnerReason; the collector never (its change
    # waits for deploy collector). scripts/hotfix_plan.py session decides; this prints it in plain lines.
    # Safety review 17 Nov: a change that would leave a waiting service on old code beside the restarted ones (S2), a
    # schema change or a dependency lock (S2 / S4), or a jobs restart over a running backtest is refused (Exit 3) unless
    # the owner's reason restarts market-data or -PartialDeploy accepts it.
    # Returns @{ Exit (0 / 2 cannot tell / 3 refused); Restart = services; Waits = service -> why; Old = service -> files }.
    $map = Get-MmDesiredMap -LocalData $localData -Services $KnownServices
    $py = Join-Path $repo '.venv-win\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $py)) { $py = 'python' }
    $a = @('-X', 'utf8', (Join-Path $repo 'scripts\hotfix_plan.py'), 'session', '--repo', $repo, '--sha', $full)
    foreach ($k in $map.Keys) { $r = Resolve-MmFullSha -Repo $repo -Ref $map[$k]; if ($r) { $a += @('--running', "$k=$r") } }
    foreach ($n in $named) { $a += @('--service', $n) }
    if ($OwnerReason) { $a += '--owner-reason' }
    if ($Partial) { $a += '--partial' }
    $lines = @(& $py @a 2>&1 | ForEach-Object { "$_" })
    $code = $LASTEXITCODE
    $out = @{ Exit = $code; Restart = @(); Waits = @{}; Keep = @{}; Old = @{}; Refused = @() }
    if ($code -notin @(0, 3)) { $lines | ForEach-Object { Say "session plan: $_" }; $out.Exit = 2; return $out }
    foreach ($ln in $lines) {
        $c = $ln -split "`t"
        switch ($c[0]) {
            'RESTART' { $out.Restart = @("$($c[1])" -split ' ' | Where-Object { $_ }) }
            'WAIT' { $out.Waits[$c[1]] = $c[2] }
            'KEEP' { $out.Keep[$c[1]] = $c[2] }
            'OLD' { $out.Old[$c[1]] = $c[2] }
            'REFUSED' { $out.Refused += $c[1] }
            'NOTE' { Say "backtest fingerprint: $($c[1])" }
        }
    }
    $end = FreezeEnd
    Say "in session: restarts $(if ($out.Restart) { $out.Restart -join ', ' } else { 'nothing' }); keeps running: $(if ($out.Keep.Count) { @($out.Keep.Keys | Sort-Object) -join ', ' } else { 'none' }) (no change reaches them or not named); the collector keeps running"
    foreach ($w in @($out.Waits.Keys | Sort-Object)) {
        if ($w -in $FeedServices) { Say "the collector change waits for scripts\mm.ps1 deploy collector $($full.Substring(0, 8)) after $end" }
        else { Say "$w waits: $($out.Waits[$w]); after $end a deploy restarts it" }
    }
    foreach ($o in @($out.Old.Keys | Sort-Object)) { Say "$o would keep running the old code of: $($out.Old[$o])" }
    if ($out.Restart -contains 'jobs') {
        # the watchdog's record of a backtest running in the jobs container (local-data\docker\watchdog\heavy-work.json)
        $hw = Join-Path $localData 'docker\watchdog\heavy-work.json'
        # second review 17 Nov: fail closed: no record, an unreadable one or one older than 15 min is an unknown state
        $busy = try {
            $j = Get-Content -LiteralPath $hw -Raw -ErrorAction Stop | ConvertFrom-Json
            $age = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - [long]$j.at_epoch
            if ($age -ge 900 -or $age -lt -60) { "its state is unknown: the watchdog's heavy-work record is $([math]::Floor($age / 60)) min old" }
            elseif ($j.backtest) { "it is running a backtest ($("$($j.why)".Trim()))" } else { '' }
        } catch { "its state is unknown: no readable heavy-work record ($hw)" }
        if ($busy -and -not $Partial) { $out.Refused += "jobs is not restarted: $busy; -PartialDeploy '<why>' restarts it anyway, or deploy without jobs" }
        elseif ($busy) { Say "jobs restarts although $busy`: -PartialDeploy accepts it" }
    }
    if ($out.Refused.Count) {
        foreach ($r in $out.Refused) { Say "refused in session: $r" }
        $out.Exit = 3; return $out
    }
    if ($out.Restart -contains 'ideas') {
        Say 'ideas restarts: the Desk, alerts and new ideas pause until it is healthy again (start allowance 60 s; its caches refill over the next minutes)'
    }
    if ($out.Restart -contains 'jobs') {
        Say 'jobs restarts: the session recorder starts again and re-reads the ideas inbox from its log (events of the gap still recorded, their lag reads late); a running batch job runs again at its next slot'
    }
    return $out
}
function CollectorDriftCheck([string]$full, [string[]]$Waiting = @(), [string]$PartialReason = '') {
    # T-4082 (from T-3890; 17 Nov 11:05 IST: 0dcee878 went to seven app services in session while the collector kept its
    # older signal_engine.yaml and shared code for the rest of the day): when an in-session deploy leaves the collector
    # waiting, scripts\collector_drift.py lists the code and config files the collector shares with the app that differ
    # between the commit it runs (last-good-collector.txt) and the commit being deployed. Drift, or a comparison that
    # cannot be made, refuses the deploy before anything restarts, unless the owner's -PartialDeploy '<why>' accepts
    # it; then the files are printed and go into the deploy-log row. Read-only (git and files); it never touches the
    # collector, and it only ever restarts less.
    # Returns @{ Exit = 0 go on / 3 refused; Refused = why; Note = text for the deploy-log row ('' = no drift) }.
    $out = @{ Exit = 0; Refused = ''; Note = '' }
    if (-not @($Waiting | Where-Object { $_ -in $FeedServices }).Count) { return $out }
    $running = if (Test-Path -LiteralPath $lastGoodCollector) { "$(Get-Content -LiteralPath $lastGoodCollector -TotalCount 1)".Trim() } else { '' }
    $files = @(); $code = 2; $first = 'collector drift: unknown, no record of the commit the collector runs (last-good-collector.txt)'
    if ($running) {
        $py = Join-Path $repo '.venv-win\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $py)) { $py = 'python' }
        $a = @('-X', 'utf8', (Join-Path $repo 'scripts\collector_drift.py'), '--repo', $repo, '--running', $running, '--target', $full)
        $lines = @(& $py @a 2>&1 | ForEach-Object { "$_" })
        $code = $LASTEXITCODE
        $first = "$(@($lines | Where-Object { $_ -match '^collector drift' })[0])"
        $files = @($lines | Where-Object { $_ -match '^  \S' } | ForEach-Object { $_.Trim() })
    }
    if ($code -eq 0) { Say $first; return $out }
    $shown = (@($files | Select-Object -First 20) -join ', ') + $(if ($files.Count -gt 20) { " and $($files.Count - 20) more" })
    if ($code -eq 3 -and $files.Count) {
        $what = "the collector would keep its older copy of $($files.Count) file(s) it shares with the app until its own deploy: $shown"
        $out.Note = "collector drift ($($files.Count)): $shown"
    } else {
        # exit 2, any other exit, or a drift answer without its list: unknown is treated as drift
        $what = "it could not be checked which shared files the collector would keep an older copy of ($(if ($first) { $first } else { "collector_drift.py exit $code" })): treated as drift"
        $out.Note = 'collector drift: unknown (treated as drift)'
    }
    if (-not $PartialReason) {
        Say "refused in session: $what"
        Say "to deploy anyway: -PartialDeploy '<why>' (the owner accepts it); or wait for $(FreezeEnd), then deploy and scripts\mm.ps1 deploy collector $($full.Substring(0, 8))"
        $out.Exit = 3; $out.Refused = $what; $out.Note = ''
        return $out
    }
    Say "collector drift accepted (-PartialDeploy): $what"
    return $out
}
function RollbackAlert([string]$sha8, [string[]]$services, [string]$why) {
    # second review 17 Nov: a failed deploy's services that could not be rolled back in session stay on the failed build:
    # one loud line now and local-data\deploy-smoke\rollback-failed.json, which the watchdog raises as a report row at
    # once (deploy/docker/watchdog.py rollback_failed_actions) until a deploy or rollback of them passes
    Say "ALERT: $($services -join ', ') still run the failed build $sha8 ($why): roll back by hand: scripts\mm.ps1 rollback <good sha> $($services -join ' ') -OwnerReason '<why>'"
    $f = Join-Path $localData 'deploy-smoke\rollback-failed.json'
    New-Item -ItemType Directory -Force -Path (Split-Path $f) | Out-Null
    @{ sha8 = $sha8; services = @($services); why = $why; at = (Get-Date).ToString('yyyy-MM-dd HH:mm') } | ConvertTo-Json -Compress | Set-Content -LiteralPath $f -Encoding ascii
}
function SessionWaits([string]$sha8 = '', [string[]]$Waiting = @(), [string[]]$Covered = @()) {
    # T-3802 safety review S5: local-data\deploy-smoke\session-waits.json names the services an in-session deploy left
    # on an older commit (market-data without the owner's reason, the collector); after the session the watchdog raises
    # one plain report row from it (deploy/docker/watchdog.py session_wait_actions) until a deploy covers them.
    # -Waiting adds them; -Covered (a passed deploy of those services, or of the collector) takes them off.
    $f = Join-Path $localData 'deploy-smoke\session-waits.json'
    $cur = try { Get-Content -LiteralPath $f -Raw -ErrorAction Stop | ConvertFrom-Json } catch { $null }
    $list = @(@($cur.services) | Where-Object { $_ -and $_ -notin $Covered })
    $sha = if ($Waiting) { $sha8 } else { "$($cur.sha8)" }
    $list = @(@($list) + @($Waiting) | Where-Object { $_ } | Select-Object -Unique)
    if (-not $list.Count) { Remove-Item -LiteralPath $f -ErrorAction SilentlyContinue; return }
    New-Item -ItemType Directory -Force -Path (Split-Path $f) | Out-Null
    @{ sha8 = $sha; services = $list; at = (Get-Date).ToString('yyyy-MM-dd HH:mm') } | ConvertTo-Json -Compress | Set-Content -LiteralPath $f -Encoding ascii
}
function DeployCollector([string]$sha) {
    # T-2123: the collector's own project (Run-Docker.ps1 -Action feed-up: its own image and context), then the
    # post-deploy check of the collector; a failed check puts the last good collector commit back
    $prev = if (Test-Path -LiteralPath $lastGoodCollector) { (Get-Content -LiteralPath $lastGoodCollector -TotalCount 1).Trim() } else { '' }
    # T-2442: the collector's own desired record (desired-collector.json), the same writer as the app's
    $fullC = Resolve-MmFullSha -Repo $repo -Ref $sha
    $sha8 = Get-MmSha8 $(if ($fullC) { $fullC } else { $sha })
    $beforeC = Read-MmDesiredStack -LocalData $localData -Record collector
    $baseC = Get-MmDesiredMap -LocalData $localData -Services $FeedServices -Record collector
    Set-MmDesiredStack -LocalData $localData -Record collector -Services $FeedServices -Sha8 $sha8 -By $script:Lane -Why "deploy collector $sha8" -State deploying -Base $baseC
    $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo 'deploy\docker\Run-Docker.ps1'), '-Action', 'feed-up', '-Ref', $sha, '-ReuseImages')
    if ($script:LockWaitMinutes -gt 0) { $a += @('-LockWaitMinutes', "$($script:LockWaitMinutes)") }   # T-3796
    $env:MM_SMOKE_BY_CALLER = '1'
    Say "deploy collector $sha (project $($ProdEnv.name)-feed)"
    # owner, 12 Nov 2026 (release speed): the whole Run-Docker output in one log, as the app deploy keeps (T-2314), so the
    # collector's build and start times can be measured; the console keeps the short view
    $rdDir = Join-Path $localData 'deploy-smoke'
    if (-not (Test-Path -LiteralPath $rdDir)) { New-Item -ItemType Directory -Force -Path $rdDir | Out-Null }
    $rdLog = Join-Path $rdDir ("run-docker-collector-{0}-{1}.log" -f $sha8, (Get-Date -Format 'yyyyMMddTHHmmss'))
    & powershell.exe @a 2>&1 | ForEach-Object { "$_" } | Tee-Object -FilePath $rdLog | Where-Object { $_ -match 'Started|Healthy|Error|error:|refus|Could not|FAIL|T-2123|T-897|SESSION OPENED|Exception|FAST' } | ForEach-Object { Write-Host "  $_" }
    $rd = $LASTEXITCODE
    if ($rd -eq $RunDockerLockTimeoutExit) {   # T-3796: the lock wait timed out, nothing was started or changed
        Set-MmDesiredStack -LocalData $localData -Record collector -Restore -From $beforeC -Why "collector deploy of $sha8 never started (Docker lock wait timed out)"
        NotStarted "collector deploy of $sha8" $rdLog; Record $sha 'collector' "NOT STARTED: $(LockTimeoutText $rdLog)"; return $RunDockerLockTimeoutExit
    }
    if ($rd -ne 0) {
        Set-MmDesiredStack -LocalData $localData -Record collector -Restore -From $beforeC -Why "collector deploy of $sha8 failed before start"
        Say "collector deploy FAILED (Run-Docker exit $rd): the running collector is unchanged"; Record $sha 'collector' "NOT DEPLOYED (Run-Docker exit $rd)"; return 1
    }
    $code = PostDeployCheck $sha 'collector' 'none' $false -Services $FeedServices -GoodFile $lastGoodCollector
    if ($code -eq 0) {
        Set-MmDesiredStack -LocalData $localData -Record collector -Services $FeedServices -Sha8 $sha8 -By $script:Lane -Why "deploy collector $sha8, check passed"
        Record $sha 'collector' 'DEPLOYED, smoke passed (collector)' (LatestSmoke); Say "DEPLOYED collector $sha, check PASSED"
        SessionWaits -Covered @($FeedServices); return 0
    }
    Record $sha 'collector' "SMOKE FAILED (smoke exit $code)" (LatestSmoke)
    if ($prev -and $prev -ne $sha) {
        Say "collector check FAILED on ${sha}: putting back $prev"
        $a[-2] = $prev
        & powershell.exe @a 2>&1 | Where-Object { "$_" -match 'Error|error:|refus|FAIL|T-2123' } | ForEach-Object { Write-Host "  $_" }
        $rb = PostDeployCheck $prev 'collector' 'none' $false -Services $FeedServices -GoodFile $lastGoodCollector
        Record $prev 'collector' "ROLLBACK after $sha (smoke exit $rb)" (LatestSmoke) 'auto-rollback' 'good: last-good-collector.txt'
        Set-MmDesiredStack -LocalData $localData -Record collector -Services $FeedServices -Sha8 $prev -By 'auto-rollback' -Why "rolled back after $sha8 failed its check" -State $(if ($rb -eq 0) { 'running' } else { 'rollback-failed' })
    } else { Set-MmDesiredStack -LocalData $localData -Record collector -Restore -From $beforeC -Why "collector check of $sha8 failed, no earlier collector" }
    return 1
}
function Deploy([string]$sha, [string]$service, [switch]$Reuse, [switch]$RestartAll) {
    # Known problem 3: Run-Docker inside this PowerShell turns docker's stderr progress into errors; run it as a child process.
    $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo 'deploy\docker\Run-Docker.ps1'), '-Action', 'up', '-Ref', $sha)
    if ($service) { $a += @('-Service', $service) }
    # T-1416: a rollback starts the commit-tagged images, no build; T-1707: a deploy too, when this commit (or one with the
    # same tree) already has them
    if ($Reuse) { $a += '-ReuseImages' }
    if ($RestartAll) { $a += '-RestartAll' }   # T-1707: recreate every service, not only the changed ones
    # T-2208: the owner's reason for restarting market-data in session, for the deploy and its automatic rollback alike
    if ($script:EmergencyReason) { $a += @('-EmergencyReason', $script:EmergencyReason) }
    if ($script:LockWaitMinutes -gt 0) { $a += @('-LockWaitMinutes', "$($script:LockWaitMinutes)") }   # T-3796
    $env:MM_SMOKE_BY_CALLER = '1'   # Run-Docker skips its own smoke; ours below adds the rollback
    Say "deploy $sha $service"
    # T-2314 (29 Oct night: two deploys failed "docker compose build failed" and the filter hid the cause): the whole
    # Run-Docker output goes to one log next to the smoke folders; the console keeps the short filtered view, and a
    # failure prints the log's last lines.
    $rdLog = Join-Path $repo ("local-data\deploy-smoke\run-docker-{0}-{1}.log" -f ($sha.Substring(0, [Math]::Min(8, $sha.Length))), (Get-Date -Format 'yyyyMMddTHHmmss'))
    & powershell.exe @a 2>&1 | ForEach-Object { "$_" } | Tee-Object -FilePath $rdLog | Where-Object { $_ -match 'Started|Healthy|Error|error:|refus|Could not|FAIL|Illegal|Exception|T-1416|T-1707|T-2633|T-897|SESSION OPENED|backtest fingerprint' } | ForEach-Object { Write-Host "  $_" }
    $script:RunDockerExit = $LASTEXITCODE   # T-1459: goes into deploy-log.tsv
    $script:RunDockerLog = $rdLog
    # T-1272 (22 Oct): Run-Docker stopped on a bad folder name before building anything, and this said nothing; the
    # smoke then failed on the old build and the "rollback" stopped the same way. Say it plainly.
    # T-3796: a timed-out lock wait (exit $RunDockerLockTimeoutExit) is not a failure: the caller says "never started"
    if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne $RunDockerLockTimeoutExit) {
        Say "Run-Docker FAILED (exit $LASTEXITCODE) for $sha before or during start: the running containers may be unchanged"
        Say "full Run-Docker output: $rdLog (last lines below)"
        Get-Content -LiteralPath $rdLog -Tail 40 -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "    $_" }
    }
    $bad =@(& docker ps --format '{{.Names}} {{.Status}}' | Where-Object { $_ -notmatch '\(healthy\)' -and $_ -notmatch 'health: starting' })
    if ($bad) { Say "unhealthy after deploy: $($bad -join '; ')" }
}
function AiHostMode {
    # T-1258: this host's ai-mode (deploy/docker/AiMode.ps1; the same file Run-Docker.ps1 reads)
    . (Join-Path $repo 'deploy\docker\AiMode.ps1')
    try { return Resolve-AiHostMode -DataRoot (AiDataRoot) } catch { Say "$_"; return $null }
}
function AiDataRoot { if ($env:MM_AI_DATA_ROOT) { $env:MM_AI_DATA_ROOT } else { Join-Path $repo 'local-data\docker' } }   # tests point it elsewhere
function ModelStatus {
    # T-1258: is a model loaded in Ollama on this PC (read-only GET /api/ps)? Unloaded is normal outside AI use (T-1169).
    try {
        $ps = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/ps' -TimeoutSec 5
        $names = @($ps.models | ForEach-Object { $_.name })
        if ($names) { Say "  model loaded: $($names -join ', ')" } else { Say '  model unloaded (normal outside AI use; mm ai on loads it)' }
        # T-2668 (owner 6 Nov: Ollama only on GPU): size_vram of size per model, the same words as aiad gpu_placement
        foreach ($m in @($ps.models)) {
            if (-not $m.size -or $m.size -le 0 -or $null -eq $m.size_vram) { continue }
            $pct = [math]::Floor([double]$m.size_vram * 100 / [double]$m.size)
            if ($m.size_vram -ge $m.size) { Say "  $($m.name): 100% GPU" }
            else { Say "  WARNING $($m.name): Local AI partly on main memory ($pct% GPU): answers are slower and it uses host RAM" }
        }
    } catch { Say '  model: Ollama not answering on 127.0.0.1:11434' }
}
function AiStatus {
    # T-1172: AI off is a normal state (exit 0); AI present but neither healthy nor starting is exit 1
    # T-1258: on an ai-mode always host the container is required (it writes the news): missing or unhealthy = exit 1
    $aiHost = AiHostMode
    if (-not $aiHost) { return 1 }
    Say "ai-mode $($aiHost.Mode)"
    $rows = @()
    foreach ($svc in @('ai')) {
        $rows += @(& docker ps -a --filter "label=com.docker.compose.project=$($ProdEnv.name)" --filter "label=com.docker.compose.service=$svc" --format '{{.Names}} {{.Status}}')
    }
    $rows = @($rows | Where-Object { $_ })
    if (-not $rows) {
        if ($aiHost.Mode -eq 'always') { Say 'the ai container is MISSING but required here (it writes the news): run a deploy'; return 1 }
        Say 'AI is off (on demand; trading never waits on it). Start it with: mm ai on'; return 0
    }
    $rows | ForEach-Object { Say "  $_" }
    if ($aiHost.Mode -eq 'always') { ModelStatus }
    if (@($rows | Where-Object { $_ -notmatch '\(healthy\)' -and $_ -notmatch 'health: starting' }).Count) { Say 'AI is NOT healthy (see above)'; return 1 }
    Say 'AI is on'; return 0
}
. (Join-Path $repo 'deploy\docker\Services.ps1')   # T-1495: the one service list, deploy/docker/services.json
# T-2123: every deploy and rollback covers the app project only; the collector (services.json project feed)
# is its own project, changed only by `deploy collector <sha>` (refused in the session hold, no override)
$KnownServices = Get-MmServices -Kind app
$FeedServices = Get-MmServices -Kind feed
$lastGoodCollector = Join-Path $localData 'deploy-smoke\last-good-collector.txt'
function RunningShaMismatch([string]$sha, [string]$service, [bool]$aiWasRunning) {
    # 23 Oct 00:15 (T-1422): 'mm deploy <sha> -DryRun' took -DryRun as a service, deployed nothing and said DEPLOYED (the
    # smoke of a non-web deploy does not read the build stamp). Every service the deploy covers must run the image this
    # SHA built (T-1416 tags each build marketmind/<service>:<sha8>); a mismatch fails the deploy like a failed smoke.
    # T-1550: the services come from Run-Docker's own rule (Get-MmDeployServices: ai on an always host, or when it ran
    # before the deploy), and the image is compared by content (Get-MmImageContentId), as compose decides a recreate.
    $aiHost = AiHostMode
    $covered = Get-MmDeployServices -AllServices $KnownServices -Service @("$service" -split ',' | Where-Object { $_ }) -AiAlways ($aiHost -and $aiHost.Mode -eq 'always') -AiRunning $aiWasRunning
    return @(Get-MmShaMismatch -Sha8 (Get-MmSha8 $sha) -Services $covered -Prefix $ProdEnv.name)
}
function WebStamp([string]$sha, [string]$service) {
    # the build stamp the web app must show: none when web was not deployed. T-1810: the stamp is the web container's own
    # MARKETMIND_BUILD_SHA (run time, not baked into the image); a container the restart plan kept (same image content and
    # compose config) shows the commit it was created with, and RunningShaMismatch has already checked its image is this
    # SHA's build. The smoke then proves the app serves its container's stamp.
    if ($service -and @("$service" -split ',') -notcontains 'web') { return 'none' }
    $running = Get-MmContainerBuildSha "$($ProdEnv.name)-web"
    if ($running -and -not (Test-MmShaPrefix (Get-MmSha8 $running) (Resolve-MmFullSha -Repo $repo -Ref $sha))) {
        Say "web kept its container from $running (same image and config, T-1707/T-1810): the smoke checks that stamp"; return $running
    }
    return $sha
}
function WatchDecisions([string]$service, [datetime]$DeployStart = [datetime]::MaxValue) {
    # T-1493: after a deploy that covers ideas, watch it (deploy\ops.conf DEPLOY_WATCH_*; defaults 300 s, every 20 s,
    # 3 error reads in a row, 2 failed fast passes in a row). Errors roll back; slowness never does. $null = not watched.
    if ($service -and @("$service" -split ',') -notcontains 'ideas') { return $null }
    # owner, 12 Nov 2026 (RELEASE_FAST_UNTIL, through 2 Dec): when ideas and every Python service it reads (one image
    # recipe: broker, trades, market-data, jobs) run since before this deploy (the restart plan kept them: same image and
    # config), ideas received no change, so there is nothing to watch; any doubt = watched as before
    $fast = Test-MmReleaseFast
    $backend = @($KnownServices | Where-Object { $_ -notin @('web', 'ai') })
    if ($fast.On -and -not @($backend | Where-Object { -not (Test-MmKeptRunning -Name "$($ProdEnv.name)-$_" -Since $DeployStart) }).Count) {
        Say $fast.Line; Say "ideas watch not needed: $($backend -join ', ') kept running (same image and config), ideas received no change"; return $null
    }
    . (Join-Path $repo 'deploy\docker\MarketHoursHold.ps1')   # Read-MmOpsConf
    $conf = Read-MmOpsConf -Path (Join-Path $repo 'deploy\ops.conf')
    $num = { param($k, $d) $v = "$($conf[$k])".Trim(); if ($v -match '^\d+$') { [int]$v } else { $d } }
    $seconds = & $num 'DEPLOY_WATCH_SECONDS' 300
    if ($seconds -le 0) { Say 'ideas watch off (DEPLOY_WATCH_SECONDS=0)'; return $null }
    # T-2309: the market schedule (the one hold rule, default window: cash open-30m to F&O close+5m) says in or off
    # session; an unanswered rule counts as in session (Held), so the watch waits for fast passes, never less
    $session = if ((Get-MarketHoursHold -CalendarFile (Join-Path $repo 'core\config\market_calendar.json')).Held) { 'in' } else { 'off' }
    Say "watching ideas for up to $seconds s, $session session (errors roll back, slowness does not; stops early when clean)"
    $v = Invoke-MmDecisionsWatch -BaseUrl $ProdEnv.url -Container "$($ProdEnv.name)-ideas" -Seconds $seconds `
        -EverySeconds (& $num 'DEPLOY_WATCH_EVERY_SECONDS' 20) -ErrorReads (& $num 'DEPLOY_WATCH_ERROR_READS' 3) -FastFailures (& $num 'DEPLOY_WATCH_FAST_FAILURES' 2) `
        -Session $session -OffCleanSeconds (& $num 'DEPLOY_WATCH_OFF_CLEAN_SECONDS' 60) -InPasses (& $num 'DEPLOY_WATCH_IN_PASSES' 2)
    if ($v.Stopped) { Say "ideas watch stopped early: $($v.Stopped)" }
    foreach ($n in @($v.Notes)) { if ($n) { Say "ideas watch note: $n" } }
    return $v
}
function WakeVmSize {
    $py = Join-Path $repo '.venv-win\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $py)) { $py = 'python' }
    & $py (Join-Path $repo 'deploy\docker\rest_cycle.py') 'vm-size' '--wake' | Out-Host
    return $LASTEXITCODE
}
function DeployWithSmoke([string]$sha, [string]$service, [switch]$Reuse, [switch]$RestartAll) {
    $aiWasRunning = Test-MmAiRunning -Project $ProdEnv.name   # T-1550: read before the up, as Run-Docker reads it
    # T-2442: the desired-stack record. Before anything starts it names this commit for the services the deploy covers
    # (state 'deploying'); a passed check makes it 'running'; a failure puts back what was desired before, per service
    # (after a deploy of some services that is two commits), never last-good.txt for every service.
    $full = Resolve-MmFullSha -Repo $repo -Ref $sha
    $sha8 = Get-MmSha8 $(if ($full) { $full } else { $sha })
    $covered = if ($service) { @("$service" -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ }) } else { @($KnownServices) }   # T-3802: 'a,b'
    $before = Read-MmDesiredStack -LocalData $localData
    $known = Get-MmDesiredMap -LocalData $localData -Services $KnownServices
    $prevMap = @{}; foreach ($s in $covered) { if ($known.ContainsKey($s)) { $prevMap[$s] = $known[$s] } }
    $resting = Get-MmRestingMark -StateDir $prodStateDir
    if ($resting) {
        Say "the stack is RESTING for the night (mm rest, session $($resting.session)): this $($script:Lane) starts the app stack on $sha8 and clears the resting mark; the collector stays at rest until the morning start"
        # T-3804 (19 Nov 2026: a night release started the stack, so no morning start ran and the VM kept the night size
        # all session): while everything is still at rest, the WSL VM gets the size the stack this deploy starts will
        # need (the session size once the night's last rest time is over; deploy/docker/rest_cycle.py do_wake_size, the
        # one switch with every refusal of its own). Exit 1 only when a switch failed and Docker does not answer.
        if ((WakeVmSize) -ne 0) {
            Say "NOT DEPLOYED: the WSL size switch failed and Docker is not answering; nothing was started (scripts\mm.ps1 start, then deploy again)"
            Record $sha $service 'NOT DEPLOYED: Docker did not answer after a failed WSL size switch; nothing was started'; return 1
        }
    }
    Set-MmDesiredStack -LocalData $localData -Services $covered -Sha8 $sha8 -By $script:Lane -Why "$($script:Lane) of $sha8" -State deploying -Base $known
    if ($resting -and $service) {
        # one service of a resting stack: the rest of it first, from the record (its images, no build)
        $st = StartDesired -Except @($service) -Why "T-2442: $($script:Lane) of $service while the stack rested: the rest of the stack from the desired record"
        if ($st -ne 0) {
            Set-MmDesiredStack -LocalData $localData -Restore -From $before -Why "the resting stack could not be started for $sha8"
            Record $sha $service "NOT DEPLOYED: the resting stack could not be started first (start-desired exit $st)"; return 1
        }
    }
    $deployStart = Get-Date
    Deploy $sha $service -Reuse:$Reuse -RestartAll:$RestartAll
    if ($script:RunDockerExit -eq $RunDockerLockTimeoutExit) {
        # T-3796 (17 Nov 2026): Run-Docker gave up waiting for the Docker lock (the nightly snapshot or another deploy held
        # it) before it built or replaced anything. Not a failed deploy: no check, no rollback (which would only wait on
        # the same lock again); the desired-stack record goes back to what it was, and one plain line says what to do.
        Set-MmDesiredStack -LocalData $localData -Restore -From $before -Why "$($script:Lane) of $sha8 never started (Docker lock wait timed out)"
        NotStarted "$($script:Lane) of $sha8" $script:RunDockerLog
        Record $sha $service "NOT STARTED: $(LockTimeoutText $script:RunDockerLog)"
        return $RunDockerLockTimeoutExit
    }
    $stamp = WebStamp $sha $service
    $mismatch = @(RunningShaMismatch $sha $service $aiWasRunning)
    $deployExit = $script:RunDockerExit
    if ($mismatch) { Say "NOT DEPLOYED: $($mismatch -join '; ')"; Record $sha $service "NOT DEPLOYED (Run-Docker exit $deployExit): $($mismatch -join '; ')" }
    else {
        $code = PostDeployCheck $sha $service $stamp $aiWasRunning
        $watch = if ($code -eq 0) { WatchDecisions $service $deployStart } else { $null }
        if ($watch -and $watch.Rollback) {
            # T-1493: the smoke passed but ideas errored after it: not a good commit, and the rollback below runs
            Say "ideas watch FAILED on ${sha}: $($watch.Reason)"
            if ($full) { Remove-MmGoodSha -LocalData $localData -FullSha $full }
            Record $sha $service "WATCH FAILED after a passed smoke (Run-Docker exit $deployExit): $($watch.Reason)" (LatestSmoke)
            $code = -1
        }
        if ($code -eq 0) {
            $watched = if ($watch) { ", ideas watch passed ($($watch.Samples.Count) reads)" } else { '' }   # T-1493
            Set-MmDesiredStack -LocalData $localData -Services $covered -Sha8 $sha8 -By $script:Lane -Why "$($script:Lane) of $sha8, check passed"
            if ($resting) { Set-MmAwakeAfterDeploy -StateDir $prodStateDir -Resting $resting -By "mm $($script:Lane) $sha8" }
            Record $sha $service "DEPLOYED, smoke passed$watched (Run-Docker exit $deployExit)" (LatestSmoke); Say "DEPLOYED $sha and smoke PASSED$watched"
            SessionWaits -Covered $covered   # T-3802 review S5: these run the new commit now
            Remove-Item -LiteralPath (Join-Path $localData 'deploy-smoke\rollback-failed.json') -ErrorAction SilentlyContinue
            # T-1569 (owner 24 Oct: "docker images keep getting accumulated, do cleanup on every deploy"): the daily cleanup
            # right after every good deploy. It keeps the running images and the rollback images of last-good and the newest
            # smoke-passed commits, never touches volumes, and skips itself in market hours and while a gate runs.
            Say 'post-deploy cleanup (images, build cache, old build contexts)'
            # owner 6 Nov 2026: after a good deploy keep only the last good commit's images (the running ones): at the next
            # deploy they are what a rollback reuses; a rollback further back rebuilds from its commit;
            # builds of commits that never passed a smoke (e.g. a rolled-back deploy) go at once, whatever their age.
            # Owner 16 Nov 2026: also every other unused image built before this deploy (-OlderThanLastGood), and the
            # build cache is trimmed to deploy\ops.conf BUILD_CACHE_KEEP_GB (4 GB, was 10; the script's own default)
            & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $repo 'deploy\docker\Daily-Cleanup.ps1') -KeepRollbackShas 1 -KeepImageHours 0 -OlderThanLastGood | Out-Host
            return 0
        }
        if ($code -ne -1) { Record $sha $service "SMOKE FAILED (smoke exit $code, Run-Docker exit $deployExit)" (LatestSmoke) }
    }
    $sessionRb = $false
    if (MarketHours) {
        # second review 17 Nov: a deploy that started off-market and failed its check inside the session: a whole-stack
        # rollback would be refused, leaving the failed build live. Roll back by the session rules only the services this
        # deploy recreated (their container carries its build stamp); market-data only with the owner's reason; anything
        # that cannot be rolled back now is an alert (local-data\deploy-smoke\rollback-failed.json, the watchdog)
        $sessionRb = $true
        $recreated = @($covered | Where-Object { (Get-MmSha8 "$(Get-MmContainerBuildSha "$($ProdEnv.name)-$_")") -eq $sha8 })
        $held = @($recreated | Where-Object { $_ -in @(Get-MmServices -Kind session-reason) -and -not $script:EmergencyReason })
        $keepMap = @{}; foreach ($k in $prevMap.Keys) { if ($k -in $recreated -and $k -notin $held) { $keepMap[$k] = $prevMap[$k] } }
        $prevMap = $keepMap
        if ($held) { RollbackAlert $sha8 $held "the session refuses restarting $($held -join ', ') without the owner's written reason" }
    }
    if (@($prevMap.Keys | Where-Object { $prevMap[$_] -ne $sha8 }).Count) {
        # T-2442: back to what the record wanted before this deploy, one Run-Docker up per commit (the whole stack in one
        # group as before; after a deploy of some services two groups), each from its commit-tagged images
        $groups = @(Get-MmDesiredGroups -Map $prevMap -Order $KnownServices)
        Say "deploy or smoke FAILED on ${sha}: rolling back to the desired stack before it: $(Format-MmDesiredLine -Groups $groups)"
        $failed = 0
        foreach ($g in $groups) {
            $svcArg = if ($groups.Count -eq 1 -and -not $sessionRb) { $service } else { $g.Services -join ',' }
            Deploy $g.Sha8 $svcArg -Reuse
            $rbStamp = if (-not $svcArg -or $g.Services -contains 'web') { WebStamp $g.Sha8 '' } else { 'none' }
            $rb = PostDeployCheck $g.Sha8 $svcArg $rbStamp $aiWasRunning -Services $(if ($groups.Count -eq 1) { @() } else { $g.Services })
            if ($rb -ne 0) { $failed = $rb }
            Record $g.Sha8 $svcArg "ROLLBACK after $sha (smoke exit $rb, Run-Docker exit $($script:RunDockerExit))" (LatestSmoke) 'auto-rollback' 'good: the desired-stack record before it'
            Set-MmDesiredStack -LocalData $localData -Services $g.Services -Sha8 $g.Sha8 -By 'auto-rollback' -Why "rolled back after $sha8 failed" -State $(if ($failed) { 'rollback-failed' } else { 'running' })
        }
        # review 30 Oct (LOW b): each group's passed check wrote last-good.txt; it ends on the main group's commit (the one
        # most services run), the commit a bare `rollback` and the change-impact gate compare with
        if (-not $failed -and $groups.Count -gt 1) { Set-Content -LiteralPath $lastGood -Value $groups[0].Sha8 -Encoding ascii }
        if ($failed -and $sessionRb) { RollbackAlert $sha8 @($groups | ForEach-Object { $_.Services }) "the in-session rollback of the failed deploy did not pass its check" }
        if ($resting) { Set-MmAwakeAfterDeploy -StateDir $prodStateDir -Resting $resting -By "mm auto-rollback after $sha8" }
        return 1
    }
    Set-MmDesiredStack -LocalData $localData -Restore -From $before -Why "$sha8 failed and no earlier commit is recorded"
    Say "smoke FAILED on $sha and no earlier good SHA is recorded: check $(LatestSmoke) and local-data\deploy-smoke\deploy-log.tsv"; return 1
}

# T-2442 review (HIGH 1): the deploy lock taken by a verb (TakeDeployLock) is released when the verb ends, also when this
# script runs inside an open console (VS Code terminal) where the process outlives it; `exit` runs this finally too
try {
switch ($Command) {
    'gate' {
        # T-2123 (owner 28-29 Oct 2026: "only mandatory tests ... gates and release under minutes"): THE release gate is
        # the change-impact gate (scripts/impact-gate.sh through run-gate.sh --impact): the guard manifest, the syntax of
        # the changed files and the tests the change reaches since what runs live, in about 30-70 s; any time (in the
        # session hold at low priority). -Full = the full suite (Playwright included): the nightly report's run, refused
        # in the session hold; it never blocks a release.
        $full = $Rest -contains '-Full'
        $ref = @($Rest | Where-Object { $_ -and $_ -ne '-Full' } | Select-Object -First 1)
        $gateArgs = @()
        if (-not $full) { $gateArgs += '--impact' }
        if ($ref) { $gateArgs += $ref }
        if ($full) {
            if (MarketHours) { Say "refused: no full suite $($Freeze.Start)-$($Freeze.End) IST on trading days (the change-impact gate runs any time: mm gate)"; exit 2 }
        }
        exit (InWsl 'scripts/run-gate.sh' $gateArgs)
    }
    'nightly' {
        # T-2123: the full suite (Playwright included) on develop, off-market, as a REPORT: never a release blocker; each
        # failed suite becomes (or updates) one board ticket (scripts/nightly_report.py). Started after the night rest
        # (deploy/docker/rest_cycle.py) or by hand.
        if (MarketHours) { Say "refused: the nightly full suite runs off-market only (freeze $($Freeze.Start)-$($Freeze.End) IST)"; exit 2 }
        $target = if ($Rest) { $Rest[0] } else { 'develop' }
        $sha = "$(& git -C $repo rev-parse --verify --quiet "$target^{commit}")".Trim()
        if (-not $sha) { Say "nightly: unknown commit '$target'"; exit 2 }
        $sha8 = $sha.Substring(0, 8)
        $rc = InWsl 'scripts/run-gate.sh' @($sha)
        $py = Join-Path $repo '.venv-win\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $py)) { $py = 'python' }
        & $py -X utf8 (Join-Path $repo 'scripts\nightly_report.py') --root $repo --sha $sha --gate-exit $rc `
            --log (Join-Path $localData "gate-logs\nightly-$sha8\gate-$sha8.log") | Out-Host   # T-3322: the full suite's own folder
        exit 0   # a report, never a blocker: the tickets carry the failures
    }
    'guards' {
        # T-1704: the guard manifest (tests/guards.txt, every repo-wide check, ~1 min) on one commit: a worktree folder
        # (its committed HEAD) or a sha/branch of this repo; default this checkout's HEAD. Windows git makes the LF
        # archive (Known problems 19, 20: never git from WSL inside a worktree); WSL unpacks it into /var/tmp (owner 11 Nov 2026: copies on disk) and runs
        # scripts/guards.sh. Prints "GUARDS PASSED <sha8>" for the hand-back. Any time (no gate, no Docker).
        $target = $Rest | Select-Object -First 1
        $gitDir = $repo; $rev = 'HEAD'
        if ($target -and (Test-Path -LiteralPath $target -PathType Container)) { $gitDir = (Resolve-Path -LiteralPath $target).Path }
        elseif ($target) { $rev = $target }
        $sha = & git -C $gitDir rev-parse --verify --quiet "$rev^{commit}"
        if ($LASTEXITCODE -ne 0 -or -not $sha) { Say "guards: unknown commit or folder '$target'"; exit 2 }
        $sha8 = "$sha".Substring(0, 8)
        if (& git -C $gitDir status --porcelain --untracked-files=no) { Say "guards: $gitDir has uncommitted changes; checking the committed $sha8 only" }
        # owner, 16 Nov 2026: callers of the same commit at once each have their own archive (one caller's clean-up never
        # removes another's); guards.sh then runs that tree once: a recorded pass answers at once ("GUARDS PASSED <sha8>
        # (recorded <time>)"), a second caller waits for the running one's result
        $tar = Join-Path $env:TEMP "mm-guards-$sha8-$PID.tar"
        & git -C $gitDir -c core.eol=lf archive --format=tar -o $tar $sha
        if ($LASTEXITCODE -ne 0) { Say "guards: git archive of $sha8 failed"; exit 2 }
        $wslTar = '/mnt/' + $tar.Substring(0, 1).ToLower() + ($tar.Substring(2) -replace '\\', '/')
        # owner, 12 Nov 2026 (RELEASE_FAST_UNTIL): the tree id too, so this pass is stamped for the gate of the same tree
        $tree = "$(& git -C $gitDir rev-parse "$sha^{tree}")".Trim()
        $rc = InWsl 'scripts/guards.sh' @('--tar', $wslTar, $sha8, $tree)
        Remove-Item -LiteralPath $tar -Force -ErrorAction SilentlyContinue
        exit $rc
    }
    'precheck' { exit (InWsl 'scripts/precheck.sh' @($Rest[0])) }
    'impact' {
        # T-4049 (owner 17 Nov 2026: "gate is always failing check and fix it should be caught before hand"): what the
        # change-impact gate runs for this commit, before the gate (scripts/impact-precheck.sh). A worktree folder = its
        # committed HEAD (default this checkout's HEAD). Git runs in the main checkout (its .git holds every worktree's
        # commits; known problem 19: never git from WSL inside a worktree). Any time; one heavy-run slot.
        $baseOpt = TakeOption $Rest '-Base'
        $target = $baseOpt.Rest | Select-Object -First 1
        $gitDir = $repo; $rev = 'HEAD'
        if ($target -and (Test-Path -LiteralPath $target -PathType Container)) { $gitDir = (Resolve-Path -LiteralPath $target).Path }
        elseif ($target) { $rev = $target }
        $sha = "$(& git -C $gitDir rev-parse --verify --quiet "$rev^{commit}")".Trim()
        if (-not $sha) { Say "impact: unknown commit or folder '$target'"; exit 2 }
        if (& git -C $gitDir status --porcelain --untracked-files=no) { Say "impact: $gitDir has uncommitted changes; checking the committed $($sha.Substring(0, 8)) only" }
        $common = "$(& git -C $gitDir rev-parse --path-format=absolute --git-common-dir)".Trim()
        $main = Split-Path ($common -replace '/', '\') -Parent
        $wslMain = '/mnt/' + $main.Substring(0, 1).ToLower() + ($main.Substring(2) -replace '\\', '/')
        $a = @($sha, '--repo', $wslMain)
        if ($baseOpt.Found) { $a += @('--base', $baseOpt.Value) }
        exit (InWsl 'scripts/impact-precheck.sh' $a)
    }
    'test-js' { exit (InWsl 'scripts/test-js.sh') }
    'smoke' { exit (BrowserSmoke ($Rest | Select-Object -First 1)) }
    'cleanup' { & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $repo 'deploy\docker\Daily-Cleanup.ps1') @Rest; exit $LASTEXITCODE }
    'deploy' {
        # T-1488: only a commit with a passed gate log is deployed; -NoGate
        # '<reason>' (owner's off-market rule: targeted tests only) deploys anyway and the record keeps the reason.
        # Root cause: fee655e6, 8baf7fe5, 70e010b4, 10936704 and 942b5d5f reached live on 23 Oct with no gate log.
        $own = TakeOption $Rest '-OwnerReason'   # T-2208 / T-3802: market-data in session
        $part = TakeOption $own.Rest '-PartialDeploy'   # safety review S2: the owner accepts a partial deploy in session
        $opt = TakeOption $part.Rest '-NoGate'
        $restartAll = @($opt.Rest) -contains '-RestartAll'   # T-1707: recreate every service (default: only changed ones)
        $pos = @($opt.Rest | Where-Object { $_ -ne '-RestartAll' })
        if (-not $pos) { Say "usage: deploy <gated sha> [service ...] [-OwnerReason '<why>'] [-NoGate '<reason>'] [-RestartAll]   |   deploy collector <gated sha>"; exit 2 }
        # T-2123: `deploy collector <sha>` is the ONLY way to change the collector: off-market, no override
        $collector = $pos[0] -eq 'collector'
        if ($collector) {
            $pos = @($pos | Select-Object -Skip 1)
            if ($pos.Count -ne 1) { Say "usage: deploy collector <gated sha>"; exit 2 }
        }
        $named = @($pos | Select-Object -Skip 1 | ForEach-Object { "$_" -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
        foreach ($svc in $named) {
            if ($svc -in $FeedServices) { Say "refused: $svc is the collector (its own project): scripts\mm.ps1 deploy collector <sha>, after the session"; exit 2 }
            if ($svc -notin $KnownServices) { Say "refused: '$svc' is not a service ($($KnownServices -join ', ')); deploy has no -DryRun (use rollback -DryRun)"; exit 2 }
        }
        $svc = $named -join ','
        $ownReason = Get-MmOwnerReason -Found:$own.Found -Reason $own.Value
        if (-not $ownReason.Allowed) { Say $ownReason.Message; exit 2 }
        if ($opt.Found -and -not $opt.Value) { Say "refused: -NoGate needs a reason, e.g. -NoGate 'weekend: targeted tests passed'"; exit 2 }
        $partial = Get-MmOwnerReason -Found:$part.Found -Reason $part.Value
        if (-not $partial.Allowed) { Say ($partial.Message -replace '-OwnerReason', '-PartialDeploy'); exit 2 }
        TakeDeployLock $(if ($collector) { 'deploy collector' } else { 'deploy' }) $pos[0]   # T-2442: one deploy at a time
        $full = Resolve-MmFullSha -Repo $repo -Ref $pos[0]
        # T-1707: a gate log of a commit with the same tree counts (the main merge commit of a gated develop)
        $ev = Get-MmDeployEvidence -LocalData $localData -FullSha $full -Ref $pos[0] -Repo $repo
        if (-not $ev.Allowed -and $full -and $opt.Found) {
            $ev = @{ Allowed = $true; Lane = 'no-gate'; Evidence = "reason: $($opt.Value -replace '[\t\r\n]+', ' ')"; Message = '' }
            Say "WARNING: $($full.Substring(0, 8)) has no passed gate; deploying on -NoGate ($($opt.Value)), recorded in deploy-log.tsv"
        }
        if (-not $ev.Allowed) { Say $ev.Message; exit 2 }
        if ($collector) {
            # T-2123: refused in the session hold on trading days through the one hold rule (shared.session), whatever
            # the evidence; there is no override flag. The one dated exception (owner, 7 Nov 2026) is in that rule; it is
            # printed here and kept in the deploy-log row.
            . (Join-Path $repo 'deploy\docker\MarketHoursHold.ps1')
            $collectorHold = Get-CollectorDeployHold
            if ($collectorHold.Held) { Say "refused: the collector is changed only off-market; it waits until $($collectorHold.End) IST (no override)"; exit 2 }
            if ($collectorHold.Exception) { Say $collectorHold.Exception; $ev.Evidence = "$($ev.Evidence); $($collectorHold.Exception)" }
            EvidenceOnly $ev
            $script:Lane = "collector/$($ev.Lane)"; $script:LaneEvidence = $ev.Evidence
            exit (DeployCollector $pos[0])
        }
        EvidenceOnly $ev
        [void](BacktestFingerprint $full)   # a note (T-3802: allowed in session, the deploy queues the rebuild)
        $script:Lane = "deploy/$($ev.Lane)"; $script:LaneEvidence = $ev.Evidence
        if ($ownReason.Reason) { $script:EmergencyReason = $ownReason.Reason; $script:LaneEvidence = "$($ev.Evidence); $($ownReason.Evidence)" }
        if (MarketHours) {
            # T-3802: in session only the services the change reaches restart (never market-data without the owner's
            # reason, never the collector); nothing reached = nothing restarted. Safety review: -NoGate is off-market only
            # (in session Run-Docker needs the gate, so it would only refuse and set off a rollback)
            if ($ev.Lane -eq 'no-gate') { Say "refused: in session a deploy needs its passed gate (-NoGate is off-market only): scripts\mm.ps1 gate $($full.Substring(0, 8))"; exit 2 }
            $plan = SessionPlan $full $named -OwnerReason:([bool]$ownReason.Reason) -Partial:([bool]$partial.Reason)
            if ($plan.Exit -eq 3) { Say 'nothing restarted (refused in session, see above)'; Record $pos[0] '' "NOT STARTED: refused in session ($(@($plan.Refused)[0]))"; exit 3 }
            if ($plan.Exit -ne 0) { Say 'refused: the session plan could not tell which services the change reaches; nothing restarted'; exit 2 }
            if ($partial.Reason) { $script:LaneEvidence = "$($script:LaneEvidence); partial deploy accepted: $($partial.Evidence)" }
            $aiHost = AiHostMode
            if ($plan.Restart -contains 'ai' -and -not ($aiHost -and $aiHost.Mode -eq 'always') -and -not (Test-MmAiRunning -Project $ProdEnv.name)) {
                $plan.Restart = @($plan.Restart | Where-Object { $_ -ne 'ai' })
                Say 'ai is off (on demand): not started by this deploy; mm ai on starts it later'
            }
            $waiting = @($plan.Waits.Keys | Sort-Object)
            if (-not $plan.Restart) {
                # safety review S5: never read as success: its own row and exit 4 (release stops there, no push, no PR)
                Say "NOTHING RESTARTED in session for $($full.Substring(0, 8)): every service keeps running$(if ($waiting) { "; waiting: $($waiting -join ', ')" })"
                Record $pos[0] '' "NOTHING RESTARTED (in session$(if ($waiting) { "; waiting: $($waiting -join ', ')" }))"
                if ($waiting) { SessionWaits -sha8 $full.Substring(0, 8) -Waiting $waiting }
                exit 4
            }
            # T-4082: a partial deploy that leaves the collector waiting says which shared files it keeps older copies
            # of; drift (or an unknown answer) is refused before anything restarts unless -PartialDeploy accepts it
            $drift = CollectorDriftCheck $full $waiting $partial.Reason
            if ($drift.Exit -ne 0) { Say 'nothing restarted (refused in session, see above)'; Record $pos[0] '' "NOT STARTED: refused in session ($($drift.Refused))"; exit 3 }
            if ($drift.Note) { $script:LaneEvidence = "$($script:LaneEvidence); $($drift.Note)" }
            $script:Lane = "deploy-in-session/$($ev.Lane)"
            $rc = DeployWithSmoke $pos[0] ($plan.Restart -join ',') -Reuse
            if ($rc -eq 0 -and $waiting) {
                # safety review S5: a partial deploy reads as one: its row, exit 5 (release does not push or raise the PR)
                SessionWaits -sha8 $full.Substring(0, 8) -Waiting $waiting
                Record $pos[0] ($waiting -join ',') "PARTIAL: deployed $($plan.Restart -join ', '); waiting for after the session: $($waiting -join ', ')$(if ($drift.Note) { "; $($drift.Note)" })"
                Say "PARTIAL deploy of $($full.Substring(0, 8)): $($waiting -join ', ') still run their older commit; after $(FreezeEnd) the watchdog reminds you"
                exit 5
            }
            exit $rc
        }
        # T-1707: the gated images when they exist (this commit's, or a same-tree commit's such as develop's for the main
        # merge commit); a missing image builds as before
        exit (DeployWithSmoke $pos[0] $svc -Reuse -RestartAll:$restartAll)
    }
    'release' {
        # Owner, 12 Nov 2026: "one gate (about 5 min), deploy the app (about 10 min), then deploy the collector (about 5
        # min). Can these times also be optimised until 2 Dec?" The three steps run as the very commands above (each takes
        # the deploy lock, checks its evidence and rolls back on its own), in order; the first failure stops the release
        # and the table says which step failed and what was not run. A gate log that already passed for this tree is the
        # evidence the deploy itself accepts (T-1707), so that gate is not run twice.
        # Pipeline 17 Nov 2026 (owner 16 Nov: "make the process super quick"): the whole normal release in one command,
        # one plain progress line per step with its seconds: gate, deploy app, deploy collector (only when something it
        # is built from changed since the commit it runs and its window allows; skipped otherwise, never refused), then
        # develop to GitHub and the develop -> main pull request (push-develop / pr-develop below). -NoPush stops after
        # the deploys.
        $noPush = $Rest -contains '-NoPush'
        $pos = @($Rest | Where-Object { $_ -and $_ -ne '-NoPush' })
        if ($pos.Count -ne 1) { Say 'usage: release <sha> [-NoPush]   (gate, deploy, deploy collector, push develop, PR; any time)'; exit 2 }
        $full = Resolve-MmFullSha -Repo $repo -Ref $pos[0]
        if (-not $full) { Say "release: unknown commit '$($pos[0])'"; exit 2 }
        $sha8 = $full.Substring(0, 8)
        # T-3802: any time; in session the app deploy restarts only the services the change reaches and the collector step
        # is skipped (its window); the gate runs at low priority as always
        . (Join-Path $repo 'deploy\docker\MarketHoursHold.ps1')
        $collectorHold = Get-CollectorDeployHold
        # the steps run this script (tests: MM_RELEASE_CHILD, a stub that records the calls and answers an exit code)
        $child = if ($env:MM_RELEASE_CHILD) { $env:MM_RELEASE_CHILD } else { $PSCommandPath }
        $run = { param([string[]]$a) & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $child @a | Out-Host; return $LASTEXITCODE }
        $steps = @(
            @{ Name = 'gate'; Run = {
                $ev = Get-MmDeployEvidence -LocalData $localData -FullSha $full -Ref $sha8 -Repo $repo
                if ($ev.Allowed -and $ev.Lane -eq 'gate') { Say "gate: already passed for this tree ($($ev.Evidence)); not run again"; return 0 }
                return (& $run @('gate', $full)) } },
            @{ Name = 'deploy app'; Run = {
                # safety review S5: in session a partial deploy (5) or nothing restarted (4) stops the release: no push, no PR
                $r = & $run @('deploy', $full)
                if ($r -in @(4, 5)) { Say "deploy app: $(if ($r -eq 4) { 'nothing restarted' } else { 'partial (services wait for after the session)' }): the release stops here, nothing pushed" }
                return $r } },
            @{ Name = 'deploy collector'; Run = { return (& $run @('deploy', 'collector', $full)) }; When = {
                if ($collectorHold.Held) { return "the collector is changed only off-market (until $($collectorHold.End) IST)" }
                $running = if (Test-Path -LiteralPath $lastGoodCollector) { (Get-Content -LiteralPath $lastGoodCollector -TotalCount 1) } else { '' }
                return (Get-MmCollectorReleaseSkip -Repo $repo -FullSha $full -Running $running) } },
            @{ Name = 'push develop'; Run = { return (& $run @('push-develop', $full)) }; When = { if ($noPush) { '-NoPush' } else { '' } } },
            @{ Name = 'pull request'; Run = { return (& $run @('pr-develop', $full)) }; When = { if ($noPush) { '-NoPush' } else { '' } } }
        )
        Say "release ${sha8}: gate, deploy app, deploy collector, push develop, pull request (stops at the first failure)"
        $res = Invoke-MmReleaseSteps -Steps $steps -Progress
        $before = @{ 'gate' = '3m 44s - 4m 08s wall (gates of 16 Nov)'; 'deploy app' = '4m 03s (52301ece) - 5m 33s (fc2185c7, packages reinstalled) to the deploy record (16 Nov)'
            'deploy collector' = '1m 05s - 2m 36s (16 Nov)' }
        Format-MmReleaseTable -Rows $res.Rows -Before $before | ForEach-Object { Say $_ }
        Add-MmReleaseTimings -LocalData $localData -Sha $sha8 -Rows $res.Rows
        if ($res.Exit -ne 0) { Say "release of $sha8 STOPPED: $(@($res.Rows | Where-Object { $_.Status -eq 'FAILED' } | ForEach-Object { $_.Name }) -join ', ') failed; nothing after it ran" }
        else { Say "RELEASED $sha8; next: the live check of what changed (skill mm-live-check)" }
        exit $res.Exit
    }
    'push-develop' {
        # Pipeline 17 Nov 2026 (a step of `release`): develop to GitHub when <sha> is on it; the pre-push hook runs the dev
        # gate as for every push. A commit that is not on develop pushes nothing (said, exit 0).
        $full = Resolve-MmFullSha -Repo $repo -Ref "$($Rest | Select-Object -First 1)"
        if (-not $full) { Say 'usage: push-develop <sha>'; exit 2 }
        & git -C $repo merge-base --is-ancestor $full develop
        if ($LASTEXITCODE -ne 0) { Say "push: $($full.Substring(0, 8)) is not on develop; nothing pushed"; exit 0 }
        & git -C $repo push origin develop 2>&1 | ForEach-Object { Write-Host "  $_" }
        exit $LASTEXITCODE
    }
    'pr-develop' {
        # Pipeline 17 Nov 2026 (a step of `release`): the one develop -> main pull request (CLAUDE.md: the owner merges it):
        # an open one already carries the push; none open = one is raised.
        $full = Resolve-MmFullSha -Repo $repo -Ref "$($Rest | Select-Object -First 1)"
        if (-not $full) { Say 'usage: pr-develop <sha>'; exit 2 }
        $url = "$(& gh pr list --base main --head develop --state open --json url --jq '.[0].url' 2>$null)".Trim()
        if ($LASTEXITCODE -ne 0) { Say 'pull request: gh could not list the open pull requests (gh auth status)'; exit 1 }
        if ($url) { Say "develop -> main pull request open, updated by the push: $url"; exit 0 }
        $s8 = $full.Substring(0, 8)
        $body = "Release ${s8}: change-impact gate passed, deployed and checked live (local-data\deploy-smoke\deploy-log.tsv). The owner merges.`n`n" +
            "$([char]::ConvertFromUtf32(0x1F916)) Generated with [Claude Code](https://claude.com/claude-code)"
        & gh pr create --base main --head develop --title "Release $s8 (develop -> main)" --body $body 2>&1 | ForEach-Object { Write-Host "  $_" }
        exit $LASTEXITCODE
    }
    'rollback' {
        # T-1416 (owner 22 Oct: instant rollback): the last good SHA (or the one given), from its commit-tagged images
        $dry = $Rest -contains '-DryRun'
        $own = TakeOption $Rest '-OwnerReason'   # T-3802: market-data in session
        $args2 = @($own.Rest | Where-Object { $_ -ne '-DryRun' })
        # T-2355: no SHA = the release before the current one (last-good.txt is already the current release)
        $sha = if ($args2.Count -gt 0) { $args2[0] } else { Get-MmRollbackSha -LocalData $localData }
        if (-not $sha) { Say 'usage: rollback [sha] [service] [-DryRun]   (no last good SHA is recorded)'; exit 2 }
        $service = $args2 | Select-Object -Skip 1 -First 1
        if ($dry) {
            $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo 'deploy\docker\Run-Docker.ps1'), '-Action', 'up', '-Ref', $sha, '-ReuseImages', '-DryRun')
            if ($service) { $a += @('-Service', $service) }
            & powershell.exe @a 2>&1 | ForEach-Object { Say "$_" }; exit $LASTEXITCODE
        }
        TakeDeployLock 'rollback' $sha   # T-2442: one deploy at a time
        # T-1488: a rollback goes only to a commit whose live smoke passed (last-good.txt or good-history.txt); any other
        # commit is a deploy and needs its gate (mm deploy)
        $full = Resolve-MmFullSha -Repo $repo -Ref $sha
        if (-not $full -or -not (Test-MmGoodSha -LocalData $localData -FullSha $full)) {
            Say "refused: $sha is not a smoke-passed commit (local-data\deploy-smoke\good-history.txt); deploy a gated commit with: deploy <sha>"; exit 2
        }
        EvidenceOnly @{ Lane = 'rollback'; Evidence = 'good-history' }
        $script:Lane = 'rollback'; $script:LaneEvidence = 'good-history'
        $ownReason = Get-MmOwnerReason -Found:$own.Found -Reason $own.Value
        if (-not $ownReason.Allowed) { Say $ownReason.Message; exit 2 }
        if ($ownReason.Reason) { $script:EmergencyReason = $ownReason.Reason; $script:LaneEvidence = "good-history; $($ownReason.Evidence)" }
        if (MarketHours) {
            # T-3802: in session a rollback restarts only the services whose code differs from the target, as a deploy
            $plan = SessionPlan $full @("$service" -split ',' | Where-Object { $_ }) -OwnerReason:([bool]$ownReason.Reason)
            if ($plan.Exit -eq 3) { Say 'nothing rolled back (refused in session, see above)'; exit 3 }
            if ($plan.Exit -ne 0) { Say 'refused: the session plan could not tell which services differ; nothing restarted'; exit 2 }
            if (-not $plan.Restart) { Say "NOTHING RESTARTED: nothing to roll back in session for $sha; every service keeps running"; exit 4 }
            $script:Lane = 'rollback-in-session'
            exit (DeployWithSmoke $sha ($plan.Restart -join ',') -Reuse)
        }
        exit (DeployWithSmoke $sha $service -Reuse)
    }
    'dev' {
        $act = if ($Rest -and $Rest[0] -in @('up', 'down')) { $Rest[0] } else { 'up' }
        $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo 'deploy\docker\Run-Docker.ps1'), '-Action', $act, '-Stack', 'dev')
        if ($Rest -contains '-Mirror') { $a += '-Mirror' }
        # T-2440: -Debug = the dev-only debugpy add-on (deploy/docker/compose.dev-debug.yaml); debugpy goes into its own
        # dev volume once (pip --target in the services' base image), never into an image. No -Debug: nothing changes.
        # -Debug is a PowerShell common parameter (the [Parameter] param block binds it, never into $Rest): read it from
        # the bound parameters and switch off the debug prompts it would otherwise turn on
        $debug = $act -eq 'up' -and ($PSBoundParameters.ContainsKey('Debug') -or $Rest -contains '-Debug')
        $DebugPreference = 'SilentlyContinue'
        if ($debug) {
            $debugVolume = 'marketmind-dev-debugpy'
            $debugpy = 'debugpy==1.8.14'
            & docker volume create $debugVolume | Out-Null
            $have = "$(& docker run --rm --network none -v "${debugVolume}:/t:ro" python:3.11-slim sh -c 'ls /t/debugpy-1.8.14.dist-info >/dev/null 2>&1 && echo yes')".Trim()
            if ($have -ne 'yes') {
                Say "installing $debugpy into the dev volume $debugVolume (once)"
                & docker run --rm -v "${debugVolume}:/t" python:3.11-slim sh -c "pip install --quiet --disable-pip-version-check --root-user-action=ignore --target /t $debugpy && chmod -R a+rX /t"
                if ($LASTEXITCODE -ne 0) { Say "dev debug: installing $debugpy failed"; exit 1 }
            }
            $a += '-DebugPython'
        }
        Say "dev stack $act$(if ($Rest -contains '-Mirror') { ' (live mirror)' })$(if ($debug) { ' (debug ports 127.0.0.1:5678-5681)' })"
        & powershell.exe @a 2>&1 | Where-Object { "$_" -match 'Started|Removed|Error|error:|refus|Could not|FAIL|URL|MIRROR|smoke' } | ForEach-Object { Write-Host "  $_" }
        $devExit = $LASTEXITCODE   # T-1575: a failed up was reported as success (exit 0) before
        if ($devExit -ne 0) { Say "dev stack $act FAILED (Run-Docker exit $devExit)"; exit 1 }
        if ($act -eq 'up') {
            # T-2123: the dev stack's collector runs in its own project too (marketmind-dev-feed), after the app's network
            $f = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo 'deploy\docker\Run-Docker.ps1'), '-Action', 'feed-up', '-Stack', 'dev')
            & powershell.exe @f 2>&1 | Where-Object { "$_" -match 'Started|Error|error:|refus|Could not|FAIL|T-2123' } | ForEach-Object { Write-Host "  $_" }
            if ($LASTEXITCODE -ne 0) { Say "dev collector FAILED (Run-Docker exit $LASTEXITCODE)"; exit 1 }
            Say "local app: $($DevEnv.url)"
            if ($debug) { Say 'debug: VS Code > Run and Debug > "Attach to ideas (local copy)" (ideas 5678, broker 5679, trades 5680, market-data 5681)' }
        }
        if ($act -eq 'down') {
            # T-1569: the dev stack builds its own marketmind/<service>:dev set (~8 GB of tags); it goes with the stack
            $devImages = @(& docker images --format '{{.Repository}}:{{.Tag}}' 2>$null | Where-Object { $_ -match '^marketmind/[a-z-]+:dev$' })
            if ($devImages) { & docker rmi $devImages 2>&1 | Out-Null; Say "removed $($devImages.Count) dev-stack images" }
            & docker volume rm marketmind-dev-debugpy 2>&1 | Out-Null   # T-2440: the -Debug add-on's debugpy volume, if any
        }
        exit 0
    }
    'ai' {
        # T-1172 (owner 21 Oct, tier 3 on demand): only ai, through Run-Docker (same lock, same gated images)
        $act = if ($Rest) { $Rest[0] } else { 'status' }
        if ($act -eq 'status') { exit (AiStatus) }
        if ($act -notin @('on', 'off')) { Say 'usage: ai on|off|status'; exit 2 }
        $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo 'deploy\docker\Run-Docker.ps1'), '-Action', "ai-$act")
        # the commit last deployed and smoke-passed, so Run-Docker reuses its build context (ai-on never builds)
        if (Test-Path -LiteralPath $lastGood) { $a += @('-Ref', (Get-Content -LiteralPath $lastGood -TotalCount 1).Trim()) }
        Say "ai $act"
        # T-1271: off is recorded BEFORE the unload (so the watchdog's 08:55-15:45 warm cannot reload in between) and
        # holds for the rest of today's AI window; on clears it. A failed off removes the marker again.
        . (Join-Path $repo 'deploy\docker\AiMode.ps1')
        if ($act -eq 'off') { Set-AiManualOff -DataRoot (AiDataRoot); Say 'manual off recorded: the watchdog will not reload the model today (mm ai on or Start AI undoes it)' }
        else { Clear-AiManualOff -DataRoot (AiDataRoot) }
        & powershell.exe @a 2>&1 | Where-Object { "$_" -match 'Started|Healthy|Stopped|Removed|Error|error:|refus|Could not|FAIL|missing|AI is' } | ForEach-Object { Write-Host "  $_" }
        $code = $LASTEXITCODE
        if ($code -ne 0) {
            if ($act -eq 'off') { Clear-AiManualOff -DataRoot (AiDataRoot) }
            Say "ai $act FAILED (exit $code)"; exit 1
        }
        exit (AiStatus)
    }
    'start-desired' {
        # T-2442: the app stack as the desired-stack record says (mm start / the watchdog's morning start run it with
        # -FromStart). Review 30 Oct (LOW c): by hand inside the session hold while the app stack runs it would recreate
        # changed services in session: refused; a stopped stack (or the morning start) starts any time.
        if (-not ($Rest -contains '-FromStart') -and (MarketHours) -and @(Get-MmServices -Kind tier1 | Where-Object { $_ -in $KnownServices -and (& docker ps -q --filter "name=^$($ProdEnv.name)-$_`$" 2>$null) }).Count) {
            Say "refused: the app stack is running and the session hold lasts until $(FreezeEnd): start-desired would recreate services in session (deploy <sha> restarts only the services a change reaches)"; exit 2
        }
        TakeDeployLock 'start' ''
        exit (StartDesired)
    }
    { $_ -in @('start', 'morning', 'rest', 'rest-collector') } {
        # T-2063: the night rest and the morning start (deploy/docker/rest_cycle.py: the steps and their checks); Windows
        # Python, the same interpreter the watchdog and the morning go/no-go use
        $py = Join-Path $repo '.venv-win\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $py)) { $py = 'python' }
        $a = @((Join-Path $repo 'deploy\docker\rest_cycle.py'))
        if ($Command -in @('rest', 'rest-collector')) { $a += $Command; if ($Rest) { $a += $Rest[0] } }
        else { $a += 'start'; if ($Rest -contains '-NoWait') { $a += '--no-wait' } }
        & $py @a | Out-Host
        exit $LASTEXITCODE
    }
    { $_ -in @('vm-size', 'vm-align') } {
        # T-3804: vm-size brings the WSL VM to the size of the part of the day with the stack at rest (deploy/docker/
        # rest_cycle.py do_vm_size, the same function the morning start and the rest call); refused inside the session
        # window, no override. vm-align (19 Nov 2026; the watchdog runs it by itself): shortly before a session morning
        # it stops a stack that runs on another size, sets the session size and starts the stack again (do_align);
        # refused at any other time and while a deploy, a rebuild, a job or a test run is going.
        $py = Join-Path $repo '.venv-win\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $py)) { $py = 'python' }
        & $py (Join-Path $repo 'deploy\docker\rest_cycle.py') $Command | Out-Host
        exit $LASTEXITCODE
    }
    default { Get-Help $PSCommandPath -Detailed | Out-String | Write-Output }
}
} finally {
    if ($script:DeployLock) { $script:DeployLock.Dispose(); $script:DeployLock = $null }
}
