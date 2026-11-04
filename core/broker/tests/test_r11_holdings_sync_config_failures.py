"""R11-24 (T-2719): holdings sync and the broker-accounts file say their failed steps in the log (error type only)
instead of a silent pass; the outcome is unchanged."""

from __future__ import annotations

import json
import logging

from src.services import broker_config_service as cfg
from src.services import holdings_sync_service as svc


class _Boom(RuntimeError):
    pass


def test_unreadable_previous_snapshot_is_logged_and_the_sync_still_writes(monkeypatch, tmp_path, caplog):
    monkeypatch.setitem(svc._SYNC_CACHE, "result", None)
    monkeypatch.setitem(svc._SYNC_CACHE, "at", 0)
    monkeypatch.setattr(svc.broker_config_service, "list_accounts", lambda: [])
    monkeypatch.setattr(svc.broker_config_service, "get_active_account", lambda: None)
    monkeypatch.setattr("src.services.kite_auth_service.get_status", lambda: {"connected": True})
    monkeypatch.setattr(svc, "_try_kite_api_direct", lambda: ([{"symbol": "ABC", "avgPrice": 10.0, "quantity": 1}], "kite_api"))
    snap = tmp_path / "holdings_snapshot.json"
    snap.write_text("{broken", encoding="utf-8")
    monkeypatch.setattr(svc, "_HOLDINGS_SNAPSHOT", snap)
    monkeypatch.setattr(svc, "_CANDLE_DIR", tmp_path)
    caplog.set_level(logging.WARNING, logger=svc.__name__)
    out = svc.sync_holdings()
    assert out.get("synced") == 1
    assert "holdings sync: previous snapshot unreadable: JSONDecodeError" in caplog.text
    assert json.loads(snap.read_text(encoding="utf-8"))["mutual_funds"] == []


def test_failed_config_invalid_mark_is_logged(monkeypatch, caplog):
    monkeypatch.setattr(cfg, "_load", lambda: {"accounts": [{"mcpServer": "https://x.example/sse"}]})

    def broken_save(_data):
        raise _Boom("accounts body secret")

    monkeypatch.setattr(cfg, "_save", broken_save)
    caplog.set_level(logging.WARNING, logger=cfg.__name__)
    assert cfg.mark_config_invalid("https://x.example/sse") is None
    assert "broker accounts: marking a config invalid failed: _Boom" in caplog.text
    assert "secret" not in caplog.text
