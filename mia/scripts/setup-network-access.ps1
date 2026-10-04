# setup-network-access.ps1
# Run once as Administrator on Windows.
# Adds "mia.local" to the hosts file so you can open http://mia.local
# in any browser on this PC instead of typing port numbers.
#
# WSL2's localhostForwarding=true (set in .wslconfig) already forwards
# WSL2 port 80 (Caddy) to Windows localhost — no portproxy needed.
#
# To undo: remove the mia.local line from
#   C:\Windows\System32\drivers\etc\hosts

#Requires -RunAsAdministrator
$ErrorActionPreference = 'Stop'

$hostsFile = "C:\Windows\System32\drivers\etc\hosts"
$entry     = "127.0.0.1  mia.local"

$content = Get-Content $hostsFile -Raw
if ($content -match 'mia\.local') {
    Write-Host "mia.local already in hosts file — nothing to do." -ForegroundColor Green
} else {
    Add-Content -Path $hostsFile -Value "`n$entry"
    Write-Host "Added: $entry" -ForegroundColor Green
}

Write-Host @"

  Once WSL2 is running:
    http://mia.local        -> Athena (full app)
    http://localhost        -> same (port 80 via Caddy)

  Route map:
    /               Athena Client  (Next.js  :3000)
    /api/*          Athena API     (FastAPI  :8000)
    /orchestrator/* Orchestrator   (FastAPI  :8001)
    /tracker/*      Trade Tracker  (FastAPI  :8002)
    /health         Aggregated health check
    /insight/*      Project Insight (read-only :4173)
"@ -ForegroundColor Cyan
