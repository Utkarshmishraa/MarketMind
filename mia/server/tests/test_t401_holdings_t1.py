"""T-463 (T-401 MF1, MF2): holdings count T1 shares and report pledged ones; a missing day change is unknown, not 0.
Kite Connect v3 portfolio docs (read 9 Oct 2026, https://kite.trade/docs/connect/v3/portfolio/): `quantity` is the
realised (T+2) quantity and `t1_quantity` the bought-but-undelivered quantity."""
from src.services.holdings_sync_service import _normalize_holdings

KITE = {"tradingsymbol": "INFY", "quantity": 10, "t1_quantity": 5, "collateral_quantity": 3, "average_price": 1500,
        "last_price": 1520, "pnl": 300, "day_change_percentage": 0.8, "exchange": "NSE", "instrument_token": 408065}


def test_quantity_includes_t1_and_pledged_is_reported():
    row = _normalize_holdings([KITE], "zerodha")[0]
    assert row["quantity"] == 15 and row["settledQuantity"] == 10 and row["t1Quantity"] == 5
    assert row["pledgedQuantity"] == 3 and row["pnl"] == 300 and row["dayChangePct"] == 0.8


def test_missing_day_change_is_none_and_a_real_zero_stays_zero():
    no_change = {k: v for k, v in KITE.items() if k != "day_change_percentage"}
    assert _normalize_holdings([no_change], "zerodha")[0]["dayChangePct"] is None
    assert _normalize_holdings([{**KITE, "day_change_percentage": 0}], "zerodha")[0]["dayChangePct"] == 0.0


def test_no_t1_field_keeps_the_settled_quantity():
    row = _normalize_holdings([{k: v for k, v in KITE.items() if k != "t1_quantity"}], "zerodha")[0]
    assert row["quantity"] == 10 and row["t1Quantity"] is None
