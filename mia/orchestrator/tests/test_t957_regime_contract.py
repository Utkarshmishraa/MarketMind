"""T-957: the Orchestrator owns the market regime; the server reads it from GET /api/orchestrator/market/regime.

Contract (provider side): the live endpoint keeps returning every field of the shared fixture
mia/tests/fixtures/t957_orchestrator_market_regime.json with the same JSON type. The server's consumer test parses the
same fixture, so a rename on either side fails one of the two tests.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from orchestrator import market_status
from orchestrator.api import create_app
from orchestrator.storage import Repository
from orchestrator.tests.test_runtime import make_settings

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "t957_orchestrator_market_regime.json"
AFTER_CLOSE = datetime(2026, 10, 6, 12, 14, tzinfo=timezone.utc)   # Tue 17:44 IST


def _fixed_clock(monkeypatch, now):
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now
    monkeypatch.setattr(market_status, "datetime", Fixed)


def test_regime_endpoint_returns_every_field_server_reads(tmp_path, monkeypatch):
    expected = {k: v for k, v in json.loads(FIXTURE.read_text(encoding="utf-8")).items() if not k.startswith("_")}
    repo = Repository(tmp_path / "o.sqlite3")
    repo.initialize()
    repo.save_regime_snapshot({"instrument": "NIFTY", "regime": "TRENDING_BULLISH", "confidence": "STRONG",
                               "trend_score": 3, "volatility_category": "HIGH"})   # SIMULATED snapshot
    _fixed_clock(monkeypatch, AFTER_CLOSE)
    with TestClient(create_app(make_settings(tmp_path / "o.sqlite3"), repo)) as client:
        body = client.get("/api/orchestrator/market/regime").json()
    for key, sample in expected.items():
        assert key in body, key
        assert isinstance(body[key], type(sample)), (key, body[key])
    assert body["regime"] == "TRENDING_BULLISH" and body["volatility_category"] == "HIGH"
    assert body["status"] == "CLOSED" and body["as_of"]


def test_regime_endpoint_without_a_snapshot_is_unavailable_with_a_reason(tmp_path):
    repo = Repository(tmp_path / "o.sqlite3")
    repo.initialize()
    with TestClient(create_app(make_settings(tmp_path / "o.sqlite3"), repo)) as client:
        body = client.get("/api/orchestrator/market/regime").json()
    assert body["status"] == "UNAVAILABLE" and body["reason"] and "regime" not in body
