#Requires -Version 5.1
# T-3495 (owner 13 Nov 2026: "ai should go down with stack; only up when required or used"): Get-MmAiSwitch
# (deploy/docker/AiMode.ps1), what Run-Docker -Action ai-on | ai-off does. Before, an always host only loaded or unloaded
# the model, so a use or a news run while the stack rested could not start the ai container, and the idle stop could
# not stop it. Pure function, no Docker.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-AiSwitch.ps1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\AiMode.ps1')
$cases = @(
    @{n = 'on-demand host: ai-on starts the container'; a = 'ai-on'; always = $false; up = $false; rest = $false; want = 'container'},
    @{n = 'on-demand host: ai-off stops the container'; a = 'ai-off'; always = $false; up = $true; rest = $false; want = 'container'},
    @{n = 'always host, stack up with ai: ai-on loads the model'; a = 'ai-on'; always = $true; up = $true; rest = $false; want = 'model'},
    @{n = 'always host, ai not running (resting): ai-on starts the container'; a = 'ai-on'; always = $true; up = $false; rest = $true; want = 'container'},
    @{n = 'always host, resting: ai-off stops the container'; a = 'ai-off'; always = $true; up = $true; rest = $true; want = 'container'},
    @{n = 'always host, stack up: ai-off only unloads the model'; a = 'ai-off'; always = $true; up = $true; rest = $false; want = 'model'}
)
$bad = 0
foreach ($c in $cases) {
    $got = Get-MmAiSwitch -Action $c.a -AiAlways $c.always -ContainerUp $c.up -StackResting $c.rest
    if ($got -eq $c.want) { Write-Host "PASS $($c.n)" } else { Write-Host "FAIL $($c.n): $got" -ForegroundColor Red; $bad++ }
}
if ($bad) { Write-Host "$bad FAILED" -ForegroundColor Red; exit 1 }
Write-Host 'Test-AiSwitch: all passed' -ForegroundColor Green
exit 0
