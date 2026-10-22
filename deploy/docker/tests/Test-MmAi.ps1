#Requires -Version 5.1
# T-1172: `scripts/mm.ps1 ai on|off|status`. AI off is a normal state (exit 0), AI present but not healthy is exit 1,
# on/off go through Run-Docker.ps1 -Action ai-on|ai-off. docker and powershell.exe are stubbed (functions win over
# programs), so nothing is started, stopped or built and Docker Desktop is never needed.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-MmAi.ps1
$mm = Join-Path $PSScriptRoot '..\..\..\scripts\mm.ps1'
$global:AiRows = @{}
$global:Child = @()
$global:ChildExit = 0
function docker {
    $svc = ($args | Where-Object { "$_" -like 'label=com.docker.compose.service=*' }) -replace '^label=com\.docker\.compose\.service=', ''
    if ($args[0] -eq 'ps' -and $svc -and $global:AiRows.ContainsKey("$svc")) { return $global:AiRows["$svc"] }
}
function powershell.exe { $global:Child = @($args); Write-Output 'AI is on: stub'; $global:LASTEXITCODE = $global:ChildExit }

# T-1258: an on-demand host (an empty temp data root; the real local-data may say ai-mode always)
$env:MM_AI_DATA_ROOT = Join-Path ([IO.Path]::GetTempPath()) "mm-ai-test-$PID"
New-Item -ItemType Directory -Force -Path $env:MM_AI_DATA_ROOT | Out-Null
$bad = 0
function Check([string]$name, [bool]$ok) { if (-not $ok) { $script:bad++ }; Write-Output ("{0} {1}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $name) }

$global:AiRows = @{}
& $mm ai status *> $null; Check 'status with no AI containers = off, exit 0' ($LASTEXITCODE -eq 0)
& $mm ai *> $null; Check 'bare ai = status' ($LASTEXITCODE -eq 0)
$global:AiRows = @{ 'ai' = 'marketmind-prod-ai Up 5 minutes (healthy)' }   # T-1225: ai-web is retired
& $mm ai status *> $null; Check 'status healthy = exit 0' ($LASTEXITCODE -eq 0)
$global:AiRows = @{ 'ai' = 'marketmind-prod-ai Up 1 minute (health: starting)' }
& $mm ai status *> $null; Check 'status starting = exit 0' ($LASTEXITCODE -eq 0)
$global:AiRows = @{ 'ai' = 'marketmind-prod-ai Up 9 minutes (unhealthy)' }
& $mm ai status *> $null; Check 'status unhealthy = exit 1' ($LASTEXITCODE -eq 1)
& $mm ai bogus *> $null; Check 'unknown verb = usage, exit 2' ($LASTEXITCODE -eq 2)

foreach ($verb in 'on', 'off') {
    $global:AiRows = @{}; $global:Child = @(); $global:ChildExit = 0
    & $mm ai $verb *> $null
    $i = [array]::IndexOf($global:Child, '-Action')
    Check "ai $verb runs Run-Docker -Action ai-$verb" (($global:Child -match 'Run-Docker\.ps1$').Count -eq 1 -and $i -ge 0 -and $global:Child[$i + 1] -eq "ai-$verb")
    Check "ai $verb never asks for a build or a service list" (-not ($global:Child -contains '-Service') -and -not ($global:Child -contains 'build'))
    Check "ai $verb exit 0 when Run-Docker succeeds" ($LASTEXITCODE -eq 0)
    $global:ChildExit = 1
    & $mm ai $verb *> $null; Check "ai $verb exit 1 when Run-Docker fails" ($LASTEXITCODE -eq 1)
}
# T-1271: off records the manual-off marker (today's IST day) for the watchdog; on clears it; a failed off removes it
$marker = Join-Path $env:MM_AI_DATA_ROOT 'aiad-state\ai-manual-off'
$global:AiRows = @{}; $global:ChildExit = 0
& $mm ai off *> $null
$today = [DateTime]::UtcNow.AddMinutes(330).ToString('yyyy-MM-dd')
Check 'ai off records the manual-off marker for today (IST)' ((Test-Path -LiteralPath $marker) -and ((Get-Content -LiteralPath $marker -Raw | ConvertFrom-Json).day -eq $today))
& $mm ai on *> $null
Check 'ai on clears the manual-off marker' (-not (Test-Path -LiteralPath $marker))
$global:ChildExit = 1
& $mm ai off *> $null
Check 'a failed ai off leaves no marker' (-not (Test-Path -LiteralPath $marker))
$global:ChildExit = 0
# T-1258: an ai-mode always host: the container is required (missing = exit 1); a healthy one with the model unloaded is fine
Set-Content -LiteralPath (Join-Path $env:MM_AI_DATA_ROOT 'ai-mode') -Value 'always' -NoNewline
$global:AiRows = @{}
& $mm ai status *> $null; Check 'always host: missing ai container = exit 1' ($LASTEXITCODE -eq 1)
$global:AiRows = @{ 'ai' = 'marketmind-prod-ai Up 5 minutes (healthy)' }
& $mm ai status *> $null; Check 'always host: healthy ai = exit 0 (model loaded or not)' ($LASTEXITCODE -eq 0)
Set-Content -LiteralPath (Join-Path $env:MM_AI_DATA_ROOT 'ai-mode') -Value 'on-demand' -NoNewline
Set-Content -LiteralPath (Join-Path $env:MM_AI_DATA_ROOT 'news-writer') -Value 'aiad' -NoNewline
& $mm ai status *> $null; Check 'on-demand + aiad writer is refused (exit 1)' ($LASTEXITCODE -eq 1)
Remove-Item -Recurse -Force -LiteralPath $env:MM_AI_DATA_ROOT
if ($bad) { Write-Output "T-1172 mm ai: $bad case(s) wrong"; exit 1 }
Write-Output 'T-1172 mm ai: all cases right'
