<#
.SYNOPSIS
  T-1134 (owner 20 Oct 2026: "improve system performance so it becomes resilient and durable during market hours"):
  measure, during the live session, how fast the pages and data feeds the trader uses answer. Read-only GETs against
  the production web app (its URL from environments.json); no Kite call of its own, nothing written to the app. One JSON line per run in
  local-data\latency\<IST date>.jsonl: {at, endpoint, ms, status}. Runs only inside the trading-day window of MarketHoursHold.ps1
  (holiday-aware); -Force runs it any time (a test). Scheduled every 5 minutes by
  Install-SessionLatency.ps1. Targets read back afterwards: Desk monitor p95 < 1 s, market context p95 < 1.5 s,
  quotes without 503.
#>
param([switch]$Force, [string]$Base = '')   # T-1575: default = production's URL (deploy/docker/environments.json)
$ErrorActionPreference = 'Continue'
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
. (Join-Path $PSScriptRoot 'Environments.ps1')
if (-not $Base) { $Base = (Get-MmEnvironment prod).url }
$hold = Get-MarketHoursHold -CalendarFile (Join-Path $repo 'mia\config\market_calendar.json')
$ist = [DateTime]::UtcNow.AddMinutes(330)
# the one holiday-aware window (MarketHoursHold.ps1, trading days 08:45-15:45 IST): no session times copied here
if (-not $hold.Held -and -not $Force) { exit 0 }

$endpoints = [ordered]@{
    'desk monitor'   = '/mia-backend/orchestrator/api/orchestrator/monitor'
    'market context' = '/mia-backend/orchestrator/api/orchestrator/market-context'
    'insight indices' = '/api/market-insight/market/indices'
    'insight OI'     = '/api/market-insight/oi/analytics/NIFTY'
    'session mode'   = '/mia-backend/orchestrator/api/orchestrator/session/mode'
    'dashboard page' = '/dashboard'
}
$dir = Join-Path $repo 'local-data\latency'
New-Item -ItemType Directory -Path $dir -Force | Out-Null
$file = Join-Path $dir ($ist.ToString('yyyy-MM-dd') + '.jsonl')
foreach ($name in $endpoints.Keys) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $status = 0
    try {
        $r = Invoke-WebRequest -Uri ($Base + $endpoints[$name]) -UseBasicParsing -TimeoutSec 30 -Method Get
        $status = [int]$r.StatusCode
    } catch {
        $status = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { -1 }
    }
    $sw.Stop()
    $line = [ordered]@{ at = $ist.ToString('yyyy-MM-ddTHH:mm:ss+05:30'); endpoint = $name; ms = [int]$sw.ElapsedMilliseconds; status = $status }
    Add-Content -LiteralPath $file -Value ($line | ConvertTo-Json -Compress) -Encoding utf8
}
