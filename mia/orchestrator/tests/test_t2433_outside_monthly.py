"""T-2433: the monthly comparison of outside calls against MarketMind (orchestrator/outside_calls.py monthly_view).
Before T-2433 there was no ``months`` view, no month grouping, no 30-call wording. Fixed clock, SIMULATED fixture rows."""
from __future__ import annotations

from datetime import date, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import clock as clk
from orchestrator import outside_calls as oc
from orchestrator import paper_ledger as pl
from orchestrator import paper_scores
from orchestrator.tests.test_t1343_alert_review import ledger_row
from orchestrator.tests.test_t2218_outside_benchmark import (CALL_DAY, CONTRACT, COSTS, IST, NOW, TEXT, bar,
                                                             env)  # noqa: F401 - env is the shared fixture

BARS = [bar("10:44", 225, 232, 220, 231), bar("10:45", 231, 252, 226, 250)]


def _save_on(db, day: date, text, source, hhmm="10:40"):
    with clk.use(clk.ManualClock(datetime.combine(day, datetime.strptime("16:30", "%H:%M").time(), IST))):
        return oc.save(db, {"text": text, "source": source, "called_at": hhmm, "confirm": True})


def _fixture(db, ledger):
    """Channel A: one call on 30 Sep; on 29 Oct one kept, one withdrawn and one watch-only (no levels)."""
    _save_on(db, date(2026, 9, 30), "NIFTY 3 NOV 22750 CE above 219, T 250 SL 180", "Channel A")
    _save_on(db, CALL_DAY, TEXT, "Channel A", "10:41")
    gone = _save_on(db, CALL_DAY, "NIFTY 3 NOV 22750 CE above 230 T 260 SL 200", "Channel A", "10:42")
    oc.mark(db, gone["call_id"], {"mark": "WITHDRAWN"})
    row = {"instrument_token": 12345, "symbol": CONTRACT["tradingsymbol"], "exchange": "NFO", "underlying": "NIFTY",
           "option_type": "CE", "expiry": "2026-11-03", "strike": 22750.0, "lot_size": 65}
    oc.save(db, {"instrument_token": 12345, "levels": {}, "source": "Channel A", "called_at": "10:43", "confirm": True},
            row, [row])
    oc.run(db, ledger, CALL_DAY, COSTS, contracts=lambda c, d: CONTRACT, bars_of=lambda *a: BARS,
           quote_near=lambda *a: None)


def test_months_group_by_ist_date_across_a_month_boundary_and_say_what_is_left_out(env):
    db, ledger = env
    _fixture(db, ledger)
    view = oc.compare_view(db, ledger, weeks=4, months=2)
    assert [m["month"] for m in view["monthly"]] == ["2026-10", "2026-09"]
    (a_oct,) = view["monthly"][0]["sources"]
    assert (a_oct["withdrawn"], a_oct["watch_only"], a_oct["calls"]) == (1, 1, 1)
    (a_sep,) = view["monthly"][1]["sources"]
    assert (a_sep["calls"], a_sep["withdrawn"], a_sep["watch_only"]) == (1, 0, 0)
    assert view["since"] == "2026-09-01" and "withdrawn calls are left out" in view["month_note"]
    assert oc.compare_view(db, ledger, weeks=4)["monthly"] is None


def test_a_hit_rate_shows_only_from_thirty_decided_calls_and_says_so_below(env):
    db, ledger = env
    _fixture(db, ledger)
    side = oc.compare_view(db, ledger, months=1)["monthly"][0]["sources"][0]
    assert side["score"]["status"] == paper_scores.INSUFFICIENT and side["score"]["hit_rate"] is None
    assert side["hit_rate_words"] == "hit rate not shown: 1 decided, it needs at least 30"
    assert side["net_rupees_1_lot_average"] == side["net_rupees_1_lot_total"]
    rows = [ledger_row(f"c{i}", "NIFTY", "X", "F", 100, 90, 120, "2026-10-29T10:00:00+05:30",
                       outcome="T1_BEFORE_STOP" if i % 3 else "STOP_FIRST", net=100.0) for i in range(30)]
    assert oc._month_side(rows)["hit_rate_words"].startswith("20 of 30 decided reached target 1 first (67%)")


def test_marketmind_same_month_figures_and_overlap(env):
    db, ledger = env
    _fixture(db, ledger)
    oct_iso, sep_iso = CALL_DAY.isoformat(), "2026-09-30"
    pl.write_session(ledger, oct_iso, [ledger_row("i1", "NIFTY", CONTRACT["tradingsymbol"], "F", 200, 180, 230,
                                                   f"{oct_iso}T10:27:00+05:30", outcome="T1_BEFORE_STOP", net=1500.0,
                                                   session=oct_iso)], "v", "OK")
    pl.write_session(ledger, sep_iso, [ledger_row("i0", "NIFTY", "NIFTY26N0322800CE", "F", 100, 90, 120,
                                                   f"{sep_iso}T11:00:00+05:30", net=-700.0, session=sep_iso)], "v", "OK")
    october, september = oc.compare_view(db, ledger, months=2)["monthly"]
    assert october["marketmind"]["live"]["net_rupees_1_lot_total"] == 1500.0
    assert september["marketmind"]["live"]["net_rupees_1_lot_total"] == -700.0
    assert october["sources"][0]["overlap"] == {"same_contract": 1, "same_day": 1}
    assert september["sources"][0]["overlap"] == {"same_contract": 0, "same_day": 0}


def test_month_start_counts_calendar_months_across_a_year_boundary():
    assert oc.month_start(date(2026, 1, 15), 1) == date(2026, 1, 1)
    assert oc.month_start(date(2026, 1, 15), 3) == date(2025, 11, 1)


def test_the_route_takes_months(env):
    db, ledger = env
    from orchestrator.outside_calls_router import build_router
    app = FastAPI()
    app.include_router(build_router(db, ledger))
    client = TestClient(app)
    assert client.get("/api/orchestrator/outside-calls?months=3").json()["monthly"] == []
    assert client.get("/api/orchestrator/outside-calls?months=13").status_code == 422
    assert NOW  # the shared fixed clock
