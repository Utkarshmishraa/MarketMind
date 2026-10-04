<#
.SYNOPSIS
    Centralized log viewer for Market Inteli Assist services.

.DESCRIPTION
    Tails or searches the most recent log files for all running services.
    Logs live in %LOCALAPPDATA%\MarketInteliAssist\logs\

.EXAMPLE
    # Tail all services (last 50 lines each, then follow)
    .\scripts\mia-logs.ps1

    # Show only errors across all services
    .\scripts\mia-logs.ps1 -Level error

    # Tail a specific service
    .\scripts\mia-logs.ps1 -Service orchestrator

    # Show last N lines without following
    .\scripts\mia-logs.ps1 -Tail 100 -NoFollow

    # Search for a keyword
    .\scripts\mia-logs.ps1 -Search "database is locked"
#>
param(
    [ValidateSet('all','orchestrator','athenaapi','athenaclient','insight','tradetracker','notification')]
    [string]$Service = 'all',

    [ValidateSet('all','error','warn')]
    [string]$Level = 'all',

    [int]$Tail = 50,
    [switch]$NoFollow,
    [string]$Search = ''
)

$logRoot = "$env:LOCALAPPDATA\MarketInteliAssist\logs"

if (-not (Test-Path $logRoot)) {
    Write-Host "No log directory found at $logRoot — has the stack been started?" -ForegroundColor Yellow
    exit 1
}

$serviceMap = @{
    orchestrator   = 'Orchestrator'
    athenaapi      = 'AthenaApi'
    athenaclient   = 'AthenaClient'
    insight        = 'Insight'
    tradetracker   = 'TradeTracker'
    notification   = 'NotificationService'
}

function Get-LatestLog([string]$Prefix) {
    $files = Get-ChildItem "$logRoot\${Prefix}-*.out.log" -ErrorAction SilentlyContinue |
             Sort-Object LastWriteTime -Descending | Select-Object -First 1
    return $files
}

function Get-LatestErrLog([string]$Prefix) {
    $files = Get-ChildItem "$logRoot\${Prefix}-*.err.log" -ErrorAction SilentlyContinue |
             Sort-Object LastWriteTime -Descending | Select-Object -First 1
    return $files
}

function Show-LogFile([string]$Path, [string]$ServiceName, [string]$Stream) {
    if (-not (Test-Path $Path)) { return }

    $color = switch ($Stream) {
        'ERR' { 'Red' }
        default { 'Cyan' }
    }

    Write-Host "`n[$ServiceName / $Stream] $(Split-Path $Path -Leaf)" -ForegroundColor $color

    $lines = Get-Content $Path -Tail $Tail -ErrorAction SilentlyContinue
    foreach ($line in $lines) {
        if ($Search -and $line -notmatch [regex]::Escape($Search)) { continue }
        if ($Level -eq 'error' -and $line -notmatch '(ERROR|Exception|Traceback|OperationalError|CRITICAL)') { continue }
        if ($Level -eq 'warn'  -and $line -notmatch '(WARN|WARNING|ERROR|Exception)') { continue }

        $lineColor = if ($line -match '(ERROR|Exception|Traceback|OperationalError|CRITICAL)') { 'Red' }
                     elseif ($line -match '(WARNING|WARN)') { 'Yellow' }
                     else { 'White' }
        Write-Host "  $line" -ForegroundColor $lineColor
    }
}

$targets = if ($Service -eq 'all') { $serviceMap.Keys } else { @($Service) }

foreach ($svc in $targets) {
    $prefix = $serviceMap[$svc]
    $outLog = Get-LatestLog $prefix
    $errLog = Get-LatestErrLog $prefix

    if ($outLog) { Show-LogFile $outLog.FullName $prefix 'OUT' }
    if ($errLog -and $errLog.Length -gt 0) { Show-LogFile $errLog.FullName $prefix 'ERR' }
}

if (-not $NoFollow) {
    Write-Host "`n--- Following logs (Ctrl+C to stop) ---" -ForegroundColor DarkGray
    # Collect all latest log files for tailing
    $watchFiles = @()
    foreach ($svc in $targets) {
        $prefix = $serviceMap[$svc]
        $outLog = Get-LatestLog $prefix
        $errLog = Get-LatestErrLog $prefix
        if ($outLog) { $watchFiles += $outLog.FullName }
        if ($errLog) { $watchFiles += $errLog.FullName }
    }

    if ($watchFiles.Count -eq 0) {
        Write-Host "No log files to follow." -ForegroundColor Yellow
        exit 0
    }

    $positions = @{}
    foreach ($f in $watchFiles) {
        $positions[$f] = (Get-Item $f).Length
    }

    while ($true) {
        foreach ($f in $watchFiles) {
            if (-not (Test-Path $f)) { continue }
            $current = (Get-Item $f).Length
            if ($current -gt $positions[$f]) {
                $stream = Get-Content $f -Raw
                $newContent = $stream.Substring([int]$positions[$f])
                $positions[$f] = $current
                $svcLabel = [System.IO.Path]::GetFileNameWithoutExtension($f) -replace '-\d{8}-\d{6}',''
                foreach ($line in ($newContent -split "`n")) {
                    $line = $line.TrimEnd()
                    if (-not $line) { continue }
                    if ($Search -and $line -notmatch [regex]::Escape($Search)) { continue }
                    if ($Level -eq 'error' -and $line -notmatch '(ERROR|Exception|Traceback|OperationalError|CRITICAL)') { continue }
                    if ($Level -eq 'warn'  -and $line -notmatch '(WARN|WARNING|ERROR|Exception)') { continue }
                    $lineColor = if ($line -match '(ERROR|Exception|Traceback|OperationalError|CRITICAL)') { 'Red' }
                                 elseif ($line -match '(WARNING|WARN)') { 'Yellow' }
                                 else { 'Gray' }
                    Write-Host "[$svcLabel] $line" -ForegroundColor $lineColor
                }
            }
        }
        Start-Sleep -Milliseconds 500
    }
}
