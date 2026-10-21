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
    gate                      full release gate on HEAD (WSL, ~6 min; not 08:15-15:45 IST on trading days)
    precheck <area>           scripts/precheck.sh client|python|ops|all (WSL)
    test-js                   Desk/dashboard node tests: node --test mia/tests/*.js (WSL)
    deploy <sha> [service]    Docker deploy of a gated SHA, then the post-deploy smoke; a failed smoke redeploys the last good SHA
    smoke [sha]               read-only Playwright smoke of the live stack (T-1133)
    cleanup [-DryRun]         daily cleanup (T-1135); skips market hours
    hotfix <service> <sha>    market-hours lane (T-1131): targeted checks, that one service only, smoke, auto rollback
    dev up|down [-Mirror]     the agents' dev stack (T-1137) on http://localhost:3400: own containers/data/images, Kite
                              login refused; replay data, or -Mirror = production's live market data read-only. Any time.
    ai on|off|status          the on-demand AI services (T-1172): start/stop only ai + ai-web, from the images the last
                              full deploy built (Run-Docker -Action ai-on|ai-off); off is a normal state. Any time.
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
    return (Get-MarketHoursHold -CalendarFile (Join-Path $repo 'mia\config\market_calendar.json')).Held
}
$lastGood = Join-Path $repo 'local-data\deploy-smoke\last-good.txt'
function Smoke([string]$sha, [string]$stamp = '') {
    if (-not $stamp) { $stamp = $sha }   # 'none': the web app was not part of this deploy, its stamp is not checked
    $code = InWsl 'scripts/post-deploy-smoke.sh' @($sha, 'http://127.0.0.1:3300', $stamp)
    if ($code -eq 0 -and $sha) { New-Item -ItemType Directory -Force -Path (Split-Path $lastGood) | Out-Null; Set-Content -LiteralPath $lastGood -Value $sha -Encoding ascii }
    return $code
}
function Deploy([string]$sha, [string]$service) {
    # Known problem 3: Run-Docker inside this PowerShell turns docker's stderr progress into errors; run it as a child process.
    $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo 'deploy\docker\Run-Docker.ps1'), '-Action', 'up', '-Ref', $sha)
    if ($service) { $a += @('-Service', $service) }
    $env:MM_SMOKE_BY_CALLER = '1'   # Run-Docker skips its own smoke; ours below adds the rollback
    Say "deploy $sha $service"
    & powershell.exe @a 2>&1 | Where-Object { "$_" -match 'Started|Healthy|Error|error:|refus|Could not|FAIL' } | ForEach-Object { Write-Host "  $_" }
    $bad = @(& docker ps --format '{{.Names}} {{.Status}}' | Where-Object { $_ -notmatch '\(healthy\)' -and $_ -notmatch 'health: starting' })
    if ($bad) { Say "unhealthy after deploy: $($bad -join '; ')" }
}
function AiStatus {
    # T-1172: AI off is a normal state (exit 0); AI present but neither healthy nor starting is exit 1
    $rows = @()
    foreach ($svc in 'ai', 'ai-web') {
        $rows += @(& docker ps -a --filter 'label=com.docker.compose.project=marketmind-prod' --filter "label=com.docker.compose.service=$svc" --format '{{.Names}} {{.Status}}')
    }
    $rows = @($rows | Where-Object { $_ })
    if (-not $rows) { Say 'AI is off (on demand; trading never waits on it). Start it with: mm ai on'; return 0 }
    $rows | ForEach-Object { Say "  $_" }
    if (@($rows | Where-Object { $_ -notmatch '\(healthy\)' -and $_ -notmatch 'health: starting' }).Count) { Say 'AI is NOT healthy (see above)'; return 1 }
    Say 'AI is on'; return 0
}
function DeployWithSmoke([string]$sha, [string]$service) {
    $prev = if (Test-Path -LiteralPath $lastGood) { (Get-Content -LiteralPath $lastGood -TotalCount 1).Trim() } else { '' }
    Deploy $sha $service
    for ($i = 0; $i -lt 40; $i++) { if ((& docker inspect -f '{{.State.Health.Status}}' marketmind-prod-web 2>$null) -eq 'healthy') { break }; Start-Sleep -Seconds 3 }   # T-972 name
    $stamp = if (-not $service -or $service -eq 'web') { $sha } else { 'none' }
    if ((Smoke $sha $stamp) -eq 0) { Say "DEPLOYED $sha and smoke PASSED"; return 0 }
    if ($prev -and $prev -ne $sha) { Say "smoke FAILED on ${sha}: rolling back to last good $prev"; Deploy $prev $service; [void](Smoke $prev); return 1 }
    Say "smoke FAILED on $sha and no earlier good SHA is recorded: check local-data\deploy-smoke\$sha"; return 1
}

switch ($Command) {
    'gate' { if (MarketHours) { Say 'refused: no gate 08:15-15:45 IST on trading days (use hotfix)'; exit 2 }; exit (InWsl 'scripts/run-gate.sh') }
    'precheck' { exit (InWsl 'scripts/precheck.sh' @($Rest[0])) }
    'test-js' { exit (InWsl 'scripts/test-js.sh') }
    'smoke' { exit (Smoke ($Rest | Select-Object -First 1)) }
    'cleanup' { & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $repo 'deploy\docker\Daily-Cleanup.ps1') @Rest; exit $LASTEXITCODE }
    'deploy' {
        if (-not $Rest) { Say 'usage: deploy <gated sha> [service]'; exit 2 }
        if (MarketHours) { Say 'refused: full deploys wait until 15:45 IST on trading days; use: hotfix <service> <sha>'; exit 2 }
        exit (DeployWithSmoke $Rest[0] ($Rest | Select-Object -Skip 1 -First 1))
    }
    'hotfix' {
        if ($Rest.Count -lt 2) { Say 'usage: hotfix <service> <sha>   (web, server, decisions, trades, market-data)'; exit 2 }
        $service, $sha = $Rest[0], $Rest[1]
        # T-1131: the market-data services are never rebuilt by a hotfix: they keep capturing through it
        if ($service -in @('live-signals', 'jobs')) { Say "refused: $service captures market data; it is not hotfixed in market hours (T-1130)"; exit 2 }
        $code = InWsl 'scripts/hotfix-check.sh' @($sha, $service)
        if ($code -ne 0) { Say "hotfix checks FAILED for $sha ($service): nothing deployed"; exit 1 }
        exit (DeployWithSmoke $sha $service)
    }
    'dev' {
        $act = if ($Rest -and $Rest[0] -in @('up', 'down')) { $Rest[0] } else { 'up' }
        $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo 'deploy\docker\Run-Docker.ps1'), '-Action', $act, '-Stack', 'dev')
        if ($Rest -contains '-Mirror') { $a += '-Mirror' }
        Say "dev stack $act$(if ($Rest -contains '-Mirror') { ' (live mirror)' })"
        & powershell.exe @a 2>&1 | Where-Object { "$_" -match 'Started|Removed|Error|error:|refus|Could not|FAIL|URL|MIRROR|smoke' } | ForEach-Object { Write-Host "  $_" }
        exit 0
    }
    'ai' {
        # T-1172 (owner 21 Oct, tier 3 on demand): only ai + ai-web, through Run-Docker (same lock, same gated images)
        $act = if ($Rest) { $Rest[0] } else { 'status' }
        if ($act -eq 'status') { exit (AiStatus) }
        if ($act -notin @('on', 'off')) { Say 'usage: ai on|off|status'; exit 2 }
        $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo 'deploy\docker\Run-Docker.ps1'), '-Action', "ai-$act")
        # the commit last deployed and smoke-passed, so Run-Docker reuses its build context (ai-on never builds)
        if (Test-Path -LiteralPath $lastGood) { $a += @('-Ref', (Get-Content -LiteralPath $lastGood -TotalCount 1).Trim()) }
        Say "ai $act"
        & powershell.exe @a 2>&1 | Where-Object { "$_" -match 'Started|Healthy|Stopped|Removed|Error|error:|refus|Could not|FAIL|missing|AI is' } | ForEach-Object { Write-Host "  $_" }
        $code = $LASTEXITCODE
        if ($code -ne 0) { Say "ai $act FAILED (exit $code)"; exit 1 }
        exit (AiStatus)
    }
    default { Get-Help $PSCommandPath -Detailed | Out-String | Write-Output }
}
