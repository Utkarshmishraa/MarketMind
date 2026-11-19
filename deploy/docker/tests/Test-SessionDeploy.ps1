# T-3802 (owner 17 Nov 2026: "Only collector deployment should be blocked in market hours"): scripts\mm.ps1's SessionPlan,
# taken from the script itself (its AST) and run on a stubbed planner (scripts/hotfix_plan.py session answers are fixed
# lines here; its own logic is tests/ops/test_t3802_session_deploy.py). It must say in plain lines which services restart
# and which keep running, that the collector change waits for `deploy collector` after the session end, that market-data
# waits without the owner's reason, that alerts pause while ideas restarts, and what a jobs restart costs; each service is
# planned against the commit it runs now. A planner that cannot tell is exit 2 (the deploy restarts nothing).
# Nothing here starts Docker, takes a lock or writes outside a temp folder.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-SessionDeploy.ps1
$ErrorActionPreference = 'Stop'
$mm = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..\scripts\mm.ps1')).Path
$ast = [System.Management.Automation.Language.Parser]::ParseFile($mm, [ref]$null, [ref]$null)
$def = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'SessionPlan' }, $true)
if (-not $def) { Write-Host 'FAIL: scripts\mm.ps1 has no function SessionPlan'; exit 1 }
Invoke-Expression $def.Extent.Text
$work = Join-Path ([System.IO.Path]::GetTempPath()) "mm-t3802-session-$PID"
New-Item -ItemType Directory -Force -Path $work | Out-Null
$failures = @()
$repo = $work; $localData = $work   # no .venv-win here: SessionPlan calls `python`, the stub below
$FeedServices = @('collector')
function Say([string]$m) { $script:said += , $m }
function FreezeEnd { '15:45 IST' }
function Get-MmDesiredMap { @{ web = 'aaaa1111'; ideas = 'aaaa1111'; 'market-data' = 'bbbb2222' } }
function Resolve-MmFullSha($Repo, $Ref) { "$Ref" + ('0' * 32) }
function python {
    $script:pyArgs = @($args)
    $global:LASTEXITCODE = $script:pyExit
    $script:pyOut
}
$full = 'cccc3333' + ('0' * 32)
# the watchdog's fresh record that jobs runs no backtest (a jobs restart needs a known state: second review, fail closed)
$hw = Join-Path $work 'docker\watchdog\heavy-work.json'
New-Item -ItemType Directory -Force -Path (Split-Path $hw) | Out-Null
function HeavyWork([bool]$backtest, [int]$ageSeconds = 0) {
    @{ backtest = $backtest; why = $(if ($backtest) { 'backtest_stale_rebuild' } else { '' }); at_epoch = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - $ageSeconds } |
        ConvertTo-Json | Set-Content -LiteralPath $hw -Encoding ascii
}
HeavyWork $false

$script:said = @(); $script:pyExit = 0
$script:pyOut = @("RESTART`tweb ideas jobs", "WAIT`tmarket-data`tthe change reaches it (core/shared/q.py); in session it restarts only with the owner's written reason (-OwnerReason), because a restart drops the live quote stream",
    "WAIT`tcollector`tthe change reaches it (core/collector/raw_capture.py); the collector changes only after the session",
    "KEEP`tbroker`tno change reaches it", "KEEP`ttrades`tno change reaches it",
    "NOTE`tchanges the backtest fingerprint (core/ideas/ideas/lifecycle.py): the deploy queues the backtest rebuild")
