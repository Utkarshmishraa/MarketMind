"""T-1044 (retire, delete): approve-to-track AT-3 is retired. The Desk approve route is gone (15f643705) and T-2784
deleted the ideas' equity hand-off writer, so nothing posts an equity idea to the Tracker any more. The Tracker's
/api/trades/equity-ideas routes, its equity quote monitor (poll_equity_once, every 2 s in session), the equity store
methods, the equity_setups table definition and the EquityIdea contract are deleted, not aliased; the F&O monitor
(poll_once) stays. Fails on the old code: both routes answered and the monitor, store and contract still had them."""
from __future__ import annotations

import shared.contracts.trades as contracts
from fastapi.testclient import TestClient

from trades import lifecycle, monitor
from trades.api import create_app
from trades.storage import TradeRepository


def test_the_equity_idea_routes_are_gone(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    app = create_app(repo)
    paths = {getattr(route, "path", "") for route in app.routes}
    assert not any("equity-ideas" in path for path in paths), sorted(p for p in paths if "equity" in p)
    assert "/api/trades/active" in paths   # the F&O read stays
    client = TestClient(app)
    assert client.get("/api/trades/equity-ideas/active").status_code == 404
    assert client.post("/api/trades/equity-ideas", json={"idea_id": "eq-1"}).status_code in {404, 405}


def test_the_equity_monitor_store_and_contract_are_gone(tmp_path):
    assert not hasattr(monitor, "poll_equity_once") and not hasattr(monitor, "equity_expired")
    assert not hasattr(monitor, "intraday_end")
    assert hasattr(monitor, "poll_once")   # the F&O monitor stays
    assert not hasattr(lifecycle, "equity_transition") and not hasattr(lifecycle, "equity_quote_problem")
    assert not hasattr(contracts, "EquityIdea")
    for name in ("accept_equity_idea", "tracked_equity_setups", "observe_equity", "equity_monitoring_state",
                 "expire_equity"):
        assert not hasattr(TradeRepository, name), name
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    with repo.connect() as conn:
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='equity_setups'").fetchone() is None
