#Requires -Version 5.1
<#
.SYNOPSIS
  T-1419 (owner 22 Oct 2026: "weekly Docker Scout scan"): scan every marketmind/*:prod image for known CVEs, read-only.

  For each local marketmind/<service>:<Tag> image it runs `docker scout cves local://<image>` (local:// = the local image
  store, never a registry lookup or a push) and writes, under local-data\image-scan\<yyyy-MM-dd>\:
    <service>.gitlab.json   the full findings (GitLab container-scanning JSON)
    <service>.txt           the critical and high findings, readable
    summary.json / summary.txt   counts per image
  and appends one JSON line per image (critical / high / medium / low counts) to local-data\image-scan\scans.jsonl.
  It changes no image, container or volume. Skips a trading day 08:45-15:45 IST (MarketHoursHold.ps1) and a running release
  gate unless -Force. If Docker Scout needs a Docker Hub login, it says so plainly, records status LOGIN_REQUIRED and exits 0
  (the owner signs in once with `docker login`); any other scan failure exits 1.
    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Scan-Images.ps1 [-Tag prod] [-Force]
  Weekly task (Sunday 10:00): deploy\docker\Install-ImageScan.ps1.
#>
param(
    [string]$Tag = 'prod',
    [string]$OutRoot = '',
    [switch]$Force
)
$ErrorActionPreference = 'Continue'
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
if (-not $OutRoot) { $OutRoot = Join-Path $repo 'local-data\image-scan' }
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
$hold = Get-MarketHoursHold -CalendarFile (Join-Path $repo 'core\config\market_calendar.json')
if ($hold.Held -and -not $Force) { Write-Output "SKIP: market hours ($($hold.Clock) IST); the next weekly run scans"; exit 0 }
$gateRunning = @(& wsl.exe -d Ubuntu-22.04 -u root -- pgrep -f 'release-gate.sh' 2>$null).Count -gt 0
if ($gateRunning -and -not $Force) { Write-Output 'SKIP: a release gate is running; the next weekly run scans'; exit 0 }

$istNow = ConvertTo-IstTime   # G9: the system's IST zone (MarketHoursHold.ps1), no hand offset
$day = $istNow.ToString('yyyy-MM-dd')
$stamp = $istNow.ToString('yyyy-MM-ddTHH:mm:ss') + '+05:30'
$dir = Join-Path $OutRoot $day
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$jsonl = Join-Path $OutRoot 'scans.jsonl'

function Scout([string[]]$scoutArgs) {
    # docker writes its progress to stderr; PowerShell 5.1 would turn it into error records, so collect it as text
    $out = @(& docker scout @scoutArgs 2>&1 | ForEach-Object { "$_" })
    return [pscustomobject]@{ Code = $LASTEXITCODE; Text = ($out -join "`n") }
}
function NeedsLogin([string]$text) { return $text -match '(?i)docker login|log ?in to|not logged in|unauthori[sz]ed|authentication required|sign in' }

$images = @(& docker images --format '{{.Repository}}:{{.Tag}}|{{.ID}}' 2>$null | Where-Object { $_ -like "marketmind/*:${Tag}|*" })
if (-not $images) { Write-Output "NO IMAGES: no marketmind/*:$Tag image on this machine; nothing scanned"; exit 0 }

# T-2345: Docker Scout's indexer unpacks every image into a trivy-* folder under %TEMP% and leaves it there (34 folders,
# 3 GB by 29 Oct). The scan gives docker its own temp folder (TMP/TEMP of this process, inherited by docker and its
# scout plugin) and deletes it at the end, also when a scan fails; trivy-* folders a run before this fix (or a killed
# run) left in the user's temp folder are deleted once they are a day old (a newer one may belong to a running scan).
$userTemp = [System.IO.Path]::GetTempPath()
$scanTemp = Join-Path $userTemp "mm-image-scan-$PID"
New-Item -ItemType Directory -Force -Path $scanTemp | Out-Null
$savedTmp = $env:TMP; $savedTemp = $env:TEMP
$env:TMP = $scanTemp; $env:TEMP = $scanTemp
function Clear-ScanTemp {
    $env:TMP = $savedTmp; $env:TEMP = $savedTemp
    Remove-Item -LiteralPath $scanTemp -Recurse -Force -ErrorAction SilentlyContinue
    $stale = @(Get-ChildItem -LiteralPath $userTemp -Directory -Filter 'trivy-*' -ErrorAction SilentlyContinue |
        Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-1) })
    foreach ($d in $stale) { Remove-Item -LiteralPath $d.FullName -Recurse -Force -ErrorAction SilentlyContinue }
    $left = @(Get-ChildItem -LiteralPath $userTemp -Directory -Filter 'trivy-*' -ErrorAction SilentlyContinue).Count
    Write-Output ("temp: scan folder removed; {0} old trivy-* folder(s) removed{1}" -f $stale.Count, $(if ($left) { ", $left newer one(s) kept" } else { '' }))
}

$rows = @(); $failed = 0; $loginNeeded = $false
try {
foreach ($line in $images) {
    $ref, $id = $line -split '\|', 2
    $svc = ($ref -split '[/:]')[1]
    $json = Join-Path $dir "$svc.gitlab.json"
    $row = [ordered]@{ at = $stamp; image = $ref; image_id = $id; status = 'OK'; critical = $null; high = $null; medium = $null; low = $null; report = $json }
    if ($loginNeeded) { $row.status = 'LOGIN_REQUIRED' }
    else {
        $r = Scout @('cves', "local://$ref", '--format', 'gitlab', '--output', $json)
        if ($r.Code -ne 0 -or -not (Test-Path -LiteralPath $json)) {
            if (NeedsLogin $r.Text) { $loginNeeded = $true; $row.status = 'LOGIN_REQUIRED' }
            else { $failed++; $row.status = 'SCAN_FAILED'; Set-Content -LiteralPath (Join-Path $dir "$svc.error.txt") -Value $r.Text -Encoding utf8 }
        } else {
            $findings = @((Get-Content -LiteralPath $json -Raw | ConvertFrom-Json).vulnerabilities)
            foreach ($sev in 'critical', 'high', 'medium', 'low') { $row[$sev] = @($findings | Where-Object { "$($_.severity)" -eq $sev }).Count }
            $txt = Scout @('cves', "local://$ref", '--only-severity', 'critical,high')
            Set-Content -LiteralPath (Join-Path $dir "$svc.txt") -Value $txt.Text -Encoding utf8
        }
    }
    $rows += [pscustomobject]$row
    Add-Content -LiteralPath $jsonl -Value ([pscustomobject]$row | ConvertTo-Json -Compress) -Encoding utf8
}
} finally { Clear-ScanTemp }

$summary = [ordered]@{ at = $stamp; tag = $Tag; login_required = $loginNeeded; failed = $failed; images = $rows }
Set-Content -LiteralPath (Join-Path $dir 'summary.json') -Value ($summary | ConvertTo-Json -Depth 4) -Encoding utf8
$lines = @("Docker Scout scan $stamp (marketmind/*:$Tag, local images only)")
$lines += $rows | ForEach-Object { '{0,-32} {1,-15} critical {2,3}  high {3,3}  medium {4,3}  low {5,3}' -f $_.image, $_.status, $_.critical, $_.high, $_.medium, $_.low }
if ($loginNeeded) { $lines += 'LOGIN REQUIRED: Docker Scout needs a Docker Hub sign-in on this PC (run `docker login` once); nothing was scanned after that point.' }
Set-Content -LiteralPath (Join-Path $dir 'summary.txt') -Value $lines -Encoding utf8
$lines | ForEach-Object { Write-Output $_ }
if ($loginNeeded) { exit 0 }
if ($failed) { Write-Output "SCAN FAILED for $failed image(s): see $dir\*.error.txt"; exit 1 }
exit 0
