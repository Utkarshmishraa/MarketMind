#Requires -Version 5.1
# T-1495: the stack's services come from ONE list, deploy/docker/services.json (name, tier, capture, dev).
# Dot-source this file; Run-Docker.ps1, scripts/mm.ps1 and the stubbed deploy tests read the names through it.
function Get-MmServices {
    # T-2123: app = the services of the app compose project (every deploy, rollback and rest); feed = the collector's
    # own project <stack>-feed (compose.feed.yaml), changed only by `mm deploy collector` (off-market)
    # T-2208: emergency = the capture services with an owner-approved in-session hotfix (`mm hotfix <sha> <service>
    # -OwnerReason '<why>'`): market-data only; never the collector (feed project) nor jobs
    param([ValidateSet('all', 'dev', 'capture', 'tier1', 'hotfixable', 'app', 'feed', 'emergency')] [string]$Kind = 'all')
    $rows = @((Get-Content -LiteralPath (Join-Path $PSScriptRoot 'services.json') -Raw | ConvertFrom-Json).services)
    $pick = switch ($Kind) {
        'all' { $rows }
        'dev' { $rows | Where-Object { $_.dev } }
        'capture' { $rows | Where-Object { $_.capture } }
        'tier1' { $rows | Where-Object { [int]$_.tier -eq 1 } }
        'hotfixable' { $rows | Where-Object { [int]$_.tier -eq 1 -and -not $_.capture } }
        'app' { $rows | Where-Object { $_.project -ne 'feed' } }
        'feed' { $rows | Where-Object { $_.project -eq 'feed' } }
        'emergency' { $rows | Where-Object { $_.emergency_hotfix -and $_.capture -and $_.project -ne 'feed' } }
    }
    return @($pick | ForEach-Object { [string]$_.name })
}
