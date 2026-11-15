# T-3533 (owner 15 Nov 2026: a firewall rule): the ai container may reach the Windows host only on Ollama's port.
# Before: host.docker.internal (Docker Desktop's host-gateway, forwarded to the Windows host's loopback) let the ai
# container reach every host port, the web port on loopback included, where the web app reads its loopback Host as the owner
# (measured 15 Nov with a throwaway network: 4000, 11434 and 445 all open).
#
# Run-Docker.ps1 calls Set-MmAiHostFirewall after every production up and ai-on (so a deploy, a rollback, a hotfix,
# start-desired and the morning start all apply it): deploy/docker/ai_host_firewall.sh rebuilds one iptables chain in the
# Docker Desktop VM (DOCKER-USER, the chain dockerd keeps for user rules) for the ai container's egress bridges. The
# VM's own iptables runs it: a short-lived helper (--pid=host --privileged, nsenter into PID 1's mount + network
# namespaces); nothing on Windows changes, no Windows Defender Firewall rule is needed. A rule the VM lost (Docker Desktop
# restarted on its own) comes back on the next start or deploy, and the host watchdog applies it again within one run
# (T-3642: ai started after the last applied stamp, ai-firewall.json; it stops ai when the rule cannot apply).
# Fail closed: when the rule cannot be applied the ai container is stopped (news pauses; trading services untouched)
# and a red line says why. The post-deploy check (scripts/post_deploy_check.py ai_host_reach) checks it from inside ai.
# Contract test: tests/ops/test_t3533_ai_host_firewall.py

$MmAiFirewallChain = 'MM-AI-HOST'
$MmAiFirewallPort = 11434   # Ollama on the Windows host (compose.yaml AIAD_OLLAMA_URL)
$MmAiFirewallNetworks = @('ollama-egress', 'ai-egress')   # the ai container's routed networks (backend is internal)
# alpine 3 (busybox nsenter, getent), pinned by digest; the iptables used is the VM's own (v1.8 nf_tables)
$MmAiFirewallImage = 'alpine@sha256:be2656061b536c1883c4034790e21d0a09c5aaaf51968b89368a3c0371ea2c9a'

function Get-MmAiBridges {
    # the Linux bridge interface of each of the project's ai egress networks that exists ('br-' + 12 id characters,
    # dockerd's name unless the network names its own bridge)
    param([Parameter(Mandatory = $true)][string]$Project)
    $bridges = @()
    foreach ($net in $MmAiFirewallNetworks) {
        # '{{json .}}': PowerShell 5.1 drops the double quotes an index template would need
        $row = @(& docker network inspect "${Project}_$net" --format '{{json .}}' 2>$null)[0]
        if ($LASTEXITCODE -ne 0 -or -not $row) { continue }
        $info = "$row" | ConvertFrom-Json
        $named = if ($info.Options) { $info.Options.'com.docker.network.bridge.name' } else { $null }
        $bridges += $(if ($named) { $named } else { "br-$($info.Id.Substring(0, 12))" })
    }
    return , $bridges
}

function Get-MmHostGateway {
    # Docker Desktop's host-gateway IPv4 (host.docker.internal; 192.168.65.254 on this PC), as compose's extra_hosts gives it
    $rows = @(& docker run --rm --add-host 'mm-host-gateway:host-gateway' $MmAiFirewallImage getent ahostsv4 mm-host-gateway 2>$null)
    if ($LASTEXITCODE -ne 0) { return '' }
    foreach ($row in $rows) { if ("$row" -match '^(\d{1,3}(\.\d{1,3}){3})\s') { return $Matches[1] } }
    return ''
}

function Write-MmAiFirewallStamp {
    # T-3642: when the rule was last applied; the host watchdog (deploy/docker/watchdog.py ai_firewall_due) applies it
    # again when the ai container started after this (Docker Desktop restarted by itself and dropped the rule)
    param([Parameter(Mandatory = $true)][string]$RepoRoot)
    $dir = Join-Path $RepoRoot 'local-data\docker\watchdog'
    try {
        if (-not (Test-Path -LiteralPath $dir)) { [void](New-Item -ItemType Directory -Path $dir -Force) }
        $epoch = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0
        "{`"applied_at_epoch`": $($epoch.ToString([Globalization.CultureInfo]::InvariantCulture))}" |
            Set-Content -LiteralPath (Join-Path $dir 'ai-firewall.json') -Encoding utf8
    } catch { Write-Host "AI host firewall: the applied stamp was not written ($($_.Exception.Message)); the watchdog applies it again." -ForegroundColor Yellow }
}

function Set-MmAiHostFirewall {
    # applies the rule; returns $true when applied (or no ai network exists: nothing to guard), $false when ai was stopped
    param([Parameter(Mandatory = $true)][string]$Project, [Parameter(Mandatory = $true)][string]$RepoRoot,
          [string]$AiContainer = '')
    $ErrorActionPreference = 'Continue'   # PowerShell 5.1: a native program's stderr must not throw here
    $bridges = Get-MmAiBridges -Project $Project
    if (-not $bridges.Count) { Write-Host 'AI host firewall: no ai network in this stack, nothing to guard.' -ForegroundColor Cyan; Write-MmAiFirewallStamp -RepoRoot $RepoRoot; return $true }
    $gateway = Get-MmHostGateway
    $why = ''
    if (-not $gateway) { $why = 'the host-gateway address could not be read' }
    else {
        $script = Join-Path $RepoRoot 'deploy\docker\ai_host_firewall.sh'
        $out = @(& docker run --rm --net=host --pid=host --privileged -v "${script}:/fw/ai_host_firewall.sh:ro" $MmAiFirewallImage `
            sh -c 'exec nsenter -t 1 -m -n -- sh -s -- $* < /fw/ai_host_firewall.sh' fw $MmAiFirewallChain $gateway $MmAiFirewallPort @bridges 2>&1)
        if ($LASTEXITCODE -eq 0) {
            Write-Host "AI host firewall: $(@($out)[-1])" -ForegroundColor Cyan
            Write-MmAiFirewallStamp -RepoRoot $RepoRoot
            return $true
        }
        $why = "the rule did not apply (exit $LASTEXITCODE): $(@($out)[-1])"
    }
    if (-not $AiContainer) { $AiContainer = "$Project-ai" }
    & docker stop $AiContainer 2>$null | Out-Null
    Write-Host "AI host firewall NOT applied ($why): the ai container $AiContainer was stopped (fail closed; news pauses, trading untouched). Fix it, then scripts\mm.ps1 ai on." -ForegroundColor Red
    return $false
}
