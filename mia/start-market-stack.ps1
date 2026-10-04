[CmdletBinding()]
param(
    [switch]$OpenDashboard,
    [switch]$Development,
    [switch]$NotificationDelivery
)

$ErrorActionPreference = "Stop"

# One stack per machine: a Windows copy on the same ports shadows the WSL services (Windows listeners win
# localhost), serving an old build and writing to the same databases. Refuse while the WSL stack is active.
$wslDistro = 'Ubuntu-22.04'
$wslRunning = ((& wsl.exe --list --running --quiet 2>$null) -replace "`0", '' | ForEach-Object { $_.Trim() }) -contains $wslDistro
if ($wslRunning) {
    & wsl.exe -d $wslDistro -- systemctl is-active --quiet mia-client 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "The WSL production stack is running (http://localhost:3000). Not starting a second Windows copy." -ForegroundColor Yellow
        Write-Host "Status: wsl -d $wslDistro -- systemctl status 'mia-*'   (new installs: wsl -d $wslDistro -- mia status)"
        Write-Host "To use the Windows stack instead, stop WSL's first: wsl -d $wslDistro -u root -- systemctl stop mia.target"
        exit 0
    }
}

Write-Host 'VS Code: Terminal > Run Task > MIA: Start stack / MIA: Live central service events' -ForegroundColor Cyan
$root = $PSScriptRoot
$clientPort = if ($env:ATHENA_CLIENT_PORT) { [int]$env:ATHENA_CLIENT_PORT } else { 3000 }
$apiPort = if ($env:ATHENA_API_PORT) { [int]$env:ATHENA_API_PORT } else { 8000 }
$insightPort = if ($env:INSIGHT_PORT) { [int]$env:INSIGHT_PORT } else { 4173 }
$orchestratorPort = if ($env:ORCHESTRATOR_PORT) { [int]$env:ORCHESTRATOR_PORT } else { 8001 }
$savedOrchestratorPort = $env:ORCHESTRATOR_PORT
$savedNotificationDelivery = $env:TELEGRAM_DELIVERY_ENABLED
$runtimeRoot = Join-Path $env:LOCALAPPDATA "MarketInteliAssist"
$logRoot = Join-Path $runtimeRoot "logs"
$pidFile = Join-Path $runtimeRoot "started-services.json"
New-Item -ItemType Directory -Force -Path $logRoot | Out-Null

$tracked = @{}
if (Test-Path $pidFile) {
    try {
        $saved = Get-Content $pidFile -Raw | ConvertFrom-Json
        foreach ($property in $saved.PSObject.Properties) {
            $tracked[$property.Name] = $property.Value
        }
    }
    catch {
        throw "Could not read the service PID file at $pidFile. Stop and inspect it before starting another stack."
    }
}

function Save-TrackedServices {
    $json = ConvertTo-Json -InputObject $tracked -Depth 5
    [System.IO.File]::WriteAllText($pidFile, $json)
}

function Test-HttpEndpoint([string]$Url) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 4
        return $response.StatusCode -ge 200 -and $response.StatusCode -lt 300
    }
    catch {
        return $false
    }
}

function Test-AthenaClientAssets([int]$Port) {
    $baseUrl = "http://127.0.0.1:$Port"
    try {
        $page = Invoke-WebRequest -UseBasicParsing -Uri "$baseUrl/orchestrator" -TimeoutSec 5
    }
    catch {
        return $false
    }
    if ($page.StatusCode -ne 200 -or $page.Content -notmatch "Market Orchestrator") {
        return $false
    }

    $assets = [regex]::Matches(
        $page.Content,
        '(?:href|src)="(/_next/static/[^"]+)"'
    ) | ForEach-Object { $_.Groups[1].Value.Replace("&amp;", "&") } |
        Sort-Object -Unique
    if (-not $assets -or -not ($assets | Where-Object { $_ -match '\.css(?:\?|$)' })) {
        return $false
    }
    foreach ($asset in $assets) {
        if (-not (Test-HttpEndpoint "$baseUrl$asset")) { return $false }
    }
    return $true
}

function Get-PortOwner([int]$Port) {
    $listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($listener) { return [int]$listener.OwningProcess }
    return $null
}

