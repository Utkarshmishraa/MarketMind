[CmdletBinding()]
param([string]$Service = 'ALL')
$ErrorActionPreference = 'Stop'
$seen = [System.Collections.Generic.HashSet[string]]::new()
Write-Host 'Central service events. Ctrl+C stops this viewer, not the services.' -ForegroundColor Cyan
while ($true) {
    try {
        $response = Invoke-RestMethod 'http://127.0.0.1:8001/api/operations/events' -TimeoutSec 4
        $events = if ($response.items) { $response.items } elseif ($response.events) { $response.events } else { $response }
        foreach ($event in ($events | Sort-Object timestamp)) {
            if ($Service -ne 'ALL' -and $event.service -ne $Service) { continue }
            if ($event.event_id -and $seen.Add([string]$event.event_id)) {
                Write-Host "$($event.timestamp) [$($event.service)] $($event.event) $(ConvertTo-Json -InputObject $event.data -Compress -Depth 5)"
            }
        }
        if ($seen.Count -gt 2000) { $seen.Clear() }
    } catch { Write-Host 'Operations collector unavailable; retrying.' -ForegroundColor Yellow }
    Start-Sleep -Seconds 2
}
