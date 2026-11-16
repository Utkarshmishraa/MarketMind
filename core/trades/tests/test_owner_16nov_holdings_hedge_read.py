"""Owner 16 Nov 2026 (hedges for holdings on Ideas): the trades service tells Ideas which holdings are already protected
by the one protective-hedge rule (trades.hedges.find), so a hedge is never suggested twice.
Fails on the old code: no such read existed (trades.holdings_hedges). Every value is SIMULATED; no Kite, no orders."""
from __future__ import annotations

from datetime import datetime, timezone

from trades.holdings_hedges import hedge_read

NOW = datetime(2026, 11, 10, 6, 0, tzinfo=timezone.utc)


def _put(pid, root, qty, account=None):
    row = {"id": pid, "status": "OPEN", "kind": "OPTION", "underlying": root, "tradingsymbol": f"{root}26NOV950PE",
           "side": "BUY", "quantity": qty, "strike": 950.0, "option_type": "PE"}
    return {**row, "account": account} if account else row


def test_a_holding_covered_by_a_long_put_is_marked_hedged_and_others_are_not():
    rows = [{"symbol": "ABC", "quantity": 250, "avgPrice": 900.0, "ltp": 1000.0},
            {"symbol": "XYZ", "quantity": 100, "avgPrice": 50.0, "ltp": 55.0}]
    out = hedge_read(rows, [_put("p1", "ABC", 250)], NOW)
    by = {h["symbol"]: h for h in out["holdings"]}
    assert out["state"] == "OK"
    assert by["ABC"]["hedged"] is True and "ABC26NOV950PE" in by["ABC"]["hedge"]
    assert by["XYZ"]["hedged"] is False and by["XYZ"]["avg_price"] == 50.0 and by["XYZ"]["ltp"] == 55.0


def test_a_partly_covered_holding_or_a_tracked_accounts_put_does_not_count():
    rows = [{"symbol": "ABC", "quantity": 250, "avgPrice": 900.0, "ltp": 1000.0}]
    assert hedge_read(rows, [_put("p1", "ABC", 125)], NOW)["holdings"][0]["hedged"] is False
    assert hedge_read(rows, [_put("p1", "ABC", 250, account={"id": "b"})], NOW)["holdings"][0]["hedged"] is False


def test_a_failed_holdings_read_is_said_never_an_empty_book():
    out = hedge_read(None, [], NOW, "HTTP 503")
    assert out["state"] == "NOT_READ" and "HTTP 503" in out["reason"] and out["holdings"] == []