function Wait-ForService(
    [string]$Name,
    [int]$ProcessId,
    [string]$Url,
    [int]$TimeoutSeconds,
    [int]$Port,
    [switch]$ValidateClientAssets
) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $healthy = Test-HttpEndpoint $Url
        if ($ValidateClientAssets) { $healthy = $healthy -and (Test-AthenaClientAssets $Port) }
        if ($healthy) { return }
        if ($ProcessId -gt 0 -and -not (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) {
            throw "$Name exited during startup. Check its log files under $logRoot."
        }
        Start-Sleep -Seconds 2
    }
    throw "$Name did not become ready at $Url within $TimeoutSeconds seconds. Check logs under $logRoot."
}

function Start-OrReuseService(
    [string]$Name,
    [int]$Port,
    [string]$Url,
    [string]$Executable,
    [string]$Arguments,
    [string]$WorkingDirectory,
    [int]$TimeoutSeconds = 90,
    [string]$OwnedCommandMarker = "",
    [switch]$ValidateClientAssets
) {
    $owner = Get-PortOwner $Port
    if ($owner) {
        $healthy = Test-HttpEndpoint $Url
        if ($ValidateClientAssets) { $healthy = $healthy -and (Test-AthenaClientAssets $Port) }
        if (-not $healthy) {
            $ownerProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$owner"
            $commandLine = [string]$ownerProcess.CommandLine
            $commandMatchesExecutable = $ownerProcess.ExecutablePath -eq $Executable -or
                $commandLine.IndexOf(
                    "`"$Executable`"",
                    [System.StringComparison]::OrdinalIgnoreCase
                ) -ge 0
            $isOwnedProcess = $OwnedCommandMarker -and
                $commandMatchesExecutable -and
                $commandLine.IndexOf(
                    $OwnedCommandMarker,
                    [System.StringComparison]::OrdinalIgnoreCase
                ) -ge 0
            if (-not $isOwnedProcess) {
                throw "Port $Port is already occupied by PID $owner, but $Url is not healthy. No unrelated process was stopped."
            }
            Write-Host "$Name on port $Port is an outdated instance of this workspace; restarting only its verified PID $owner." -ForegroundColor Yellow
            Stop-Process -Id $owner
            $releaseDeadline = (Get-Date).AddSeconds(15)
            while ((Get-Date) -lt $releaseDeadline -and (Get-PortOwner $Port)) {
                Start-Sleep -Milliseconds 500
            }
            if (Get-PortOwner $Port) {
                throw "Could not release port $Port after stopping the verified $Name process."
            }
        }
        else {
            $retainedOwner = $false
            if ($tracked.ContainsKey($Name)) {
                $record = $tracked[$Name]
                $recordedProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$([int]$record.pid)" -ErrorAction SilentlyContinue
                $listenerProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$owner" -ErrorAction SilentlyContinue
                # A Windows venv child owns the socket while the recorded parent
                # remains the process that the launcher created and can stop.
                $retainedOwner = $recordedProcess -and $listenerProcess -and
                    $recordedProcess.ExecutablePath -eq $record.executable -and
                    $recordedProcess.CommandLine -and
                    $recordedProcess.CommandLine.IndexOf([string]$record.marker, [System.StringComparison]::OrdinalIgnoreCase) -ge 0 -and
                    ($owner -eq [int]$record.pid -or (
                        $listenerProcess.ParentProcessId -eq [int]$record.pid -and
                        $listenerProcess.CommandLine -eq $recordedProcess.CommandLine))
            }
            if ($retainedOwner) {
                Write-Host "$Name is already running (PID $owner)." -ForegroundColor DarkGreen
            }
            else {
                Write-Host "$Name is already healthy on port $Port; reusing PID $owner." -ForegroundColor DarkGreen
                if ($tracked.ContainsKey($Name)) { $tracked.Remove($Name) }
            }
            Save-TrackedServices
            return
        }
    }

    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $stdout = Join-Path $logRoot "$Name-$stamp.out.log"
    $stderr = Join-Path $logRoot "$Name-$stamp.err.log"
    $process = Start-Process `
        -FilePath $Executable `
        -ArgumentList $Arguments `
        -WorkingDirectory $WorkingDirectory `
        -WindowStyle Hidden `
        -PassThru `
        -RedirectStandardOutput $stdout `
        -RedirectStandardError $stderr

    $tracked[$Name] = @{
        pid = $process.Id
        executable = $Executable
        marker = $Arguments
    }
    Save-TrackedServices
    Wait-ForService `
        -Name $Name `
        -ProcessId $process.Id `
        -Url $Url `
        -TimeoutSeconds $TimeoutSeconds `
        -Port $Port `
        -ValidateClientAssets:$ValidateClientAssets
    Write-Host "$Name started and is healthy at $Url." -ForegroundColor Green
}

$node = Get-Command node -ErrorAction SilentlyContinue
$python = Get-Command python -ErrorAction SilentlyContinue
$clientDir = Join-Path $root "athena\app\client"
$aiDir = Join-Path $root "athena\app\ai"
$aiPython = Join-Path $aiDir ".venv\Scripts\python.exe"
$insightDir = Join-Path $root "Project insight"
$orchestratorDir = Join-Path $root "orchestrator"

if (-not $node) { throw "Node.js is required. Install Node.js LTS, then rerun this script." }
if (-not $python) { throw "Python is required. Install Python 3.11+, then rerun this script." }
if (-not (Test-Path $aiPython)) {
    throw "Athena's Python environment was not found at $aiPython. See the README setup commands; this launcher will not install dependencies or stop existing services."
}
if (-not (Test-Path (Join-Path $clientDir "node_modules\next\dist\bin\next"))) {
    throw "Athena client dependencies are missing. Run npm install from athena\app\client, then rerun this script."
}

$nextCli = Join-Path $clientDir "node_modules\next\dist\bin\next"
$insightServer = Join-Path $insightDir "server.cjs"
$savedDistDir = $env:NEXT_DIST_DIR
$savedWatchPolling = $env:WATCHPACK_POLLING
$savedNextPolling = $env:NEXT_WEBPACK_USEPOLLING
$savedInsightProcessPort = $env:PORT
$frontendMode = if (-not $Development -and (Test-Path (Join-Path $clientDir '.next\BUILD_ID'))) { 'start' } else { 'dev' }
$env:NEXT_DIST_DIR = if ($frontendMode -eq 'start') { '.next' } else { '.next-dev' }
if ($frontendMode -eq 'dev' -and -not $Development) {
    Write-Warning 'No production build found. Using development mode; run npm run build in athena/app/client for fast navigation.'
}
$env:WATCHPACK_POLLING = "true"
$env:NEXT_WEBPACK_USEPOLLING = "true"

try {
    $env:PORT = "$insightPort"
    Start-OrReuseService `
        -Name "Insight" `
        -Port $insightPort `
        -Url "http://127.0.0.1:$insightPort/" `
        -Executable $node.Source `
        -Arguments "`"$insightServer`"" `
        -WorkingDirectory $insightDir

    if ($null -eq $savedInsightProcessPort) { Remove-Item Env:PORT -ErrorAction SilentlyContinue }
    else { $env:PORT = $savedInsightProcessPort }

    Start-OrReuseService `
        -Name "AthenaApi" `
        -Port $apiPort `
        -Url "http://127.0.0.1:$apiPort/health" `
        -Executable $aiPython `
        -Arguments "-m uvicorn main:app --host 127.0.0.1 --port $apiPort" `
        -WorkingDirectory $aiDir `
        -TimeoutSeconds 120 `
        -OwnedCommandMarker $aiPython

    $env:ORCHESTRATOR_PORT = "$orchestratorPort"
    Start-OrReuseService `
        -Name "Orchestrator" `
        -Port $orchestratorPort `
        -Url "http://127.0.0.1:$orchestratorPort/health" `
        -Executable $aiPython `
        -Arguments "-m orchestrator.main" `
        -WorkingDirectory $root

    Start-OrReuseService `
        -Name "TradeTracker" `
        -Port 8002 `
        -Url "http://127.0.0.1:8002/api/tracker/status" `
        -Executable $aiPython `
        -Arguments "-m uvicorn trade_tracker.api:create_app --factory --host 127.0.0.1 --port 8002" `
        -WorkingDirectory $root

    $env:TELEGRAM_DELIVERY_ENABLED = if ($NotificationDelivery) { 'true' } else { 'false' }
    Start-OrReuseService `
        -Name "NotificationService" `
        -Port 8003 `
        -Url "http://127.0.0.1:8003/api/telegram/status" `
        -Executable $aiPython `
        -Arguments "-m uvicorn telegram_bot.api:create_app --factory --host 127.0.0.1 --port 8003" `
        -WorkingDirectory $root

    Start-OrReuseService `
        -Name "AthenaClient" `
        -Port $clientPort `
        -Url "http://127.0.0.1:$clientPort/insight" `
        -Executable $node.Source `
        -Arguments "`"$nextCli`" $frontendMode --hostname 127.0.0.1 --port $clientPort" `
        -WorkingDirectory $clientDir `
        -TimeoutSeconds 180 `
        -OwnedCommandMarker $clientDir `
        -ValidateClientAssets
}
finally {
    if ($null -eq $savedDistDir) { Remove-Item Env:NEXT_DIST_DIR -ErrorAction SilentlyContinue }
    else { $env:NEXT_DIST_DIR = $savedDistDir }
    if ($null -eq $savedWatchPolling) { Remove-Item Env:WATCHPACK_POLLING -ErrorAction SilentlyContinue }
    else { $env:WATCHPACK_POLLING = $savedWatchPolling }
    if ($null -eq $savedNextPolling) { Remove-Item Env:NEXT_WEBPACK_USEPOLLING -ErrorAction SilentlyContinue }
    else { $env:NEXT_WEBPACK_USEPOLLING = $savedNextPolling }
    if ($null -eq $savedInsightProcessPort) { Remove-Item Env:PORT -ErrorAction SilentlyContinue }
    else { $env:PORT = $savedInsightProcessPort }
    if ($null -eq $savedOrchestratorPort) { Remove-Item Env:ORCHESTRATOR_PORT -ErrorAction SilentlyContinue }
    else { $env:ORCHESTRATOR_PORT = $savedOrchestratorPort }
    if ($null -eq $savedNotificationDelivery) { Remove-Item Env:TELEGRAM_DELIVERY_ENABLED -ErrorAction SilentlyContinue }
    else { $env:TELEGRAM_DELIVERY_ENABLED = $savedNotificationDelivery }
}

$ollamaUrl = "http://127.0.0.1:11434/api/tags"
if (Test-HttpEndpoint $ollamaUrl) {
    Write-Host "Ollama is already running at http://127.0.0.1:11434." -ForegroundColor DarkGreen
}
else {
    $ollama = Get-Command ollama -ErrorAction SilentlyContinue
    if ($ollama) {
        Start-OrReuseService `
            -Name "Ollama" `
            -Port 11434 `
            -Url $ollamaUrl `
            -Executable $ollama.Source `
            -Arguments "serve" `
            -WorkingDirectory $root `
            -TimeoutSeconds 60
    }
    else {
        Write-Warning "Ollama was not found; Athena AI services that need a local model may be unavailable."
    }
}

Write-Host ""
Write-Host "Market Intelligence stack is ready:" -ForegroundColor Cyan
Write-Host "  Athena (main dashboard): http://127.0.0.1:$clientPort/"
Write-Host "  Insight workspace:       http://127.0.0.1:$clientPort/insight"
Write-Host "  Orchestrator workspace:  http://127.0.0.1:$clientPort/orchestrator"
Write-Host "  Athena API docs:         http://127.0.0.1:$apiPort/docs"
Write-Host "  Standalone Insight:      http://127.0.0.1:$insightPort/"
Write-Host "  Standalone Orchestrator: http://127.0.0.1:$orchestratorPort/"
Write-Host "  Trade Tracker:           http://127.0.0.1:8002/docs"
Write-Host "  Notification Service:    http://127.0.0.1:8003/docs (delivery requires -NotificationDelivery and configured credentials)"
Write-Host "  Runtime logs:            $logRoot"
Write-Host "Run .\stop-market-stack.ps1 to stop only services launched by this script."

if ($OpenDashboard) {
    Start-Process "http://127.0.0.1:$clientPort/"
}
