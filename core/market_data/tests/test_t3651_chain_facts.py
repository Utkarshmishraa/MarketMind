"""T-3651: the option-chain facts known BEFORE a moment, from the recorder's own store (the market-data second opinion on
every alert). SIMULATED snapshots, fixed instants. Fails on the code before T-3651 (no market_data.chain_facts)."""
from __future__ import annotations

import gzip
import json
import sqlite3
from datetime import datetime

import pytest

from market_data import chain_facts as cf
from market_data.options import IST
from market_data.snapshots import SCHEMA


def ist(hh, mm, ss=0):
    return datetime(2026, 11, 16, hh, mm, ss, tzinfo=IST)


def snap(conn, minute: datetime, *, pcr, ce, pe, iv, quote=None, symbol="NIFTY", expiry="2026-11-17", spot=24000.0,
         max_pain=24100.0):
    cur = conn.execute("INSERT INTO chain_snapshots (captured_at, quote_time, symbol, expiry, source, spot, atm, pcr, max_pain,"
                       " total_ce_oi, total_pe_oi) VALUES (?,?,?,?,'SIMULATED',?,24000,?,?,?,?)",
                       (minute.isoformat(), (quote or minute).isoformat(), symbol, expiry, spot, pcr, max_pain, ce, pe))
    for side, v in (("CE", iv - 1), ("PE", iv + 1)):
        conn.execute("INSERT INTO chain_rows (snapshot_id, strike, side, iv) VALUES (?, 24000, ?, ?)", (cur.lastrowid, side, v))


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.executescript(SCHEMA)
    snap(c, ist(9, 30), pcr=0.9, ce=1000, pe=900, iv=12.0)
    snap(c, ist(10, 0), pcr=1.1, ce=1100, pe=1210, iv=13.0)
    snap(c, ist(10, 1), pcr=2.0, ce=1, pe=2, iv=40.0)             # the minute the alert fires in: not yet complete
    return c


def test_facts_known_before_t_with_their_changes(conn):
    got = cf.facts(conn, "nifty", ist(10, 1, 30))
    assert got["status"] == "OK" and got["as_of"] == ist(10, 0).isoformat()   # 10:01 had not ended at 10:01:30
    assert got["pcr"] == 1.1 and got["pcr_change"] == pytest.approx(0.2)
    assert got["ce_oi_change_pct"] == pytest.approx(10.0) and got["pe_oi_change_pct"] == pytest.approx(34.4444, abs=1e-3)
    assert got["atm_iv"] == 13.0 and got["atm_iv_change"] == pytest.approx(1.0)
    assert got["max_pain_distance_pct"] == pytest.approx(100 / 24000 * 100, abs=1e-3)


def test_quotes_newer_than_t_are_not_known_before_t(conn):
    snap(conn, ist(10, 5), pcr=3.0, ce=5, pe=15, iv=50.0, quote=ist(10, 7))
    got = cf.facts(conn, "NIFTY", ist(10, 6, 30))
    assert got["as_of"] == ist(10, 1).isoformat()                  # 10:05's quotes are from 10:07: skipped


def test_missing_facts_are_unknown_never_zero(conn):
    early = cf.facts(conn, "NIFTY", ist(9, 31, 5))
    assert early["status"] == "OK" and early["pcr"] == 0.9
    assert {early[k] for k in ("pcr_change", "ce_oi_change_pct", "pe_oi_change_pct", "atm_iv_change")} == {cf.UNKNOWN}
    stock = cf.facts(conn, "SBIN", ist(10, 1, 30))
    assert stock["status"] == cf.UNKNOWN and {stock[k] for k in cf.FIELDS} == {cf.UNKNOWN}
    assert "no option chain recorded" in stock["reason"]
    stale = cf.facts(conn, "NIFTY", ist(10, 30))
    assert stale["status"] == cf.UNKNOWN and "minutes before the alert" in stale["reason"]
    before_open = cf.facts(conn, "NIFTY", ist(9, 20))
    assert before_open["status"] == cf.UNKNOWN


def test_the_backfill_loads_the_archive_atm_rows_and_answers_the_same(tmp_path):
    day = tmp_path / "2026-11-16"
    day.mkdir()
    snaps = [{"snapshot_id": 7, "captured_at": ist(10, 0).isoformat(), "quote_time": ist(10, 0).isoformat(), "symbol": "NIFTY",
              "expiry": "2026-11-17", "source": "KITE_LIVE", "spot": 24000.0, "atm": 24000.0, "pcr": 1.1, "max_pain": 24100.0,
              "total_ce_oi": 1100, "total_pe_oi": 1210}]
    rows = [{"snapshot_id": 7, "strike": 24000.0, "side": s, "iv": v} for s, v in (("CE", 12.0), ("PE", 14.0))]
    rows.append({"snapshot_id": 7, "strike": 24500.0, "side": "CE", "iv": 99.0})   # not ATM: not loaded
    for name, body in (("chain_snapshots", snaps), ("chain_rows", rows)):
        with gzip.open(day / f"{name}.jsonl.gz", "wt", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(x) + "\n" for x in body))
    conn = sqlite3.connect(":memory:")
    assert cf.load_archive([day], conn) == 1
    assert conn.execute("SELECT COUNT(*) FROM chain_rows").fetchone()[0] == 2
    [out] = cf.backfill([{"key": "k", "at": ist(10, 2).isoformat(), "symbol": "SBIN", "is_index": False}], conn)
    assert out["market_chain"]["atm_iv"] == 13.0 and out["own_chain"]["status"] == cf.UNKNOWN
