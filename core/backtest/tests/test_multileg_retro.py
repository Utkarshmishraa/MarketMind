"""Owner 16 Nov 2026 night: the multi-leg Strategy ideas replayed from recorded quotes. The LIVE proposer runs over a
fixture session's recorded inputs (option master recorded before the open, 1-minute index bars, a quote tape), every
input cut at the decision; each idea is walked by the one engine and stored ONLY in the replayed table. Fixed dates,
SIMULATED.

Old behaviour: there was no replay of the proposer (12-13 Nov held tapes but no ideas), so no replayed set existed."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from backtest import multileg_retro as mr
from ideas.tests import test_t3612_multileg_alert as t3612

DAY = t3612.NOW.date()   # Tue 17 Nov 2026 (a trading day)
IST = t3612.IST


def fixture_root(tmp_path):
    root = tmp_path / "replay-data"
    snaps = root / "catalogue" / "snapshots"
    snaps.mkdir(parents=True)
    rows = [{"tradingsymbol": c.tradingsymbol, "instrument_token": c.instrument_token, "name": "NIFTY",
             "expiry": c.expiry.isoformat(), "strike": c.strike, "option_type": c.option_type, "lot_size": c.lot_size,
             "tick_size": 0.05} for c in t3612.CHAIN]
    (snaps / "nfo_options_20261116T103000.000000Z.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    (snaps / "nfo_options_20261117T103000.000000Z.json").write_text(json.dumps({"rows": []}), encoding="utf-8")  # after
    minute = root / "minute_history" / "minute"
    minute.mkdir(parents=True)
    candles, d = [], DAY - timedelta(days=12)
    while d <= DAY:
        if d.weekday() < 5:
            t = datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST)
            end = datetime(d.year, d.month, d.day, 15, 30, tzinfo=IST) if d < DAY else t3612.NOW
            i = 0
            while t < end:
                px = t3612.SPOT + (i % 7) - 3
                candles.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), px, px + 2, px - 2, px, 0])
                t += timedelta(minutes=1)
                i += 1
        d += timedelta(days=1)
    (minute / "NIFTY_50.json").write_text(json.dumps({"candles": candles}), encoding="utf-8")
    tape = root / "live_sessions" / DAY.isoformat()
    tape.mkdir(parents=True)
    lines = []
    for c in t3612.CHAIN:
        b = t3612.BOOKS[c.tradingsymbol]
        stamped = t3612.NOW - timedelta(seconds=10)
        body = {"tradingsymbol": c.tradingsymbol, "timestamp": stamped.isoformat(), "lot_size": c.lot_size,
                "leg": {"bidprice": b.bid, "askPrice": b.ask, "bidQty": 750.0, "askQty": 750.0}}
        lines.append(json.dumps({"r": (stamped + timedelta(seconds=1)).isoformat(), "q": body}) + "\n")
    (tape / "option_quotes.ndjson").write_text("".join(lines), encoding="utf-8")
    return root


def test_the_live_proposer_replays_a_taped_session_into_the_replayed_table_only(tmp_path):
    from ideas.paper_ledger import PaperLedger
    root = fixture_root(tmp_path)
    ledger = PaperLedger(tmp_path / "paper-ledger.sqlite3")
    body = mr.run(root, DAY, DAY, ledger=ledger, work=tmp_path / "work")
    day = body["sessions"][0]
    assert day["master"].startswith("nfo_options_20261116")            # the master recorded before the open
    names = {f"{p['template']} {p['underlying']}" for p in day["posted"]}
    assert {"IRON_CONDOR NIFTY", "LONG_STRADDLE NIFTY"} <= names       # the neutral templates form at 10:00
    assert body["alerts"] == len(day["posted"]) and body["rows"]
    formed = [r for r in body["rows"] if r["state"] == "FORMED"]
    assert formed and all(r["provenance"] == "REPLAYED" for r in body["rows"])
    assert all(r["decided_at"] <= t3612.NOW.isoformat() for r in formed)
    with ledger.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM paper_multileg").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM paper_multileg_replayed").fetchone()[0] == len(body["rows"])
    text = "\n".join(mr.report_lines(body, DAY, DAY))
    assert "REPLAYED FROM RECORDED QUOTES" in text and "| IRON_CONDOR | NIFTY |" in text
