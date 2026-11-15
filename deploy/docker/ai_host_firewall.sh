#!/bin/sh
# T-3533 (owner 15 Nov 2026: a firewall rule): the ai container may reach the Windows host only on Ollama's port.
#
# Run by deploy/docker/AiHostFirewall.ps1 (Run-Docker.ps1 after every production up and ai-on) inside the Docker
# Desktop VM's own network namespace and iptables (nsenter into PID 1 of a --pid=host container: the VM's iptables
# v1.8 nf_tables, the tables dockerd writes). Never run by hand on the Windows host; it changes no Windows firewall.
#
#   ai_host_firewall.sh <chain> <host-gateway IPv4> <ollama port> <bridge interface>...
#
# Why here: on Docker Desktop (WSL2) host.docker.internal (host-gateway, 192.168.65.254) is forwarded to the Windows
# host's loopback, so without a rule the ai container reached the web port on loopback, where the web app reads its
# loopback Host as the owner. The ai container's routed traffic leaves its egress bridges through the VM's FORWARD
# chain, whose DOCKER-USER chain dockerd keeps for user rules (https://docs.docker.com/engine/network/packet-filtering-firewalls/,
# retrieved 2026-11-15). One chain of our own, rebuilt on every run (idempotent), jumped to from DOCKER-USER for each of
# the ai container's egress bridges only:
#   * TCP to the host gateway on the Ollama port: RETURN (Docker's own rules then allow it as before);
#   * anything else to the host gateway or a private / link-local / CGNAT range (the Windows host's other addresses,
#     the LAN, Tailscale): REJECT (TCP reset, so a refused port answers at once);
#   * the rest (the news feeds on the internet, ai-egress, T-1258): RETURN.
# The ai networks are IPv4 only (compose: no enable_ipv6), so the IPv6 host-gateway address is not reachable from them.
set -eu
chain="$1"; gateway="$2"; port="$3"; shift 3
[ "$#" -gt 0 ] || { echo "T-3533: no ai bridge interface given" >&2; exit 2; }
iptables -N "$chain" 2>/dev/null || true
iptables -F "$chain"
iptables -A "$chain" -p tcp -d "$gateway" --dport "$port" -j RETURN
for net in "$gateway/32" 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 100.64.0.0/10 169.254.0.0/16; do
    iptables -A "$chain" -p tcp -d "$net" -j REJECT --reject-with tcp-reset
    iptables -A "$chain" -d "$net" -j REJECT --reject-with icmp-port-unreachable
done
# the jumps of an earlier run (a recreated network has a new bridge), then one per bridge of this run, first in line
iptables -S DOCKER-USER | grep -- "-j $chain\$" | sed 's/^-A /-D /' | while read -r rule; do
    # shellcheck disable=SC2086 # the rule's own words
    iptables $rule
done
for bridge in "$@"; do
    iptables -I DOCKER-USER 1 -i "$bridge" -j "$chain"
done
echo "T-3533: ai host firewall on $*: host $gateway only tcp/$port; private ranges refused"
