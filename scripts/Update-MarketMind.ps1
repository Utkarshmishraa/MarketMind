#Requires -Version 5.1
<#
.SYNOPSIS
  Fetch GitHub's main release commit and deploy that exact commit inside WSL.
  The current checkout branch and its local files are left untouched.
  1. git fetch origin main
  2. wsl -u root -- marketmind update <origin/main SHA>   (MIA + AIAD rebuilt, services restarted, rolls back if unhealthy)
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

Step 'Release source (origin/main)'
& git -C $root fetch --quiet origin 'refs/heads/main:refs/remotes/origin/main'
if ($LASTEXITCODE -ne 0) { Write-Host '  Could not fetch GitHub main. Nothing was deployed.' -ForegroundColor Red; Done 1 }
$mainSha = (& git -C $root rev-parse --verify --quiet refs/remotes/origin/main 2>$null)
if (-not $mainSha) { Write-Host '  GitHub main is unknown. Nothing was deployed.' -ForegroundColor Red; Done 1 }
$mainSha = $mainSha.Trim()
Write-Host "  Fetched GitHub main at $($mainSha.Substring(0, 7)); checkout '$((& git -C $root branch --show-current).Trim())' and local files left untouched." -ForegroundColor Green

# The live machine runs GitHub's `main` only (user, 8 Oct 2026): `develop` gets a quick gate during development, `main`
# the full release gate. Whatever branch this folder is on, Update deploys the exact commit GitHub's main points at.
$deploySha = $mainSha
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
