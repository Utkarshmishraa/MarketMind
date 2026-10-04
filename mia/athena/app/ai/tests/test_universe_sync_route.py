"""Verify the /tickers/universe/sync endpoint and TickerScanStatusDTO completeness."""
import os
import tempfile

import pytest

_tmp = tempfile.mktemp(suffix=".db")
os.environ.setdefault("DB_PATH", _tmp)

from src.app_factory import create_app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="module")
def client():
    app = create_app()
    return TestClient(app)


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
