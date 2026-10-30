"""T-2389 part 3 (live 30 Oct 10:47 /portfolio: "JPL 6 shares at Rs 1,119.00 . now Rs 1,407.95 . +Rs 1,733.70" the day
after the 6 shares were sold): Kite keeps sold shares in the holding quantity until settlement and reports them as
`used_quantity` ("Quantity sold from the net holding quantity", https://kite.trade/docs/connect/v3/portfolio/, retrieved
2026-10-30). The holdings DTO counted them as held. Fixture rows only, fixed clock. Old code: quantity 6, no sold part."""
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))

from src.dto.zerodha_dto import HoldingDTO  # noqa: E402
from src.services import market_state_service, trade_journal, zerodha_service  # noqa: E402
from src.services.holdings_sync_service import _normalize_holdings  # noqa: E402

JPL = {"tradingsymbol": "JPL", "exchange": "NSE", "instrument_token": 7, "quantity": 6, "t1_quantity": 0,
       "used_quantity": 6, "average_price": 1119.0, "last_price": 1407.95, "pnl": 1733.7, "close_price": 1400.0}


def test_sold_not_settled_shares_are_never_counted_as_held():
    row = _normalize_holdings([JPL], "zerodha")[0]
    assert row["quantity"] == 0.0 and row["soldQuantity"] == 6.0      # old: quantity 6, the sale invisible
    assert row["pnl"] == 0.0                                           # the sale's result is the Trade Tracker's
    partial = _normalize_holdings([{**JPL, "quantity": 10, "used_quantity": 6, "pnl": 2889.5}], "zerodha")[0]
    assert partial["quantity"] == 4.0 and partial["pnl"] == (1407.95 - 1119.0) * 4
    untouched = _normalize_holdings([{k: v for k, v in JPL.items() if k != "used_quantity"}], "zerodha")[0]
    assert untouched["quantity"] == 6.0 and untouched["soldQuantity"] is None and untouched["pnl"] == 1733.7


def test_holdings_dto_says_sold_settles_on_the_next_session(monkeypatch, tmp_path):
    snap = tmp_path / "holdings_snapshot.json"
    snap.write_text(json.dumps({"holdings": _normalize_holdings([JPL], "zerodha")}), encoding="utf-8")
    monkeypatch.setattr(zerodha_service, "_snapshot_path", lambda: snap)
    monkeypatch.setattr(trade_journal, "_now", lambda: datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc))
    monkeypatch.setattr(trade_journal, "last_delivery_sales",
                        lambda: {"JPL": {"day": date(2026, 10, 29), "quantity": 6}})
    rows = [zerodha_service._normalize_holding(h)
            for h in zerodha_service.mark_sold_not_settled(zerodha_service._load_snapshot_holdings())]
    dto = HoldingDTO(**rows[0])
    assert (dto.quantity, dto.soldQuantity, dto.soldSettlesOn) == (0.0, 6.0, "2026-10-30")   # T+1 (Thu -> Fri)
    monkeypatch.setattr(trade_journal, "last_delivery_sales", lambda: {})
    rows = zerodha_service.mark_sold_not_settled(zerodha_service._load_snapshot_holdings())
    assert rows[0]["soldSettlesOn"] is None                            # unknown sale day: no guessed date


T1_MORNING = {**JPL, "used_quantity": 0, "pnl": 1733.7}   # live 30 Oct: Kite's used_quantity 0, the 6 still listed


def _holdings_on(monkeypatch, tmp_path, kite_row, now, sales):
    snap = tmp_path / "holdings_snapshot.json"
    snap.write_text(json.dumps({"holdings": _normalize_holdings([kite_row], "zerodha")}), encoding="utf-8")
    monkeypatch.setattr(zerodha_service, "_snapshot_path", lambda: snap)
    monkeypatch.setattr(trade_journal, "_now", lambda: now)
    monkeypatch.setattr(trade_journal, "last_delivery_sales", lambda: sales)
    return [HoldingDTO(**zerodha_service._normalize_holding(h))
            for h in zerodha_service.mark_sold_not_settled(zerodha_service._load_snapshot_holdings())]


