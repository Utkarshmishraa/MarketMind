"""SIMULATED sessions: reconnect must reach every read-only Kite consumer."""
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.candles import Candle, CandleManager
from orchestrator.config import _kite_credentials, current_kite_credentials
from orchestrator.forecast import ForecastEngine
from orchestrator.levels import LevelTracker
from orchestrator.pipeline import run_analysis
from orchestrator.providers import ProviderManager
from orchestrator.replay import fetch_replay_session
from orchestrator.risk import RiskEngine
from orchestrator.storage import Repository
from orchestrator.tests.test_runtime import make_settings


def save_session(path, token="new-token"):
    path.write_text(f'ZERODHA_API_KEY="new-key"\nZERODHA_ACCESS_TOKEN="{token}"\n')


def test_saved_pair_wins_over_stale_environment_and_disconnect(tmp_path, monkeypatch):
    settings = make_settings(tmp_path / "test.db")
    monkeypatch.setenv("ZERODHA_API_KEY", "old-key")
    monkeypatch.setenv("ZERODHA_ACCESS_TOKEN", "old-token")
    save_session(settings.server_kite_env_file)
    assert current_kite_credentials(settings) == ("new-key", "new-token")
    save_session(settings.server_kite_env_file, "rotated-token")
    assert current_kite_credentials(settings) == ("new-key", "rotated-token")
    settings.server_kite_env_file.write_text("UNRELATED_SETTING=true\n")
    assert current_kite_credentials(settings) == (None, None)


def test_incomplete_saved_pair_cannot_mix_with_environment(tmp_path, monkeypatch):
    path = tmp_path / ".env.local"
    path.write_text("ZERODHA_API_KEY=new-key\n")
    monkeypatch.setenv("ZERODHA_ACCESS_TOKEN", "old-token")
    with pytest.raises(ValueError, match="both"):
        _kite_credentials(path)


def test_env_only_and_legacy_session_support(tmp_path, monkeypatch):
    monkeypatch.setenv("ZERODHA_API_KEY", "env-key")
    monkeypatch.setenv("ZERODHA_ACCESS_TOKEN", "env-token")
    path = tmp_path / ".env.local"
    assert _kite_credentials(path) == ("env-key", "env-token")
    path.write_text("export KITE_API_KEY='legacy-key'\nKITE_ACCESS_TOKEN=legacy-token\n")
    assert _kite_credentials(path) == ("legacy-key", "legacy-token")


@pytest.mark.asyncio
async def test_provider_requests_refresh_without_restart(tmp_path):
    settings = make_settings(tmp_path / "test.db")
    save_session(settings.server_kite_env_file)
    seen = []

    def handler(request):
        seen.append((request.url.path, request.headers.get("Authorization")))
        return httpx.Response(200, json={"quotes": {"NSE:INFY": {
            "last_price": 100, "exchange_timestamp": datetime.now(timezone.utc).isoformat(),
            "ohlc": {}}}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        repository = Repository(settings.database_path)
        repository.initialize()
        manager = ProviderManager(settings, repository, client)
        await manager.fetch_zerodha_quotes(["NSE:INFY"])
        save_session(settings.server_kite_env_file, "rotated-token")
        await manager.fetch_zerodha_quotes(["NSE:INFY"])
        settings.server_kite_env_file.write_text("")
        assert manager.zerodha_credentials() == (None, None)
    assert seen == [("/api/market/quotes", None), ("/api/market/quotes", None)]


@pytest.mark.asyncio
async def test_pipeline_uses_current_saved_session(tmp_path):
    settings = make_settings(tmp_path / "test.db")
    save_session(settings.server_kite_env_file)
    with patch("orchestrator.candles.fetch_zerodha_candles", AsyncMock(return_value=[])) as fetch:
        await run_analysis(http_client=None, settings=settings, repo=Repository(settings.database_path),
                           candle_manager=CandleManager(), forecast_engine=ForecastEngine(),
                           risk_engine=RiskEngine(), level_tracker=LevelTracker(), provider_agreement=False)
    assert fetch.await_count >= 1          # the saved session passes the credential gate; insight_data holds Kite
    assert "access_token" not in fetch.call_args.kwargs


@pytest.mark.asyncio
async def test_replay_uses_current_saved_session(tmp_path):
    settings = make_settings(tmp_path / "test.db")
    save_session(settings.server_kite_env_file)
    start = datetime(2020, 1, 2, 3, 45, tzinfo=timezone.utc)
    candle = Candle(start, start + timedelta(minutes=5), 100, 101, 99, 100, 0, True, "5m")
    with patch("orchestrator.candles.fetch_zerodha_candles", AsyncMock(return_value=[candle])) as fetch:
        result = await fetch_replay_session(None, settings, date(2020, 1, 2))
    assert len(result.candles) == 1
    assert "access_token" not in fetch.call_args.kwargs


def test_chart_gateway_observes_reconnect_on_running_app(tmp_path, monkeypatch):
    monkeypatch.setenv("IDEAS_WORKER_ENABLED", "false")
    settings = make_settings(tmp_path / "test.db")
    save_session(settings.server_kite_env_file)
    with patch("orchestrator.candles.fetch_zerodha_candles", AsyncMock(return_value=[])) as fetch:
        with TestClient(create_app(settings)) as client:
            assert client.get("/api/orchestrator/chart-data?symbol=NIFTY").status_code == 200
            save_session(settings.server_kite_env_file, "rotated-token")
            assert client.get("/api/orchestrator/chart-data?symbol=NIFTY").status_code == 200
    assert fetch.await_count == 2 and all("access_token" not in call.kwargs for call in fetch.call_args_list)
