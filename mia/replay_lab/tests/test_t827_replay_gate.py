"""T-827: a recorded session's taped quotes replayed through the live liquidity check give the live verdicts; a
different verdict is reported, never hidden; no network is used. SIMULATED session, tape and database."""
import json
import socket
import sqlite3
from datetime import datetime

import pytest

from quote_tape import DESK_TAPE_FILE, IST, QuoteTape
from replay_lab.tools import replay_gate

LIMITS = {"max_bid_ask_spread_percent": 2.0, "min_option_volume": 100, "min_option_oi": 500}
SHOWN = datetime(2026, 10, 19, 10, 0, 30, tzinfo=IST)


def quote(ts, bid, ask, vol=9e5, oi=4e5):
    return {"tradingsymbol": ts, "source": "KITE_WS_LIVE", "timestamp": "2026-10-19T10:00:20+05:30", "lot_size": 65,
            "strike": 23000.0, "option_type": "PE",
            "leg": {"tradingsymbol": ts, "bidprice": bid, "askPrice": ask, "lastPrice": ask, "totalTradedVolume": vol, "openInterest": oi}}


@pytest.fixture
def session(tmp_path):
    tape = QuoteTape(tmp_path / "live_sessions", DESK_TAPE_FILE)
    at = datetime(2026, 10, 19, 10, 0, 25, tzinfo=IST)
    tape.record(quote("NIFTY26O2023000PE", 100.0, 100.5), received=at)   # tight, liquid: OK
    tape.record(quote("NIFTY26O2023100PE", 100.0, 110.0), received=at)   # 10 % spread: not OK
    db = tmp_path / "o.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE notification_inbox (event_id TEXT PRIMARY KEY, payload_json TEXT)")
        conn.execute("CREATE TABLE idea_alert_snapshots (event_id TEXT PRIMARY KEY, idea_id TEXT, mode TEXT, session TEXT,"
                     " first_shown_at TEXT, quote_verdict TEXT, quote_source TEXT)")
        for eid, ts, verdict in (("e1", "NIFTY26O2023000PE", "OK"), ("e2", "NIFTY26O2023100PE", "OK"), ("e3", "NIFTY26O2023200PE", "NO_QUOTE")):
            contract = {"tradingsymbol": ts, "underlying": "NIFTY", "strike": 23000, "option_type": "PE", "lot_size": 65}
            conn.execute("INSERT INTO notification_inbox VALUES (?,?)", (eid, json.dumps({"contract": contract})))
            conn.execute("INSERT INTO idea_alert_snapshots VALUES (?,?,?,?,?,?,?)",
                         (eid, "i-" + eid, "LIVE", "2026-10-19", SHOWN.isoformat(), verdict, "KITE_WS_LIVE"))
    return tmp_path / "live_sessions", db


def test_replayed_verdicts_match_or_are_reported(session, monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("the replay must not open a network connection")
    monkeypatch.setattr(socket, "create_connection", no_network)
    tapes, db = session
    report = replay_gate.run("2026-10-19", db, tapes, LIMITS)
    assert report["cards"] == 3 and "Kite never contacted" in report["label"]
    by = {r["event_id"]: r for r in report["rows"]}
    assert by["e1"]["outcome"] == "MATCH" and by["e1"]["replayed"]["verdict"] == "OK"
    assert by["e2"]["outcome"] == "MISMATCH" and by["e2"]["replayed"]["verdict"] != "OK"   # a different verdict is shown
    assert by["e3"]["outcome"] == "NO_TAPE"
    assert report["counts"] == {"MATCH": 1, "MISMATCH": 1, "NO_TAPE": 1}


def test_a_session_without_a_tape_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="no option-quote tape for 2026-10-19"):
        replay_gate.run("2026-10-19", tmp_path / "o.sqlite3", tmp_path, LIMITS)
