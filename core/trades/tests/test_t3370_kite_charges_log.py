"""T-3370 (a): every Kite charges check of the owner's real fills is kept, append-only, with the modelled charges beside
Kite's, so modelled vs Kite can be compared over time; ``python -m trades.kite_charges_log`` reports it.

Old code: the check was computed for today's fills on each read and thrown away (Kite's /trades lists today's fills
only, so a past day could never be compared); market-data's rows carried no order reference; there was no
trades.kite_charges_log. SIMULATED answers shaped on market_data/kite_charges.py; no Kite, no network, no orders."""
from __future__ import annotations

import hashlib
import sqlite3
from datetime import date

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import option_charges
from market_data import kite_charges as kc
from trades import kite_calcs, kite_charges_log as kl
from trades.kite_calcs import kite_calcs_router


def _row(ref, sym, qty, kite, ours, status="OK", stt_k=10.0, stt_m=10.0, day="2026-11-12"):
    row = {"exchange": "NFO", "tradingsymbol": sym, "transaction_type": "BUY", "product": "NRML", "quantity": qty,
           "average_price": 100.0, "day": day, "order_ref": ref, "status": status,
           "kite": {"total": kite, "stt": stt_k, "brokerage": 20.0}}
    if status == "OK":
        row.update(model={"total": ours, "stt": stt_m, "brokerage": 20.0}, diff={"total": round(ours - kite, 2)})
    return row


def body(*rows, at="2026-11-12T15:40:00+05:30"):
    return {"orders": list(rows), "summary": {}, "source": "KITE_CHARGES_CALCULATION", "fetched_at": at}


def test_market_data_rows_carry_the_trade_day_and_a_one_way_order_reference():
    orders = kc.orders_from_fills([
        {"order_id": "250112000123", "exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000CE", "product": "NRML",
         "transaction_type": "BUY", "quantity": 75, "average_price": 100.0, "fill_timestamp": "2026-11-12 10:01:00"}])
    kite = [{"tradingsymbol": "NIFTY26NOV24000CE", "transaction_type": "BUY", "quantity": 75,
             "charges": {"total": 30.0}}]
    row = kc.compare(orders, kite, option_charges.load_costs())["orders"][0]
    assert row["day"] == "2026-11-12"
    assert row["order_ref"] == hashlib.sha256(b"250112000123").hexdigest()[:16] and "250112000123" not in str(row)
    legs = kc.legs_of(["NFO:NIFTY26NOV24000CE:BUY:75:NRML:100"], date(2026, 11, 12))
    assert kc.compare(legs, kite, option_charges.load_costs())["orders"][0]["order_ref"] is None, "no real order"


def test_a_check_is_appended_once_and_never_rewritten(tmp_path):
    db = tmp_path / "log.sqlite3"
    first = body(_row("r1", "NIFTY26NOV24000CE", 75, 30.0, 31.0), _row("r2", "MCXTHING", 1, 55.0, None, "UNMODELLED"),
                 {"status": "UNMATCHED", "order_ref": "r3", "quantity": 1, "average_price": 1.0})
    assert kl.record(first, db) == 2 and kl.record(first, db) == 0, "a repeat read adds nothing"
    later = body(_row("r1", "NIFTY26NOV24000CE", 150, 58.0, 60.0))   # the order filled further during the day
    assert kl.record(later, db) == 1
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM kite_charges_checks").fetchone()[0] == 3
        for sql in ("UPDATE kite_charges_checks SET kite_total = 0", "DELETE FROM kite_charges_checks"):
            with pytest.raises(sqlite3.DatabaseError, match="append-only"):
                conn.execute(sql)
    latest = kl.latest(db)
    assert [(r["order_ref"], r["quantity"]) for r in latest] == [("r2", 1.0), ("r1", 150.0)]


def test_the_report_compares_model_and_kite_per_day_segment_and_part(tmp_path, capsys):
    db = tmp_path / "log.sqlite3"
    kl.record(body(_row("a", "NIFTY26NOV24000CE", 75, 30.0, 31.0, stt_m=11.0)), db)
    kl.record(body(_row("b", "NIFTY26DECFUT", 75, 100.0, 98.0, day="2026-11-13"),
                   _row("c", "X", 1, 5.0, None, "UNMODELLED", day="2026-11-13"), at="2026-11-13T15:40:00+05:30"), db)
    out = kl.summary(kl.latest(db))
    assert out["all"] == {"orders": 2, "unmodelled": 1, "kite_total": 130.0, "model_total": 129.0, "diff": -1.0,
                          "parts_diff": {"stt": 1.0, "exchange": 0.0, "sebi": 0.0, "brokerage": 0.0,
                                         "stamp_duty": 0.0, "gst": 0.0}, "diff_pct": -0.77}
    assert out["days"]["2026-11-12"]["diff"] == 1.0 and out["segments"]["FUTURE"]["diff"] == -2.0
    assert kl.summary(kl.latest(db, since="2026-11-13"))["all"]["orders"] == 1
    assert kl.main(["--db", str(db)]) == 0
    printed = capsys.readouterr().out
    assert "ALL: 2 orders, Kite Rs 130.00, model Rs 129.00, model - Kite Rs -1.00 (-0.77 %), 1 not modelled" in printed


def test_reading_the_charges_check_records_it(tmp_path, monkeypatch):
    db = tmp_path / "service.sqlite3"
    monkeypatch.setenv(kl.ENV, str(db))
    answer = body(_row("r9", "NIFTY26NOV24000CE", 75, 30.0, 31.0))

    def md(request):
        return httpx.Response(200, json=answer)
    app = FastAPI()
    app.include_router(kite_calcs_router(clock=lambda: 0.0, transport=httpx.MockTransport(md)))
    assert TestClient(app).get(kite_calcs.CHARGES_ROUTE).json()["state"] == "ok"
    assert [r["order_ref"] for r in kl.latest(db)] == ["r9"]
