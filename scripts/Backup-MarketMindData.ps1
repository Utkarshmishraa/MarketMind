#Requires -Version 5.1
<#
.SYNOPSIS
  Copy MarketMind's data (D:\MarketMind\local-data) to an external disk as a verified, dated backup (T-769).

.DESCRIPTION
  Each run creates <Destination>\MarketMind-Backups\<PC>-<yyyyMMdd-HHmmss>\ and never deletes or overwrites an
  earlier backup. Files are copied with robocopy, then every copied file is checked against a SHA-256 manifest of the
  source; the folder gets a COMPLETE marker only when all files match (FAILED otherwise, kept for inspection).

  SQLite databases must not be copied while they are being written, so running MarketMind containers are stopped
  for the copy and started again afterwards. That is refused in the change freeze (deploy\ops.conf FREEZE_START-FREEZE_END IST on a trading day, T-1521).

  The Kite API key/secret and session files are left out unless -IncludeSecrets is given: after a restore, enter
  them again in Settings. The disposable client build cache is never copied.

.EXAMPLE
  .\scripts\Backup-MarketMindData.ps1 -Destination E:\
.EXAMPLE
  .\scripts\Backup-MarketMindData.ps1 -Verify E:\MarketMind-Backups\UTKARSH-1-20261015-213000
#>
[CmdletBinding(DefaultParameterSetName = 'Backup')]
param(
    [Parameter(ParameterSetName = 'Backup')][string]$Destination = '',
    [Parameter(ParameterSetName = 'Backup')][string]$Source = '',
    [Parameter(ParameterSetName = 'Backup')][switch]$IncludeSecrets,
    # For a second internal disk folder or tests; a backup on the source drive does not survive that drive failing.
    [Parameter(ParameterSetName = 'Backup')][switch]$AllowSameDrive,
    [Parameter(ParameterSetName = 'Backup')][string]$ProjectName = '',   # T-1575: default = production's name (deploy/docker/environments.json)
    [Parameter(ParameterSetName = 'Backup')][switch]$Yes,
    [Parameter(ParameterSetName = 'Verify', Mandatory = $true)][string]$Verify
)
$ErrorActionPreference = 'Stop'
$SecretPatterns = @('.env', '.env.*', '*.env', 'session.env', '*.key', '*.pem')
$SkippedDirs = @('client-cache')

function Write-Step($text) { Write-Host "  $text" -ForegroundColor Cyan }
function Fail($text) { Write-Host "  $text" -ForegroundColor Red; exit 1 }

function Test-IsSecret([string]$name) {
    foreach ($pattern in $SecretPatterns) { if ($name -like $pattern) { return $true } }
    return $false
}

