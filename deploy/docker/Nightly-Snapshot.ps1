#Requires -Version 5.1
<#
.SYNOPSIS
  T-814 (owner approval 15 Oct 2026; T-810 RPO 24 h): the nightly consistent snapshot of the Docker data root.
  Runs Run-Docker.ps1 -Action snapshot -NoBuild (snapshot inside the Docker VM with the running image, then the
  restore drill) and appends one result line to local-data\snapshots\nightly.jsonl. Copy-only: it never deletes or
  prunes a snapshot (owner, 15 Oct: D: keeps everything and is cleaned up by hand; the watchdog's disk guard warns).
  Never touches Kite, orders or secrets (secrets are left out of the snapshot).
#>
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$snapRoot = Join-Path $root 'local-data\snapshots'
New-Item -ItemType Directory -Path $snapRoot -Force | Out-Null
$log = Join-Path $snapRoot 'nightly.jsonl'
$started = Get-Date
$before = @(Get-ChildItem -LiteralPath $snapRoot -Directory -ErrorAction SilentlyContinue | ForEach-Object Name)
$ok = $true
$detail = ''
try {
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -Command "& '$PSScriptRoot\Run-Docker.ps1' -Action snapshot -NoBuild" 2>&1 | ForEach-Object { "$_" }
    if ($LASTEXITCODE -ne 0) { $ok = $false }
    $detail = (@($out) | Select-Object -Last 3) -join ' | '
} catch {
    $ok = $false
    $detail = $_.Exception.Message
}
$new = @(Get-ChildItem -LiteralPath $snapRoot -Directory | Where-Object { $before -notcontains $_.Name -and $_.Name -notlike 'restore-drill-*' } | ForEach-Object Name)
$entry = [ordered]@{
    at = $started.ToUniversalTime().ToString('o'); seconds = [int]((Get-Date) - $started).TotalSeconds
    ok = $ok -and ($detail -match 'verified by a restore drill'); snapshot = ($new -join ','); detail = $detail
}
Add-Content -LiteralPath $log -Value ($entry | ConvertTo-Json -Compress) -Encoding utf8
if (-not $entry.ok) { exit 1 }
