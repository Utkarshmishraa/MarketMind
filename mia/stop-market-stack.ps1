[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$runtimeRoot = Join-Path $env:LOCALAPPDATA "MarketInteliAssist"
$pidFile = Join-Path $runtimeRoot "started-services.json"
if (-not (Test-Path $pidFile)) {
    Write-Host "No launcher PID file found; no services were stopped."
    return
}

try {
    $saved = Get-Content $pidFile -Raw | ConvertFrom-Json
}
catch {
    throw "Could not read $pidFile. No processes were stopped."
}

$expectedMarkers = @{
    Insight = "Project insight\server.cjs"
    AthenaApi = "uvicorn main:app"
    Orchestrator = "-m orchestrator.main"
    TradeTracker = "uvicorn trade_tracker.api:create_app"
    NotificationService = "uvicorn telegram_bot.api:create_app"
    AthenaClient = "athena\app\client"
    Ollama = "serve"
}
$remaining = @{}
foreach ($property in $saved.PSObject.Properties) {
    $name = $property.Name
    $record = $property.Value
    $processId = [int]$record.pid
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$processId" -ErrorAction SilentlyContinue
    if (-not $process) {
        Write-Host "$name (PID $processId) is already stopped."
        continue
    }

    $expectedMarker = $expectedMarkers[$name]
    $matchesExecutable = $process.ExecutablePath -eq $record.executable
    $matchesCommand = $expectedMarker -and
        $process.CommandLine.IndexOf(
            $expectedMarker,
            [System.StringComparison]::OrdinalIgnoreCase
        ) -ge 0 -and
        $process.CommandLine.IndexOf(
            [string]$record.marker,
            [System.StringComparison]::OrdinalIgnoreCase
        ) -ge 0
    if (-not $matchesExecutable -or -not $matchesCommand) {
        Write-Warning "$name PID $processId no longer matches the recorded command. It was left running."
        $remaining[$name] = $record
        continue
    }

    # Windows venv executables may spawn a Python child that owns the listener.
    $children = Get-CimInstance Win32_Process -Filter "ParentProcessId=$processId"
    foreach ($child in $children) {
        if ($child.CommandLine -and $child.CommandLine.IndexOf($expectedMarker, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) {
            Stop-Process -Id $child.ProcessId -ErrorAction SilentlyContinue
        }
    }
    Stop-Process -Id $processId -ErrorAction SilentlyContinue
    Write-Host "Stopped $name (PID $processId)."
}

if ($remaining.Count -eq 0) {
    Remove-Item $pidFile
}
else {
    [System.IO.File]::WriteAllText(
        $pidFile,
        (ConvertTo-Json -InputObject $remaining -Depth 5)
    )
}