$p = SessionPlan $full @() -OwnerReason:$false
$text = $script:said -join "`n"
if ($p.Exit -ne 0 -or (@($p.Restart) -join ',') -ne 'web,ideas,jobs') { $failures += "the restart list is wrong: exit $($p.Exit), $(@($p.Restart) -join ',')" }
if ($text -notmatch 'in session: restarts web, ideas, jobs; keeps running: broker, trades .*; the collector keeps running') { $failures += "no line saying which restart and which keep running: $text" }
if ($text -notmatch [regex]::Escape('the collector change waits for scripts\mm.ps1 deploy collector cccc3333 after 15:45 IST')) { $failures += "no collector waits line: $text" }
if ($text -notmatch "market-data waits: .*owner's written reason.*after 15:45 IST a deploy restarts it") { $failures += "no market-data waits line: $text" }
if ($text -notmatch 'ideas restarts: the Desk, alerts and new ideas pause until it is healthy again \(start allowance 60 s') { $failures += "no ideas pause line: $text" }
if ($text -notmatch 'jobs restarts: the session recorder starts again and re-reads the ideas inbox') { $failures += "no jobs line: $text" }
if ($text -notmatch 'backtest fingerprint: changes the backtest fingerprint') { $failures += "the backtest note is not printed: $text" }
$a = $script:pyArgs -join ' '
foreach ($want in @('session --repo', "--sha $full", "--running web=aaaa1111$('0' * 32)", "--running market-data=bbbb2222$('0' * 32)")) {
    if ($a -notlike "*$want*") { $failures += "the planner was not asked '$want': $a" }
}
if ($a -like '*--owner-reason*' -or $a -like '*--service*') { $failures += "the planner got a reason or a service it was not given: $a" }

# named services and the owner's reason reach the planner
$script:said = @(); $script:pyOut = @("RESTART`tmarket-data")
$p = SessionPlan $full @('market-data') -OwnerReason
$a = $script:pyArgs -join ' '
if ($a -notlike '*--service market-data*' -or $a -notlike '*--owner-reason*') { $failures += "named service / reason not passed: $a" }
if ((@($p.Restart) -join ',') -ne 'market-data') { $failures += 'market-data with the reason does not restart' }

# safety review S2: a refusal (exit 3) restarts nothing and says why; -PartialDeploy reaches the planner
$script:said = @(); $script:pyExit = 3
$script:pyOut = @("RESTART`tideas", "WAIT`tmarket-data`twaits", "OLD`tmarket-data`tcore/shared/quotes.py",
    "REFUSED`tmarket-data would keep running the old code of core/shared/quotes.py while ideas run the new: -OwnerReason '<why>' restarts it too, or -PartialDeploy '<why>'")
$p = SessionPlan $full @()
$text = $script:said -join "`n"
if ($p.Exit -ne 3 -or $text -notmatch 'refused in session: market-data would keep running the old code' -or $text -notmatch 'market-data would keep running the old code of: core/shared/quotes.py') { $failures += "a refused plan was not exit 3 with its lines: $($p.Exit) $text" }
$script:pyExit = 0; $script:pyOut = @("RESTART`tideas")
$p = SessionPlan $full @() -Partial
if (($script:pyArgs -join ' ') -notlike '*--partial*') { $failures += 'the owner''s partial acceptance did not reach the planner' }

# a jobs restart over a running backtest (the watchdog's heavy-work.json) is refused unless -PartialDeploy accepts it
HeavyWork $true
$script:said = @(); $script:pyOut = @("RESTART`tweb jobs")
$p = SessionPlan $full @()
if ($p.Exit -ne 3 -or ($script:said -join ' ') -notmatch 'jobs is not restarted: it is running a backtest \(backtest_stale_rebuild\)') { $failures += "a jobs restart over a running backtest was not refused: $($script:said -join ' ')" }
$script:said = @()
$p = SessionPlan $full @() -Partial
if ($p.Exit -ne 0 -or (@($p.Restart) -join ',') -ne 'web,jobs') { $failures += "-PartialDeploy did not accept the jobs restart: $($p.Exit)" }
# second review: an unknown state (no record, or one older than 15 minutes) refuses too, saying why
foreach ($case in @(@('stale', 1200), @('missing', -1))) {
    if ($case[1] -lt 0) { Remove-Item -LiteralPath $hw } else { HeavyWork $false $case[1] }
    $script:said = @()
    $p = SessionPlan $full @()
    if ($p.Exit -ne 3 -or ($script:said -join ' ') -notmatch 'jobs is not restarted: its state is unknown') { $failures += "a $($case[0]) heavy-work record let jobs restart: $($script:said -join ' ')" }
}
HeavyWork $false

