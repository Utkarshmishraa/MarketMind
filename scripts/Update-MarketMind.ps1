#Requires -Version 5.1
<#
.SYNOPSIS
  Update MarketMind to the latest code of this checkout's branch and deploy it inside WSL.
  1. git pull (fast-forward only; refuses if you have local changes)
  2. wsl -u root -- marketmind update <branch>   (MIA + AIAD rebuilt, services restarted, rolls back if unhealthy)
  3. marketmind health
  CHANGE FREEZE (T-255, docs/PROCESS.md): refuses on a trading day between FREEZE_START and FREEZE_END
  (deploy/ops.conf, default 08:30-15:45 IST). The normal release window is the evening. A real incident can use
  -Force -Reason "why" (typed, at least 10 characters); the override is logged as an incident.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [switch]$Yes, [switch]$Force, [string]$Reason = '')
$ErrorActionPreference = 'Continue'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
function Step($m) { Write-Host "`n> $m" -ForegroundColor Cyan }
function Done($code) { Write-Host ''; if (-not $Yes) { [void](Read-Host 'Press Enter to close') }; exit $code }

Write-Host "`n  MarketMind update`n" -ForegroundColor White
. (Join-Path $PSScriptRoot 'MarketMind-Shared.ps1')
if (Test-MmGuest) { Write-Host "  MarketMind on this PC is run by the Windows account '$((Get-MmOwner).Name)': update it from that account." -ForegroundColor Yellow; Done 0 }
$branch = (& git -C $root rev-parse --abbrev-ref HEAD).Trim()
if ($branch -eq 'HEAD' -or -not $branch) { Write-Host '  Detached checkout: git checkout main, then run this again.' -ForegroundColor Red; Done 1 }

# A checkout left on a branch that does not exist on GitHub (6 Oct: product-review-2026-10 on the live machine) cannot pull,
# and "up to date" would then deploy stale local code. Move such a checkout to main (kept aligned with GitHub main below).
& git -C $root fetch --quiet origin 2>$null
$onRemote = (& git -C $root rev-parse --verify --quiet "refs/remotes/origin/$branch" 2>$null)
if (-not $onRemote) {
  Write-Host "  Branch '$branch' is not on GitHub: switching this checkout to main (the release branch)." -ForegroundColor Yellow
  # Never carry tracked, uncommitted work onto main: if the tree is dirty, stop and say what to do (untracked files are ignored).
  $dirty = @(& git -C $root status --porcelain --untracked-files=no 2>$null)
  if ($dirty.Count -gt 0) {
    Write-Host "  This checkout has unsaved changes to tracked files, so it was NOT switched to main and nothing was deployed. Close VS Code / other editors, then run Repair MarketMind (or discard the changes), and run Update again." -ForegroundColor Red
    Done 1
  }
  $coOut = (& git -C $root checkout main 2>&1 | Out-String).Trim()
  if ($LASTEXITCODE -ne 0) { Write-Host "  Could not switch to main. Nothing was deployed. Git said: $coOut" -ForegroundColor Red; Done 1 }
  $branch = (& git -C $root rev-parse --abbrev-ref HEAD).Trim()
}

. (Join-Path $PSScriptRoot 'MarketMind-Policy.ps1')
# -Yes only skips the "press Enter" prompts; it never bypasses the freeze (an unattended run has no typed reason).
$gate = Invoke-MmFreezeGate -Root $root -Action 'Update MarketMind' -Force:$Force -Reason $(if ($Reason) { $Reason } elseif ($env:MARKETMIND_FORCE_REASON_B64) { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($env:MARKETMIND_FORCE_REASON_B64)) } else { '' }) -NonInteractive:$Yes -SkipLog:($env:MARKETMIND_UPDATE_REEXEC -eq '1')
if (-not $gate.Allowed) { Write-Host '  Run it in the evening release window, or for a real incident: Update-MarketMind.ps1 -Force -Reason "what is broken"' -ForegroundColor Yellow; Done 3 }
$forceArgs = @(); if ($gate.ReasonB64) { $forceArgs = @('--force-reason-b64', $gate.ReasonB64) }

