#Requires -Version 5.1
# T-1495: the stack's services come from ONE list, deploy/docker/services.json (name, tier, capture, dev).
# Dot-source this file; Run-Docker.ps1, scripts/mm.ps1 and the stubbed deploy tests read the names through it.
function Get-MmServices {
    # T-2123: app = the services of the app compose project (every deploy, rollback and rest); feed = the collector's
    # own project <stack>-feed (compose.feed.yaml), changed only by `mm deploy collector` (off-market)
    # T-3802 (owner 17 Nov 2026: only the collector deploy is blocked in market hours): session-restart = the services a
    # gated deploy restarts in session when the change reaches them; session-reason = only with the owner's written reason
    # (scripts\mm.ps1 deploy ... -OwnerReason '<why>': market-data); the collector (session never) is neither
    param([ValidateSet('all', 'dev', 'capture', 'tier1', 'app', 'feed', 'session-restart', 'session-reason')] [string]$Kind = 'all')
    $rows = @((Get-Content -LiteralPath (Join-Path $PSScriptRoot 'services.json') -Raw | ConvertFrom-Json).services)
    $pick = switch ($Kind) {
        'all' { $rows }
        'dev' { $rows | Where-Object { $_.dev } }
        'capture' { $rows | Where-Object { $_.capture } }
        'tier1' { $rows | Where-Object { [int]$_.tier -eq 1 } }
        'app' { $rows | Where-Object { $_.project -ne 'feed' } }
        'feed' { $rows | Where-Object { $_.project -eq 'feed' } }
        'session-restart' { $rows | Where-Object { $_.session -eq 'restart' -and $_.project -ne 'feed' } }
        'session-reason' { $rows | Where-Object { $_.session -eq 'owner_reason' -and $_.project -ne 'feed' } }
    }
    return @($pick | ForEach-Object { [string]$_.name })
}
