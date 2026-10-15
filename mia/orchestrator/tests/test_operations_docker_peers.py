"""T-770: in Docker mode, service and browser telemetry arrive from the private backend network, not from loopback.
The Operations intake refused them, so the Operations page showed only the Orchestrator's own events."""
from __future__ import annotations

import pytest

from orchestrator.operations import telemetry_peer_allowed


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "testclient"])
def test_loopback_is_always_accepted(host):
    assert telemetry_peer_allowed(host, docker_network=False)
    assert telemetry_peer_allowed(host, docker_network=True)


@pytest.mark.parametrize("host", ["172.18.0.5", "10.0.3.7", "192.168.65.4"])
def test_private_container_peers_only_in_docker_mode(host):
    assert telemetry_peer_allowed(host, docker_network=True)
    assert not telemetry_peer_allowed(host, docker_network=False)


@pytest.mark.parametrize("host", ["8.8.8.8", "100.106.230.78", "", None, "not-an-ip"])
def test_public_tailnet_and_unknown_peers_are_refused(host):
    # 100.64.0.0/10 is the Tailscale (CGNAT) range: tailnet devices reach the app through the client proxy only.
    assert not telemetry_peer_allowed(host, docker_network=True)
    assert not telemetry_peer_allowed(host, docker_network=False)
