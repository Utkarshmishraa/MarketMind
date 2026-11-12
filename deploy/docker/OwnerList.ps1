#Requires -Version 5.1
# T-1917 / committee review 13 Nov 2026 (security P2, action 14): the owner's Tailscale login(s), MIA_OWNER_TAILSCALE_LOGINS,
# live in a machine-only file (local-data\docker\owner-tailscale-logins, never in git), so every deploy - whatever shell
# starts it - passes the same list; a value already set in the environment wins. The web app treats an empty list as
# "no Tailscale login is the owner" (owner = this PC only, core/web/lib/host-guard.mjs); a release of the web app on the
# live machine is refused without the list, so a new or restored PC never starts with the owner's phone silently
# reduced to view only (before 13 Nov an empty list made every signed-in login the owner). Dot-sourced by Run-Docker.ps1; tested by
# deploy\docker\tests\Test-OwnerList.ps1.

function Get-MmOwnerLogins {
    param([Parameter(Mandatory)][string]$DataRoot, [string]$Current = '')
    if ("$Current".Trim()) { return "$Current".Trim() }
    $file = Join-Path $DataRoot 'owner-tailscale-logins'
    if (Test-Path -LiteralPath $file) { return "$(Get-Content -LiteralPath $file -Raw)".Trim() }
    return ''
}

function Get-MmOwnerListRefusal {
    # The refusal message, or $null: a production up / build of the web app on the live machine needs a non-empty list.
    param([string]$Stack, [string]$Role, [string]$Action, [string[]]$Service = @(), [string]$Logins = '')
    if ($Stack -ne 'prod' -or $Role -ne 'live' -or $Action -notin @('up', 'build')) { return $null }
    if (@($Service).Count -gt 0 -and 'web' -notin @($Service)) { return $null }
    $names = @("$Logins".Split(',') | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($names.Count -gt 0) { return $null }
    return ("Committee review 13 Nov 2026: no owner list. local-data\docker\owner-tailscale-logins (or MIA_OWNER_TAILSCALE_LOGINS) " +
            "is missing or empty, so no phone login would be the owner. Write the owner's Tailscale login(s) there " +
            "(comma list; docs/OPERATIONS.md 'Owner vs testers') and deploy again.")
}