function Get-SourceFiles([string]$root, [bool]$withSecrets) {
    $rootFull = (Resolve-Path -LiteralPath $root).Path.TrimEnd('\')
    Get-ChildItem -LiteralPath $rootFull -Recurse -File -Force | Where-Object {
        $relative = $_.FullName.Substring($rootFull.Length + 1)
        $top = $relative.Split('\')[0]
        $inSkipped = $false
        foreach ($dir in $SkippedDirs) { if ($relative -like "*\$dir\*" -or $top -eq $dir) { $inSkipped = $true } }
        -not $inSkipped -and ($withSecrets -or -not (Test-IsSecret $_.Name))
    }
}

function Get-Manifest([string]$root, $files) {
    $rootFull = (Resolve-Path -LiteralPath $root).Path.TrimEnd('\')
    foreach ($file in $files) {
        [pscustomobject]@{
            path   = $file.FullName.Substring($rootFull.Length + 1)
            size   = $file.Length
            sha256 = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
        }
    }
}

function Test-Backup([string]$backupDir) {
    $manifestPath = Join-Path $backupDir 'MANIFEST.json'
    if (-not (Test-Path -LiteralPath $manifestPath)) { return @("no MANIFEST.json in $backupDir") }
    $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    $dataDir = Join-Path $backupDir 'local-data'
    $problems = @()
    foreach ($entry in @($manifest.files)) {
        $copy = Join-Path $dataDir $entry.path
        if (-not (Test-Path -LiteralPath $copy)) { $problems += "missing: $($entry.path)"; continue }
        $hash = (Get-FileHash -LiteralPath $copy -Algorithm SHA256).Hash
        if ($hash -ne $entry.sha256) { $problems += "changed: $($entry.path)" }
    }
    return $problems
}

# T-1521: the one change-freeze hold (deploy\ops.conf window, holiday-aware), not a weekday-only copy of the window
. (Join-Path $PSScriptRoot '..\deploy\docker\MarketHoursHold.ps1')

function Get-RunningContainers([string]$project) {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { return @() }
    $ids = & docker ps --quiet --filter "label=com.docker.compose.project=$project" 2>$null
    if ($LASTEXITCODE -ne 0) { return @() }
    return @($ids | Where-Object { $_ })
}

# ---------------------------------------------------------------------------------------------------- verify only
if ($PSCmdlet.ParameterSetName -eq 'Verify') {
    Write-Host "`n  Verifying $Verify`n" -ForegroundColor White
    $problems = @(Test-Backup $Verify)
    if ($problems.Count) { $problems | Select-Object -First 20 | ForEach-Object { Write-Host "  $_" -ForegroundColor Red }; Fail "$($problems.Count) problem(s): this backup is not intact." }
    Write-Host '  [OK] Every file matches its manifest.' -ForegroundColor Green
    exit 0
}

# ---------------------------------------------------------------------------------------------------- backup
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $Source) { $Source = Join-Path $repoRoot 'local-data' }
if (-not (Test-Path -LiteralPath $Source)) { Fail "Nothing to back up: $Source does not exist." }
$Source = (Resolve-Path -LiteralPath $Source).Path.TrimEnd('\')
if (-not $Destination) {
    Write-Host "`n  Drives on this PC:" -ForegroundColor White
    Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Free } | ForEach-Object {
        Write-Host ("    {0}:  {1,8:N1} GB free" -f $_.Name, ($_.Free / 1GB))
    }
    $Destination = Read-Host '  Backup drive or folder (for example E:\)'
}
if (-not $Destination) { Fail 'No destination given.' }
if (-not (Test-Path -LiteralPath $Destination)) { Fail "Destination $Destination is not reachable (is the disk attached?)." }
$Destination = (Resolve-Path -LiteralPath $Destination).Path
$destFull = $Destination.TrimEnd('\') + '\'
if ($destFull.StartsWith($Source + '\', [StringComparison]::OrdinalIgnoreCase)) { Fail 'The destination is inside the data folder itself.' }
if (-not $AllowSameDrive -and [IO.Path]::GetPathRoot($Destination) -eq [IO.Path]::GetPathRoot($Source)) {
    Fail "The destination is on the same drive as the data ($([IO.Path]::GetPathRoot($Source))). Choose the external disk."
}

$files = @(Get-SourceFiles $Source $IncludeSecrets.IsPresent)
$total = ($files | Measure-Object Length -Sum).Sum
if ($null -eq $total) { $total = 0 }
$drive = Get-PSDrive -Name ([IO.Path]::GetPathRoot($Destination).Substring(0, 1))
$needed = [long]($total * 1.1) + 1GB
if ($drive.Free -lt $needed) {
    Fail ("Not enough space on {0}: {1:N1} GB free, {2:N1} GB needed." -f $drive.Name, ($drive.Free / 1GB), ($needed / 1GB))
}

if (-not $ProjectName) { . (Join-Path $PSScriptRoot '..\deploy\docker\Environments.ps1'); $ProjectName = (Get-MmEnvironment prod).name }
$running = @(Get-RunningContainers $ProjectName)
if ($running.Count) {
    $freeze = Get-ChangeFreezeHold
    if ($freeze.Held) { Fail "MarketMind is running during market hours ($($freeze.Start)-$($freeze.End) IST on trading day $($freeze.Day)). Back up after the close." }
    Write-Host "  MarketMind is running ($($running.Count) containers). It will be stopped for the copy and started again." -ForegroundColor Yellow
    if (-not $Yes -and (Read-Host '  Continue? (y/N)') -notmatch '^[yY]') { Fail 'Cancelled.' }
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupDir = Join-Path (Join-Path $Destination 'MarketMind-Backups') "$env:COMPUTERNAME-$stamp"
$dataDir = Join-Path $backupDir 'local-data'
New-Item -ItemType Directory -Path $dataDir -Force | Out-Null
Write-Host "`n  MarketMind backup -> $backupDir`n" -ForegroundColor White

$stopped = @()
try {
    if ($running.Count) {
        Write-Step 'Stopping MarketMind containers for a consistent copy'
        & docker stop --time 30 @running | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'docker stop failed' }
        $stopped = $running
        $files = @(Get-SourceFiles $Source $IncludeSecrets.IsPresent)   # list again now nothing is writing
        $total = ($files | Measure-Object Length -Sum).Sum
        if ($null -eq $total) { $total = 0 }
    }
    Write-Step ("Hashing {0} files ({1:N2} GB)" -f $files.Count, ($total / 1GB))
    $manifest = @(Get-Manifest $Source $files)

    Write-Step 'Copying'
    $robocopyArgs = @($Source, $dataDir, '/E', '/COPY:DAT', '/DCOPY:DAT', '/R:2', '/W:2', '/NP', '/NFL', '/NDL', '/NJH', '/XD') + $SkippedDirs
    if (-not $IncludeSecrets) { $robocopyArgs += @('/XF') + $SecretPatterns }
    & robocopy @robocopyArgs | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy failed with exit code $LASTEXITCODE" }

    [pscustomobject]@{
        created          = (Get-Date).ToString('o')
        computer         = $env:COMPUTERNAME
        source           = $Source
        includes_secrets = $IncludeSecrets.IsPresent
        excluded_dirs    = $SkippedDirs
        file_count       = $manifest.Count
        total_bytes      = $total
        files            = $manifest
    } | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $backupDir 'MANIFEST.json') -Encoding UTF8
} finally {
    if ($stopped.Count) {
        Write-Step 'Starting MarketMind containers again'
        & docker start @stopped | Out-Null
    }
}

Write-Step 'Verifying every copied file'
$problems = @(Test-Backup $backupDir)
if ($problems.Count) {
    Set-Content -LiteralPath (Join-Path $backupDir 'FAILED') -Value ($problems -join "`r`n")
    $problems | Select-Object -First 20 | ForEach-Object { Write-Host "  $_" -ForegroundColor Red }
    Fail "Backup NOT verified ($($problems.Count) problem(s)). The folder is kept for inspection; nothing was deleted."
}
Set-Content -LiteralPath (Join-Path $backupDir 'COMPLETE') -Value (Get-Date).ToString('o')
Write-Host ("`n  [OK] {0} files, {1:N2} GB, verified. {2}" -f $manifest.Count, ($total / 1GB), $backupDir) -ForegroundColor Green
if (-not $IncludeSecrets) { Write-Host '  Kite key/secret/session were not copied: after a restore, enter them again in Settings.' -ForegroundColor Gray }
$earlier = @(Get-ChildItem -LiteralPath (Join-Path $Destination 'MarketMind-Backups') -Directory | Sort-Object Name)
Write-Host "  Backups on this disk: $($earlier.Count) (delete old ones yourself when the disk fills)." -ForegroundColor Gray
exit 0
