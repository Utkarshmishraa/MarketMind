# T-3477 (owner 13 Nov 2026: "i want entire day log to stay so i can check them as and when i am free"): a container's
# docker log goes with the container. Run-Docker.ps1 calls Invoke-MmLogCopy right before a production up / down /
# feed-up / feed-down recreates or removes containers, so their last lines reach the whole-day copy
# (deploy/docker/watchdog.py --copy-logs -> deploy/docker/log_copy.py) before they are gone; the host watchdog copies
# the rest every run. Advice only: a copy that fails never stops the deploy or the rest (one line says so).
# Stub test: deploy/docker/tests/Test-LogCopy.ps1

function Invoke-MmLogCopy {
    param([Parameter(Mandatory = $true)][string]$RepoRoot, [string]$Python = '')
    if (-not $Python) {
        $Python = Join-Path $RepoRoot '.venv-win\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $Python)) { $Python = 'python' }
    }
    $script = Join-Path $RepoRoot 'deploy\docker\watchdog.py'
    # Windows PowerShell 5.1 turns a native program's stderr into errors, which 'Stop' (the caller's) would throw
    $ErrorActionPreference = 'Continue'
    try {
        $out = @(& $Python $script --copy-logs 2>$null)
        $code = $LASTEXITCODE
        $line = if ($out.Count -gt 0) { [string]$out[$out.Count - 1] } else { '' }
        if ($code -ne 0 -or -not $line) { return "Whole-day logs: not copied before this step (exit $code); the watchdog copies the rest on its next run" }
        return $line
    } catch {
        return "Whole-day logs: not copied before this step ($($_.Exception.Message)); the watchdog copies the rest on its next run"
    }
}