$lock = Join-Path $root '.git\index.lock'
if (Test-Path $lock) {
  # A crashed git (or an interrupted update) leaves this behind and blocks every git command.
  if (Get-Process git -ErrorAction SilentlyContinue) { Write-Host '  Git is busy (close VS Code / other Git windows) and run Update again.' -ForegroundColor Red; Done 1 }
  Remove-Item $lock -Force; Write-Host '  Removed a stale .git\index.lock (no Git was running).' -ForegroundColor Yellow
}

Step "git pull ($branch)"
& git -C $root fetch --quiet origin
# The deployed checkout compares itself with this checkout's local `main` (Morning Check, "Deployed commit"). Keep that ref
# equal to GitHub's main: a diverged local main (6 Oct: 4a567fc on the live machine) caused a false NO-GO. Nothing is lost:
# a differing local main is kept as a backup branch first. Skipped when main is the checked-out branch.
$curBranch = (& git -C $root branch --show-current 2>$null)
if ($curBranch -and $curBranch.Trim() -ne 'main') {
  $lm = (& git -C $root rev-parse --verify --quiet refs/heads/main 2>$null); $om = (& git -C $root rev-parse --verify --quiet refs/remotes/origin/main 2>$null)
  if ($lm -and $om -and $lm -ne $om) {
    $stampM = Get-Date -Format 'yyyyMMdd-HHmm'
    cmd /c "git -C `"$root`" branch main-backup-$stampM refs/heads/main >nul 2>&1"
    cmd /c "git -C `"$root`" branch -f main refs/remotes/origin/main >nul 2>&1"
    Write-Host "  Local main aligned with GitHub main (previous main kept as branch main-backup-$stampM)." -ForegroundColor Yellow
    # Keep only the newest 3 backups (names carry a sortable timestamp).
    $oldBackups = @(& git -C $root for-each-ref --format='%(refname:short)' 'refs/heads/main-backup-*' 2>$null | Sort-Object -Descending | Select-Object -Skip 3)
    foreach ($ob in $oldBackups) { if ($ob) { cmd /c "git -C `"$root`" branch -D $ob >nul 2>&1" } }
  }
}
$behind = [int](& git -C $root rev-list --count "HEAD..origin/$branch")
if ($behind -eq 0) { Write-Host '  Already up to date with GitHub.' }
else {
  cmd /c "git -C `"$root`" pull --ff-only --quiet origin $branch >nul 2>&1"
  if ($LASTEXITCODE -ne 0) {
    # F-06 (re-review 9 Oct 2026): on the live laptop this folder is also the agents' shared checkout. With uncommitted
    # tracked changes, never stash or hard-reset here: refuse, so nobody's work in progress is moved out from under them.
    $dirty = @(& git -C $root status --porcelain --untracked-files=no 2>$null | Where-Object { $_ })
    if ($dirty.Count) {
      Write-Host "  git pull failed and this checkout has $($dirty.Count) uncommitted change(s) (work in progress)." -ForegroundColor Red
      Write-Host '  Update did not stash or reset anything and deployed nothing. Commit or park the work, or deploy a pushed' -ForegroundColor Red
      Write-Host '  main SHA from WSL: marketmind update <sha> (docs/OPERATIONS.md section 4).' -ForegroundColor Red
      Done 1
    }
    # Machines that only run MarketMind never edit code here, so align with GitHub — but keep everything first:
    # local edits go to a stash and the old commit to a backup branch (nothing is deleted).
    $stamp = Get-Date -Format 'yyyyMMdd-HHmm'
    Write-Host "  git pull failed (local changes or a diverged branch). Backing up and aligning with GitHub..." -ForegroundColor Yellow
    cmd /c "git -C `"$root`" stash push -u -m update-backup-$stamp >nul 2>&1"
    cmd /c "git -C `"$root`" branch update-backup-$stamp >nul 2>&1"
    cmd /c "git -C `"$root`" reset --hard --quiet origin/$branch >nul 2>&1"
    if ($LASTEXITCODE -ne 0) { Write-Host '  Could not align with GitHub. Nothing was deployed. See docs/OPERATIONS.md section 4.' -ForegroundColor Red; Done 1 }
    Write-Host "  Aligned with GitHub. Your previous state is kept as branch update-backup-$stamp (and 'git stash list')." -ForegroundColor Green
  }
  Write-Host "  Pulled $behind commit(s): now $((& git -C $root rev-parse --short HEAD).Trim())" -ForegroundColor Green
  # PowerShell already loaded this file before the pull: if the pull changed it, run the new version instead so a
  # single click always uses the latest update logic (the pull inside it is then a no-op).
  if (-not $env:MARKETMIND_UPDATE_REEXEC -and ((& git -C $root diff --name-only "HEAD@{1}" HEAD) -contains 'scripts/Update-MarketMind.ps1')) {
    $reexecArgs = @{} + $PSBoundParameters; $reexecArgs.Remove('Reason')
    $env:MARKETMIND_UPDATE_REEXEC = '1'; $env:MARKETMIND_FORCE_REASON_B64 = $gate.ReasonB64   # the new script re-reads the typed reason (spaces do not survive a native argument list)
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $PSCommandPath @reexecArgs
    exit $LASTEXITCODE
  }
}

# The live machine runs GitHub's `main` only (user, 8 Oct 2026): `develop` gets a quick gate during development, `main`
# the full release gate. Whatever branch this folder is on, Update deploys the exact commit GitHub's main points at.
$deploySha = (& git -C $root rev-parse --verify --quiet refs/remotes/origin/main 2>$null)
if (-not $deploySha) { Write-Host '  GitHub main is unknown (fetch failed?). Nothing was deployed.' -ForegroundColor Red; Done 1 }
$deploySha = $deploySha.Trim()
$deployShort = $deploySha.Substring(0, 7)

# T-202: generated files (aiad/build) and file-mode flips in /opt/marketmind must never block an update. This runs
# from the checkout just pulled, so even a machine whose deployed update logic is older gets the fix.
$wslRoot = (& wsl.exe -d $Distro wslpath -a ($root -replace '\\', '/')).Trim()   # wsl.exe drops backslashes
& wsl.exe -d $Distro -u root -- bash "$wslRoot/scripts/preclean-deployed.sh"

Step "Deploy inside WSL (marketmind update main @ $deployShort)"
& wsl.exe -d $Distro -u root -- marketmind update $deploySha @forceArgs
$code = $LASTEXITCODE
if ($code -ne 0) {
  Write-Host "  Update did not complete (exit $code). The end of the install log:" -ForegroundColor Red
  & wsl.exe -d $Distro -u root -- tail -40 /var/log/marketmind-install.log
  Write-Host "`nUPDATE MARKETMIND: FAILED - exit $code; the release was rolled back where it could be. Send this window's text to the developers." -ForegroundColor Red
  Done $code
}

Step 'Health'
& wsl.exe -d $Distro -- marketmind health

# T-172: what the browser on this Windows machine actually reaches (WSL networking + CORS), not only WSL itself.
Step 'Browser path from Windows'
$bad = 0
$news = '/news?window_hours=72&region=ALL&large_only=false&include_us_macro=true&min_sources=1&offset=0&limit=18&refresh=false'
# T-223: connect via 127.0.0.1 only. Windows resolves `localhost` to ::1 first and the WSL services listen on
# 127.0.0.1 only (they must stay loopback-only), so each `localhost` request waited ~21 s for the IPv6 SYN to
# time out. Both page origins are still sent as the Origin header, so CORS for either origin stays checked.
foreach ($origin in 'http://localhost:3000', 'http://127.0.0.1:3000') {
  foreach ($api in @('http://127.0.0.1:8000')) {
    try {
      $r = Invoke-WebRequest -UseBasicParsing "$api$news" -Headers @{ Origin = $origin } -TimeoutSec 60
      $acao = $r.Headers['Access-Control-Allow-Origin']
      if ($r.StatusCode -eq 200 -and $acao -eq $origin) { Write-Host "  [PASS] news $api from page $origin" -ForegroundColor Green }
      else { Write-Host "  [FAIL] news $api from page $origin : HTTP $($r.StatusCode), CORS '$acao'" -ForegroundColor Red; $bad++ }
    } catch { Write-Host "  [FAIL] news $api from page $origin : $($_.Exception.Message)" -ForegroundColor Red; $bad++ }
  }
}
foreach ($page in 'http://127.0.0.1:3000/news', 'http://127.0.0.1:4173/', 'http://127.0.0.1:3100/') {
  try { $null = Invoke-WebRequest -UseBasicParsing $page -TimeoutSec 60; Write-Host "  [PASS] $page" -ForegroundColor Green }
  catch { Write-Host "  [FAIL] $page : $($_.Exception.Message)" -ForegroundColor Red; $bad++ }
}
# T-343: ONE shared implementation (MarketMind-Ops.ps1) registers the desktop icons, the evening study and the WSL watchdog
# tasks; the same function runs at every MarketMind launch. -Force: an update always refreshes them.
. (Join-Path $root 'scripts\MarketMind-Ops.ps1')
try { [void](Invoke-MmEnsureRegistrations -Root $root -Distro $Distro -Force -SkipWsl) } catch { Write-Host "  [!] registrations: $($_.Exception.Message)" -ForegroundColor Yellow }
if ($bad) { Write-Host "  $bad check(s) failed from Windows. Send this window's text to the developers (it already holds the verify report)." -ForegroundColor Red; Write-Host "`nUPDATE MARKETMIND: FAILED - $bad browser-path check(s) failed" -ForegroundColor Red; Done 1 }

# 5 Oct 2026 ("handle everything via scripts"): everything that used to be typed after an update happens here, by itself.
# Permissions, journald limits, timers (ban-list retry, session bundle, watchdog, archive, batches), optional engine
# packages. Idempotent; a problem here is reported but never rolls the release back.
Step 'After-update steps (permissions, timers, logging, engine packages)'
& wsl.exe -d $Distro -u root -- env FORCE_COLOR=1 marketmind post-update
$postCode = $LASTEXITCODE

# Same read-only GO / NO-GO screen as the Morning Check, so the update ends with the answer to "is it ready?".
# --any-machine: also useful on a dev machine; --no-log: an update must not write a NO-GO incident for a Kite login still due.
Step 'Morning-check summary (read-only)'
& wsl.exe -d $Distro -u root -- env FORCE_COLOR=1 marketmind go-no-go --any-machine --no-log
$goCode = $LASTEXITCODE
$sha = (& git -C $root rev-parse --short HEAD).Trim()
Write-Host ''
if ($goCode -eq 0) { Write-Host '  What to do next: nothing is required now. On a trading day log in to Kite on THIS machine (MIA, Settings, Connect Zerodha) before 08:35, then double-click Morning Check.' -ForegroundColor Cyan }
else { Write-Host '  What to do next: read the red (blocking) lines above. The usual one is the Kite login (MIA, Settings, Connect Zerodha); then double-click Morning Check. If a red line is not about Kite, send this window to the developers.' -ForegroundColor Cyan }
if ($postCode -ne 0) { Write-Host '  The after-update steps reported ATTENTION above; the release itself passed verification.' -ForegroundColor Yellow }
$verdict = if ($goCode -eq 0) { 'GO' } else { 'NO-GO' }
$postWord = if ($postCode -eq 0) { 'after-update steps OK' } else { 'after-update steps need attention' }
Write-Host "`nUPDATE MARKETMIND: OK - release $sha deployed and verified, $postWord, morning check $verdict" -ForegroundColor Green
Done 0
