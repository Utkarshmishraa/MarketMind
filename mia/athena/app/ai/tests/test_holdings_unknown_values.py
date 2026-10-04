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
