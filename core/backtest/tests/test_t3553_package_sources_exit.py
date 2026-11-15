"""T-3553 slice 2: the day's multi-leg packages built from its Strategy idea alerts and the owner's held strategies
(backtest.sandbox.package_sources), checked point in time (that day's option master, the dated NSE lots), and exited at
their own rule over recorded books (backtest.research.package_exit) in the Test-a-day block.

Old behaviour this fails on: packages came only from a hand-made JSON file with the lot and tick typed in; no Strategy
idea or held strategy was replayed, nothing checked a leg was listed that day or used the lot NSE printed for it, and a
filled package was never exited (no target / stop / time / expiry settlement, no net after costs). Mocked stores, books
and a fixed clock; no Kite, no order.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from backtest.core.data import FoLots
from backtest.research import execution as ex
from backtest.research import package_exit as pe
from backtest.research import package_fill as pf
from backtest.sandbox import package_replay as pr
from backtest.sandbox import package_sources as ps
from ideas.storage import Repository

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 11, 12)
T0 = datetime(2026, 11, 12, 10, 0, 0, tzinfo=IST)
CFG = {"sync": {"max_skew_ms": 1000, "window_seconds": 60}, "fill": {"limit_ticks": 2, "leg_order": "BUY_FIRST"}}
LONG, SHORT = "NFO:NIFTY26NOV24000CE", "NFO:NIFTY26NOV24200CE"
EXPIRY = "2026-11-24"
EXITS = {"target_pct": 50.0, "target_of": "MAX_PROFIT", "stop_pct": 50.0, "time_stop_sessions": 5}
TEMPLATES = {"BULL_CALL_DEBIT": {"exits": EXITS}}
MASTER = [{"tradingsymbol": "NIFTY26NOV24000CE", "name": "NIFTY", "expiry": EXPIRY, "strike": 24000, "lot_size": 75,
           "instrument_type": "CE", "exchange": "NFO", "tick_size": 0.05},
          {"tradingsymbol": "NIFTY26NOV24200CE", "name": "NIFTY", "expiry": EXPIRY, "strike": 24200, "lot_size": 75,
           "instrument_type": "CE", "exchange": "NFO", "tick_size": ""},
          {"tradingsymbol": "NIFTY26NOV10OLDCE", "name": "NIFTY", "expiry": "2026-11-10", "strike": 23000,
           "lot_size": 75, "instrument_type": "CE", "exchange": "NFO", "tick_size": 0.05}]


def _idea_store(tmp_path):
    repo = Repository(tmp_path / "live.sqlite3")
    idea = {"template": "BULL_CALL_DEBIT", "underlying": "NIFTY", "expiry": EXPIRY,
            "legs": [{"side": "BUY", "type": "CE", "strike": 24000, "lots": 1, "lot_size": 75, "price": 120.0,
                      "tradingsymbol": "NIFTY26NOV24000CE", "exchange": "NFO"},
                     {"side": "SELL", "type": "CE", "strike": 24200, "lots": 1, "lot_size": 75, "price": 60.0,
                      "tradingsymbol": "NIFTY26NOV24200CE", "exchange": "NFO"}]}
    with repo.connect() as conn:
        conn.execute("CREATE TABLE alerts (alert_id TEXT, kind TEXT, session TEXT, first_fired_at TEXT, fired_at TEXT,"
                     " detail_json TEXT)")
        conn.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?)", ("a1", "STRATEGY_IDEA", DAY.isoformat(), T0.isoformat(),
                                                                 T0.isoformat(), json.dumps({"idea": idea})))
        conn.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?)", ("a2", "STRATEGY_IDEA", "2026-11-11", T0.isoformat(),
                                                                 T0.isoformat(), json.dumps({"idea": idea})))
        conn.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?)", ("a3", "READY", DAY.isoformat(), T0.isoformat(),
                                                                 T0.isoformat(), "{}"))
    return repo


def _tracker(tmp_path, first_at=T0, dissolved=False, name="tracker"):
    from trades.strategies import SCHEMA
    repo = Repository(tmp_path / f"{name}.sqlite3")
    with repo.connect() as conn:
        for stmt in SCHEMA:
            conn.execute(stmt.replace("'SETTLED')", "'SETTLED','DISSOLVED')"))
        conn.execute("INSERT INTO strategy_instances (strategy_id, source, underlying, family, status, origin, "
                     "created_at, updated_at) VALUES ('s1','PERSONAL','NIFTY','IRON_FLY','OPEN','CONFIRMED',?,?)",
                     (first_at.isoformat(), first_at.isoformat()))
        for seq, (sym, side, strike) in enumerate((("NIFTY26NOV24000CE", "BUY", 24000), ("NIFTY26NOV24200CE", "SELL", 24200))):
            conn.execute("INSERT INTO strategy_legs (leg_key, strategy_id, ref_kind, leg_ref, transaction_side, "
                         "position_effect, instrument_type, option_right, role, quantity_ratio, lot_size, expiry, strike,"
                         " exchange, tradingsymbol, seq, added_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (f"PERSONAL_LEG:{seq}", "s1", "PERSONAL_LEG", str(seq), side, "OPEN", "OPTION", "CE", "SINGLE",
                          1, 75, EXPIRY, strike, "NFO", sym, seq, first_at.isoformat()))
        conn.execute("INSERT INTO strategy_events VALUES ('e1','s1','ENTERED',?, '{}')", (first_at.isoformat(),))
        if dissolved:
            conn.execute("INSERT INTO strategy_events VALUES ('e2','s1','DISSOLVED',?, '{}')", (first_at.isoformat(),))
    return repo


def test_strategy_idea_alerts_of_the_session_become_packages_with_their_template_exits(tmp_path):
    with _idea_store(tmp_path).connect() as conn:
        out = ps.for_day(DAY, live_conn=conn, master_rows=MASTER, model={}, lots=None, templates=TEMPLATES)
    assert [p["id"] for p in out] == ["a1"]                     # only this session's STRATEGY_IDEA alerts
    p = out[0]
    assert p["source"] == ps.IDEA and p["at"] == T0 and p["exits"] == EXITS and "leg_gaps" not in p
    assert [(leg.key, leg.side, leg.ratio, leg.lot_size) for leg in p["legs"]] == [
        (LONG, "BUY", 1, 75.0), (SHORT, "SELL", 1, 75.0)]
    tick = {i["key"]: (i["tick"], i["tick_basis"]) for i in p["leg_info"]}
    assert tick[LONG] == (0.05, "instrument master") and tick[SHORT][0] == 0.05 and tick[SHORT][1] != "instrument master"


def test_held_strategies_first_recorded_that_session_are_packages_held_to_expiry_without_a_template(tmp_path):
    with _tracker(tmp_path).connect() as conn:
        out = ps.for_day(DAY, tracker_conn=conn, master_rows=MASTER, model={}, lots=None, templates=TEMPLATES)
    assert len(out) == 1 and out[0]["source"] == ps.HELD and out[0]["exits"] == ps.HOLD_TO_EXPIRY
    with _tracker(tmp_path, dissolved=True, name="b").connect() as conn:
        assert ps.for_day(DAY, tracker_conn=conn, master_rows=MASTER, model={}, lots=None, templates=TEMPLATES) == []
    with _tracker(tmp_path, first_at=T0 - timedelta(days=1), name="c").connect() as conn:
        assert ps.for_day(DAY, tracker_conn=conn, master_rows=MASTER, model={}, lots=None, templates=TEMPLATES) == []


def test_point_in_time_lot_is_the_one_nse_printed_and_unlisted_or_expired_legs_are_incomplete():
    lots = FoLots({"first": "2024-07-08", "lots": {"NIFTY": [[EXPIRY, "2026-11-01", 65]]}})
    raw = {"id": "x", "legs": [{"instrument_id": LONG, "side": "BUY", "ratio": 1, "stated_lot": 75}]}
    got = ps.checked(raw, DAY, ps.master_index(MASTER), {}, lots)
    assert got["legs"][0].lot_size == 65 and got["leg_info"][0]["lot_basis"] == "NSE_FO_BHAVCOPY_LOT"
    assert got["leg_info"][0]["stated_lot"] == 75                   # the stated lot is kept, never used
    for key, kind in (("NFO:NIFTY26NOV99999CE", ps.NOT_LISTED), ("NFO:NIFTY26NOV10OLDCE", ps.NOT_LISTED),
                      ("BFO:SENSEX26NOV80000CE", ps.NO_MASTER)):
        bad = ps.checked({"id": "y", "legs": [{"instrument_id": key, "side": "BUY", "ratio": 1}]}, DAY,
                         ps.master_index(MASTER), {}, lots)
        assert bad["leg_gaps"][0]["kind"] == kind and not bad["legs"]
    out = pr.block(None, [{**bad, "at": T0, "units": 1, "label": "y"}], CFG)
    assert out["counts"][pf.INCOMPLETE] == 1 and "SENSEX" in out["packages"][0]["reason"]


def _book(at, bids, asks):
    return ex.Quote(at, tuple(bids), tuple(asks))


def _entry():
    legs = [pf.PackageLeg(LONG, "BUY", 1, 75.0, 0.05), pf.PackageLeg(SHORT, "SELL", 1, 75.0, 0.05)]
    books = {LONG: [_book(T0, [(119.9, 750)], [(120.0, 750)])], SHORT: [_book(T0, [(60.0, 750)], [(60.1, 750)])]}
    info = [{"key": LONG, "type": "CE", "strike": 24000.0, "expiry": EXPIRY, "underlying": "NIFTY"},
            {"key": SHORT, "type": "CE", "strike": 24200.0, "expiry": EXPIRY, "underlying": "NIFTY"}]
    return legs, info, pf.replay(legs, books, T0, 1, CFG)


def _close(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 15, 30, tzinfo=IST)


def _closes(days):
    return [(d, _close(d)) for d in days]


def _books_at(marks: dict):
    """day -> (long bid, short ask) at 15:29:50, or None (no capture that day)."""
    def read(day, start, end):
        if day not in marks:
            return None
        if marks[day] == "gap":
            return {LONG: [_book(_close(day) - timedelta(seconds=10), [(1, 75)], [(2, 75)])], SHORT: []}
        lb, sa = marks[day]
        at = _close(day) - timedelta(seconds=10)
        return {LONG: [_book(at, [(lb, 750)], [(lb + 1, 750)])], SHORT: [_book(at, [(sa - 1, 750)], [(sa, 750)])]}
    return read


def test_exit_takes_the_target_at_a_close_liquidated_on_the_recorded_books_net_of_charges():
    from option_charges import load_costs
    legs, info, entry = _entry()
    d1, d2 = DAY, date(2026, 11, 13)
    out = pe.exit_package(entry, legs, info, EXITS, entry_day=DAY, entry_at=T0, closes=_closes([d1, d2]),
                          books_at=_books_at({d1: (125.0, 62.0), d2: (205.0, 70.0)}), settle=lambda _d: None,
                          costs=load_costs(), cfg=CFG)
    assert out["outcome"] == pe.TARGET and out["exit_day"] == d2.isoformat() and out["sessions_held"] == 2
    assert out["gross"] == pytest.approx(((205 - 120) + (60 - 70)) * 75)    # bought leg sold at the bid, sold leg bought back
    assert out["charges"] > 0 and out["net"] == pytest.approx(out["gross"] - out["charges"])
    assert out["max_profit"] == pytest.approx((200 - 60) * 75)


def test_exit_settles_at_expiry_and_says_the_settlement_basis():
    legs, info, entry = _entry()
    expiry = date.fromisoformat(EXPIRY)
    out = pe.exit_package(entry, legs, info, ps.HOLD_TO_EXPIRY, entry_day=DAY, entry_at=T0,
                          closes=_closes([DAY, expiry]), books_at=_books_at({DAY: (125.0, 62.0)}),
                          settle=lambda d: (24100.0, "STAND_IN: test") if d == expiry else None, costs=None, cfg=CFG)
    assert out["outcome"] == pe.EXPIRY and out["rule"] == "HOLD_TO_EXPIRY"
    assert out["gross"] == pytest.approx((100 - 120 + 60) * 75) and out["settlement"]["value"] == 24100.0
    assert out["net"] is None and out["net_reason"].startswith("CHARGES_UNAVAILABLE")   # no fee schedule: no rupee figure
    gone = pe.exit_package(entry, legs, info, ps.HOLD_TO_EXPIRY, entry_day=DAY, entry_at=T0,
                           closes=_closes([DAY, expiry]), books_at=_books_at({DAY: (125.0, 62.0)}),
                           settle=lambda _d: None, costs=None, cfg=CFG)
    assert gone["outcome"] == pf.INCOMPLETE and "settlement" in gone["reason"]


def test_exit_close_without_synchronised_books_is_incomplete_and_a_record_that_ends_leaves_it_open():
    legs, info, entry = _entry()
    d2 = date(2026, 11, 13)
    gap = pe.exit_package(entry, legs, info, EXITS, entry_day=DAY, entry_at=T0, closes=_closes([DAY, d2]),
                          books_at=_books_at({DAY: "gap"}), settle=lambda _d: None, costs=None, cfg=CFG)
    assert gap["outcome"] == pf.INCOMPLETE and SHORT in gap["reason"]
    open_ = pe.exit_package(entry, legs, info, EXITS, entry_day=DAY, entry_at=T0, closes=_closes([DAY, d2]),
                            books_at=_books_at({DAY: (125.0, 62.0)}), settle=lambda _d: None, costs=None, cfg=CFG)
    assert open_["outcome"] == pe.OPEN and DAY.isoformat() in open_["reason"]


def test_block_enters_and_exits_the_days_packages_and_totals_the_net_after_costs(tmp_path):
    from option_charges import load_costs
    legs, info, _ = _entry()
    pack = {"id": "a1", "label": "Strategy idea", "source": ps.IDEA, "at": T0, "units": 1, "legs": legs,
            "leg_info": info, "exits": EXITS}

    def packets(_root, key, _s, _e):
        bid, ask = (119.9, 120.0) if key == LONG else (60.0, 60.1)
        at = int(T0.timestamp() * 1_000_000)
        return [{"exchange_timestamp": at, "depth": {"buy": [{"price": bid, "quantity": 750}],
                                                     "sell": [{"price": ask, "quantity": 750}]}}]
    d2 = date(2026, 11, 13)
    reads = {"closes": lambda *_a: _closes([DAY, d2]), "costs": load_costs(), "settle": lambda *_a: None,
             "books_at": lambda day, s, e, _keys: _books_at({DAY: (125.0, 62.0), d2: (205.0, 70.0)})(day, s, e)}
    out = pr.block(tmp_path, [pack], CFG, read=packets, exit_reads=reads)
    row = out["packages"][0]
    assert row["state"] == pf.FILLED and row["exit"]["outcome"] == pe.TARGET and row["source"] == ps.IDEA
    assert out["net_after_costs"] == row["exit"]["net"] and out["exits"] == {pe.TARGET: 1}
    assert any("net after costs" in line and "TARGET" in line for line in pr.lines(out))


def test_read_day_reads_both_stores_and_a_day_without_an_option_master_names_every_leg_masterless(tmp_path):
    live, tracker = _idea_store(tmp_path), _tracker(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    out = ps.read_day(DAY, tmp_path / "no-data", live.database_path, tracker.database_path, work)
    assert sorted(p["source"] for p in out) == [ps.HELD, ps.IDEA]
    assert all(g["kind"] == ps.NO_MASTER for p in out for g in p["leg_gaps"])      # no master recorded: never priced
