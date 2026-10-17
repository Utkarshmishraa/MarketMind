# T-978: the nightly snapshot task runs AFTER the night backtest jobs (owner 17 Oct 2026: heavy jobs 01:30-04:30 IST),
# so it backs up the fresh results. Registers nothing (-WhatIf in a child process).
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

# 2. after every night job of mia/config/batches.yaml ({at_ist: "HH:MM", for: previous_session})
$batches = Get-Content -LiteralPath (Join-Path $root 'mia\config\batches.yaml') -Raw
$night = @([regex]::Matches($batches, 'at_ist:\s*"(\d\d:\d\d)",\s*for:\s*previous_session') | ForEach-Object { $_.Groups[1].Value })
Check ($night.Count -ge 3) "expected the three night backtest jobs in batches.yaml, found $($night.Count)"
foreach ($t in $night) { Check ([TimeSpan]$default -gt [TimeSpan]$t) "snapshot $default is not after the night job at $t" }
Check ([TimeSpan]$default -lt [TimeSpan]'08:45') "snapshot $default is not before the 08:45 market-day hold"

# 3. -WhatIf shows the daily trigger at 04:30 and registers nothing
$out = & powershell -NoProfile -ExecutionPolicy Bypass -File $installer -WhatIf 2>&1 | ForEach-Object { "$_" }
Check ((@($out) -join "`n") -match 'daily at 04:30') "-WhatIf output does not show 'daily at 04:30': $(@($out) -join ' | ')"
Check (-not ((@($out) -join "`n") -match 'Registered ')) '-WhatIf registered the task'

if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: the nightly snapshot defaults to 04:30, after the night backtest jobs and before the market-day hold' -ForegroundColor Green