# second review: a start in session only starts stopped containers (--no-recreate right after 'up')
$imgAst = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot '..\DeployImages.ps1'), [ref]$null, [ref]$null)
Invoke-Expression ($imgAst.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Add-MmNoRecreate' }, $true)).Extent.Text
$w = Add-MmNoRecreate -Words @('--project-name', 'p', 'up', '--detach', '--no-build', '--no-deps', 'web')
if (($w -join ' ') -ne '--project-name p up --no-recreate --detach --no-build --no-deps web') { $failures += "no --no-recreate after up: $($w -join ' ')" }
if ((Add-MmNoRecreate -Words @('build', 'web')) -join ' ' -ne 'build web') { $failures += 'a build got --no-recreate' }
$rdText = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\Run-Docker.ps1') -Raw
if ($rdText -notmatch [regex]::Escape("`$Action -eq 'up' -and `$Stack -eq 'prod' -and `$NoBuild -and (Get-ChangeFreezeHold -Now `$Now).Held") -or
    $rdText.IndexOf('Add-MmNoRecreate -Words $dockerArgs') -gt $rdText.IndexOf('if (-not $skipCompose) { & docker @dockerArgs; $composeExit = $LASTEXITCODE }')) {
    $failures += 'the in-session start is not --no-recreate right before compose up'
}

# a planner that cannot tell: exit 2, nothing to restart
$script:said = @(); $script:pyExit = 2; $script:pyOut = @("ERROR`tgit: bad object")
$p = SessionPlan $full @()
if ($p.Exit -ne 2 -or @($p.Restart).Count) { $failures += "a failed plan was not exit 2 with nothing to restart: $($p.Exit)" }

# T-4082 (from T-3890; 17 Nov 11:05 IST: a partial in-session deploy left the collector on older shared code and config
# with only "PARTIAL ... waiting for after the session: collector" in the record). CollectorDriftCheck is taken from
# scripts\mm.ps1 and run on a stubbed scripts\collector_drift.py (its own logic: tests/ops/test_t3890_collector_drift.py).
# Old code: no such check; the deploy went ahead and the row named no file.
$driftDef = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'CollectorDriftCheck' }, $true)
if (-not $driftDef) { $failures += 'scripts\mm.ps1 has no function CollectorDriftCheck' } else {
    Invoke-Expression $driftDef.Extent.Text
    $lastGoodCollector = Join-Path $work 'last-good-collector.txt'
    Set-Content -LiteralPath $lastGoodCollector -Value ('dddd4444' + ('0' * 32)) -Encoding ascii
    $driftLines = @("collector drift: 2 file(s) the collector shares with the app differ between the commit it runs (dddd4444) and $full; the app would read them newer than the collector writes:",
        '  core/config/signal_engine.yaml', '  core/shared/contracts/engine_bars.py')
    # the collector is not waiting: nothing is asked
    $script:said = @(); $script:pyArgs = @(); $script:pyExit = 3; $script:pyOut = $driftLines
    $d = CollectorDriftCheck $full @('market-data') ''
    if ($d.Exit -ne 0 -or $d.Note -or $script:pyArgs.Count) { $failures += "drift was checked although the collector is not waiting: $($script:pyArgs -join ' ')" }
    # drift without the owner's acceptance: refused before anything restarts, the files named
    $script:said = @()
    $d = CollectorDriftCheck $full @('collector', 'market-data') ''
    $text = $script:said -join "`n"; $a = $script:pyArgs -join ' '
    if ($d.Exit -ne 3 -or $d.Note) { $failures += "collector drift did not refuse the partial deploy: exit $($d.Exit)" }
    if ($d.Refused -ne 'the collector would keep its older copy of 2 file(s) it shares with the app until its own deploy: core/config/signal_engine.yaml, core/shared/contracts/engine_bars.py') { $failures += "the refusal does not name the files: $($d.Refused)" }
    if ($text -notmatch 'refused in session: the collector would keep its older copy of 2 file' -or $text -notmatch [regex]::Escape("-PartialDeploy '<why>' (the owner accepts it); or wait for 15:45 IST, then deploy and scripts\mm.ps1 deploy collector cccc3333")) { $failures += "no plain refusal lines: $text" }
    foreach ($want in @('collector_drift.py', "--running dddd4444$('0' * 32)", "--target $full")) { if ($a -notlike "*$want*") { $failures += "collector_drift.py was not asked '$want': $a" } }
    # the owner's -PartialDeploy accepts it: the deploy goes on and the row carries the file list
    $script:said = @()
    $d = CollectorDriftCheck $full @('collector') 'owner 17 Nov 11:45: deploy now'
    if ($d.Exit -ne 0 -or $d.Note -ne 'collector drift (2): core/config/signal_engine.yaml, core/shared/contracts/engine_bars.py') { $failures += "accepted drift is not exit 0 with the file list for the row: $($d.Exit) / $($d.Note)" }
    if (($script:said -join ' ') -notmatch 'collector drift accepted \(-PartialDeploy\): the collector would keep its older copy of 2 file') { $failures += "accepted drift is not said: $($script:said -join ' ')" }
    # no drift: one line, the deploy goes on, nothing for the row
    $script:said = @(); $script:pyExit = 0; $script:pyOut = @("collector drift: none, the collector (dddd4444) shares the same code and config as $full")
    $d = CollectorDriftCheck $full @('collector') ''
    if ($d.Exit -ne 0 -or $d.Note -or ($script:said -join ' ') -notmatch 'collector drift: none') { $failures += "no drift was not a plain go-on: $($d.Exit) / $($d.Note)" }
    # unknown (git cannot compare, or no record of the collector's commit) is treated as drift
    $script:said = @(); $script:pyExit = 2; $script:pyOut = @('collector drift: unknown, git could not compare dddd4444 with x')
    $d = CollectorDriftCheck $full @('collector') ''
    if ($d.Exit -ne 3 -or $d.Refused -notmatch 'could not be checked .*git could not compare.*treated as drift') { $failures += "an unknown drift was not refused: $($d.Exit) / $($d.Refused)" }
    $d = CollectorDriftCheck $full @('collector') 'owner: accepted'
    if ($d.Exit -ne 0 -or $d.Note -ne 'collector drift: unknown (treated as drift)') { $failures += "an accepted unknown drift is not recorded as unknown: $($d.Note)" }
    Remove-Item -LiteralPath $lastGoodCollector
    $script:said = @(); $script:pyArgs = @(); $script:pyExit = 0
    $d = CollectorDriftCheck $full @('collector') ''
    if ($d.Exit -ne 3 -or $script:pyArgs.Count -or $d.Refused -notmatch 'no record of the commit the collector runs') { $failures += "a missing collector record was not refused as unknown: $($d.Exit) / $($d.Refused)" }
    # the wiring: the check runs after the plan and before anything restarts, and its note reaches the PARTIAL row
    $mmText = Get-Content -LiteralPath $mm -Raw
    $at = $mmText.IndexOf('$drift = CollectorDriftCheck $full $waiting $partial.Reason')
    if ($at -lt 0 -or $at -gt $mmText.IndexOf('$rc = DeployWithSmoke $pos[0] ($plan.Restart -join '','') -Reuse') -or $at -lt $mmText.IndexOf('$plan = SessionPlan $full $named')) { $failures += 'the drift check is not between the session plan and the deploy' }
    if ($mmText.IndexOf('waiting for after the session: $($waiting -join '', '')$(if ($drift.Note) { "; $($drift.Note)" })') -lt 0) { $failures += 'the PARTIAL row does not carry the drift file list' }
    if ($mmText.IndexOf('if ($drift.Exit -ne 0) { Say ''nothing restarted (refused in session, see above)''; Record $pos[0] '''' "NOT STARTED: refused in session ($($drift.Refused))"; exit 3 }') -lt 0) { $failures += 'a refused drift does not stop the deploy with exit 3 and its row' }
}

Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: the in-session plan names what restarts and what keeps running, holds market-data and the collector with their lines, says the ideas pause and the jobs cost, and restarts nothing when it cannot tell' -ForegroundColor Green
