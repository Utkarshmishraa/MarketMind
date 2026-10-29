"""T-1813: a closed leg's trade R is computed ONCE (personal_trades.closed_r) and carried by every closed record the
Tracker serves: /personal/closed-trades (analytics) and /personal/positions (the Desk's monitor and, through
/api/orchestrator/personal/closed, its Review card). Before, positions carried no R and the Review card computed its
own from a different stop rule (your stop first, first entry) than the Tracker's (MIA rule stop first, average entry)."""
from __future__ import annotations

from datetime import date, datetime

from trade_tracker.personal_trades import IST

from trade_tracker.personal_rules import R_BASIS, closed_r

from test_personal_net_and_analytics import _closed_pos, _store, tracker  # noqa: F401 - pytest fixture


def test_closed_r_uses_the_mia_stop_at_entry_and_the_average_entry():
    pos = {"side": "BUY", "entry_price": 100.0, "exit_price": 130.0, "quantity": 75,
           "levels_at_entry": {"stop": 90.0}, "user_plan": {"initial_stop": 95.0}}
    r = closed_r(pos, 2000.0)
    assert (r["r_multiple"], r["r_gross"], r["r_stop"], r["r_stop_source"]) == (3.0, 3.0, 90.0, "MIA_RULE")
    assert r["risk_per_unit"] == 10.0 and r["trade_risk"] == 750.0 and r["r_net"] == round(2000 / 750, 2)
    assert r["r_basis"] == R_BASIS


def test_no_stop_leaves_r_unknown_never_zero():
    r = closed_r({"side": "SELL", "entry_price": 100.0, "exit_price": 90.0, "quantity": 50}, 400.0)
    assert r["r_multiple"] is None and r["r_net"] is None and r["risk_per_unit"] is None


def test_positions_and_closed_trades_carry_the_same_r(tracker, monkeypatch):
    pos = _closed_pos("a", levels_at_entry={"stop": 1.0}, levels_requested_at="2026-10-06T04:01:00+00:00")
    _store(tracker, pos)
    now = datetime(2026, 10, 6, 15, 0, tzinfo=IST)
    item = next(i for i in tracker.positions(now=now, status="all")["items"] if i["id"] == "a")
    closed = next(i for i in tracker.closed_trades(date(2026, 10, 6), date(2026, 10, 6))["items"] if i["id"] == "a")
    assert item["r_multiple"] is not None and item["r_basis"] == R_BASIS
    assert (item["r_multiple"], item["r_gross"], item["r_net"]) == (closed["r_multiple"], closed["r_gross"], closed["r_net"])
    assert item["r_stop"] == 1.0 and item["r_stop_source"] == "MIA_RULE" and item["risk_per_unit"] > 0
