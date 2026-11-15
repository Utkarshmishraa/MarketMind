"""T-3238: the REAL_OPTION_EOD layer: MODELLED day-horizon option trades re-priced on real NSE daily closes of the same contract
(entry at the entry session's close; exit at the next open or the horizon end's close), development span only, costs through
option_charges, and the per-family model-minus-real gap. SIMULATED store rows with known prices; no network, no Kite."""
from __future__ import annotations

from datetime import datetime

import pytest

from backtest.core import MODELLED, REAL_OPTION, REAL_PRICES
from backtest.tools import fo_bhavcopy as fb
from backtest.tools import fo_eod_layer as L
from option_charges import load_costs

D1, D2, D3, CUT = "2023-03-01", "2023-03-02", "2023-03-03", "2023-03-06"
EXPIRY = "2023-03-29"
SESSIONS = [D1, D2, D3, CUT, "2023-03-07"]


def next_session(day: str) -> str:
    return SESSIONS[SESSIONS.index(day) + 1]


def put(store, day: str, *, open_: float, close: float, contracts: int = 50, strike: float = 17500.0, files: bool = True):
    row = (day, "NIFTY", "OPTIDX", EXPIRY, strike, "CE", open_, close, open_, close, close, contracts, 1000, 0, None, 50, "LEGACY")
    with store.connect() as conn:
        conn.execute(f"INSERT OR REPLACE INTO fo_eod ({', '.join(fb.COLUMNS)}) VALUES ({', '.join('?' for _ in fb.COLUMNS)})", row)
        if files:
            conn.execute("INSERT OR REPLACE INTO fo_files VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         (day, f"fo{day}.csv", "sha-" + day, "LEGACY", 1, 0, 0, "2026-11-15T00:00:00+00:00"))


def trade(**over) -> dict:
    row = {"layer": MODELLED, "family": "BREAKOUT", "side": "CE", "symbol": "NIFTY", "contract": "NIFTY 29MAR23 17500 CE~MODEL",
           "expiry": EXPIRY, "strike": 17500.0, "quantity": 50, "session": D1, "horizon_end": D2, "horizon_sessions": 2,
           "horizon_complete": True, "label_horizon": "2_SESSIONS", "net_rupees": 900.0}
    return {**row, **over}


@pytest.fixture()
def store(tmp_path):
    s = fb.Store(tmp_path / "fo_eod.sqlite3")
    put(s, D1, open_=95.0, close=100.0)
    put(s, D2, open_=110.0, close=120.0)
    put(s, D3, open_=90.0, close=80.0)
    put(s, CUT, open_=500.0, close=500.0)   # embargo / holdout side: must never be read
    return s


def run(store, rows, model=None, development=(D1, D2, D3)):
    return L.build(rows, store, load_costs(), development=set(development), cut=CUT, next_session=next_session,
                   files=set(store.dates()), instant=lambda row, day, field: datetime.fromisoformat(f"{day}T15:30:00+05:30"),
                   model=model)


def test_only_modelled_day_horizon_rows_enter_the_layer():
    assert L.day_horizon(trade())
    assert not L.day_horizon(trade(label_horizon="SAME_DAY_PLAN_EXIT"))
    assert not L.day_horizon(trade(layer=REAL_OPTION))
    assert not L.day_horizon(trade(horizon_sessions=1))           # the expiry-week cut: one session, not held overnight
    assert not L.day_horizon(trade(horizon_complete=False))


def test_entry_at_the_entry_close_exit_at_next_open_and_horizon_close(store):
    out = run(store, [trade()])
    by_rule = {r["exit_rule"]: r for r in out["rows"]}
    nxt, hold = by_rule[L.NEXT_OPEN], by_rule[L.HORIZON_CLOSE]
    assert (nxt["entry"], nxt["exit"], nxt["exit_session"], nxt["exit_field"]) == (100.0, 110.0, D2, "open")
    assert (hold["entry"], hold["exit"], hold["exit_session"]) == (100.0, 120.0, D2)
    assert nxt["gross_rupees"] == 500.0 and hold["gross_rupees"] == 1000.0      # 50 units
    for r in (nxt, hold):
        assert r["costs_rupees"] > 0 and r["net_rupees"] == pytest.approx(r["gross_rupees"] - r["costs_rupees"], abs=0.01)
        assert r["layer"] == L.LAYER and r["premium_basis"] == REAL_PRICES and r["label"] == "NSE daily close, not intraday fills"
        assert r["modelled_row_net_rupees"] == 900.0


def test_no_price_at_or_after_the_embargo_start_is_read(store):
    assert set(L.contract_prices(store, "NIFTY", EXPIRY, 17500.0, "CE", before=CUT)) == {D1, D2, D3}
    out = run(store, [trade(session=D3, horizon_end=CUT)])
    assert out["rows"] == [] and out["not_evaluated"] == {L.OUTSIDE_DEVELOPMENT: 1}


def test_a_missing_price_is_not_evaluated_with_its_reason_never_a_stale_fill(store):
    put(store, D2, open_=110.0, close=120.0, contracts=0)        # held (open interest) but nobody traded it that day
    out = run(store, [trade(), trade(strike=18000.0)])
    assert out["rows"] == []
    assert out["not_evaluated"] == {f"{L.NEXT_OPEN}:{L.NOT_TRADED}": 1, f"{L.HORIZON_CLOSE}:{L.NOT_TRADED}": 1,
                                    f"{L.NEXT_OPEN}:{L.NOT_LISTED}": 1, f"{L.HORIZON_CLOSE}:{L.NOT_LISTED}": 1}


def test_a_day_without_a_bhavcopy_file_is_named(tmp_path):
    s = fb.Store(tmp_path / "fo.sqlite3")
    put(s, D1, open_=95.0, close=100.0)
    out = run(s, [trade()])
    assert out["not_evaluated"] == {f"{L.NEXT_OPEN}:{L.NO_NEXT_SESSION}": 1, f"{L.HORIZON_CLOSE}:{L.NO_NEXT_SESSION}": 1}


def test_the_gap_is_model_minus_real_on_the_same_fills_per_family(store):
    model = lambda row, day, at, field: {D1: 100.0, D2: 130.0}[day]   # the model is 10 above real at the exit (both rules)
    out = run(store, [trade(), trade(family="PULLBACK")], model=model)
    hold = [r for r in out["rows"] if r["exit_rule"] == L.HORIZON_CLOSE]
    at = datetime.fromisoformat(f"{D2}T15:30:00+05:30")
    priced = L.net(100.0, 130.0, trade(), D1, D2, load_costs(), at, at)["net_rupees"]   # the same fills, the same costs
    want = round(priced - hold[0]["net_rupees"], 2)
    assert 400.0 < want < 500.0 and all(r["gap_rupees"] == want for r in hold)   # 10 a unit x 50, less the dearer exit's costs
    table = L.compare(out["rows"], pooled_haircut=180.0)
    cell = table[L.HORIZON_CLOSE]["BREAKOUT|CE"]
    assert cell["trades"] == 1 and cell["real_eod_net_rs"] == hold[0]["net_rupees"] and cell["modelled_row_net_rs"] == 900.0
    assert cell["gap_model_minus_real_rs"] == want and cell["gap_minus_pooled_rs"] == round(want - 180.0, 2)
    assert table[L.HORIZON_CLOSE]["ALL"]["trades"] == 2 and set(table) == {L.NEXT_OPEN, L.HORIZON_CLOSE}


def test_coverage_names_the_years_with_no_file_and_the_fingerprint_moves_with_inputs():
    cov = L.coverage(["2018-01-01", "2019-06-03", "2026-11-13"], "2016-01-01")
    assert cov["years_without_files"] == ["2016", "2017"] + [str(y) for y in range(2020, 2026)]
    a = L.fingerprint("t1", [(D1, "sha-a", "LEGACY")], "c1")
    assert a != L.fingerprint("t1", [(D1, "sha-b", "LEGACY")], "c1") and a != L.fingerprint("t2", [(D1, "sha-a", "LEGACY")], "c1")
    assert L.TERMS["use"].startswith("personal research only")


def test_the_close_entry_study_trades_enter_the_layer_and_the_row_gap_is_its_model_minus_real(store):
    """T-3238 follow-up: the T-3212 study's verdict-entry trades (layer_row) are day-horizon MODELLED rows of the layer, priced on the
    same contract; row_gap is the study's own net minus the real net, with its interval."""
    from datetime import date
    from backtest.tools import close_entry_pullback_study as study
    days = [date.fromisoformat(d) for d in (D1, D2, D3)]
    row = {**study.layer_row("NIFTY 50", days, 0, 1, 17490.0, date.fromisoformat(EXPIRY), 50.0, 50, 900.0), "horizon_sessions": 2}
    assert L.day_horizon(row) and row["family"] == study.FAMILY and row["strike"] == 17500.0 and row["side"] == "CE"
    out = run(store, [row, {**row, "session": D2, "horizon_end": D3, "net_rupees": -100.0}])
    hold = [r for r in out["rows"] if r["exit_rule"] == L.HORIZON_CLOSE]
    assert [(r["entry"], r["exit"]) for r in hold] == [(100.0, 120.0), (120.0, 80.0)]
    cell = L.compare(out["rows"], pooled_haircut=None)[L.HORIZON_CLOSE][f"{study.FAMILY}|CE"]
    want = round(((900.0 - hold[0]["net_rupees"]) + (-100.0 - hold[1]["net_rupees"])) / 2, 2)
    assert cell["row_gap_model_minus_real_rs"] == want and cell["row_gap_ci95_rs"] is not None
    assert cell["real_eod_net_ci95_rs"] is not None
