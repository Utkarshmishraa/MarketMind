"""T-400.2 capital base from Kite start-of-day cash: frozen for the day, M8 conservative collateral rule, no guess."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from orchestrator import capital_snapshot as cs
from orchestrator import risk_budget as rb
from orchestrator.storage import Repository

IST = timezone(timedelta(hours=5, minutes=30))
CFG = {"risk_pct": 1.0, "daily_limit_r": 3, "max_capital_per_trade_pct": 4,
       "equity": {"collateral_in_opening_balance": "EXCLUDED"}}


def margins(opening=300000.0, live=286000.0, collateral=0.0, at="2026-10-08T09:02:00+05:30"):
    return {"opening_balance": opening, "live_balance": live, "collateral": collateral, "fetched_at": at}


@pytest.fixture(autouse=True)
def store(tmp_path):
    repo = Repository(tmp_path / "orch.sqlite3")
    cs.bind(repo)
    yield repo
    cs.bind(None)
    cs.reset_memory()


def test_body_parser_keeps_only_the_three_numbers_and_refuses_other_sources():
    m, why = cs.margins_from_body({"opening_balance": 1.0, "live_balance": "x", "collateral": float("nan"),
                                   "fetched_at": "t", "source": "KITE_MARGINS", "cash": 5})
    assert why is None and m == {"opening_balance": 1.0, "live_balance": None, "collateral": None, "fetched_at": "t"}
    assert cs.margins_from_body({"opening_balance": 1.0})[0] is None


def test_first_read_sets_the_base_and_a_later_read_keeps_it():
    # T-948: the capital-snapshot worker stores the first read (persist=True); later reads only read it
    first = cs.capital(CFG, margins(), None, datetime(2026, 10, 8, 9, 2, tzinfo=IST), persist=True)
    b = rb.build_budget(CFG, first)
    # T-882: no personal risk percent, so no 1R even with a base and a risk_pct key in the config
    assert b["one_r"] is None and b["unavailable"]["one_r"].startswith("removed (T-882)")
    assert b["equity"] == 300000.0 and b["equity_source"] == "KITE_MARGINS" and b["equity_as_of"].startswith("2026-10-08T09:02")
    later = cs.capital(CFG, margins(opening=350000.0, live=286000.0, at="2026-10-08T11:00:00+05:30"), None,
                       datetime(2026, 10, 8, 11, 0, tzinfo=IST))
    b = rb.build_budget(CFG, later)
    assert b["equity"] == 300000.0 and b["live_cash"] == 286000.0     # frozen base, live cash from this read


def test_a_read_before_the_preopen_is_not_stored():
    early = cs.capital(CFG, margins(), None, datetime(2026, 10, 8, 8, 30, tzinfo=IST))
    assert early["base"] is None and "pre-open" in early["unavailable"]["base"]


def test_t882_a_trading_capital_cap_key_is_ignored_the_base_is_the_kite_fact():
    cfg = {**CFG, "equity": {**CFG["equity"], "trading_capital_cap_rupees": 200000}}
    cap = cs.capital(cfg, margins(), None, datetime(2026, 10, 8, 9, 30, tzinfo=IST))
    b = rb.build_budget(cfg, cap)
    # T-882: no personal capital cap: the base stays the Kite start-of-day cash and nothing is capped
    assert cap["base"] == 300000.0 and cap["source"] == cs.SOURCE and cap["cap_rupees"] is None
    assert cap["cap_binds"] is False and b["one_r"] is None
    cs.reset_memory()


def test_t882_old_manual_rupees_key_is_ignored_too():
    cfg = {**CFG, "equity": {**CFG["equity"], "manual_rupees": 250000}}
    cap = cs.capital(cfg, margins(), None, datetime(2026, 10, 8, 9, 30, tzinfo=IST))
    # T-882: the old manual_rupees key no longer caps the base either
    assert cap["base"] == 300000.0 and cap["cap_rupees"] is None and cap["source"] == cs.SOURCE


def test_server_unavailable_gives_no_base_and_no_typed_number():
    cap = cs.capital(CFG, None, "Kite margins unavailable: Kite session not valid on this machine today",
                     datetime(2026, 10, 8, 9, 30, tzinfo=IST))
    b = rb.build_budget(CFG, cap)
    # T-882: the base is unknown with the Kite reason; 1R is removed (not "unknown")
    assert cap["base"] is None and b["equity"] is None and "Kite margins unavailable" in b["unavailable"]["base"]
    assert b["one_r"] is None and b["unavailable"]["one_r"].startswith("removed (T-882)")


@pytest.mark.parametrize("opening", [0.0, -5000.0])
def test_a_debit_or_zero_opening_balance_is_unavailable(opening):
    cap = cs.capital(CFG, margins(opening=opening), None, datetime(2026, 10, 8, 9, 30, tzinfo=IST))
    assert cap["base"] is None and cap["unavailable"]["base"]


def test_m8_unverified_collateral_relation_subtracts_collateral_and_says_so():
    cfg = {**CFG, "equity": {"collateral_in_opening_balance": "UNVERIFIED"}}
    cap = cs.capital(cfg, margins(opening=400000.0, collateral=100000.0), None, datetime(2026, 10, 8, 9, 30, tzinfo=IST))
    assert cap["base"] == 300000.0 and cap["source"] == cs.SOURCE_UNVERIFIED
    assert any("review M8" in n for n in cap["notes"])


def test_m8_unknown_collateral_with_an_unverified_relation_is_unavailable():
    cfg = {**CFG, "equity": {"collateral_in_opening_balance": "UNVERIFIED"}}
    cap = cs.capital(cfg, margins(collateral=None), None, datetime(2026, 10, 8, 9, 30, tzinfo=IST))
    assert cap["base"] is None and "collateral" in cap["unavailable"]["base"]


def test_m8_no_collateral_is_plain_kite_margins():
    cfg = {**CFG, "equity": {"collateral_in_opening_balance": "UNVERIFIED"}}
    cap = cs.capital(cfg, margins(collateral=0.0), None, datetime(2026, 10, 8, 9, 30, tzinfo=IST))
    assert cap["base"] == 300000.0 and cap["source"] == cs.SOURCE


def test_the_day_row_survives_a_restart(store):
    cs.capital(CFG, margins(), None, datetime(2026, 10, 8, 9, 5, tzinfo=IST), persist=True)
    cs.bind(Repository(store.database_path))          # a new process binding the same database
    cap = cs.capital(CFG, None, "the server down", datetime(2026, 10, 8, 12, 0, tzinfo=IST))
    assert cap["base"] == 300000.0 and cap["live_cash"] is None and cap["unavailable"]["live_cash"] == "the server down"


def test_t793_later_reads_of_a_stored_day_take_no_write_lock(monkeypatch):
    """T-793: the first read of the day wins, so once it is stored a later read must not INSERT again (the INSERT ran on
    every risk-budget read and queued behind a long writer on 15 Oct 11:19)."""
    writes = []
    real = cs._put_first
    monkeypatch.setattr(cs, "_put_first", lambda day, payload: writes.append(day) or real(day, payload))
    cs.capital(CFG, margins(), None, datetime(2026, 10, 8, 9, 2, tzinfo=IST), persist=True)
    later = cs.capital(CFG, margins(opening=350000.0, at="2026-10-08T11:00:00+05:30"), None,
                       datetime(2026, 10, 8, 11, 0, tzinfo=IST), persist=True)
    assert writes == ["2026-10-08"]
    assert later["base"] == 300000.0          # still the first read's base (T-882: the base, not a 1R)


def test_t948_a_read_shows_the_first_read_it_would_store_but_stores_nothing(store):
    """T-948: GET /risk-budget saved the day's first capital reading. A read now projects it (same rule) and writes
    nothing, not even the table; the worker (persist=True / record) is the writer."""
    import sqlite3
    cap = cs.capital(CFG, margins(), None, datetime(2026, 10, 8, 9, 5, tzinfo=IST))
    assert cap["base"] == 300000.0 and cap["as_of"].startswith("2026-10-08T09:05")
    with sqlite3.connect(store.database_path) as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='capital_snapshots'").fetchone() is None
    early = cs.capital(CFG, margins(), None, datetime(2026, 10, 8, 8, 30, tzinfo=IST))
    assert early["base"] is None   # before the pre-open nothing is projected either
    cs.initialize(store)
    cs.record(margins(), datetime(2026, 10, 8, 9, 6, tzinfo=IST))
    later = cs.capital(CFG, margins(opening=350000.0), None, datetime(2026, 10, 8, 11, 0, tzinfo=IST))
    assert later["base"] == 300000.0 and later["as_of"].startswith("2026-10-08T09:06")   # the stored first read


# -- G6 #7 (time-awareness audit, owner 24 Oct 2026): margins only on a trading day from its pre-open ----------------
def test_g6_a_weekend_read_stores_no_row_and_shows_the_last_trading_days_base():
    cs.capital(CFG, margins(), None, datetime(2026, 10, 23, 9, 2, tzinfo=IST), persist=True)        # Fri, trading
    sat = cs.capital(CFG, margins(opening=999999.0), None, datetime(2026, 10, 24, 9, 30, tzinfo=IST), persist=True)
    assert cs._get("2026-10-24") is None                     # the old code stored a bogus Saturday "first read" here
    assert sat["base"] == 300000.0 and sat["as_of"].startswith("2026-10-23")
    assert any("last trading day (2026-10-23)" in n for n in sat["notes"])


def test_g6_a_row_stored_on_a_weekend_by_an_older_build_is_never_the_base():
    cs.capital(CFG, margins(opening=250000.0), None, datetime(2026, 10, 23, 9, 2, tzinfo=IST), persist=True)
    cs._put_first("2026-10-24", {"day": "2026-10-24", "first_read_at": "2026-10-24T09:00:00+05:30",
                                 "fetched_at": None, "opening_balance": 999999.0, "collateral": 0.0})
    sun = cs.capital(CFG, None, "logged out", datetime(2026, 10, 25, 11, 0, tzinfo=IST))
    assert sun["base"] == 250000.0 and sun["as_of"].startswith("2026-10-23")


def test_g6_no_margins_read_is_due_before_the_preopen_or_off_a_trading_day():
    assert cs.read_due(datetime(2026, 10, 23, 8, 59, tzinfo=IST)) is False      # Fri before the 09:00 pre-open
    assert cs.read_due(datetime(2026, 10, 23, 9, 0, tzinfo=IST)) is True
    assert cs.read_due(datetime(2026, 10, 24, 9, 30, tzinfo=IST)) is False      # Saturday
    assert cs.read_due(datetime(2027, 1, 4, 9, 30, tzinfo=IST)) is False        # UNKNOWN (no 2027 calendar): closed
    assert cs.seconds_to_preopen(datetime(2026, 10, 23, 8, 0, tzinfo=IST)) == 3600.0
    assert cs.seconds_to_preopen(datetime(2026, 10, 24, 8, 0, tzinfo=IST)) is None


def test_g6_an_unknown_day_has_no_base_fail_closed():
    cs.capital(CFG, margins(), None, datetime(2026, 12, 31, 9, 2, tzinfo=IST), persist=True)
    cap = cs.capital(CFG, margins(), None, datetime(2027, 1, 4, 9, 30, tzinfo=IST), persist=True)
    assert cap["base"] is None and "cannot say" in cap["unavailable"]["base"]
