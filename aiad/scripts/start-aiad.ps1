<#
.SYNOPSIS
  Start the AIAD backend and web UI, then open the workspace in your browser.

.DESCRIPTION
  Starts `ai-router serve` (loopback only) and the Next.js UI, waits until both answer, and opens
  http://127.0.0.1:3100. Both run in the background; stop them with scripts\stop-aiad.ps1.
  It never starts Ollama (start Ollama yourself) and never installs anything.

  Run from anywhere:  powershell -File scripts\start-aiad.ps1
#>
param(
    [int]$ApiPort = 8766,
    [int]$UiPort = 3100,
    [switch]$NoBrowser
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$router = Join-Path $root ".venv\Scripts\ai-router.exe"
$web = Join-Path $root "apps\web"
$logs = Join-Path $root ".aiad-run"
New-Item -ItemType Directory -Force -Path $logs | Out-Null

if (-not (Test-Path $router)) { throw "ai-router not found. Create the venv first (see README): python -m venv .venv; .venv\Scripts\pip install -e .[dev]" }
if (-not (Test-Path (Join-Path $web "node_modules"))) { throw "UI dependencies missing. Run: cd apps\web; npm install --ignore-scripts" }

function Test-Port([int]$port) {
    try { (New-Object Net.Sockets.TcpClient("127.0.0.1", $port)).Close(); return $true } catch { return $false }
}
if (Test-Port $ApiPort) { throw "Port $ApiPort is already in use. Stop the other process or pass -ApiPort." }
if (Test-Port $UiPort) { throw "Port $UiPort is already in use. Stop the other process or pass -UiPort." }

try {
    $null = Invoke-RestMethod "http://127.0.0.1:11434/api/version" -TimeoutSec 3
    Write-Host "Ollama is running."
} catch {
    Write-Warning "Ollama is not reachable on 127.0.0.1:11434. The UI will start, but chat needs Ollama running."
}

$apiProc = Start-Process -FilePath $router -ArgumentList @("serve", "--port", "$ApiPort") `
    -WorkingDirectory $root -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $logs "backend.log") -RedirectStandardError (Join-Path $logs "backend.err.log")

$env:AIAD_API_URL = "http://127.0.0.1:$ApiPort"
$uiProc = Start-Process -FilePath "npx.cmd" -ArgumentList @("next", "dev", "-H", "127.0.0.1", "-p", "$UiPort") `
    -WorkingDirectory $web -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $logs "ui.log") -RedirectStandardError (Join-Path $logs "ui.err.log")

@{ api = $apiProc.Id; ui = $uiProc.Id; apiPort = $ApiPort; uiPort = $UiPort } | ConvertTo-Json |
    Set-Content (Join-Path $logs "pids.json") -Encoding ascii

Write-Host "Waiting for the backend and UI..."
$ready = $false
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Seconds 1
    if ((Test-Port $ApiPort) -and (Test-Port $UiPort)) { $ready = $true; break }
}
if (-not $ready) {
    Write-Warning "Not ready after 60s. See logs in $logs"
    exit 1
}
Start-Sleep -Seconds 2
Write-Host ""
Write-Host "AIAD is running:  http://127.0.0.1:$UiPort"
Write-Host "Logs: $logs     Stop with: powershell -File scripts\stop-aiad.ps1"
if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$UiPort" }
