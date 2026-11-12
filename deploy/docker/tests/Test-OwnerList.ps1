# Committee review 13 Nov 2026 (security P2, action 14): a release of the web app on the live machine is refused without the
# owner list (local-data\docker\owner-tailscale-logins or MIA_OWNER_TAILSCALE_LOGINS); the dev stack, a non-live machine,
# a release that leaves web alone and every other action are not. Old code: no such check (Run-Docker read the file if it
# was there and went on with an empty list, which made every signed-in Tailscale login the owner).
# Run: powershell -ExecutionPolicy Bypass -File deploy\docker\tests\Test-OwnerList.ps1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\OwnerList.ps1')
$failures = 0
function Check($ok, $what) { if ($ok) { Write-Host "ok   $what" } else { Write-Host "FAIL $what"; $script:failures++ } }
$work = Join-Path ([IO.Path]::GetTempPath()) ("owner-list-" + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $work
try {
    function Refused($p) { [bool](Get-MmOwnerListRefusal @p) }
    $live = @{Stack = 'prod'; Role = 'live'; Action = 'up'}
    Check (Refused ($live + @{Logins = ''})) 'live machine, full up, no list: refused'
    Check (Refused ($live + @{Logins = ' , '})) 'a list of blanks is no list: refused'
    Check (Refused (@{Stack = 'prod'; Role = 'live'; Action = 'build'; Logins = ''})) 'live machine, full build, no list: refused'
    Check (Refused ($live + @{Service = @('web'); Logins = ''})) 'live machine, web alone, no list: refused'
    Check (Refused ($live + @{Service = @('ideas', 'web'); Logins = ''})) 'live machine, web among others, no list: refused'
    Check (-not (Refused ($live + @{Logins = 'owner@example.com'}))) 'live machine with the list: goes on'
    Check (-not (Refused ($live + @{Service = @('ideas'); Logins = ''}))) 'a release that leaves web alone: goes on'
    Check (-not (Refused (@{Stack = 'dev'; Role = 'dev'; Action = 'up'; Logins = ''}))) 'the dev stack: goes on'
    Check (-not (Refused (@{Stack = 'prod'; Role = ''; Action = 'up'; Logins = ''}))) 'a machine whose role is not live: goes on'
    foreach ($a in @('down', 'ps', 'logs', 'feed-up', 'ai-on')) {
        Check (-not (Refused (@{Stack = 'prod'; Role = 'live'; Action = $a; Logins = ''}))) "action ${a}: goes on"
    }
    $msg = Get-MmOwnerListRefusal -Stack prod -Role live -Action up
    Check ("$msg" -match 'owner-tailscale-logins' -and "$msg" -notmatch '@') 'the refusal names the file, never a login'

    Check ((Get-MmOwnerLogins -DataRoot $work) -eq '') 'no file, no environment value: empty'
    Set-Content -LiteralPath (Join-Path $work 'owner-tailscale-logins') -Encoding ascii -Value " owner@example.com `r`n"
    Check ((Get-MmOwnerLogins -DataRoot $work) -eq 'owner@example.com') 'the machine file is read and trimmed'
    Check ((Get-MmOwnerLogins -DataRoot $work -Current 'other@example.com') -eq 'other@example.com') 'an environment value wins'

    $rd = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\Run-Docker.ps1') -Raw
    Check ($rd -match "\. \(Join-Path \`$PSScriptRoot 'OwnerList\.ps1'\)" -and $rd -match 'if \(\$ownerListRefusal\) \{ throw \$ownerListRefusal \}') 'Run-Docker.ps1 asks the rule and throws its refusal'
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
if ($failures) { Write-Host "$failures FAILED"; exit 1 } else { Write-Host 'Test-OwnerList: all checks passed'; exit 0 }
