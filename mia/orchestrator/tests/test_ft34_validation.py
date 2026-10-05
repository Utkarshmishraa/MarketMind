"""FT-34 / FT-24 follow-ups (T-292): wrong status codes and silently ignored parameters on the Orchestrator API."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.tests.test_runtime import make_settings


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("IDEAS_WORKER_ENABLED", "false")
    app = create_app(make_settings(tmp_path / "ft34.db", insight=False))
    with TestClient(app) as test_client:
        monkeypatch.setattr(app.state.providers, "zerodha_credentials", lambda: ("k", "t"), raising=False)
        yield test_client


def test_unknown_watch_instrument_is_404_not_503(client, monkeypatch):
    from orchestrator.watch_market import WatchMarket

    async def empty_catalogue(self):
        return [{"instrument_token": 5, "exchange": "NSE", "symbol": "X"}]
    monkeypatch.setattr(WatchMarket, "catalogue", empty_catalogue)
    assert client.get("/api/orchestrator/watch/chart?instrument_token=1&timeframe=5m").status_code == 404
    assert client.get("/api/orchestrator/watch/related?instrument_token=1").status_code == 404


def test_chart_data_rejects_an_unknown_interval(client):
    assert client.get("/api/orchestrator/chart-data?symbol=NIFTY&interval=zz").status_code == 422


def test_daily_batch_rejects_a_malformed_date(client):
    assert client.post("/api/orchestrator/batch/daily?date=2026-13-45").status_code == 422


def test_operations_events_limit_is_validated(client):
    assert client.get("/api/operations/events?limit=-1").status_code == 422
    assert client.get("/api/operations/events?limit=5").status_code == 200
