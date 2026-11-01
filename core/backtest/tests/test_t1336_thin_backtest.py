"""T-1336: the THIN backtest scorer labels with replay_gate, fills at the taped ask / bid (else CANDLE, labelled), costs
a CANDLE side with the half-spread, reports Wilson intervals and keeps 22 Oct as the holdout. SIMULATED database and
tape only; no network, and the live database is only ever copied read-only."""
import json
import socket
import sqlite3
from datetime import datetime, timedelta

import pytest

from ideas import paper_ledger
from quote_tape import DESK_TAPE_FILE, IST, QuoteTape, TapeReplay
from backtest.outcomes import costs_for
from option_charges import load_costs
from backtest.tools import thin_backtest as tb

LIMITS = {"max_bid_ask_spread_percent": 2.0, "min_option_volume": 100, "min_option_oi": 500}
COSTS = load_costs()   # the real config/costs.yaml: charges known, so net rupees are numbers
SESSION = "2026-10-19"
CARD = datetime(2026, 10, 19, 10, 0, 30, tzinfo=IST)
EXIT = datetime(2026, 10, 19, 11, 0, 0, tzinfo=IST)


def body(ts, bid, ask, vol=9e5, oi=4e5, stamp="10:00:20"):
    return {"tradingsymbol": ts, "source": "KITE_WS_LIVE", "timestamp": f"{SESSION}T{stamp}+05:30", "lot_size": 50,
            "strike": 1000.0, "option_type": "CE",
            "leg": {"tradingsymbol": ts, "bidprice": bid, "askPrice": ask, "lastPrice": ask,
                    "totalTradedVolume": vol, "openInterest": oi}}


@pytest.fixture
def world(tmp_path, monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("the scorer must not open a network connection")
    monkeypatch.setattr(socket, "create_connection", no_network)
    tapes = tmp_path / "live_sessions"
    tape = QuoteTape(tapes, DESK_TAPE_FILE)
    # OK contract: tight and liquid at the card; taped at entry and at exit
    tape.record(body("OKC", 100.0, 100.5), received=CARD - timedelta(seconds=5))
    tape.record(body("OKC", 100.2, 100.8, stamp="10:00:40"), received=CARD + timedelta(seconds=10))
    tape.record(body("OKC", 120.0, 120.6, stamp="11:00:30"), received=EXIT + timedelta(seconds=30))
    # THIN contract: 10 % spread at the card, nothing taped near the exit
    tape.record(body("THC", 50.0, 55.0, vol=1e3, oi=1e3), received=CARD - timedelta(seconds=5))
    db = tmp_path / "live.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE ideas (idea_id TEXT PRIMARY KEY, kind TEXT, side TEXT)")
        conn.execute("CREATE TABLE idea_outcomes (idea_id TEXT, mode TEXT, session TEXT, family TEXT, tradingsymbol TEXT,"
                     " entry_detected_at TEXT, entry_price REAL, initial_stop REAL, target_1 REAL, risk_points REAL,"
                     " risk_per_lot REAL, first_outcome TEXT, closed INTEGER, exit_type TEXT, exit_at TEXT, exit_price REAL)")
        conn.execute("CREATE TABLE idea_events (event_id TEXT, idea_id TEXT, type TEXT, at TEXT, detected_at TEXT, void_reason TEXT)")
        conn.execute("CREATE TABLE notification_inbox (event_id TEXT PRIMARY KEY, received_at TEXT, payload_json TEXT)")
        for iid, ts, entry, stop, outcome, closed, exit_price in (
                ("i-ok", "OKC", 100.0, 90.0, "T1", 1, 120.0), ("i-thin", "THC", 52.0, 47.0, "STOP", 1, 47.0),
                ("i-open", "OKC", 100.0, 90.0, "NONE", 0, None), ("i-none", "NOQ", 10.0, 9.0, "STOP", 1, 9.0)):
            conn.execute("INSERT INTO ideas VALUES (?,?,?)", (iid, "OPTION", "BUY"))
            conn.execute("INSERT INTO idea_outcomes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (iid, "LIVE", SESSION, "INTRADAY_BREAKOUT", ts, (CARD + timedelta(seconds=10)).isoformat(),
                          entry, stop, entry + 2 * (entry - stop), entry - stop, (entry - stop) * 50, outcome, closed,
                          "TARGET_1_HIT" if outcome == "T1" else "STOP_HIT", EXIT.isoformat() if closed else None,
                          exit_price))
            contract = {"tradingsymbol": ts, "underlying": "ABC", "strike": 1000, "option_type": "CE", "lot_size": 50}
            conn.execute("INSERT INTO idea_events VALUES (?,?,?,?,?,NULL)",
                         ("e-" + iid, iid, "NEW_IDEA", "2026-10-19T09:55:00+05:30", CARD.isoformat()))
            conn.execute("INSERT INTO notification_inbox VALUES (?,?,?)",
                         ("e-" + iid, CARD.isoformat(), json.dumps({"contract": contract})))
            if closed:
                conn.execute("INSERT INTO idea_events VALUES (?,?,?,?,?,NULL)",
                             ("x-" + iid, iid, "TARGET_1_HIT" if outcome == "T1" else "STOP_HIT", EXIT.isoformat(),
                              EXIT.isoformat()))
    return db, tapes


def scored(world):
    db, tapes = world
    copy = tb.copy_db(db, db.parent / "copy" / "o.sqlite3")
    report = tb.run(copy, tapes, [SESSION, "2026-10-22"], "development", LIMITS, COSTS)
    return report, {r["idea_id"]: r for r in report["rows"]}


