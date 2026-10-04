"""T-154 (Codex finding): unknown holding numbers stay unknown and make portfolio totals PARTIAL."""
from src.services.holdings_sync_service import _normalize_holdings
from src.services.zerodha_service import _default_analysis


def test_missing_price_and_pnl_stay_unknown_not_zero():
    rows = _normalize_holdings([
        {"tradingsymbol": "AAA", "quantity": 10, "average_price": 100, "last_price": None, "pnl": None},
        {"tradingsymbol": "BBB", "quantity": 5, "average_price": 50, "last_price": 60},
    ], "zerodha")
    aaa, bbb = rows
    assert aaa["ltp"] is None and aaa["pnl"] is None and aaa["dataComplete"] is False
    assert set(aaa["missingFields"]) == {"ltp", "pnl"}
    assert bbb["ltp"] == 60 and bbb["pnl"] == 50 and bbb["dataComplete"] is True


def test_zero_pnl_is_a_real_value_and_totals_flag_partial():
    rows = _normalize_holdings([
        {"tradingsymbol": "AAA", "quantity": 10, "average_price": 100, "last_price": 100, "pnl": 0},
        {"tradingsymbol": "CCC", "quantity": "bad", "average_price": 10, "last_price": 11},
    ], "zerodha")
    assert rows[0]["pnl"] == 0 and rows[0]["dataComplete"] is True
    assert rows[1]["quantity"] is None and rows[1]["dataComplete"] is False
    analysis = _default_analysis(rows)
    assert analysis["valueStatus"] == "PARTIAL" and analysis["incompleteHoldings"] == ["CCC"]


def test_snapshot_round_trip_keeps_unknowns_and_reports_partial(tmp_path, monkeypatch):
    """Review 5 Oct: the production path reads holdings back from the snapshot file."""
    import json
    from src.services import zerodha_service
    snap = tmp_path / "holdings_snapshot.json"
    snap.write_text(json.dumps({"holdings": _normalize_holdings([
        {"tradingsymbol": "AAA", "quantity": 10, "average_price": 100, "last_price": None},
        {"tradingsymbol": "BBB", "quantity": 5, "average_price": 50, "last_price": 60},
    ], "zerodha")}), encoding="utf-8")
    monkeypatch.setattr(zerodha_service, "_snapshot_path", lambda: snap)
    rows = zerodha_service._load_snapshot_holdings()
    assert rows[0]["ltp"] is None and rows[0]["dataComplete"] is False and rows[1]["dataComplete"] is True
    assert _default_analysis(rows)["valueStatus"] == "PARTIAL"
    csv_row = zerodha_service._normalize_holding({"symbol": "CCC", "avgPrice": 10, "ltp": None, "quantity": 3})
    assert csv_row["ltp"] is None and csv_row["pnl"] is None and csv_row["dataComplete"] is False

