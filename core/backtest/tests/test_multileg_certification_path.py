"""Owner 16 Nov 2026: the multi-leg certification path. The outcome engine on recorded option quotes
(backtest.multileg_quotes) and the certification rule (backtest.multileg_certify), on a fixture quote tape with a fixed
clock. Each test fails on the old behaviour: before it there was no quote-based multi-leg engine, no paper certification
rule, and a Strategy idea could never become takeable at all."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from backtest import multileg_certify as mc
from backtest import multileg_quotes as mq
from backtest.core import gate_store
from backtest.core import go_live
from shared.session import IST

DAY = date(2026, 11, 16)
EXPIRY = "2026-11-24"
BUY, SELL = "NIFTY26NOV25000CE", "NIFTY26NOV25200CE"
EXITS = {"target_pct": 50.0, "target_of": "MAX_PROFIT", "stop_pct": 50.0, "time_stop_sessions": 5}
TEMPLATES = {"BULL_CALL_DEBIT": {"exits": EXITS}}
PARTS = {"code": "c", "settings": "s", "cost_model": "m"}


def at(h, m, s=0, day=DAY):
    return datetime(day.year, day.month, day.day, h, m, s, tzinfo=IST)


def line(symbol, when, bid, ask, qty=650):
    body = {"source": "KITE_LIVE", "tradingsymbol": symbol, "underlying": "NIFTY", "lot_size": 65,
            "leg": {"bidprice": bid, "askPrice": ask},
            "depth": {"buy": [[bid, qty, 3], [bid - 0.5, qty, 2]], "sell": [[ask, qty, 3], [ask + 0.5, qty, 2]]}}
    return json.dumps({"r": when.isoformat(), "q": body}) + "\n"


def tape(tmp: Path, rows: list[str], day=DAY) -> Path:
    folder = tmp / "tapes" / day.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "option_quotes.ndjson").write_text("".join(rows), encoding="utf-8")
    return tmp / "tapes"


def alert(priced=None, margin=40000.0):
    idea = {"template": "BULL_CALL_DEBIT", "underlying": "NIFTY", "expiry": EXPIRY, "net": "DEBIT",
            "priced_at": (priced or at(10, 0)).isoformat(),
            "margin": {"state": "ok", "final": margin} if margin else {"state": "error"},
            "legs": [{"side": "BUY", "type": "CE", "strike": 25000.0, "lots": 1.0, "lot_size": 65, "tradingsymbol": BUY,
                      "exchange": "NFO", "price": 100.0},
                     {"side": "SELL", "type": "CE", "strike": 25200.0, "lots": 1.0, "lot_size": 65,
                      "tradingsymbol": SELL, "exchange": "NFO", "price": 40.0}]}
    return {"alert_id": "a1", "session": DAY.isoformat(), "first_fired_at": at(10, 0, 5).isoformat(),
            "detail": {"idea": idea}}


def run(tmp, rows, a=None, closes=None):
    from option_charges import load_costs
    books = mq.TapeBooks([tape(tmp, rows)])
    pkg = mq.package_of(a or alert(), TEMPLATES)
    return mq.run_package(pkg, books_at=books.books_at, closes=closes or [(DAY, at(15, 30))],
                          settle=lambda d: None, costs=load_costs(), cfg=mq.load_config())


ENTRY = [line(BUY, at(9, 59, 50), 99.0, 100.0), line(SELL, at(9, 59, 52), 40.0, 41.0)]


def test_each_leg_enters_at_its_own_ask_or_bid_never_the_mid(tmp_path):
    row = run(tmp_path, ENTRY)
    assert row["state"] == mq.FORMED
    prices = {r["key"].split(":")[1]: r["avg_price"] for r in row["entry_legs"]}
    assert prices == {BUY: 100.0, SELL: 40.0}            # bought at the ask, sold at the bid (mid would be 99.5 / 40.5)
    assert row["entry_net_per_unit"] == pytest.approx((100.0 - 40.0) * 65)


def test_a_missing_or_stale_leg_quote_forms_no_structure_and_is_counted(tmp_path):
    missing = run(tmp_path / "a", ENTRY[:1])
    stale = run(tmp_path / "b", [line(BUY, at(9, 59, 50), 99.0, 100.0), line(SELL, at(9, 50), 40.0, 41.0)])
    for row in (missing, stale):
        assert row["state"] == mq.NOT_FORMED and "no quote within 60" in row["reason"]
    cells = mq.summarise([missing, stale])
    assert cells[0]["not_formed"] == 2 and cells[0]["n"] == 0


def test_exit_by_rule_on_recorded_books_with_charges_once_per_leg_and_stress(tmp_path, monkeypatch):
    import option_charges
    calls = []
    real = option_charges.round_trip
    monkeypatch.setattr(option_charges, "round_trip", lambda *a, **k: calls.append(a) or real(*a, **k))
    exit_books = [line(BUY, at(15, 29, 40), 200.0, 201.0), line(SELL, at(15, 29, 45), 59.0, 60.0)]
    row = run(tmp_path, ENTRY + exit_books)
    assert row["outcome"] == "TARGET"                      # (200-100)*65 - (60-40)*65 = 5200 >= 50 % of 9100
    assert row["gross"] == pytest.approx(5200.0)
    assert len(calls) == 2                                  # charges: one round trip per leg, once
    assert row["net"] == pytest.approx(5200.0 - row["charges"])
    assert row["stress_cost"] == pytest.approx(2 * 65 * 0.05 * 2 * 2)   # 2 legs x 65 x tick x 2 ticks x 2 sides
    assert row["net_stress"] == pytest.approx(row["net"] - row["stress_cost"])
    assert row["margin_basis"] == mq.KITE_MARGIN and row["return_on_margin"] == pytest.approx(row["net_stress"] / 40000, abs=1e-5)
    cell = mq.summarise([row])[0]
    assert cell["n"] == 1 and cell["win_rate"] == 1.0 and cell["days_held"] == 1


def test_no_recorded_margin_is_a_labelled_estimate(tmp_path):
    exit_books = [line(BUY, at(15, 29, 40), 200.0, 201.0), line(SELL, at(15, 29, 45), 59.0, 60.0)]
    row = run(tmp_path, ENTRY + exit_books, a=alert(margin=None))
    assert row["margin_basis"] == mq.ESTIMATE and row["margin"] == pytest.approx(3900.0)


def test_an_unpriced_close_is_skipped_and_the_structure_stays_open(tmp_path):
    row = run(tmp_path, ENTRY)
    assert row["state"] == mq.FORMED and row["outcome"] == "OPEN"
    assert any("not checked" in n for n in row["notes"])


# ── the certification rule ────────────────────────────────────────────────────────────────────────────────────────
def paper(day: date, net: float, margin=40000.0) -> dict:
    return {"template": "BULL_CALL_DEBIT", "underlying": "NIFTY", "state": mq.FORMED, "outcome": "TARGET",
            "decided_at": at(10, 0, day=day).isoformat(), "exit_day": day.isoformat(), "net": net + 26,
            "net_stress": net, "margin": margin, "sessions_held": 1}


def days(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def passing(start=date(2026, 10, 1), n=40):   # 40 sessions before the window (15 Dec 2026)
    return [paper(d, 900.0 + (i % 5) * 40) for i, d in enumerate(days(start, n))]


def test_thin_record_is_not_certifiable():
    cfg = mc.load_config()
    thin = [paper(d, -200.0 + i * 30) for i, d in enumerate(days(date(2026, 11, 16), 6))]
    got = mc.evaluate(thin, cfg, today=date(2026, 11, 24), variants=18)
    assert got["state"] == mc.PAPER and not got["development_passes"] and not got["holdout_due"]
    assert mc.words(got, cfg).startswith("Paper record: 6 of 20 sessions, 6 trades, net ")
    assert mc.words(got, cfg).endswith("after costs: not yet certifiable")
    assert mc.evaluate([], cfg, today=DAY, variants=18)["state"] == mc.NOT_CERTIFIED


def test_passing_synthetic_record_is_certifiable_and_takeable_only_with_the_owner_approval(tmp_path):
    cfg = mc.load_config()
    rows = passing() + passing(date(2026, 12, 15), 12)     # development + the frozen window
    reading = mc.evaluate(rows, cfg, today=date(2027, 1, 4), variants=18)
    assert reading["development_passes"] and reading["grade"] == mc.PROVEN and reading["holdout_due"]
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    ver = mc.version(cfg, TEMPLATES)
    now = datetime(2027, 1, 4, 18, 0, tzinfo=IST)
    ledger = tmp_path / "holdout_spent.jsonl"
    row = mc.read_holdout(store, "BULL_CALL_DEBIT", "NIFTY", rows, reading, cfg, ver, now, ledger)
    assert row["verdict"] == "CERTIFIED" and len(row["holdout_sessions"]) == 12
    again = mc.read_holdout(store, "BULL_CALL_DEBIT", "NIFTY", rows, reading, cfg, ver, now, ledger)
    assert "already read" in again["waits"]                 # the window is read once
    assert len(ledger.read_text().splitlines()) == 1
    body = mc.report(rows, cfg, TEMPLATES, store=store, now=now, cells=[("BULL_CALL_DEBIT", "NIFTY")])
    cell = body["cells"]["BULL_CALL_DEBIT|NIFTY"]
    assert cell["state"] == mc.CERTIFIABLE and cell["takeable"] is False      # certifiable is not takeable
    layer = [cfg["certification"]["layer"]]
    # the existing owner go-live press is the only approval write; every press is recorded
    out = go_live.press(store, layer, mc.family_of("BULL_CALL_DEBIT"), "NIFTY", "APPROVE", "owner", ver, None,
                        now_parts=PARTS)
    assert out["owner_go_live"]["switch"] == "ON"
    approved = mc.refresh_switch(body, store, "BULL_CALL_DEBIT", "NIFTY", cfg, TEMPLATES)["cells"]["BULL_CALL_DEBIT|NIFTY"]
    assert approved["takeable"] is True and approved["state"] == mc.TAKEABLE
    assert approved["words"] == "Certified and approved by you: takeable"
    go_live.press(store, layer, mc.family_of("BULL_CALL_DEBIT"), "NIFTY", "WITHDRAW", "owner", ver, None)
    withdrawn = mc.refresh_switch(body, store, "BULL_CALL_DEBIT", "NIFTY", cfg, TEMPLATES)["cells"]["BULL_CALL_DEBIT|NIFTY"]
    assert withdrawn["takeable"] is False and withdrawn["state"] == mc.HELD


def test_development_pass_never_reads_the_window_before_it_ends(tmp_path):
    cfg = mc.load_config()
    reading = mc.evaluate(passing(), cfg, today=date(2026, 12, 31), variants=18)
    assert reading["state"] == mc.WAITS and not reading["holdout_due"]
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    out = mc.read_holdout(store, "BULL_CALL_DEBIT", "NIFTY", passing(), reading, cfg, "v", datetime.now(IST),
                          tmp_path / "ledger.jsonl")
    assert "waits" in out and not (tmp_path / "ledger.jsonl").exists()


def test_monte_carlo_risk_is_a_labelled_research_output():
    out = mc.monte_carlo(passing(), 40000.0)
    assert out["state"] == "OK" and out["label"] == "SIMULATED"
    assert mc.monte_carlo(passing()[:2], 40000.0)["state"] == "NOT RUN"
