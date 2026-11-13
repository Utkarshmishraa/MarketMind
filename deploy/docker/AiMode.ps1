# T-1258 (owner 22 Oct 2026: "aiad can be turned on and off based on system but on this system let them have internet
# access as well"): ONE per-host AI setting, saved under local-data like machine-role and kite-redirect-url (outside Git)
# and read by Run-Docker.ps1, scripts/mm.ps1, deploy/docker/watchdog.py and scripts/go_no_go.py (same file, same rule).
#
#   ai-mode     always     the `ai` container starts with the stack (compose.ai-always.yaml: internet egress for the
#                          news feeds, a small memory/CPU limit) and is a required service; `mm ai on|off` only warms
#                          or unloads the model in Ollama, so news ingestion never stops.
#               on-demand  (default when unset: safe for a new machine) `ai` stays behind the compose profile 'ai'
#                          (T-1172): `mm ai on|off` starts/stops the container; AI off is a normal state.
# T-1257 (lead decision 1 Nov 2026): the AI app is the one news writer; the news-writer setting is deleted. On an
# on-demand host news is written while AI runs; the local copy runs no writer (its stored news says so).
function Resolve-AiHostMode {
    param([Parameter(Mandatory)][string]$DataRoot, [string]$AiMode = '')
    $modeFile = Join-Path $DataRoot 'ai-mode'
    if ($AiMode) {
        if ($AiMode -notin @('always', 'on-demand')) { throw "T-1258: -AiMode must be always or on-demand, got '$AiMode'" }
        Set-Content -LiteralPath $modeFile -Value $AiMode -NoNewline
    }
    $mode = 'on-demand'
    if (Test-Path -LiteralPath $modeFile) {
        $saved = (Get-Content -LiteralPath $modeFile -Raw).Trim().ToLowerInvariant()
        if ($saved -notin @('always', 'on-demand')) { throw "T-1258: $modeFile holds '$saved'; it must be always or on-demand." }
        $mode = $saved
    }
    [pscustomobject]@{ Mode = $mode }
}

# T-1271: `mm ai off` is respected for the rest of that IST day's AI window. The watchdog (deploy/docker/watchdog.py
# warm_step) loads the model in its warm window on verified session days (08:55-15:45 on a regular day); without this marker it reloaded the model ~2 minutes after
# the owner turned it off. The marker lives in aiad-state (mounted in the ai container at /var/lib/aiad), so `mm ai on`
# here and the board's Start AI (AIAD POST /v1/model/warm, ai/api/model_warm.py) both clear it. It holds only the IST
# day, so it lapses at that day's window end by itself (no clock arithmetic here; the window lives in deploy/ops.conf).
$script:AiManualOffName = 'ai-manual-off'
function Set-AiManualOff {
    param([Parameter(Mandatory)][string]$DataRoot)
    $dir = Join-Path $DataRoot 'aiad-state'
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $now = [DateTime]::UtcNow
    . (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')   # G9: ConvertTo-IstTime, the system's IST zone
    $day = (ConvertTo-IstTime -Utc $now).ToString('yyyy-MM-dd')
    $body = '{"day": "' + $day + '", "set_at": "' + $now.ToString('yyyy-MM-ddTHH:mm:ssZ') + '", "by": "mm ai off"}'
    Set-Content -LiteralPath (Join-Path $dir $script:AiManualOffName) -Value $body -Encoding ascii -NoNewline
}
function Clear-AiManualOff {
    param([Parameter(Mandatory)][string]$DataRoot)
    $path = Join-Path (Join-Path $DataRoot 'aiad-state') $script:AiManualOffName
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Force }
}

# T-3495 (owner 13 Nov 2026: "ai should go down with stack; only up when required or used"): what Run-Docker -Action
# ai-on | ai-off does on this host. 'container' = start / stop the ai container (compose up / rm --stop); 'model' = only
# load or unload the model in Ollama (ai-router warm). On an on-demand host always the container. On an always host the
# container rests with the stack: ai-on starts it when it is not running (a use or a news run while the stack rests,
# deploy/docker/rest_cycle.py ai-up), ai-off stops it while the stack rests (the idle stop, ai-down); otherwise the model.
function Get-MmAiSwitch {
    param([Parameter(Mandatory)][ValidateSet('ai-on', 'ai-off')][string]$Action, [bool]$AiAlways, [bool]$ContainerUp,
          [bool]$StackResting)
    if (-not $AiAlways) { return 'container' }
    if ($Action -eq 'ai-on' -and -not $ContainerUp) { return 'container' }
    if ($Action -eq 'ai-off' -and $StackResting) { return 'container' }
    return 'model'
}
