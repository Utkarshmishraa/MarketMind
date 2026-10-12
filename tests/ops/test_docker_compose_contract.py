"""Docker Compose exposes one local web port and keeps internal APIs private."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "docker" / "compose.yaml"
DOCKER_RUNNER = ROOT / "deploy" / "docker" / "Run-Docker.ps1"
EXPECTED_SERVICES = {"client", "athena", "orchestrator", "tracker", "insight-data"}


def load_compose():
    assert COMPOSE.is_file(), "T-681 must provide a Compose file"
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def test_docker_publishes_only_the_loopback_app_and_no_wifi_gateway():
    services = load_compose()["services"]
    assert set(services) == EXPECTED_SERVICES
    assert services["client"]["ports"] == ["127.0.0.1:3300:3000"]
    assert all("ports" not in service for name, service in services.items() if name != "client")
    assert not any("MARKETMIND_DOCKER_PORT" in str(service) for service in services.values())
    assert not any("gateway" in name.lower() for name in services)


def test_windows_runner_points_to_docker_port_and_no_bind_address_option():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    assert "[int]$Port" not in runner
    assert "BindAddress" not in runner
    assert "MARKETMIND_DOCKER_PORT" not in runner
    assert "http://localhost:3300" in runner
    assert "tailscale serve --bg http://127.0.0.1:3300" in runner


def test_windows_runner_does_not_create_a_phone_passcode_or_extra_ingress():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    assert "phone-only read-only passcode" not in runner
    assert "MARKETMIND_WEB_ACCESS_FILE" not in runner
    assert "MARKETMIND_DOCKER_BIND" not in runner


def test_windows_runner_removes_services_from_the_previous_compose_setup():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    assert "@('up', '--detach', '--no-build', '--remove-orphans')" in runner
    assert "@('down', '--remove-orphans')" in runner


def test_retired_wifi_gateway_implementation_and_launchers_are_absent():
    retired = [
        ROOT / "mia" / "athena" / "app" / "client" / "scripts" / "lan-gateway.mjs",
        ROOT / "mia" / "athena" / "app" / "client" / "lib" / "web-access.mjs",
        ROOT / "mia" / "athena" / "app" / "client" / "lib" / "passcode.mjs",
        ROOT / "mia" / "deploy" / "systemd" / "mia-lan-gateway.service.in",
        ROOT / "mia" / "scripts" / "web-access.sh",
        ROOT / "scripts" / "Set-PhoneAccess.ps1",
        ROOT / "scripts" / "Set-RemoteAccess.ps1",
        ROOT / "scripts" / "Diagnose-LanAccess.ps1",
    ]
    assert all(not path.exists() for path in retired), [path for path in retired if path.exists()]


def test_kite_services_have_outbound_network_without_publishing_api_ports():
    config = load_compose()
    services = config["services"]
    networks = config["networks"]

    assert networks["backend"]["internal"] is True
    assert networks["host-ingress"]["driver"] == "bridge"
    assert networks["host-ingress"]["driver_opts"]["com.docker.network.bridge.enable_ip_masquerade"] == "false"
    assert set(services["client"]["networks"]) == {"backend", "host-ingress"}
    assert networks["kite-egress"]["driver"] == "bridge"
    assert "internal" not in networks["kite-egress"]
    assert set(services["athena"]["networks"]) == {"backend", "kite-egress"}
    assert set(services["insight-data"]["networks"]) == {"backend", "kite-egress"}
    assert services["orchestrator"]["networks"] == ["backend"]
    assert services["tracker"]["networks"] == ["backend"]
    assert all("ports" not in services[name] for name in EXPECTED_SERVICES - {"client"})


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
    assert "secrets" not in config["services"]["client"]
    assert "secrets" not in config
    assert not any("MIA_WEB_ACCESS_FILE" in str(service) for service in config["services"].values())
    assert all(not any(key in str(service.get("environment", {})) for key in
                       ("ZERODHA_API_KEY", "ZERODHA_API_SECRET", "ZERODHA_ACCESS_TOKEN"))
               for service in config["services"].values())


def test_state_uses_named_local_volumes_and_api_urls_use_service_dns():
    config = load_compose()
    services = config["services"]
    assert set(config["volumes"]) == {"client-cache", "athena-state", "athena-candles", "orchestrator-state", "tracker-state", "insight-data-state", "insight-kite-session"}
    assert services["client"]["environment"]["ORCHESTRATOR_INTERNAL_URL"] == "http://orchestrator:8001"
    assert services["client"]["environment"]["ATHENA_INTERNAL_URL"] == "http://athena:8000"
    assert services["client"]["environment"]["TRACKER_INTERNAL_URL"] == "http://tracker:8002"
    assert services["client"]["environment"]["INSIGHT_DATA_INTERNAL_URL"] == "http://insight-data:8004"
    assert services["athena"]["environment"]["INSIGHT_DATA_BASE_URL"] == "http://insight-data:8004"
    assert services["orchestrator"]["environment"]["TRADE_TRACKER_URL"] == "http://tracker:8002"
    assert services["orchestrator"]["environment"]["INSIGHT_OPTION_BASE_URL"] == "http://insight-data:8004"
    assert all("MARKETMIND_DOCKER_NETWORK" in service.get("environment", {})
               for name, service in services.items() if name != "client")
    assert services["orchestrator"]["environment"]["MARKETMIND_API_TOKEN_REQUIRED"] == "1"


def test_kite_credentials_use_writable_persistent_athena_state():
    config = load_compose()
    athena = config["services"]["athena"]

    assert athena["read_only"] is True
    assert athena["environment"]["ATHENA_KITE_ENV_FILE"] == \
        "/opt/mia/athena/app/ai/data/.env.local"
    assert "/opt/mia/athena/app/ai/data" in athena["volumes"][0]


def test_candle_cache_uses_writable_persistent_volume_in_read_only_athena():
    config = load_compose()
    athena = config["services"]["athena"]
    dockerfile = config["x-python-defaults"]["build"]["dockerfile_inline"]

    assert athena["read_only"] is True
    assert "athena-candles:/opt/mia/athena/data" in athena["volumes"]
    assert "/opt/mia/athena/data/zerodha" in dockerfile
    assert "chown -R 10001:10001 /var/lib/mia /opt/mia/athena/app/ai/data /opt/mia/athena/data" in dockerfile


def test_insight_data_gets_only_a_read_only_kite_session_volume():
    config = load_compose()
    athena = config["services"]["athena"]
    insight = config["services"]["insight-data"]
    session_volume = "insight-kite-session"

    assert session_volume in config["volumes"]
    assert athena["environment"]["INSIGHT_KITE_SESSION_FILE"] == "/var/lib/mia/insight-session/session.env"
    assert f"{session_volume}:/var/lib/mia/insight-session" in athena["volumes"]
    assert insight["environment"]["ATHENA_KITE_ENV_FILE"] == "/var/lib/mia/insight-session/session.env"
    assert f"{session_volume}:/var/lib/mia/insight-session:ro" in insight["volumes"]
    assert "athena-state:/opt/mia/athena/app/ai/data" not in insight["volumes"]


def test_kite_redirect_url_uses_the_single_canonical_local_address():
    client = load_compose()["services"]["client"]
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")

    assert client["environment"]["MIA_KITE_REDIRECT_URL"] == "https://laptop-33v4igm1.tailfa041a.ts.net/kite-callback"
    assert client["environment"]["MARKETMIND_ROLE"] == "${MARKETMIND_ROLE:-}"
    assert "[ValidateSet('', 'live', 'dev')]" in runner
    assert "$env:MARKETMIND_ROLE = $MachineRole" in runner
    assert "KiteRedirectUrl" not in runner
    assert "laptop-33v4igm1.tailfa041a.ts.net/kite-callback" in COMPOSE.read_text(encoding="utf-8")


def test_windows_client_image_includes_shared_orchestrator_module_and_build_urls():
    build = load_compose()["services"]["client"]["build"]
    dockerfile = build["dockerfile_inline"]

    assert build["context"].endswith("/mia")
    assert "COPY athena/app/client/package.json athena/app/client/package-lock.json ./" in dockerfile
    assert "COPY athena/app/client/ ./" in dockerfile
    assert "COPY config/ /opt/mia/config/" in dockerfile
    assert "COPY --from=build --chown=node:node /opt/mia/config /opt/mia/config" in dockerfile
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
