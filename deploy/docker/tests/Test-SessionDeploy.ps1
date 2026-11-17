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
New-Item -ItemType Directory -Force -Path (Join-Path $work 'docker\watchdog') | Out-Null
@{ backtest = $true; why = 'backtest_stale_rebuild'; at_epoch = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $work 'docker\watchdog\heavy-work.json') -Encoding ascii
$script:said = @(); $script:pyOut = @("RESTART`tweb jobs")
$p = SessionPlan $full @()
if ($p.Exit -ne 3 -or ($script:said -join ' ') -notmatch 'jobs is running a backtest \(backtest_stale_rebuild\)') { $failures += "a jobs restart over a running backtest was not refused: $($script:said -join ' ')" }
$script:said = @()
$p = SessionPlan $full @() -Partial
if ($p.Exit -ne 0 -or (@($p.Restart) -join ',') -ne 'web,jobs') { $failures += "-PartialDeploy did not accept the jobs restart: $($p.Exit)" }
Remove-Item -LiteralPath (Join-Path $work 'docker\watchdog\heavy-work.json')

# a planner that cannot tell: exit 2, nothing to restart
$script:said = @(); $script:pyExit = 2; $script:pyOut = @("ERROR`tgit: bad object")
$p = SessionPlan $full @()
if ($p.Exit -ne 2 -or @($p.Restart).Count) { $failures += "a failed plan was not exit 2 with nothing to restart: $($p.Exit)" }

Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: the in-session plan names what restarts and what keeps running, holds market-data and the collector with their lines, says the ideas pause and the jobs cost, and restarts nothing when it cannot tell' -ForegroundColor Green
