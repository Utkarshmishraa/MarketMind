"""T-3651 (owner 15 Nov 2026): the option-chain facts of one underlying as the recorded chain knew them BEFORE a moment T,
for the market-data second opinion on every alert (ideas/alerts/second_opinion.py keeps the fact log, ai/ the model).

Read only, from this service's own snapshot store (market_data/snapshots.py, the T-164 recorder): the newest snapshot of the
nearest expiry whose minute ended before T (``captured_at`` + 1 minute <= T: a minute is complete only after it ends) and
whose quotes are not newer than T, and the snapshot ``LOOKBACK_MINUTES`` before it for the changes. A fact that cannot be
had is the string ``UNKNOWN`` with its reason, never 0: no chain recorded for the symbol (stocks: the recorder keeps the
index chains), nothing within ``MAX_AGE_MINUTES`` before T, no earlier snapshot for a change, an ATM row without IV.

Facts (raw, no direction; the model signs them with the alert's side):
  pcr, pcr_change                  put-call OI ratio of the expiry and its change over the lookback
  ce_oi_change_pct, pe_oi_change_pct  % change of total call / put OI over the lookback
  atm_iv, atm_iv_change            ATM strike's IV (CE and PE averaged, as atm_iv_history) and its change, IV points
  max_pain_distance_pct            (max pain - spot) / spot, %

GET /api/snapshots/chain-facts?symbol=NIFTY&at=<ISO with offset> serves ``facts`` (market_data/api.py). The backfill
(``python -m market_data.chain_facts backfill``) runs the same ``facts`` over a store loaded from the after-close archive
(``<data>/archive/<day>/chain_snapshots.jsonl.gz`` + ``chain_rows.jsonl.gz``), never the live store. Information only:
nothing here decides, blocks or orders anything.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from market_data.options import IST

UNKNOWN = "UNKNOWN"
LOOKBACK_MINUTES = 30   # technical: the window the changes are measured over. UNCALIBRATED
MAX_AGE_MINUTES = 5     # technical: a snapshot older than this before T is not "the chain at T"
FIELDS = ("pcr", "pcr_change", "ce_oi_change_pct", "pe_oi_change_pct", "atm_iv", "atm_iv_change", "max_pain_distance_pct")


def _ist(at: datetime) -> datetime:
    return at.astimezone(IST) if at.tzinfo else at.replace(tzinfo=IST)


def _stamp(at: datetime) -> str:
    """The recorder's ``captured_at`` spelling (IST, seconds, +05:30), so the store's text order is time order."""
    return _ist(at).replace(microsecond=0).isoformat()


def unknown(symbol: str | None, reason: str) -> dict:
    return {"status": UNKNOWN, "symbol": symbol, "reason": reason, **dict.fromkeys(FIELDS, UNKNOWN)}


def _snapshot(conn: sqlite3.Connection, symbol: str, upto: str, day_start: str, expiry: str | None, quotes_by: str):
    sql = ("SELECT id, captured_at, quote_time, expiry, spot, atm, pcr, max_pain, total_ce_oi, total_pe_oi "
           "FROM chain_snapshots WHERE symbol = ? AND captured_at <= ? AND captured_at >= ? AND expiry >= ?"
           + (" AND expiry = ?" if expiry else "") + " ORDER BY captured_at DESC, expiry ASC LIMIT 8")
    args = [symbol, upto, day_start, day_start[:10], *([expiry] if expiry else [])]
    for row in conn.execute(sql, args).fetchall():
        quote = row[2]
        if quote:
            try:
                if datetime.fromisoformat(str(quote)) > datetime.fromisoformat(quotes_by):
                    continue   # its quotes are newer than T: not known before T
            except ValueError:
                pass
        return row
    return None


def _atm_iv(conn: sqlite3.Connection, snapshot_id: int, atm: Any) -> float | None:
    if atm is None:
        return None
    got = conn.execute("SELECT AVG(iv) FROM chain_rows WHERE snapshot_id = ? AND strike = ? AND iv IS NOT NULL AND iv > 0",
                       (snapshot_id, atm)).fetchone()
    return None if not got or got[0] is None else float(got[0])


def _pct(now: Any, then: Any) -> float | str:
    try:
        now, then = float(now), float(then)
    except (TypeError, ValueError):
        return UNKNOWN
    return round((now - then) / then * 100.0, 4) if then > 0 else UNKNOWN


def facts(conn: sqlite3.Connection, symbol: str, at: datetime, *, lookback_minutes: int = LOOKBACK_MINUTES,
          max_age_minutes: int = MAX_AGE_MINUTES) -> dict:
    """The chain facts of ``symbol`` known before ``at`` (see the module text); every missing fact is UNKNOWN."""
    symbol = str(symbol or "").strip().upper()
    at = _ist(at)
    day_start = _stamp(at.replace(hour=0, minute=0, second=0, microsecond=0))
    upto = _stamp(at - timedelta(minutes=1))   # the minute must have ended before T
    now = _snapshot(conn, symbol, upto, day_start, None, at.isoformat())
    if now is None:
        has_any = conn.execute("SELECT 1 FROM chain_snapshots WHERE symbol = ? LIMIT 1", (symbol,)).fetchone()
        return unknown(symbol, "no option chain recorded for this symbol" if not has_any
                       else "no recorded chain before the alert in its session")
    sid, captured, _quote, expiry, spot, atm, pcr, max_pain, ce_oi, pe_oi = now
    age = (at - datetime.fromisoformat(captured)).total_seconds() / 60.0
    if age > max_age_minutes + 1:
        return unknown(symbol, f"newest recorded chain was {age:.0f} minutes before the alert")
    then = _snapshot(conn, symbol, _stamp(datetime.fromisoformat(captured) - timedelta(minutes=lookback_minutes)),
                     day_start, expiry, at.isoformat())
    iv_now = _atm_iv(conn, sid, atm)
    out: dict[str, Any] = {"status": "OK", "symbol": symbol, "as_of": captured, "expiry": expiry, "spot": spot,
                           "lookback_minutes": lookback_minutes, "reason": None}
    out["pcr"] = round(float(pcr), 4) if pcr is not None else UNKNOWN
    out["max_pain_distance_pct"] = (round((float(max_pain) - float(spot)) / float(spot) * 100.0, 4)
                                    if max_pain is not None and spot else UNKNOWN)
    out["atm_iv"] = round(iv_now, 4) if iv_now is not None else UNKNOWN
    if then is None:
        out.update(pcr_change=UNKNOWN, ce_oi_change_pct=UNKNOWN, pe_oi_change_pct=UNKNOWN, atm_iv_change=UNKNOWN,
                   change_reason=f"no recorded chain {lookback_minutes} minutes earlier in the session")
        return out
    t_sid, _c, _q, _e, _s, t_atm, t_pcr, _mp, t_ce, t_pe = then
    out["pcr_change"] = round(float(pcr) - float(t_pcr), 4) if pcr is not None and t_pcr is not None else UNKNOWN
    out["ce_oi_change_pct"], out["pe_oi_change_pct"] = _pct(ce_oi, t_ce), _pct(pe_oi, t_pe)
    iv_then = _atm_iv(conn, t_sid, t_atm)
    out["atm_iv_change"] = round(iv_now - iv_then, 4) if iv_now is not None and iv_then is not None else UNKNOWN
    out["then_as_of"] = _c
    return out


# ── the backfill: the same facts over the after-close archive (a temporary store, never the live one) ──

SNAPSHOT_COLUMNS = ("captured_at", "quote_time", "symbol", "expiry", "source", "spot", "atm", "pcr", "pcr_atm_5",
                    "max_pain", "total_ce_oi", "total_pe_oi")


def load_archive(days: list[Path], conn: sqlite3.Connection) -> int:
    """Load each archived day's snapshots and their ATM rows (the only rows ``facts`` reads) into ``conn`` (the store's
    schema). Snapshot ids are renumbered per day. Returns the snapshots loaded."""
    from market_data.snapshots import SCHEMA
    conn.executescript(SCHEMA)
    loaded = 0
    for day in sorted(days):
        snaps, rows = day / "chain_snapshots.jsonl.gz", day / "chain_rows.jsonl.gz"
        if not snaps.is_file() or not rows.is_file():
            continue
        ids: dict[int, tuple[int, float]] = {}
        with gzip.open(snaps, "rt", encoding="utf-8") as fh:
            for line in fh:
                s = json.loads(line)
                cur = conn.execute(f"INSERT OR IGNORE INTO chain_snapshots ({','.join(SNAPSHOT_COLUMNS)}) VALUES "
                                   f"({','.join('?' * len(SNAPSHOT_COLUMNS))})", [s.get(c) for c in SNAPSHOT_COLUMNS])
                if cur.rowcount:
                    ids[int(s["snapshot_id"])] = (int(cur.lastrowid), s.get("atm"))
                    loaded += 1
        with gzip.open(rows, "rt", encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                got = ids.get(int(r.get("snapshot_id") or -1))
                if got and r.get("strike") == got[1]:
                    conn.execute("INSERT OR IGNORE INTO chain_rows (snapshot_id, strike, side, ltp, bid, ask, oi, oi_change,"
                                 " volume, iv) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                 (got[0], r["strike"], r["side"], r.get("ltp"), r.get("bid"), r.get("ask"), r.get("oi"),
                                  r.get("oi_change"), r.get("volume"), r.get("iv")))
        conn.commit()
    return loaded


def backfill(alerts: list[dict], conn: sqlite3.Connection, market_symbol: str = "NIFTY") -> list[dict]:
    """{key, market_chain, own_chain} for each alert {key, at, symbol, is_index}: the market's chain (NIFTY) and the
    alert's own underlying's chain (UNKNOWN for a stock: the recorder keeps index chains only)."""
    out = []
    for a in alerts:
        at = datetime.fromisoformat(a["at"])
        own = facts(conn, a["symbol"], at) if a.get("is_index") else unknown(a.get("symbol"), "no option chain recorded for stocks")
        out.append({"key": a["key"], "market_chain": facts(conn, market_symbol, at), "own_chain": own})
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="T-3651 chain facts known before T (backfill over the archive)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backfill")
    b.add_argument("--archive", required=True, help="folder holding <YYYY-MM-DD>/chain_*.jsonl.gz")
    b.add_argument("--alerts", required=True, help="JSON lines {key, at, symbol, is_index}")
    b.add_argument("--out", required=True)
    b.add_argument("--work-db", required=True, help="a NEW sqlite file for the loaded archive (never the live store)")
    args = parser.parse_args(argv)
    work = Path(args.work_db)
    if work.exists():
        print(f"CONFIG: {work} exists: pass a new file", file=sys.stderr)
        return 2
    from shared.observability.sqlite_pool import pooled_connection
    with pooled_connection(work) as conn:
        n = load_archive([p for p in Path(args.archive).iterdir() if p.is_dir()], conn)
        alerts = [json.loads(x) for x in Path(args.alerts).read_text(encoding="utf-8").splitlines() if x.strip()]
        rows = backfill(alerts, conn)
    Path(args.out).write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")
    known = sum(r["market_chain"]["status"] == "OK" for r in rows)
    print(f"chain facts: {n} snapshots loaded, {len(rows)} alerts, market chain known for {known}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
