"""T-681: Docker Compose stays loopback-only and isolated from broker/live state."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "docker" / "compose.yaml"
DOCKER_RUNNER = ROOT / "deploy" / "docker" / "Run-Docker.ps1"
EXPECTED_SERVICES = {"client", "lan-gateway", "athena", "orchestrator", "tracker", "insight-data"}


def load_compose():
    assert COMPOSE.is_file(), "T-681 must provide a Compose file"
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def test_desktop_is_loopback_only_and_lan_uses_the_authenticated_gateway():
    services = load_compose()["services"]
    assert set(services) == EXPECTED_SERVICES
    assert services["client"]["ports"] == [
        "127.0.0.1:${MARKETMIND_DOCKER_PORT:-3000}:3000"
    ]
    gateway = services["lan-gateway"]
    assert gateway["profiles"] == ["lan"]
    assert gateway["ports"] == [
        "${MARKETMIND_DOCKER_BIND:?Run Run-Docker.ps1 with a LAN bind address}:${MARKETMIND_DOCKER_PORT:-3000}:3001"
    ]
    assert gateway["command"] == ["node", "scripts/lan-gateway.mjs"]
    assert gateway["environment"]["MIA_CLIENT_HOST"] == "client"
    assert all("ports" not in services[name] for name in EXPECTED_SERVICES - {"client", "lan-gateway"})


def test_windows_runner_accepts_a_specific_lan_address_without_wildcard_binding():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    assert "[string]$BindAddress = '127.0.0.1'" in runner
    assert "$env:MARKETMIND_DOCKER_BIND = $parsedBindAddress.ToString()" in runner
    assert "IPAddress]::Parse($BindAddress)" in runner
    assert "$parsedBindAddress.Equals([System.Net.IPAddress]::Any)" in runner


def test_windows_runner_hashes_phone_passcode_and_keeps_it_out_of_command_lines():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    assert "Read-Host 'Create the phone-only read-only passcode" in runner
    assert "-AsSecureString" in runner
    assert "scripts/web-access-passcode.mjs" in runner
    assert "MARKETMIND_WEB_SESSION_SECRET" in runner
    assert "session-secret" in runner
    assert "MIA_WEB_ALLOWED_HOSTS" in runner or "MARKETMIND_WEB_ALLOWED_HOSTS" in runner
    assert "Set-PrivateAcl $passcodeFile" in runner
    assert "/.docker-secrets/" in (COMPOSE.parent / ".gitignore").read_text(encoding="utf-8")


def test_client_host_ingress_keeps_backend_private_and_disables_egress_nat():
    config = load_compose()
    services = config["services"]
    networks = config["networks"]

    assert networks["backend"]["internal"] is True
    assert networks["host-ingress"]["driver"] == "bridge"
    assert networks["host-ingress"]["driver_opts"]["com.docker.network.bridge.enable_ip_masquerade"] == "false"
    assert set(services["client"]["networks"]) == {"backend", "host-ingress"}
    assert set(services["lan-gateway"]["networks"]) == {"backend", "host-ingress"}
    assert all(services[name]["networks"] == ["backend"] for name in EXPECTED_SERVICES - {"client", "lan-gateway"})


def test_services_use_private_network_health_checks_and_bounded_logs():
    config = load_compose()
    assert config["networks"]["backend"]["internal"] is True
    for service in config["services"].values():
        assert service["healthcheck"]["retries"] >= 3
        assert service["logging"]["driver"] == "local"
        assert int(service["logging"]["options"]["max-size"].removesuffix("m")) <= 20
        assert "env_file" not in service
        for mount in service.get("volumes", []):
            source = str(mount).split(":", 1)[0]
            assert source in config["volumes"], "host bind mounts are not allowed in the local test stack"
            assert not source.startswith(("/etc/mia", ".env", "../"))
    assert config["services"]["client"]["secrets"] == ["web_access"]
    assert config["secrets"]["web_access"]["file"] == "${MARKETMIND_WEB_ACCESS_FILE:-./.docker-secrets/web-access.json}"
    assert config["services"]["client"]["environment"]["MIA_WEB_ACCESS_FILE"] == "/run/secrets/web_access"
    assert config["services"]["lan-gateway"]["environment"]["MIA_WEB_PHONE_WRITES"] == ""
    assert all(not any(key in str(service.get("environment", {})) for key in
                       ("ZERODHA_API_KEY", "ZERODHA_API_SECRET", "ZERODHA_ACCESS_TOKEN"))
               for service in config["services"].values())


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
    assert all("MARKETMIND_DOCKER_NETWORK" in service.get("environment", {})
               for name, service in services.items() if name not in {"client", "lan-gateway"})
    assert services["orchestrator"]["environment"]["MARKETMIND_API_TOKEN_REQUIRED"] == "1"


def test_kite_credentials_use_writable_persistent_athena_state():
    config = load_compose()
    athena = config["services"]["athena"]

    assert athena["read_only"] is True
    assert athena["environment"]["ATHENA_KITE_ENV_FILE"] == \
        "/opt/mia/athena/app/ai/data/.env.local"
    assert "/opt/mia/athena/app/ai/data" in athena["volumes"][0]


def test_kite_redirect_url_is_configurable_and_defaults_to_the_published_port():
    client = load_compose()["services"]["client"]
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")

    assert client["environment"]["MIA_KITE_REDIRECT_URL"] == "${MIA_KITE_REDIRECT_URL:-}"
    assert client["environment"]["MARKETMIND_ROLE"] == "${MARKETMIND_ROLE:-}"
    assert "[string]$KiteRedirectUrl = ''" in runner
    assert "[ValidateSet('', 'live', 'dev')]" in runner
    assert "$env:MARKETMIND_ROLE = $MachineRole" in runner
    assert '"http://localhost:$Port/kite-callback"' in runner
    assert "$env:MIA_KITE_REDIRECT_URL = $parsedKiteRedirectUrl.AbsoluteUri" in runner
    assert "AbsolutePath -ne '/kite-callback'" in runner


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