def test_thin_label_comes_from_replay_gate(world):
    report, rows = scored(world)
    assert "PROVISIONAL" in report["label"] and "Kite never contacted" in report["label"]
    assert rows["i-ok"]["bucket"] == "OK" and rows["i-thin"]["bucket"] == "THIN"
    assert rows["i-none"]["bucket"] == "UNLABELLED"           # no taped quote: never merged into THIN or OK


def test_fill_basis_per_row(world):
    _, rows = scored(world)
    ok, thin = rows["i-ok"], rows["i-thin"]
    assert (ok["entry_basis"], ok["entry_fill"]) == ("TAPE", 100.8)      # the ask nearest the entry detection
    assert (ok["exit_basis"], ok["exit_fill"], ok["exit_time_basis"]) == ("TAPE", 120.0, "DETECTED")   # the bid
    assert (thin["entry_basis"], thin["entry_fill"]) == ("TAPE", 55.0)
    assert (thin["exit_basis"], thin["exit_fill"]) == ("CANDLE", 47.0)   # nothing taped near the exit: labelled
    assert rows["i-open"]["scored"] is False and rows["i-open"]["skip_reason"] == "open"


def test_candle_side_pays_half_the_labelling_spread(world):
    _, rows = scored(world)
    thin = rows["i-thin"]
    expected = costs_for(55.0, 47.0, 50, 1, COSTS, {"entry": 0.0, "exit": 5.0})
    assert thin["costs_rupees"] == expected["total"]
    floor = float(COSTS["slippage"]["min_rupees_per_unit_per_side"])
    assert expected["slippage"] == round((floor + max(2.5, floor)) * 50, 2)   # floor on the taped side, half of 5.0 on the candle side
    assert thin["costs_rupees"] is not None and thin["net_r"] is not None
    assert thin["slippage_basis"] == "floor+half_spread"
    assert thin["net_r"] == round(((47.0 - 55.0) * 50 - expected["total"]) / (5.0 * 50), 4)
    assert thin["candle_net_r"] > thin["net_r"]                          # the candle model hides the spread


def test_nearest_side_matches_paper_ledger_at_its_window(world):
    _, tapes = world
    tape = TapeReplay([tapes / SESSION / DESK_TAPE_FILE])
    at = CARD + timedelta(seconds=10)
    assert tb.nearest_side(tape, "OKC", at, "BUY", window_s=paper_ledger.TAPE_WINDOW_S) == \
        paper_ledger.tape_entry_quote(tape, "OKC", at, "BUY")
    assert tb.nearest_side(tape, "OKC", EXIT - timedelta(seconds=60), "SELL") ==         {"price": 120.0, "at": (EXIT + timedelta(seconds=30)).isoformat()}                  # 90 s away: inside 120 s
    assert tb.nearest_side(tape, "OKC", EXIT - timedelta(seconds=60), "SELL", window_s=60) is None


def test_wilson_interval_and_min_n_flag(world):
    report, _ = scored(world)
    ok = report["summary"]["by_bucket"]["OK"]
    assert (ok["n"], ok["t1"], ok["n_not_scored"]) == (1, 1, 1)
    assert ok["wilson95"] == [0.2065, 1.0] and ok["below_min_n"] is True
    assert ok["basis"]["entry_basis"] == {"TAPE": 1}
    assert report["summary"]["by_bucket"]["THIN"]["t1_rate"] == 0.0


def test_holdout_is_the_latest_quarter_and_16_oct_stays_development():
    dev, hold = tb.split_sessions(["2026-10-16", "2026-10-19", "2026-10-21", "2026-10-22"])
    assert dev == ["2026-10-16", "2026-10-19", "2026-10-21"] and hold == ["2026-10-22"]
    dev, hold = tb.split_sessions(["2026-10-15", "2026-10-16"])
    assert "2026-10-16" in dev and hold == []                            # already seen by T-496: never holdout


def test_holdout_is_scored_only_when_asked(world):
    db, tapes = world
    report = tb.run(db, tapes, [SESSION, "2026-10-22"], "development", LIMITS, COSTS)
    assert report["scored_sessions"] == [SESSION] and report["holdout"] == ["2026-10-22"] and report["ideas"] == 4
    report = tb.run(db, tapes, [SESSION, "2026-10-22"], "holdout", LIMITS, COSTS)
    assert report["scored_sessions"] == ["2026-10-22"] and report["ideas"] == 0


def test_exit_after_the_session_uses_the_bar_time():
    at, basis = tb.exit_time("2026-10-21", "2026-10-21T15:10:00+05:30", "2026-10-22T05:12:37+00:00")
    assert basis == "BAR" and at.isoformat() == "2026-10-21T15:10:00+05:30"


def test_the_session_close_comes_from_the_schedule_not_a_literal():
    # T-360 guard: the F&O close of the day's era (config/session_schedule.yaml); detection at the close counts, a
    # minute later falls back to the bar time
    import shared.session
    from datetime import date
    close = shared.session.load().close_time(date(2026, 10, 21), "FO")
    at_close = datetime.combine(date(2026, 10, 21), close, IST)
    assert tb.exit_time("2026-10-21", "2026-10-21T15:10:00+05:30", at_close.isoformat())[1] == "DETECTED"
    late = (at_close + timedelta(minutes=1)).isoformat()
    assert tb.exit_time("2026-10-21", "2026-10-21T15:10:00+05:30", late)[1] == "BAR"


def test_copy_never_writes_the_source(world):
    db, _ = world
    before = db.read_bytes()
    tb.copy_db(db, db.parent / "c" / "x.sqlite3")
    assert db.read_bytes() == before
