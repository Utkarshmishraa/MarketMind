"""FT-14 (5 Oct): holdings sync works from a connected Kite session without a legacy broker-accounts entry."""
from __future__ import annotations

from src.services import holdings_sync_service as svc


def _no_cache(monkeypatch):
    monkeypatch.setitem(svc._SYNC_CACHE, "result", None)
    monkeypatch.setitem(svc._SYNC_CACHE, "at", 0)


def test_kite_connected_without_legacy_account_syncs_through_the_kite_api(monkeypatch, tmp_path):
    _no_cache(monkeypatch)
    monkeypatch.setattr(svc.broker_config_service, "list_accounts", lambda: [])
    monkeypatch.setattr(svc.broker_config_service, "get_active_account", lambda: None)
    monkeypatch.setattr("src.services.kite_auth_service.get_status", lambda: {"connected": True})
    holdings = [{"symbol": "ABC", "avgPrice": 10.0, "quantity": 1}]
    monkeypatch.setattr(svc, "_try_kite_api_direct", lambda: (holdings, "kite_api"))
    monkeypatch.setattr(svc, "_call_mcp", lambda *a, **k: (_ for _ in ()).throw(AssertionError("MCP must not be called")))
    monkeypatch.setattr(svc, "_HOLDINGS_SNAPSHOT", tmp_path / "holdings_snapshot.json")
    monkeypatch.setattr(svc, "_CANDLE_DIR", tmp_path)
    out = svc.sync_holdings()
    assert out.get("error") in (None, "") and out.get("synced") == 1 and out.get("broker") == "zerodha"


def test_not_connected_and_no_account_still_reports_no_broker_account(monkeypatch):
    _no_cache(monkeypatch)
    monkeypatch.setattr(svc.broker_config_service, "list_accounts", lambda: [])
    monkeypatch.setattr(svc.broker_config_service, "get_active_account", lambda: None)
    monkeypatch.setattr("src.services.kite_auth_service.get_status", lambda: {"connected": False})
    out = svc.sync_holdings()
    assert out["synced"] == 0 and "No broker account configured" in out["error"]
