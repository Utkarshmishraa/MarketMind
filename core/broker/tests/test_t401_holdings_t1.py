"""T-463 (T-401 MF1, MF2): holdings count T1 and pledged shares; a missing day change is unknown, not 0.
Kite Connect v3 portfolio docs (read 9 Oct 2026, https://kite.trade/docs/connect/v3/portfolio/): `quantity` is the
realised (T+2) quantity, `t1_quantity` the bought-but-undelivered one and `collateral_quantity` the pledged one."""
from src.services.holdings_sync_service import _normalize_holdings

KITE = {"tradingsymbol": "INFY", "quantity": 10, "t1_quantity": 5, "collateral_quantity": 3, "average_price": 1500,
        "last_price": 1520, "pnl": 300, "day_change_percentage": 0.8, "exchange": "NSE", "instrument_token": 408065}


def test_quantity_includes_t1_and_pledged():
    row = _normalize_holdings([KITE], "zerodha")[0]
    assert row["quantity"] == 18 and row["settledQuantity"] == 10 and row["t1Quantity"] == 5
    assert row["pledgedQuantity"] == 3 and row["pnl"] == 300 and row["dayChangePct"] == 0.8


def test_missing_day_change_is_none_and_a_real_zero_stays_zero():
    no_change = {k: v for k, v in KITE.items() if k != "day_change_percentage"}
    assert _normalize_holdings([no_change], "zerodha")[0]["dayChangePct"] is None
    assert _normalize_holdings([{**KITE, "day_change_percentage": 0}], "zerodha")[0]["dayChangePct"] == 0.0


def test_no_t1_field_keeps_the_settled_quantity():
    row = _normalize_holdings([{k: v for k, v in KITE.items() if k != "t1_quantity"}], "zerodha")[0]
    assert row["quantity"] == 13 and row["t1Quantity"] is None


def test_t1438_close_price_gives_the_day_change_when_kite_sent_no_percentage():
    base = {k: v for k, v in KITE.items() if k != "day_change_percentage"}
    assert _normalize_holdings([{**base, "close_price": 1500}], "zerodha")[0]["dayChangePct"] == 1.3333
    assert _normalize_holdings([{**base, "close_price": 0}], "zerodha")[0]["dayChangePct"] is None   # 0 is Kite's "unknown"


def test_t1438_snapshot_round_trip_keeps_an_unknown_day_change_unknown(tmp_path, monkeypatch):
    """Fixture rows only (no live P&L). The snapshot the sync writes holds null for a day change Kite did not send;
    the holdings route used to turn it into 0.0, so Holdings > Today showed Rs 0 / 0.00 % in market hours."""
    import json
    from src.dto.zerodha_dto import HoldingDTO
    from src.services import zerodha_service
    snap = tmp_path / "holdings_snapshot.json"
    snap.write_text(json.dumps({"holdings": [
        {"symbol": "FIXTURE1", "quantity": 10, "avgPrice": 100, "ltp": 110, "pnl": 100, "dayChangePct": None},
        {"symbol": "FIXTURE2", "quantity": 5, "avgPrice": 50, "ltp": 49, "pnl": -5, "dayChangePct": 0},
        {"symbol": "FIXTURE3", "quantity": 5, "avgPrice": 50, "ltp": 51, "pnl": 5, "dayChangePct": -1.5}]}), encoding="utf-8")
    monkeypatch.setattr(zerodha_service, "_snapshot_path", lambda: snap)
    rows = [zerodha_service._normalize_holding(h) for h in zerodha_service._load_snapshot_holdings()]
    assert [r["dayChangePct"] for r in rows] == [None, 0.0, -1.5]
    assert HoldingDTO(**rows[0]).dayChangePct is None


def test_a_wholly_pledged_holding_is_not_zero_shares():
    row = _normalize_holdings([{**KITE, "quantity": 0, "t1_quantity": 0, "collateral_quantity": 58, "pnl": -12042.9}],
                              "zerodha")[0]
    assert row["quantity"] == 58 and row["pledgedQuantity"] == 58 and row["pnl"] == -12042.9
