"""T-367: local API writes use a server-only capability token end to end."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_installer_creates_one_persistent_token_for_both_api_stacks():
    installer = (ROOT / "scripts/install-suite.sh").read_text(encoding="utf-8")
    assert "secrets.token_urlsafe(32)" in installer
    assert 'setenv_a MARKETMIND_API_TOKEN "$MARKETMIND_TOKEN"' in installer
    assert 'setenv_file MARKETMIND_API_TOKEN "$api_env" "$MARKETMIND_TOKEN"' in installer
    assert 'setenv_file MARKETMIND_API_TOKEN_REQUIRED "$api_env" 1' in installer
    assert "unset MARKETMIND_TOKEN" in installer


def test_orchestrator_and_athena_install_the_mutation_guard():
    orchestrator = (ROOT / "mia/orchestrator/api.py").read_text(encoding="utf-8")
    athena = (ROOT / "mia/athena/app/ai/src/app_factory.py").read_text(encoding="utf-8")
    assert "install_cross_site_guard(app, require_api_token=True)" in orchestrator
    assert "install_cross_site_guard(app, allowed_origins, require_api_token=True)" in athena
    for unit in ("mia/deploy/systemd/mia-orchestrator.service.in", "mia/deploy/systemd/mia-athena.service.in"):
        assert "Environment=MARKETMIND_API_TOKEN_REQUIRED=1" in (ROOT / unit).read_text(encoding="utf-8")


def test_next_proxy_keeps_token_server_side_and_rejects_headerless_writes():
    middleware = (ROOT / "mia/athena/app/client/middleware.js").read_text(encoding="utf-8")
    assert "a browser origin is required for API writes" in middleware
    assert "process.env.MARKETMIND_API_TOKEN" in middleware
    assert "headers.set('x-marketmind-api-token', apiToken)" in middleware


def test_web_service_loads_the_private_token_environment():
    unit = (ROOT / "deploy/systemd/aiad-web.service.in").read_text(encoding="utf-8")
    assert "EnvironmentFile=-/etc/aiad/aiad.env" in unit


def test_internal_write_callers_forward_the_server_token():
    tracker = (ROOT / "mia/trade_tracker/api.py").read_text(encoding="utf-8")
    telemetry = (ROOT / "mia/market_observability/client.py").read_text(encoding="utf-8")
    launcher = (ROOT / "scripts/marketmind.sh").read_text(encoding="utf-8")
    market_events = (ROOT / "mia/market_events/cli.py").read_text(encoding="utf-8")
    tracker_writes = (ROOT / "mia/trade_tracker/personal_trades.py").read_text(encoding="utf-8")
    assert 'headers = {"X-MarketMind-API-Token": token} if token else {}' in tracker
    assert "headers['X-MarketMind-API-Token'] = token" in telemetry
    assert "headers=headers" in market_events and '"X-MarketMind-API-Token": token' in market_events
    assert "X-MarketMind-API-Token" in tracker_writes
    assert "load_local_api_token" in launcher
