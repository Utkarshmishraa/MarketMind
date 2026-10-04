"""Verify the /tickers/universe/sync endpoint and TickerScanStatusDTO completeness."""
import pytest

from fastapi.testclient import TestClient

from src.app_factory import create_app
from src.services import ticker_intelligence_service


@pytest.fixture
def client(tmp_path, monkeypatch):
    # This service caches schema initialization in module state. Give each test
    # its own database and reset the flag so the fixture always creates the
    # ticker_universe table, even when another test initialized a different DB.
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    monkeypatch.setattr(ticker_intelligence_service, "_db_initialized", False)
    ticker_intelligence_service._ensure_db()
    return TestClient(create_app())


def test_universe_sync_route_exists_and_returns_typed_payload(client):
    r = client.post("/tickers/universe/sync?force_refresh=false")
    assert r.status_code == 200, r.text
    body = r.json()
    for field in ("active", "nse", "bse", "sme", "total", "source"):
        assert field in body, f"missing field: {field}"


def test_scan_status_dto_exposes_new_fields(client):
    r = client.get("/tickers/scan/status")
    assert r.status_code == 200, r.text
    body = r.json()
    assert "scanUniverseTickers" in body, "scanUniverseTickers missing from DTO response"
    assert "currentSymbol" in body, "currentSymbol missing from DTO response"
    assert "blockedSymbols" in body, "blockedSymbols missing from DTO response"
