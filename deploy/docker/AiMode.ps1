# T-1258 (owner 22 Oct 2026: "aiad can be turned on and off based on system but on this system let them have internet
# access as well"): ONE per-host AI setting, saved under local-data like machine-role and kite-redirect-url (outside Git)
# and read by Run-Docker.ps1, scripts/mm.ps1, deploy/docker/watchdog.py and scripts/go_no_go.py (same file, same rule).
#
#   ai-mode     always     the `ai` container starts with the stack (compose.ai-always.yaml: internet egress for the
#                          news feeds, a small memory/CPU limit) and is a required service; `mm ai on|off` only warms
#                          or unloads the model in Ollama, so news ingestion never stops.
#               on-demand  (default when unset: safe for a new machine) `ai` stays behind the compose profile 'ai'
#                          (T-1172): `mm ai on|off` starts/stops the container; AI off is a normal state.
#   news-writer aiad | server  the one news writer (T-1159). Unset = aiad when always, server when on-demand.
#                          on-demand + aiad is refused: news would stop whenever AI is off.
function Resolve-AiHostMode {
    param([Parameter(Mandatory)][string]$DataRoot, [string]$AiMode = '', [string]$NewsWriter = '')
    $modeFile = Join-Path $DataRoot 'ai-mode'
    $writerFile = Join-Path $DataRoot 'news-writer'
    if ($AiMode) {
        if ($AiMode -notin @('always', 'on-demand')) { throw "T-1258: -AiMode must be always or on-demand, got '$AiMode'" }
        Set-Content -LiteralPath $modeFile -Value $AiMode -NoNewline
    }
    if ($NewsWriter) {
        if ($NewsWriter -notin @('aiad', 'server')) { throw "T-1258: -NewsWriter must be aiad or server, got '$NewsWriter'" }
        Set-Content -LiteralPath $writerFile -Value $NewsWriter -NoNewline
    }
    $mode = 'on-demand'
    if (Test-Path -LiteralPath $modeFile) {
        $saved = (Get-Content -LiteralPath $modeFile -Raw).Trim().ToLowerInvariant()
        if ($saved -notin @('always', 'on-demand')) { throw "T-1258: $modeFile holds '$saved'; it must be always or on-demand." }
        $mode = $saved
    }
    $writer = if ($mode -eq 'always') { 'aiad' } else { 'server' }
    if (Test-Path -LiteralPath $writerFile) {
        $saved = (Get-Content -LiteralPath $writerFile -Raw).Trim().ToLowerInvariant()
        if ($saved -notin @('aiad', 'server')) { throw "T-1258: $writerFile holds '$saved'; it must be aiad or server." }
        $writer = $saved
    }
    if ($mode -eq 'on-demand' -and $writer -eq 'aiad') {
        throw ("T-1258: refused: AI is on demand on this host (ai-mode=on-demand) but AIAD is set as the news writer " +
            "(news-writer=aiad), so news would stop whenever AI is off. Either make AI always on here " +
            "(Run-Docker.ps1 -AiMode always) or let the server write news (Run-Docker.ps1 -NewsWriter server).")
    }
    [pscustomobject]@{ Mode = $mode; NewsWriter = $writer }
}

# T-1271: `mm ai off` is respected for the rest of that IST day's AI window. The watchdog (deploy/docker/watchdog.py
# warm_step) loads the model in its warm window on verified session days (08:55-15:45 on a regular day); without this marker it reloaded the model ~2 minutes after
# the owner turned it off. The marker lives in aiad-state (mounted in the ai container at /var/lib/aiad), so `mm ai on`
# here and the board's Start AI (AIAD POST /v1/model/warm, aiad/api/model_warm.py) both clear it. It holds only the IST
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
