from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from orchestrator.candles import parse_zerodha_candles
from trade_tracker.api import create_app as tracker_app
from trade_tracker.storage import TradeRepository


def test_kite_iso_candles_exclude_all_future_bars():
    now = datetime(2026, 10, 2, 4, 0, tzinfo=timezone.utc)
    rows = [[ts, 100, 101, 99, 100, 10] for ts in (
        "2026-10-02T09:20:00+0530", "2026-10-02T09:30:00+0530",
        "2026-10-02T09:35:00+0530")]
    candles = parse_zerodha_candles(rows, "5m", 5, now)
    assert [c.is_closed for c in candles] == [True, False, False]


@pytest.mark.parametrize("direction", ["CE", "PE"])
def test_bought_option_premium_profit_has_same_sign(tmp_path, direction):
    with TestClient(tracker_app(TradeRepository(tmp_path / "tracker.db"))) as client:
        response = client.post("/api/tracker/trades", json={"direction": direction, "lot_size": 65,
            "state": "CLOSED", "entry_price": 100, "exit_price": 120})
    assert response.json()["trade"]["pnl_points"] == 20


def test_paper_trade_log_requires_the_contract_lot(tmp_path):
    """T-146: no silent 25-lot default (NIFTY's lot is 65), so rupee P&L cannot be understated."""
    with TestClient(tracker_app(TradeRepository(tmp_path / "tracker.db"))) as client:
        assert client.post("/api/tracker/trades", json={"direction": "CE", "state": "OPEN"}).status_code == 422
        assert client.post("/api/tracker/trades", json={"direction": "CE", "lot_size": 0}).status_code == 422
        assert client.post("/api/tracker/trades", json={"direction": "CE", "lot_size": True}).status_code == 422


@pytest.mark.parametrize("token", ["WATCH_CE", "ARMED_PE", "ALERT_CE"])
def test_incomplete_setup_is_not_accepted_as_a_tracked_trade(tmp_path, token):
    with TestClient(tracker_app(TradeRepository(tmp_path / "tracker.db"))) as client:
        response = client.post("/api/trades", json={"decision": token, "risk": {"status": "ALLOWED"}})
        assert response.status_code == 422
        assert client.get("/api/trades/active").json()["items"] == []
