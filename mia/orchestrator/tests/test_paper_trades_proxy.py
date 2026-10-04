"""MIA-T-101: the paper-trades proxy must use the loaded configuration, not the optional argument."""
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from orchestrator import api
from orchestrator.tests.test_runtime import make_settings


def test_paper_trades_works_when_app_is_built_with_default_settings(monkeypatch, tmp_path: Path):
    settings = replace(make_settings(tmp_path / "o.sqlite3", insight=False), trade_tracker_url="http://127.0.0.1:9")
    monkeypatch.setattr(api, "load_settings", lambda: settings)
    with TestClient(api.create_app()) as client:  # production path: no settings argument
        response = client.get("/api/orchestrator/paper-trades?limit=5")
    assert response.status_code == 200
    assert response.json()["status"] == "TRADE_TRACKER_UNAVAILABLE"
