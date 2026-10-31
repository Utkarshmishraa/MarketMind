# T-978: the nightly snapshot task runs AFTER the backtest jobs, so it backs up the fresh results. T-2063 (owner 26 Oct
# 2026): those jobs run in the after-close chain the same evening (no fixed night time any more), so 04:30 is after them.
# Registers nothing (-WhatIf in a child process).
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-NightlySnapshotSchedule.ps1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$installer = Join-Path $root 'deploy\docker\Install-NightlySnapshot.ps1'
$failures = @()
function Check([bool]$ok, [string]$what) { if (-not $ok) { $script:failures += $what } }

# 1. the -At default, read from the script's own parameter block (not from a comment)
$ast = [System.Management.Automation.Language.Parser]::ParseFile($installer, [ref]$null, [ref]$null)
$param = $ast.ParamBlock.Parameters | Where-Object { $_.Name.VariablePath.UserPath -eq 'At' }
$default = if ($param) { $param.DefaultValue.Extent.Text.Trim("'`"") } else { $null }
Check ($default -eq '04:30') "Install-NightlySnapshot.ps1 -At default is '$default', expected '04:30'"

# 2. the backtest jobs of core/config/batches.yaml run in the after-close chain (hold: night), none at a fixed night time
$batches = Get-Content -LiteralPath (Join-Path $root 'core\config\batches.yaml') -Raw
$heavy = @([regex]::Matches($batches, 'schedule:\s*\{after_close_minutes:\s*\d+,\s*hold:\s*night\}'))
Check ($heavy.Count -ge 3) "expected the backtest jobs in the after-close chain (hold: night), found $($heavy.Count)"
Check (-not ($batches -match 'schedule:\s*\{at_ist'))'a batch job has a fixed night time again (at_ist): the snapshot may run before it' 
Check ([TimeSpan]$default -lt [TimeSpan]'08:45') "snapshot $default is not before the 08:45 market-day hold"

# 3. -WhatIf shows the daily trigger at 04:30 and registers nothing
$out = & powershell -NoProfile -ExecutionPolicy Bypass -File $installer -WhatIf 2>&1 | ForEach-Object { "$_" }
Check ((@($out) -join "`n") -match 'daily at 04:30') "-WhatIf output does not show 'daily at 04:30': $(@($out) -join ' | ')"
Check (-not ((@($out) -join "`n") -match 'Registered ')) '-WhatIf registered the task'

if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: the nightly snapshot defaults to 04:30, after the night backtest jobs and before the market-day hold' -ForegroundColor Green
