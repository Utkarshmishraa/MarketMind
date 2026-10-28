"""T-1002: the Tracker's quote monitor failing pass after pass (T-1000: every 2 s for days, warnings only) raises one
`worker_failing` incident through the Operations telemetry path, and the first good pass records `worker_recovered`."""
from __future__ import annotations

import asyncio
import time

from fastapi.testclient import TestClient

from trade_tracker.api import create_app
from trade_tracker.storage import TradeRepository


def test_equity_monitor_failing_in_a_row_raises_one_incident_and_recovery_clears_it(tmp_path, monkeypatch):
    import trade_tracker.monitor as monitor
    monkeypatch.setenv("APPROVAL_INBOX_URL", "")
    monkeypatch.setenv("ORCHESTRATOR_API_BASE_URL", "http://127.0.0.1:9")
    # T-2122: PERSONAL_TRADES_ENABLED is deleted; the Kite readers are stubbed instead (no server in unit tests)
    from trade_tracker import order_history, personal_trades

    async def _no_pass(*_a, **_k):
        return None

    async def _beat_only(self):
        while True:
            (getattr(self, "tick_beat", None) or (lambda: None))()
            await asyncio.sleep(30)
    monkeypatch.setattr(personal_trades.PersonalTracker, "session_pass", _no_pass)
    monkeypatch.setattr(personal_trades.PersonalTracker, "offhours_pass", _no_pass)
    monkeypatch.setattr(personal_trades.PersonalTracker, "tick_worker", _beat_only)
    monkeypatch.setattr(order_history.OrderRecorder, "poll_once", _no_pass)
    monkeypatch.setenv("WORKER_INCIDENT_AFTER", "2")
    healthy = {"ok": False}

    async def poll_once(*_a, **_k):
        return None

    async def poll_equity_once(*_a, **_k):
        if not healthy["ok"]:
            raise ConnectionError("orchestrator quotes unreachable")

    monkeypatch.setattr(monitor, "poll_once", poll_once)
    monkeypatch.setattr(monitor, "poll_equity_once", poll_equity_once)
    from market_observability.client import TelemetryClient
    sent = []
    monkeypatch.setattr(TelemetryClient, "emit", lambda self, event, **data: sent.append((event, data)))

    def wait_for(name):
        deadline = time.time() + 10
        while time.time() < deadline and not any(e == name for e, _ in sent):
            time.sleep(0.05)

    app = create_app(TradeRepository(tmp_path / "tracker.sqlite3"))
    with TestClient(app):
        wait_for("worker_failing")
        healthy["ok"] = True
        wait_for("worker_recovered")
    failing = [d for e, d in sent if e == "worker_failing"]
    assert len(failing) == 1, sent
    assert failing[0]["worker"] == "monitor_quotes.equity" and failing[0]["error_class"] == "ConnectionError"
    assert failing[0]["level"] == "ERROR" and failing[0]["consecutive_failures"] == 2
    recovered = [d for e, d in sent if e == "worker_recovered"]
    assert len(recovered) == 1 and recovered[0]["level"] == "INFO"
    assert [d["level"] for e, d in sent if e == "supervisor_started"] == ["INFO"]
