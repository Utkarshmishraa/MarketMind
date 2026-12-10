"""Docker Compose exposes one local web port and keeps internal APIs private."""
import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "docker" / "compose.yaml"
DOCKER_RUNNER = ROOT / "deploy" / "docker" / "Run-Docker.ps1"
SERVICES = json.loads((ROOT / "deploy" / "docker" / "services.json").read_text(encoding="utf-8"))["services"]   # T-1495
EXPECTED_SERVICES = {s["name"] for s in SERVICES}   # T-1225: ai-web retired
# T-795: ai is a separate application (its own logging and runtime); the core Python-service rules do not apply to it.
NOT_MIA_PYTHON = {"web", "ai"}


def load_compose():
    """T-2123: the stack = the app project (compose.yaml) + the collector's own project (compose.feed.yaml), one network."""
    assert COMPOSE.is_file(), "T-681 must provide a Compose file"
    app = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    feed = yaml.safe_load(COMPOSE.with_name("compose.feed.yaml").read_text(encoding="utf-8"))
    return {**app, "services": {**app["services"], **feed["services"]}}


def test_docker_publishes_only_the_loopback_app_and_no_wifi_gateway():
    services = load_compose()["services"]
    assert set(services) == EXPECTED_SERVICES
    # T-1603: production publishes 4000 (default); the dev stack sets MARKETMIND_WEB_PORT=3000 (environments.json)
    assert services["web"]["ports"] == ["127.0.0.1:${MARKETMIND_WEB_PORT:-4000}:3000"]
    # T-1225: the AI app's own page (ai-web, :3100) is retired; the web app is the only published port
    assert all("ports" not in service for name, service in services.items() if name != "web")
    assert "3100" not in COMPOSE.read_text(encoding="utf-8")
    assert not any("MARKETMIND_DOCKER_PORT" in str(service) for service in services.values())
    assert not any("gateway" in name.lower() for name in services)


def test_windows_runner_points_to_docker_port_and_no_bind_address_option():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    assert "[int]$Port" not in runner
    assert "BindAddress" not in runner
    assert "MARKETMIND_DOCKER_PORT" not in runner
    # T-1575: the URLs come from deploy/docker/environments.json (Get-MmEnvironment), not literals in the runner
    assert '"Production URL: $($StackEnv.url)"' in runner
    assert '"Tailnet URL: run tailscale serve --bg $($StackEnv.url), then tailscale serve status."' in runner
    assert "4000" not in runner and "3300" not in runner and "3400" not in runner


def test_windows_runner_does_not_create_a_phone_passcode_or_extra_ingress():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    assert "phone-only read-only passcode" not in runner
    assert "MARKETMIND_WEB_ACCESS_FILE" not in runner
    assert "MARKETMIND_DOCKER_BIND" not in runner


def test_windows_runner_removes_services_from_the_previous_compose_setup():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    # T-2508: the up words are DeployImages.ps1 Get-MmUpArgs; a whole-set up (also the dev stack's) removes the orphans
    helper = (DOCKER_RUNNER.parent / "DeployImages.ps1").read_text(encoding="utf-8-sig")
    assert "$words = @('up', '--detach', '--no-build')" in helper and "if ($WholeSet) { $words += '--remove-orphans' }" in helper
    assert "$dockerArgs += Get-MmUpArgs -Service $Service -WholeSet" in runner
    assert "@('down', '--remove-orphans')" in runner


def test_windows_runner_can_recreate_named_services_only():
    # T-791: a market-hours fix to one service must not restart the signal engine (minutes of warm-up).
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    assert "[string[]]$Service = @()" in runner
    # T-1172: + the ai profile on a full build; owner 12 Nov 2026: what the first pass (ideas, jobs, web) has not built
    assert "& docker @dockerArgs @buildProfile build @rest" in runner
    assert "$rest = @($buildServices | Where-Object { $_ -notin $firstPass })" in runner
    assert "if ($Service.Count -eq 0 -and $firstOfRecipe.Count -gt 0) {" in runner   # a named service: no first pass
    helper = (DOCKER_RUNNER.parent / "DeployImages.ps1").read_text(encoding="utf-8-sig")
    assert "if ($named.Count -gt 0) { $words += '--no-deps' }" in helper   # T-2508: Get-MmUpArgs
    assert "if (-not $WholeSetUp) {" in runner and "$dockerArgs += Get-MmUpArgs -Service $Service" in runner
    # T-1495: the names are checked against services.json (no copy in a ValidateSet)
    assert "$AllServices = Get-MmServices" in runner and "not a service" in runner