def test_sold_not_settled_comes_from_the_stored_sale_when_kite_reports_used_quantity_0(monkeypatch, tmp_path):
    """T-2389 follow-up (c): on T+1 morning Kite reports used_quantity 0 and still lists the 6 sold shares. The stored
    29 Oct sale of 6 marks them sold (settles 30 Oct), held 0. Old code: held 6, sold 0 ('JPL 6 @ 1,119')."""
    sale = {"JPL": {"day": date(2026, 10, 29), "quantity": 6}}
    (dto,) = _holdings_on(monkeypatch, tmp_path, T1_MORNING, datetime(2026, 10, 30, 4, 30, tzinfo=timezone.utc), sale)
    assert (dto.quantity, dto.soldQuantity, dto.soldSettlesOn, dto.pnl) == (0.0, 6.0, "2026-10-30", 0.0)
    # a holding of 10 with 6 of them sold: 4 held, and the P&L is of the 4 only
    (part,) = _holdings_on(monkeypatch, tmp_path, {**T1_MORNING, "quantity": 10},
                           datetime(2026, 10, 30, 4, 30, tzinfo=timezone.utc), sale)
    assert (part.quantity, part.soldQuantity, part.pnl) == (4.0, 6.0, (1407.95 - 1119.0) * 4)
    # after settlement (the session after T+1) Kite's quantity is the account's again: nothing is moved
    (later,) = _holdings_on(monkeypatch, tmp_path, T1_MORNING, datetime(2026, 11, 2, 4, 30, tzinfo=timezone.utc), sale)
    assert later.quantity == 6.0 and not later.soldQuantity and later.soldSettlesOn is None
    # Kite already dropped the sold shares (fewer listed than sold): nothing is moved, never below 0
    (gone,) = _holdings_on(monkeypatch, tmp_path, {**T1_MORNING, "quantity": 2},
                           datetime(2026, 10, 30, 4, 30, tzinfo=timezone.utc), sale)
    assert gone.quantity == 2.0 and not gone.soldQuantity


def test_settlement_day_skips_the_weekend():
    assert market_state_service.settlement_day(date(2026, 10, 30)) == date(2026, 11, 2)   # Fri -> Mon


def test_last_delivery_sales_reads_the_stored_cnc_sales_net_of_buys(monkeypatch, tmp_path):
    monkeypatch.setattr(trade_journal, "db_path", lambda: str(tmp_path / "news.db"))
    monkeypatch.setattr(trade_journal, "_now", lambda: datetime(2026, 10, 30, 6, 0, tzinfo=timezone.utc))
    conn = trade_journal.connection()
    rows = [("s1", "2026-10-29", {"symbol": "JPL", "side": "SELL", "product": "CNC", "quantity": 4}),
            ("s2", "2026-10-29", {"symbol": "JPL", "side": "SELL", "product": "CNC", "quantity": 2}),
            ("m1", "2026-10-30", {"symbol": "JPL", "side": "SELL", "product": "MIS", "quantity": 9}),
            ("b1", "2026-10-30", {"symbol": "JPL", "side": "BUY", "product": "CNC", "quantity": 1}),
            ("x1", "2026-10-01", {"symbol": "JPL", "side": "SELL", "product": "CNC", "quantity": 5}),
            ("i1", "2026-10-28", {"symbol": "ABC", "side": "BUY", "product": "CNC", "quantity": 3}),
            ("i2", "2026-10-28", {"symbol": "ABC", "side": "SELL", "product": "CNC", "quantity": 3})]
    conn.executemany("INSERT INTO broker_fills VALUES ('acct', ?, ?, ?)",
                     [(t, d, json.dumps(p)) for t, d, p in rows])
    conn.commit()
    conn.close()
    assert trade_journal.last_delivery_sales() == {"JPL": {"day": date(2026, 10, 29), "quantity": 6},
                                                   "ABC": {"day": date(2026, 10, 28), "quantity": 0}}
