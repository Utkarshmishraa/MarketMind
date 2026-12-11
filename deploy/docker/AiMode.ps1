# T-1258 (owner 22 Oct 2026: "aiad can be turned on and off based on system but on this system let them have internet
# access as well"): ONE per-host AI setting, saved under local-data like machine-role and kite-redirect-url (outside Git)
# and read by Run-Docker.ps1, scripts/mm.ps1, deploy/docker/watchdog.py and scripts/go_no_go.py (same file, same rule).
#
#   ai-mode     always     the `ai` container starts with the stack (compose.ai-always.yaml: internet egress for the
#                          news feeds, a small memory/CPU limit) and is a required service; `mm ai on|off` does nothing while the stack is up:
#                          the news ingestion never stops.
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

# What Run-Docker -Action ai-on | ai-off does on this host. 'container' = start / stop the news service (compose up /
# rm --stop); 'none' = nothing: it runs with the stack (an always host, T-3495). On an on-demand host always the
# container; on an always host ai-on starts it when it is not running and ai-off stops it while the stack rests.
function Get-MmAiSwitch {
    param([Parameter(Mandatory)][ValidateSet('ai-on', 'ai-off')][string]$Action, [bool]$AiAlways, [bool]$ContainerUp,
          [bool]$StackResting)
    if (-not $AiAlways) { return 'container' }
    if ($Action -eq 'ai-on' -and -not $ContainerUp) { return 'container' }
    if ($Action -eq 'ai-off' -and $StackResting) { return 'container' }
    return 'none'
}
