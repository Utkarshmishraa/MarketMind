# T-3477 (owner 13 Nov 2026: "i want entire day log to stay so i can check them as and when i am free"): a container's
# docker log goes with the container. Run-Docker.ps1 calls Write-MmLogCopy right before a production up / down /
# feed-up / feed-down recreates or removes containers, so their last lines reach the whole-day copy
# (deploy/docker/watchdog.py --copy-logs -> deploy/docker/log_copy.py) before they are gone; the host watchdog copies
# the rest every run. A copy that fails never stops the deploy or the rest.
# T-3537 (review 14 Nov 2026): a failed copy (exit not 0, no line, Python missing) is tried once more; when the second
# try fails too, the line is printed loudly (red, WARNING) instead of one quiet cyan line, and the step goes on.
# Stub test: deploy/docker/tests/Test-LogCopy.ps1

function Invoke-MmLogCopy {
    # one or two tries; returns @{ Ok; Line; Attempts }
    param([Parameter(Mandatory = $true)][string]$RepoRoot, [string]$Python = '', [ValidateRange(1, 3)][int]$Tries = 2)
    return Invoke-MmWatchdogCli -RepoRoot $RepoRoot -Flag '--copy-logs' -Fallback 'Whole-day logs: not copied before this step' -Python $Python -Tries $Tries
}

function Invoke-MmWatchdogCli {
    # one watchdog.py step the deploy runs (--copy-logs, T-3522 --jobs-cpus), one or more tries; returns
    # @{ Ok; Line; Attempts } (Line: its last output line, or -Fallback with the exit code or the error). Never throws.
    param([Parameter(Mandatory = $true)][string]$RepoRoot, [Parameter(Mandatory = $true)][string]$Flag,
          [Parameter(Mandatory = $true)][string]$Fallback, [string]$Python = '', [ValidateRange(1, 3)][int]$Tries = 1)
    if (-not $Python) {
        $Python = Join-Path $RepoRoot '.venv-win\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $Python)) { $Python = 'python' }
    }
    $script = Join-Path $RepoRoot 'deploy\docker\watchdog.py'
    # Windows PowerShell 5.1 turns a native program's stderr into errors, which 'Stop' (the caller's) would throw
    $ErrorActionPreference = 'Continue'
    $line = ''
    for ($n = 1; $n -le $Tries; $n++) {
        try {
            $out = @(& $Python $script $Flag 2>$null)
            $code = $LASTEXITCODE
            $last = if ($out.Count -gt 0) { [string]$out[$out.Count - 1] } else { '' }
            if ($code -eq 0 -and $last) { return [pscustomobject]@{ Ok = $true; Line = $last; Attempts = $n } }
            $line = if ($last) { "$last (exit $code)" } else { "$Fallback (exit $code)" }
        } catch {
            $line = "$Fallback ($($_.Exception.Message))"
        }
    }
    return [pscustomobject]@{ Ok = $false; Line = $line; Attempts = $Tries }
}

function Write-MmLogCopy {
    # the one call site form: copy (with its retry), then one cyan line, or a loud red one after two failed tries
    param([Parameter(Mandatory = $true)][string]$RepoRoot, [string]$Python = '')
    $copy = Invoke-MmLogCopy -RepoRoot $RepoRoot -Python $Python
    # prints only (Write-Host): nothing reaches the caller's pipeline (docs/COMMANDS.md known problem 4)
    if ($copy.Ok) { Write-Host $copy.Line -ForegroundColor Cyan; return }
    Write-Host "WARNING: $($copy.Line); tried $($copy.Attempts) times. The step goes on: lines of the containers it removes that were not copied are lost; the watchdog copies the rest on its next run." -ForegroundColor Red
}

# T-3522 (14 Nov 00:2x: the rebuild started right after an off-market deploy ran 7 workers on the 8 CPUs compose gives a
# recreated jobs container; the watchdog raised the limit later, but a started pool never resizes): after an up that
# recreated jobs, Run-Docker.ps1 sets the market-time target (watchdog.py --jobs-cpus: jobs_cpu_target, the one hold
# rule) BEFORE it starts the backtest rebuild. A failure is one loud line; the watchdog's next run tries again.
function Write-MmJobsCpuTarget {
    param([Parameter(Mandatory = $true)][string]$RepoRoot, [string]$Python = '')
    $set = Invoke-MmWatchdogCli -RepoRoot $RepoRoot -Flag '--jobs-cpus' -Fallback 'Jobs CPU: not set after the deploy' -Python $Python
    if ($set.Ok) { Write-Host $set.Line -ForegroundColor Cyan; return }
    Write-Host "WARNING: $($set.Line). A rebuild started now sizes its workers on the CPU limit compose gave; the watchdog sets the target on its next run." -ForegroundColor Red
}
