"""T-681: Docker Compose stays loopback-only and isolated from broker/live state."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "docker" / "compose.yaml"
DOCKER_RUNNER = ROOT / "deploy" / "docker" / "Run-Docker.ps1"
EXPECTED_SERVICES = {"client", "athena", "orchestrator", "tracker", "insight-data"}


def load_compose():
    assert COMPOSE.is_file(), "T-681 must provide a Compose file"
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def test_only_client_publishes_configured_host_address_and_defaults_to_loopback():
    services = load_compose()["services"]
    assert set(services) == EXPECTED_SERVICES
    assert services["client"]["ports"] == [
        "${MARKETMIND_DOCKER_BIND:-127.0.0.1}:${MARKETMIND_DOCKER_PORT:-3000}:3000"
    ]
    assert all("ports" not in services[name] for name in EXPECTED_SERVICES - {"client"})


def test_windows_runner_accepts_a_specific_lan_address_without_wildcard_binding():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    assert "[string]$BindAddress = '127.0.0.1'" in runner
    assert "$env:MARKETMIND_DOCKER_BIND = $parsedBindAddress.ToString()" in runner
    assert "IPAddress]::Parse($BindAddress)" in runner
    assert "$parsedBindAddress.Equals([System.Net.IPAddress]::Any)" in runner


def test_client_host_ingress_keeps_backend_private_and_disables_egress_nat():
    config = load_compose()
    services = config["services"]
    networks = config["networks"]

    assert networks["backend"]["internal"] is True
    assert networks["host-ingress"]["driver"] == "bridge"
    assert networks["host-ingress"]["driver_opts"]["com.docker.network.bridge.enable_ip_masquerade"] == "false"
    assert set(services["client"]["networks"]) == {"backend", "host-ingress"}
    assert all(services[name]["networks"] == ["backend"] for name in EXPECTED_SERVICES - {"client"})


def test_services_use_private_network_health_checks_and_bounded_logs():
    config = load_compose()
    assert config["networks"]["backend"]["internal"] is True
    for service in config["services"].values():
        assert service["healthcheck"]["retries"] >= 3
        assert service["logging"]["driver"] == "local"
        assert int(service["logging"]["options"]["max-size"].removesuffix("m")) <= 20
        assert "env_file" not in service
        assert "secrets" not in service
        for mount in service.get("volumes", []):
            source = str(mount).split(":", 1)[0]
            assert source in config["volumes"], "host bind mounts are not allowed in the local test stack"
            assert not source.startswith(("/etc/mia", ".env", "../"))


def test_state_uses_named_local_volumes_and_api_urls_use_service_dns():
    config = load_compose()
    services = config["services"]
    assert set(config["volumes"]) == {"client-cache", "athena-state", "orchestrator-state", "tracker-state", "insight-data-state"}
    assert services["client"]["environment"]["ORCHESTRATOR_INTERNAL_URL"] == "http://orchestrator:8001"
    assert services["client"]["environment"]["ATHENA_INTERNAL_URL"] == "http://athena:8000"
    assert services["client"]["environment"]["TRACKER_INTERNAL_URL"] == "http://tracker:8002"
    assert services["client"]["environment"]["INSIGHT_DATA_INTERNAL_URL"] == "http://insight-data:8004"
    assert services["orchestrator"]["environment"]["TRADE_TRACKER_URL"] == "http://tracker:8002"
    assert services["orchestrator"]["environment"]["INSIGHT_OPTION_BASE_URL"] == "http://insight-data:8004"
    assert all("MARKETMIND_DOCKER_NETWORK" in service.get("environment", {}) for name, service in services.items() if name != "client")
    assert services["orchestrator"]["environment"]["MARKETMIND_API_TOKEN_REQUIRED"] == "1"


def test_windows_client_image_includes_shared_orchestrator_module_and_build_urls():
    build = load_compose()["services"]["client"]["build"]
    dockerfile = build["dockerfile_inline"]

    assert build["context"].endswith("/mia")
    assert "COPY athena/app/client/package.json athena/app/client/package-lock.json ./" in dockerfile
    assert "COPY athena/app/client/ ./" in dockerfile
    assert "COPY orchestrator/dashboard/alerts-fx.js /opt/mia/orchestrator/dashboard/alerts-fx.js" in dockerfile
    assert "ATHENA_INTERNAL_URL=$${ATHENA_INTERNAL_URL}" in dockerfile
    assert "ORCHESTRATOR_INTERNAL_URL=$${ORCHESTRATOR_INTERNAL_URL}" in dockerfile
    assert "TRACKER_INTERNAL_URL=$${TRACKER_INTERNAL_URL}" in dockerfile


def test_windows_runner_archives_only_committed_source_and_never_deletes_volumes():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    assert "git archive" in runner
    assert "HEAD" in runner
    assert "docker compose" in runner
    assert "down -v" not in runner