def test_retired_wifi_gateway_implementation_and_launchers_are_absent():
    retired = [
        ROOT / "core" / "web" / "scripts" / "lan-gateway.mjs",
        ROOT / "core" / "web" / "lib" / "web-access.mjs",
        ROOT / "core" / "web" / "lib" / "passcode.mjs",
        ROOT / "core" / "deploy" / "systemd" / "mia-lan-gateway.service.in",
        ROOT / "core" / "scripts" / "web-access.sh",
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
    assert set(services["web"]["networks"]) == {"backend", "host-ingress"}
    # T-3512: a connection that arrives on web's host-ingress address may be the owner (core/web/lib/peer-trust.mjs),
    # so no other production service may share that network
    assert [n for n, s in services.items() if "host-ingress" in (s.get("networks") or [])] == ["web"]
    assert networks["kite-egress"]["driver"] == "bridge"
    assert "internal" not in networks["kite-egress"]
    assert set(services["broker"]["networks"]) == {"backend", "kite-egress"}
    assert set(services["market-data"]["networks"]) == {"backend", "kite-egress", "market-mirror"}   # T-1137
    assert networks["market-mirror"]["internal"] is True
    assert [n for n, s in services.items() if "market-mirror" in (s.get("networks") or [])] == ["market-data"]
    assert set(services["collector"]["networks"]) == {"backend", "feed-egress"}   # T-2123: its own egress bridge
    assert set(services["ideas"]["networks"]) == {"backend", "kite-egress"}
    assert services["trades"]["networks"] == ["backend"]
    assert all("ports" not in services[name] for name in EXPECTED_SERVICES - {"web"})


def test_services_use_private_network_health_checks_and_bounded_logs():
    config = load_compose()
    assert config["networks"]["backend"]["internal"] is True
    for service in config["services"].values():
        assert service["healthcheck"]["retries"] >= 3
        assert service["logging"]["driver"] == "local"
        assert int(service["logging"]["options"]["max-size"].removesuffix("m")) <= 20
        assert "env_file" not in service
        for mount in service.get("volumes", []):
            # T-946 (owner 22 Oct: live data moved to Docker named volumes): a mount is a bind below the data root or one
            # of the named volumes declared in this file (tests/ops/test_t946_volumes.py checks which paths are which)
            if mount["type"] == "volume":
                assert mount["source"] in config["volumes"] and mount["volume"] == {"nocopy": True}
                continue
            assert mount["type"] == "bind"
            if mount["source"] == "${MARKETMIND_BOARD_DIR:?Run Run-Docker.ps1 first}":
                # T-2358: the one bind outside the data root: the checkout's docs folder, read-only, for the live board
                assert mount["target"] == "/opt/core/board" and mount["read_only"] is True
                assert service["environment"]["MM_BOARD_FILE"] == "/opt/core/board/BOARD.md"
                continue
            if mount["source"] == "${MARKETMIND_DEPLOY_LOG_DIR:?Run Run-Docker.ps1 first}":
                # T-2589: the host's deploy evidence folder, read-only, for the Development page's releases
                assert mount["target"] == "/opt/core/deploy-log" and mount["read_only"] is True
                assert mount["bind"]["create_host_path"] is False
                assert service["environment"]["MM_DEPLOY_LOG_FILE"] == "/opt/core/deploy-log/deploy-log.tsv"
                continue
            if mount["source"] == "${MARKETMIND_RESEARCH_REGISTRY_DIR:?Run Run-Docker.ps1 first}":
                # MVP 028: the host's research registry, read-only, for System > Strategies' research results
                assert mount["target"] == "/opt/core/research-registry" and mount["read_only"] is True
                assert mount["bind"]["create_host_path"] is False
                assert service["environment"]["MM_RESEARCH_REGISTRY"] == "/opt/core/research-registry"
                continue
            if mount["source"] == "${MARKETMIND_MODEL_EVAL_DIR:?Run Run-Docker.ps1 first}":
                # T-3650: the host's fine-tune round results, read-only, for the AI page's round cards
                assert mount["target"] == "/var/lib/ai-eval" and mount["read_only"] is True
                assert mount["bind"]["create_host_path"] is False
                assert service["environment"]["AI_MODEL_EVAL_DIR"] == "/var/lib/ai-eval"
                continue
            assert mount["source"].startswith("${MARKETMIND_DATA_ROOT:?Run Run-Docker.ps1 first}/")
            assert not mount["source"].startswith(("/etc/marketmind", ".env", "../"))
            assert mount["bind"]["create_host_path"] is True
    assert "secrets" not in config["services"]["web"]
    assert "secrets" not in config
    assert not any("MM_WEB_ACCESS_FILE" in str(service) for service in config["services"].values())
    assert all(not any(key in str(service.get("environment", {})) for key in
                       ("ZERODHA_API_KEY", "ZERODHA_API_SECRET", "ZERODHA_ACCESS_TOKEN"))
               for service in config["services"].values())


def test_state_uses_project_local_windows_bind_mounts_and_api_urls_use_service_dns():
    config = load_compose()
    services = config["services"]
    # T-946 (owner 22 Oct 2026): the live data is in named volumes (one per former D: folder); the bind mounts left are
    # secrets, host-written and hand-edited files. Same container paths as before, so no code changed.
    assert set(config["volumes"]) == {"orchestrator-state", "tracker-state", "insight-data-state", "replay-data",
                                      "server-state", "server-candles", "kite-limiter", "kite-session-state", "aiad-state", "client-cache",
                                      "jobs-state"}   # T-1640: the jobs-owned store (no former D: folder)
    mount_targets = {
        name: {mount["target"]: mount for mount in service.get("volumes", [])}
        for name, service in services.items()
    }
    assert mount_targets["web"]["/opt/core/web/.next/cache"]["source"] == "client-cache"
    assert mount_targets["broker"]["/opt/core/server/data"]["source"] == "server-state"
    assert mount_targets["broker"]["/opt/core/server/data/zerodha"]["source"] == "server-candles"
    for sub in ("config", "tickers"):   # T-1200: the candle folder inside the one data root
        assert mount_targets["broker"][f"/opt/core/server/data/{sub}"]["source"].endswith(f"/server-candles/{sub}")
    assert mount_targets["broker"]["/var/lib/core/insight-session"]["source"] == "kite-session-state"
    assert mount_targets["ideas"]["/var/lib/core/orchestrator"]["source"] == "orchestrator-state"
    assert mount_targets["trades"]["/var/lib/core/tracker"]["source"] == "tracker-state"
    assert mount_targets["market-data"]["/var/lib/core/insight-data"]["source"] == "insight-data-state"
    assert mount_targets["broker"]["/opt/core/replay_lab/data"]["source"] == "replay-data"
    assert mount_targets["ideas"]["/opt/core/replay_lab/data"]["source"] == "replay-data"
    assert mount_targets["market-data"]["/opt/core/replay_lab/data"]["source"] == "replay-data"  # T-946: one replay volume
    assert "$env:MARKETMIND_DATA_ROOT = $dataRoot.Replace('\\', '/')" in DOCKER_RUNNER.read_text(encoding="utf-8")
    # T-1575: the data folder is the environment's (deploy/docker/environments.json: local-data/docker for prod)
    assert "$dataRoot = Join-Path $repoRoot ($StackEnv.data_dir.Replace('/', '\\'))" in DOCKER_RUNNER.read_text(encoding="utf-8")
    assert json.loads((ROOT / "deploy" / "docker" / "environments.json").read_text(encoding="utf-8"))["environments"]["prod"]["data_dir"] == "local-data/docker"
    assert services["web"]["environment"]["ORCHESTRATOR_INTERNAL_URL"] == "http://ideas:8001"
    assert services["web"]["environment"]["SERVER_INTERNAL_URL"] == "http://broker:8000"
    assert services["web"]["environment"]["TRACKER_INTERNAL_URL"] == "http://trades:8002"
    assert services["web"]["environment"]["INSIGHT_DATA_INTERNAL_URL"] == "http://market-data:8004"
    assert services["broker"]["environment"]["INSIGHT_DATA_BASE_URL"] == "http://market-data:8004"
    assert services["broker"]["environment"]["SIGNAL_ENGINE_URL"] == "http://collector:8005"
    assert services["ideas"]["environment"]["TRADE_TRACKER_URL"] == "http://trades:8002"
    assert services["ideas"]["environment"]["INSIGHT_DATA_BASE_URL"] == "http://market-data:8004"   # owner 20 Oct: the one Insight setting
    assert not {"INSIGHT_API_BASE_URL", "INSIGHT_OPTION_BASE_URL"} & set(services["ideas"]["environment"])
    assert services["ideas"]["environment"]["SIGNAL_ENGINE_URL"] == "http://collector:8005"
    assert services["trades"]["environment"]["SERVER_API_BASE_URL"] == "http://broker:8000"
    assert services["broker"]["environment"]["TRADE_TRACKER_URL"] == "http://trades:8002"   # T-914 login nudge
    assert services["trades"]["environment"]["SIGNAL_ENGINE_URL"] == "http://collector:8005"
    assert all("MARKETMIND_DOCKER_NETWORK" in service.get("environment", {})
               for name, service in services.items() if name not in NOT_MIA_PYTHON)
    # T-1190: the dead MARKETMIND_API_TOKEN_REQUIRED flag is gone; the service token is checked below



# T-1190 (replaces T-1189's dead-flag check): every write route of ideas, trades and server needs the service token.
# The flag MARKETMIND_API_TOKEN_REQUIRED that no code read is deleted; the contract is now the real token: compose mounts
# the token folder read-only into the web server and every core service that writes to another, ai does not get it, the
# three write services install the guard, and the runners create the token file once.
DEAD_FLAG = "MARKETMIND_API_TOKEN_REQUIRED"
TOKEN_ENV = "MARKETMIND_SERVICE_TOKEN_FILE"
TOKEN_HOLDERS = {s["name"] for s in SERVICES if s["tier"] == 1}   # every always-on service; never on-demand ai
GUARDED_APPS = {"ideas": "core/ideas/api.py", "trades": "core/trades/api.py", "broker": "core/broker/src/app_factory.py",
                "collector": "core/collector/service.py"}   # T-2502: POST /leases; T-2528: POST /ticks/latest, /ticks/stream
CODE_SUFFIXES = {".py", ".js", ".jsx", ".mjs", ".ts", ".tsx", ".sh", ".ps1", ".yaml", ".yml"}
CODE_SKIP = {"node_modules", ".venv", "venv", "__pycache__", ".next", "local-data"}


def test_dead_token_flag_is_gone_everywhere():
    found = []
    for base in ("core", "ai", "scripts", "deploy"):
        for path in (ROOT / base).rglob("*"):
            rel = path.relative_to(ROOT)
            if path.suffix in CODE_SUFFIXES and path.is_file() and not CODE_SKIP & set(rel.parts):
                if DEAD_FLAG in path.read_text(encoding="utf-8", errors="replace"):
                    found.append(rel.as_posix())
    assert not found, f"{DEAD_FLAG} was never read by any code (T-1189); T-1190 deleted it: {found}"


def test_service_token_is_mounted_read_only_into_exactly_the_writers():
    services = load_compose()["services"]
    holders = set()
    for name, service in services.items():
        env = service.get("environment") or {}
        mounts = [m for m in service.get("volumes", []) if m.get("target") == "/run/marketmind"]
        if TOKEN_ENV in env or mounts:
            holders.add(name)
            assert env[TOKEN_ENV] == "/run/marketmind/service-token", name
            assert len(mounts) == 1 and mounts[0]["read_only"] is True, name
            assert mounts[0]["source"].endswith("}/secrets"), name
    assert holders == TOKEN_HOLDERS, "ai only reads core; it must never get the write token"
    assert services["web"]["group_add"] == ["10001"]   # the client (uid 1000) reads the 0640 file on Linux hosts


def test_the_write_services_install_the_guard():
    for service, path in GUARDED_APPS.items():
        text = (ROOT / path).read_text(encoding="utf-8")
        assert f"install_service_token_guard(app, '{service}')" in text, path
    guard = (ROOT / "core/shared/observability/service_token.py").read_text(encoding="utf-8")
    assert "hmac.compare_digest" in guard and "status_code=401" in guard and TOKEN_ENV in guard


def test_runner_creates_the_token_once_and_never_shows_it():
    ps1 = DOCKER_RUNNER.read_text(encoding="utf-8")
    assert "'secrets'" in ps1 and r"secrets\service-token" in ps1 and "RandomNumberGenerator" in ps1
    # T-3415: one helper creates each token once (never replaces an existing one); the telemetry token beside it
    assert "New-MmTokenFile -Path $serviceTokenFile" in ps1 and r"telemetry\telemetry-token" in ps1
    assert "if ((Test-Path -LiteralPath $Path) -and (Get-Item -LiteralPath $Path).Length -gt 0) { return }" in ps1
    assert "(not shown)" in ps1
    assert not re.search(r"(Write-Host|echo)[^\r\n]*\$tokenText", ps1)


def test_kite_credentials_use_writable_persistent_server_state():
    config = load_compose()
    server = config["services"]["broker"]

    assert server["read_only"] is True
    # T-946: the Kite env file stays on the D: bind (server-state), mounted outside the data volume: the server writes it
    # with an atomic rename, which a single-file bind mount cannot take
    assert server["environment"]["SERVER_KITE_ENV_FILE"] == \
        "/var/lib/core/server-kite/.env.local"
    kite = next(mount for mount in server["volumes"] if mount["target"] == "/var/lib/core/server-kite")
    assert kite["type"] == "bind" and kite["source"].endswith("/server-state") and not kite.get("read_only")
    assert any(mount["target"] == "/opt/core/server/data" for mount in server["volumes"])


def test_candle_cache_uses_writable_persistent_volume_in_read_only_server():
    config = load_compose()
    server = config["services"]["broker"]
    dockerfile = config["x-python-defaults"]["build"]["dockerfile_inline"]

    assert server["read_only"] is True
    assert any(mount["target"] == "/opt/core/server/data/zerodha" and   # T-946: the candle cache volume
               mount["source"] == "server-candles" and not mount.get("read_only") for mount in server["volumes"])
    assert "/opt/core/server/data/zerodha" in dockerfile
    assert "chown -R 10001:10001 /var/lib/core /opt/core/server/data" in dockerfile


def test_insight_data_gets_only_a_read_only_kite_session_volume():
    config = load_compose()
    server = config["services"]["broker"]
    insight = config["services"]["market-data"]
    session_mount = next(mount for mount in server["volumes"]
                         if mount["target"] == "/var/lib/core/insight-session")
    insight_mount = next(mount for mount in insight["volumes"]
                         if mount["target"] == "/var/lib/core/insight-session")
    assert session_mount["type"] == "volume" and session_mount["source"] == "kite-session-state"
    assert insight_mount["source"] == session_mount["source"]
    assert insight_mount["read_only"] is True
    assert server["environment"]["INSIGHT_KITE_SESSION_FILE"] == "/var/lib/core/insight-session/session.env"
    assert insight["environment"]["SERVER_KITE_ENV_FILE"] == "/var/lib/core/insight-session/session.env"
    assert all(mount["target"] != "/opt/core/server/data" for mount in insight["volumes"])


def test_idea_scanner_can_read_the_shared_session_without_access_to_server_state():
    services = load_compose()["services"]
    orch = services["ideas"]
    mounts = {mount["target"]: mount for mount in orch["volumes"]}
    assert orch["environment"]["SERVER_KITE_ENV_FILE"] == "/var/lib/core/insight-session/session.env"
    assert mounts["/var/lib/core/insight-session"]["read_only"] is True
    assert mounts["/var/lib/core/insight-session"]["source"] == "kite-session-state"
    assert "/opt/core/server/data" not in mounts
    assert "kite-egress" in orch["networks"]


def test_personal_levels_use_the_configured_internal_orchestrator_address():
    services = load_compose()["services"]
    assert services["trades"]["environment"]["ORCHESTRATOR_API_BASE_URL"] == "http://ideas:8001"


def test_all_core_gateway_readers_have_the_addresses_their_source_consumes():
    services = load_compose()["services"]
    for name in ("broker", "ideas", "collector"):
        assert services[name]["environment"]["INSIGHT_DATA_BASE_URL"] == "http://market-data:8004"
    assert services["broker"]["environment"]["ORCHESTRATOR_API_BASE_URL"] == "http://ideas:8001"
    assert services["trades"]["environment"]["APPROVAL_INBOX_URL"] == "http://ideas:8001/api/ideas/inbox/events"


def test_all_broker_readers_share_one_writable_limiter_directory():
    services = load_compose()["services"]
    sources = set()
    for name in ("broker", "ideas", "market-data", "collector"):
        service = services[name]
        target = service["environment"]["MM_KITE_LIMITER_DIR"]
        mount = next(mount for mount in service["volumes"] if mount["target"] == target)
        assert not mount.get("read_only", False)
        sources.add(mount["source"])
    assert len(sources) == 1


def test_signal_engine_is_private_and_persists_its_spool_on_the_windows_host():
    config = load_compose()
    service = config["services"]["collector"]
    mounts = {mount["target"]: mount for mount in service["volumes"]}

    assert service["command"] == ["python", "-m", "collector"]
    assert "ports" not in service
    assert mounts["/opt/core/replay_lab/data"]["source"] == "replay-data"   # T-946: the replay volume
    assert mounts["/var/lib/core/insight-data"]["read_only"] is True
    assert mounts["/var/lib/core/insight-session"]["read_only"] is True
    assert service["environment"]["MM_SIGNAL_DATA_DIR"] == "/opt/core/replay_lab/data/market_minds"
    assert service["environment"]["MM_SIGNAL_ENGINE"] == "${MM_SIGNAL_ENGINE:-${MIA_SIGNAL_ENGINE:-}}"
    assert service["environment"]["MM_SIGNAL_ENGINE_CONFIG"] == \
        "${MM_SIGNAL_ENGINE_CONFIG:-${MIA_SIGNAL_ENGINE_CONFIG:-}}"
    # T-2123 / T-2067: liveness; capture-down (/health 503) is an alert, never a restart
    assert service["healthcheck"]["test"][-1].endswith("127.0.0.1:8005/health/live', timeout=3)")


def test_signal_engine_image_installs_its_locked_streaming_stack():
    service = load_compose()["services"]["collector"]
    build = service["build"]
    dockerfile = build["dockerfile_inline"]

    assert service["image"] == "marketmind/collector:${MARKETMIND_IMAGE_TAG:-prod}"  # T-759, T-1201
    assert build["context"] == "${MARKETMIND_FEED_CONTEXT:?Run Run-Docker.ps1 -Action feed-up first}"   # T-2123: own context
    assert "COPY requirements/runtime.lock.txt /tmp/runtime.lock.txt" in dockerfile
    assert "COPY requirements/signal-engine.optional.txt /tmp/signal-engine.optional.txt" in dockerfile
    assert "-c /tmp/runtime.lock.txt -r /tmp/signal-engine.optional.txt" in dockerfile
    assert "import pyarrow, polars, duckdb, numba" in dockerfile


def test_kite_redirect_url_is_configured_per_host_and_never_committed():
    """T-760 (C-02): the callback registered with Kite differs per host (laptop tailnet name, cloud VM tailnet name).
    Compose takes it from the runner; no machine name is committed, and an unset value reaches Settings as
    NOT CONFIGURED instead of another machine's address."""
    client = load_compose()["services"]["web"]
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")

    assert client["environment"]["MARKETMIND_KITE_REDIRECT_URL"] == "${MARKETMIND_KITE_REDIRECT_URL:-}"
    assert client["environment"]["MARKETMIND_ROLE"] == "${MARKETMIND_ROLE:-}"
    assert "[ValidateSet('', 'live', 'dev')]" in runner
    assert "$env:MARKETMIND_ROLE = $resolvedRole" in runner   # T-917: resolved on the host, see below
    assert "[string]$KiteRedirectUrl" in runner
    assert "$env:MARKETMIND_KITE_REDIRECT_URL" in runner
    for text in (COMPOSE.read_text(encoding="utf-8"), runner):
        assert ".ts.net" not in text and "laptop-" not in text


def test_windows_client_image_includes_shared_orchestrator_module_and_build_urls():
    build = load_compose()["services"]["web"]["build"]
    dockerfile = build["dockerfile_inline"]

    assert build["context"].endswith("/core")
    assert "COPY web/package.json web/package-lock.json ./" in dockerfile
    assert "COPY web/ ./" in dockerfile
    assert "COPY config/ /opt/core/config/" in dockerfile
    assert "COPY --from=build --chown=node:node /opt/core/config /opt/core/config" in dockerfile
    assert "orchestrator/dashboard" not in dockerfile   # T-1745: the Desk's shared logic is inside web/ (lib/desk-logic)
    assert "SERVER_INTERNAL_URL=$${SERVER_INTERNAL_URL}" in dockerfile
    assert "ORCHESTRATOR_INTERNAL_URL=$${ORCHESTRATOR_INTERNAL_URL}" in dockerfile
    assert "TRACKER_INTERNAL_URL=$${TRACKER_INTERNAL_URL}" in dockerfile


def test_windows_runner_archives_only_committed_source_and_never_deletes_volumes():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    assert "git archive" in runner
    assert "HEAD" in runner
    assert "docker compose" in runner
    assert "down -v" not in runner


def test_local_data_directory_is_git_ignored_and_documented_for_windows_storage():
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    architecture = (ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")   # T-2529: the data root is in section 6
    assert "/local-data/" in gitignore
    assert "D:\\MarketMind\\local-data" in architecture   # T-2529: the live checkout moved from C:\DONOTDELETE


def test_windows_runner_packages_only_board_and_ux_review_documents():
    # T-1025: the runtime-doc rules live in the one context list both runners read
    runner = (DOCKER_RUNNER.parent / "context-paths.txt").read_text(encoding="utf-8")
    dockerfile = load_compose()["services"]["web"]["build"]["dockerfile_inline"]

    assert "BOARD" not in runner   # T-2358: the server reads the live board from the docs bind, not an image
    assert "^docs/designs/ux-register\\.json$" in runner
    assert "^docs/designs/[^/]+\\.md$" in runner
    assert "design-system/tokens\\.json" in runner
    assert "'^docs/designs/screens" not in runner
    # T-2311: the web image takes no docs (the server image carries the board, the source stage the rest)
    assert "COPY docs/" not in dockerfile and "/opt/core/docs" not in dockerfile


def test_client_cache_mount_is_the_running_apps_next_cache():
    """T-760 (C-02): the writable cache mount must be the app's own .next/cache (the container root is read-only);
    it used to target /app/.next/cache, a path the app never uses."""
    client = load_compose()["services"]["web"]
    runtime = client["build"]["dockerfile_inline"].split("AS runtime", 1)[1]
    workdir = re.search(r"^\s*WORKDIR\s+(\S+)", runtime, re.M).group(1)
    targets = [mount["target"] for mount in client["volumes"]]
    assert sorted(targets) == sorted([f"{workdir}/.next/cache", "/run/marketmind"])   # T-1190: + the read-only service token folder


def test_scheduler_runs_the_timer_jobs_privately_with_capped_resources():
    """T-762 (C-04): Docker mode had no timers, so batches, the F&O ban list and the recorder never ran."""
    scheduler = load_compose()["services"]["jobs"]
    assert scheduler["command"] == ["python", "-m", "jobs.loop"]
    assert "ports" not in scheduler
    assert set(scheduler["networks"]) == {"backend", "kite-egress"}
    assert scheduler["mem_limit"] and scheduler["cpus"]
    mounts = {mount["target"]: mount for mount in scheduler["volumes"]}
    for target in ("/opt/core/replay_lab/data", "/var/lib/core/jobs", "/var/lib/core/insight-data", "/var/lib/core/kite-limiter"):
        assert not mounts[target].get("read_only"), target
    for target in ("/var/lib/core/insight-session", "/var/lib/core/orchestrator", "/opt/core/orchestrator/data"):
        assert mounts[target]["read_only"] is True, target   # T-1640: the ideas store is only read
    env = scheduler["environment"]
    assert env["BATCH_SCHEDULER_STATE"].startswith("/var/lib/core/jobs/")   # T-1640: the jobs-owned volume
    assert env["MARKET_EVENTS_BAN_PUSH_URL"] == "http://ideas:8001/api/ideas/ban-list"
    assert env["SCHEDULER_ORCHESTRATOR_URL"] == "http://ideas:8001"
    assert "127.0.0.1" not in str(env) and "localhost" not in str(env)


def test_t1602_every_quote_tape_service_gets_the_one_folder_variable_and_its_volume():
    """T-1602: 23 Oct the nightly paper ledger and alert review (jobs) saw no quote tape although it was on disk: the
    reader's variable was set per service and the jobs service lacked it. One anchor, one variable, the volume mounted."""
    compose = load_compose()
    folder = compose["x-quote-tape-dir"]
    assert COMPOSE.read_text(encoding="utf-8").count(folder) == 1   # the path is written once (the anchor)
    source = (ROOT / "core" / "quote_tape.py").read_text(encoding="utf-8")
    assert 'TAPE_DIR_ENV = "MM_QUOTE_TAPE_DIR"' in source           # the variable the code reads
    services = compose["services"]
    users = {name for name, s in services.items() if "MM_QUOTE_TAPE_DIR" in (s.get("environment") or {})}
    # ideas (desk tape writer + closed-market reader), market-data (option tape writer), jobs (nightly readers)
    assert users == {"ideas", "market-data", "jobs"}
    for name in users:
        assert services[name]["environment"]["MM_QUOTE_TAPE_DIR"] == folder, name
        mounts = [m for m in services[name]["volumes"] if isinstance(m, dict) and m.get("source") == "replay-data"]
        assert any(folder.startswith(m["target"].rstrip("/") + "/") and not m.get("read_only") for m in mounts), name
    retired = ("ORCH_QUOTE_TAPE_DIR", "INSIGHT_QUOTE_TAPE_DIR")
    for path in [COMPOSE, *(p for p in (ROOT / "core").rglob("*.py") if "node_modules" not in p.parts)]:
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert not any(name in text for name in retired), path


def test_orchestrator_default_data_path_is_its_persistent_state():
    """T-762: market events and other orchestrator/data defaults were read-only in the image. T-1640: ideas owns
    the store (read-write); jobs reads it read-only and writes its market events into its own volume."""
    services = load_compose()["services"]
    for name in ("ideas", "jobs"):
        mounts = {mount["target"]: mount for mount in services[name]["volumes"]}
        assert mounts["/opt/core/orchestrator/data"]["source"] == "orchestrator-state"   # T-946: the same volume
        assert bool(mounts["/opt/core/orchestrator/data"].get("read_only")) is (name == "jobs"), name
    assert services["jobs"]["environment"]["MARKET_EVENTS_DIR"].startswith("/var/lib/core/jobs/")


def test_python_services_send_telemetry_to_the_orchestrator_collector():
    """T-770: the default http://127.0.0.1:8001 is each container itself, so Operations only saw the Orchestrator."""
    services = load_compose()["services"]
    for name, service in services.items():
        if name in NOT_MIA_PYTHON:
            continue
        assert service["environment"]["MARKET_TELEMETRY_URL"] == "http://ideas:8001/api/ideas/operations/events", name


def test_python_services_receive_the_build_commit_for_provenance():
    services = load_compose()["services"]
    for name, service in services.items():
        if name != "web":   # web requires the stamp (its own check); ai carries it too
            assert service["environment"]["MARKETMIND_BUILD_SHA"] == "${MARKETMIND_BUILD_SHA:-}", name


def test_t795_aiad_is_private_reaches_only_host_ollama_and_its_token_is_a_read_only_file():
    """T-795 (owner 15 Oct): ai runs on the private compose network, never published; only its service routes accept
    the name 'ai'; Ollama is the host's (GPU); the client token is a machine-only file, never in the compose file."""
    config = load_compose()
    services, networks = config["services"], config["networks"]
    ai = services["ai"]
    assert "ports" not in ai and "expose" not in ai
    assert set(ai["networks"]) == {"backend", "ollama-egress"} and networks["backend"]["internal"] is True
    env = ai["environment"]
    assert env["AI_SERVICE_HOST"] == "ai" and env["AI_BIND_HOST"] == "0.0.0.0"
    assert env["AI_OLLAMA_URL"] == "http://host.docker.internal:11434" and env["AI_OLLAMA_DOCKER_HOST"] == "1"
    assert env["AI_ANALYSIS_PROVIDERS"] == "local"                       # no cloud CLI provider in the container
    # T-1881: the evidence intake and market explain reach core's ideas service over backend (the default
    # 127.0.0.1:8001 is the ai container itself: every intake run was DEGRADED, "core is not reachable")
    assert env["AI_CORE_URL"] == "http://ideas:8001" and "backend" in services["ideas"]["networks"]
    # T-2775: the news tagger's stock names come from market-data's Kite instrument list (read-only GET, backend)
    assert env["AI_MARKET_DATA_URL"] == "http://market-data:8004" and "backend" in services["market-data"]["networks"]
    assert ai["read_only"] is True and ai["cap_drop"] == ["ALL"] and ai["user"] == "10001:10001"
    assert {m["target"]: m["source"] for m in ai["volumes"]}["/var/lib/ai"] == "aiad-state"   # T-946: a volume
    gpu = ai["deploy"]["resources"]["reservations"]["devices"]
    assert gpu == [{"driver": "nvidia", "count": "all", "capabilities": ["gpu"]}]   # VRAM read for GPU-only admission
    for name in ("ideas", "broker"):
        svc = services[name]
        assert svc["environment"]["AI_URL"] == "http://ai:8766"
        assert svc["environment"]["AI_CLIENT_TOKEN_FILE"] == "/run/ai/client-token"
        mount = {m["target"]: m for m in svc["volumes"]}["/run/ai"]
        assert mount["source"].endswith("/aiad-client") and mount["read_only"] is True
    assert "AI_CLIENT_TOKEN:" not in COMPOSE.read_text(encoding="utf-8")   # never a token value in the compose file
    # T-1206: jobs reads the token for the knowledge-intake request only, by its own variable, so the idea validation
    # in jobs stays off (T-1540: AI_CLIENT_TOKEN_FILE stays unset there)
    jobs = services["jobs"]
    assert jobs["environment"]["SCHEDULER_AI_TOKEN_FILE"] == "/run/ai/client-token"
    assert "AI_CLIENT_TOKEN_FILE" not in jobs["environment"]
    mount = {m["target"]: m for m in jobs["volumes"]}["/run/ai"]
    assert mount["source"].endswith("/aiad-client") and mount["read_only"] is True


def test_t795_the_token_action_writes_the_file_and_never_prints_the_token():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    action = runner.split("if ($Action -eq 'aiad-token')", 1)[1].split("switch ($Action)", 1)[0]
    assert r"aiad-client\client-token" in action and "WriteAllText($tokenFile, $token)" in action
    assert "Write-Host $token" not in action and "Write-Output $token" not in action and "$token |" not in action
    assert "Test-Path -LiteralPath $tokenFile" in action                   # never silently replaces a working token


def test_t764_snapshot_runs_inside_docker_and_proves_itself_with_a_restore_drill():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    action = runner.split("if ($Action -eq 'snapshot')", 1)[1].split("if ($Action -eq 'aiad-token')", 1)[0]
    assert "'run', '--rm', '--no-deps'" in action and "data_backup.snapshot" in action      # same VM as the writers
    assert "snapshot --source /data" in action and "drill --backup" in action
    assert ".Replace('', " not in runner and ".Replace('\\', '/')" in action   # an empty pattern throws at run time
    removes = [line for line in action.splitlines() if "Remove-Item" in line]
    assert removes == ["        Remove-Item -LiteralPath $scratch -Recurse -Force   # only the drill's own temporary restored copy"]
    assert action.index("$drillExit -ne 0") < action.index("Remove-Item")                    # a failed drill keeps its copy


def test_t814_nightly_snapshot_reuses_the_running_image_and_never_deletes():
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    action = runner.split("if ($Action -eq 'snapshot')", 1)[1].split("if ($Action -eq 'aiad-token')", 1)[0]
    assert "[switch]$NoBuild" in runner and "if (-not $NoBuild) {" in action
    assert action.index("if (-not $NoBuild) {") < action.index("build ideas")         # the build is skippable
    docker_dir = DOCKER_RUNNER.parent
    nightly = (docker_dir / "Nightly-Snapshot.ps1").read_text(encoding="utf-8")
    assert "-Action snapshot -NoBuild" in nightly and "nightly.jsonl" in nightly
    # ok only from files on disk: COMPLETE + DRILL_OK (written after a passed drill) + no drill copy left; the child's exit
    # code is recorded but not trusted (PowerShell 5.1 + docker stderr gave exit 1 on a good run, 15 Oct 22:00)
    assert "ok = $complete -and ($drillLeft.Count -eq 0)" in nightly and '\\DRILL_OK"' in nightly
    assert "verified by a restore drill" not in nightly
    marker = action.index("DRILL_OK")
    assert action.index("$drillExit -ne 0") < marker and action.index("Remove-Item") < marker   # only after a passed drill
    for word in ("Remove-Item", "rmdir", "del ", "prune", "place_order", "Kite"):
        assert word not in nightly.split("#>", 1)[1], word                                    # copy-only, no broker
    installer = (docker_dir / "Install-NightlySnapshot.ps1").read_text(encoding="utf-8")
    assert "Nightly-Snapshot.ps1" in installer and "New-ScheduledTaskTrigger -Daily" in installer
    assert "-StartWhenAvailable" in installer and "MultipleInstances IgnoreNew" in installer
    assert "RunLevel Highest" not in installer and "-User SYSTEM" not in installer            # current user, no elevation


def test_t912_machine_role_is_resolved_on_the_host_and_survives_a_redeploy():
    """T-917 (owner 17 Oct: Settings on the live PC showed "Machine role not set"). Inside a container the hostname is
    the container id and local-data/live-machines.txt is not in the client image, so the client's own fallback can never
    match; and a deploy without -MachineRole handed Compose an empty role. Run-Docker.ps1 now resolves the role on the
    host in this order: -MachineRole (saved under local-data, outside Git, like the Kite redirect URL) > the saved
    role > this computer's name listed in local-data/live-machines.txt (T-3505: on the machine, outside Git) > not set."""
    runner = DOCKER_RUNNER.read_text(encoding="utf-8")
    block = runner[runner.index("T-917"):runner.index("$env:MARKETMIND_ROLE = $resolvedRole")]
    assert "$roleFile = Join-Path $dataRoot 'machine-role'" in block
    assert "if ($MachineRole) { Set-Content -LiteralPath $roleFile -Value $MachineRole -NoNewline }" in block
    order = [block.index(s) for s in ("$resolvedRole = $MachineRole", "Get-Content -LiteralPath $roleFile",
                                      r"local-data\live-machines.txt", "$env:COMPUTERNAME")]
    assert order == sorted(order)
    assert "$savedRole -in @('live', 'dev')" in block              # a damaged file never yields a third role
    assert runner.index("$dataRoot = (Resolve-Path") < runner.index("$roleFile")
    assert "$env:MARKETMIND_ROLE = $MachineRole" not in runner      # the old per-run value, lost on every redeploy
