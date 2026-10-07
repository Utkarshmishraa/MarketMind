"""Post-close shadow outcomes of OBSERVED engine signals (T-300).

    python -m signal_engine.outcomes [--date YYYY-MM-DD]        (default: the last session that has observed signals)

For every signal with ``delivery='OBSERVED'`` of a session, walks the stored 1-minute bars of the UNDERLYING after the
signal's 5m bar closed and records, in the engine-owned table ``signal_outcomes`` (same ``engine.sqlite3``):

* stop hit (the signal's ``invalidation``), 1R, 1.5R, or the time exit (``rules.window.end``, 14:30), whichever is first
  for ``first_event`` (STOP / R1 / TIME); ``hit_1r`` / ``hit_1_5r`` say whether that target was reached BEFORE the stop;
* MAE / MFE in R over the walk (until the stop or the time exit), direction-aware: CE is long, PE is short;
* ``r_at_1r`` / ``r_at_1_5r``: the R of the two fixed rules "take the target, else stop, else time exit";
* minutes from the signal close to each event.

Conservative rules: a bar that touches both the stop and a target counts the stop first (and its favourable side is not
counted in MFE); R is measured from ``trigger_close`` to ``invalidation`` (a signal with a zero/wrong-side risk is
recorded INVALID_RISK, never scored). This is SHADOW evidence on the underlying: no option premium, no costs, no order is
involved, and the rules are UNPROVEN. Rows are never deleted; a COMPLETE row is final, a NO_DATA / OPEN row is
re-evaluated on the next run (idempotent).
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional, Sequence

from .bars import IST, to_ist
from .state import connect_db
from .store import ParquetStore, StoreUnavailable
from .types import Bar

log = logging.getLogger("signal_engine.outcomes")
DEFAULT_EXIT_HHMM = "14:30"          # only used when signal_engine.yaml cannot be read; normally rules.window.end
TARGETS_R = (1.0, 1.5)               # the two fixed targets of the shadow study (ideas.yaml options.targets_r[0:2])
OBSERVED = "OBSERVED"
FINAL = ("COMPLETE", "INVALID_RISK")  # never rewritten; NO_DATA / OPEN are re-evaluated

_SCHEMA = """
CREATE TABLE IF NOT EXISTS signal_outcomes (
    signal_id TEXT PRIMARY KEY,
    session TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    status TEXT NOT NULL,
    first_event TEXT,
    minutes_to_first REAL,
    stop_minutes REAL,
    r1_minutes REAL,
    r15_minutes REAL,
    hit_1r INTEGER,
    hit_1_5r INTEGER,
    r_at_1r REAL,
    r_at_1_5r REAL,
    mae_r REAL,
    mfe_r REAL,
    risk_points REAL,
    bars_walked INTEGER,
    exit_at TEXT,
    note TEXT,
    computed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_signal_outcomes_session ON signal_outcomes(session);
"""
_COLUMNS = ("signal_id", "session", "symbol", "side", "status", "first_event", "minutes_to_first", "stop_minutes",
            "r1_minutes", "r15_minutes", "hit_1r", "hit_1_5r", "r_at_1r", "r_at_1_5r", "mae_r", "mfe_r", "risk_points",
            "bars_walked", "exit_at", "note", "computed_at")


def migrate(conn: sqlite3.Connection) -> None:
    """Idempotent: creates the table/index, adds any missing column (future-proof); never drops or deletes."""
    conn.executescript(_SCHEMA)
    have = {r[1] for r in conn.execute("PRAGMA table_info(signal_outcomes)")}
    for col in _COLUMNS:
        if col not in have:
            conn.execute(f"ALTER TABLE signal_outcomes ADD COLUMN {col}")


def _exit_time(day: date, hhmm: str) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=IST)


def exit_hhmm() -> str:
    try:
        from .config import DEFAULT_CONFIG, load_config
        return str(load_config(DEFAULT_CONFIG).rules.window.end)
    except Exception:                       # unreadable config: documented fallback; exit_at is stored on every row
        return DEFAULT_EXIT_HHMM


def evaluate(side: str, entry: float, stop: float, entry_at: datetime, bars: Sequence[Bar], exit_at: datetime) -> dict:
    """Pure walk. ``bars`` are 1m bars of the underlying; only those opening in [entry_at, exit_at) are used."""
    out = {"status": "NO_DATA", "first_event": None, "minutes_to_first": None, "stop_minutes": None, "r1_minutes": None,
           "r15_minutes": None, "hit_1r": None, "hit_1_5r": None, "r_at_1r": None, "r_at_1_5r": None, "mae_r": None,
           "mfe_r": None, "risk_points": None, "bars_walked": 0, "exit_at": exit_at.isoformat(), "note": ""}
    long = side == "CE"
    risk = (entry - stop) if long else (stop - entry)
    # T375-F11: an infinite entry or stop gives an infinite "positive" risk; it is not a level, so never scored
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in (entry, stop)):
        out.update(status="INVALID_RISK", note="entry or stop is not a finite number")
        return out
    out["risk_points"] = round(risk, 4)
    if side not in ("CE", "PE") or not risk > 0:
        out.update(status="INVALID_RISK", note="risk is not positive on the stop side of the entry")
        return out
    walk = sorted((b for b in bars if entry_at <= to_ist(b.ts_open) < exit_at), key=lambda b: to_ist(b.ts_open))
    if not walk:
        out["note"] = "no 1m bars after the signal"
        return out
    t1, t15 = TARGETS_R
    mae = mfe = 0.0
    stop_m = r1_m = r15_m = None
    last = walk[0]
    n = 0

    def mins(b: Bar) -> float:
        return round((to_ist(b.ts_open) - entry_at).total_seconds() / 60.0, 2)

    for b in walk:
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in (b.o, b.h, b.l, b.c)):
            # T375-F12: a NaN / +-inf price is not a reading; scoring past it would give non-finite or invented R
            # values. Nothing is scored; the row stays NO_DATA (re-evaluated on the next run).
            out.update(bars_walked=n, note=f"1m bar at {to_ist(b.ts_open).strftime('%H:%M')} has a non-finite price: not scored")
            return out
        n += 1
        last = b
        adverse = ((entry - b.l) if long else (b.h - entry)) / risk          # >0 = against the trade
        favour = ((b.h - entry) if long else (entry - b.l)) / risk
        mae = max(mae, adverse)
        if adverse >= 1.0:                                                    # stop touched; tie rule: stop first
            stop_m = mins(b)
            break
        mfe = max(mfe, favour)
        if r1_m is None and favour >= t1:
            r1_m = mins(b)
        if r15_m is None and favour >= t15:
            r15_m = mins(b)
    stopped = stop_m is not None
    reached_exit = stopped or to_ist(last.ts_open) + timedelta(minutes=1) >= exit_at
    time_r = None if stopped else ((last.c - entry) if long else (entry - last.c)) / risk
    out.update(bars_walked=n, mae_r=round(mae, 3), mfe_r=round(mfe, 3), stop_minutes=stop_m, r1_minutes=r1_m,
               r15_minutes=r15_m, status="COMPLETE" if reached_exit else "OPEN")
    if not reached_exit:
        out["note"] = "bars end before the time exit and the stop was not hit (data incomplete or session still running)"
    out["hit_1r"] = 1 if r1_m is not None else 0
    out["hit_1_5r"] = 1 if r15_m is not None else 0
    if r1_m is not None:                      # a target is only ever set on a bar before the stop bar
        out["first_event"], out["minutes_to_first"] = "R1", r1_m
    elif stopped:
        out["first_event"], out["minutes_to_first"] = "STOP", stop_m
    elif reached_exit:
        out["first_event"] = "TIME"
        out["minutes_to_first"] = round((exit_at - entry_at).total_seconds() / 60.0, 2)
    # r_at_*: fixed rule "take the target, else the stop, else the time exit"
    for key, tm, tgt in (("r_at_1r", r1_m, t1), ("r_at_1_5r", r15_m, t15)):
        if tm is not None:
            out[key] = tgt
        elif stopped:
            out[key] = -1.0
        elif reached_exit:
            out[key] = round(time_r, 3)
    return out


def _signals(conn: sqlite3.Connection, session: str) -> list:
    return conn.execute("SELECT signal_id, session, symbol, side, trigger_ts_close, trigger_close, invalidation "
                        "FROM signals WHERE session=? AND delivery=? ORDER BY trigger_ts_close, signal_id",
                        (session, OBSERVED)).fetchall()


def last_session(conn: sqlite3.Connection) -> Optional[str]:
    r = conn.execute("SELECT MAX(session) FROM signals WHERE delivery=?", (OBSERVED,)).fetchone()
    return r[0] if r and r[0] else None


def run(session: Optional[str], db_path: Path, data_root: Path, exit_at_hhmm: Optional[str] = None,
        now: Optional[datetime] = None) -> dict:
    """Compute and persist outcomes for one session. Returns counts. Raises StoreUnavailable without pyarrow."""
    db_path = Path(db_path)
    if not db_path.exists():
        return {"session": session, "signals": 0, "note": "no engine database (engine never ran on this machine)"}
    conn = connect_db(db_path)
    try:
        migrate(conn)
        session = session or last_session(conn)
        if not session:
            return {"session": None, "signals": 0, "note": "no observed signals"}
        day = date.fromisoformat(session)
        exit_at = _exit_time(day, exit_at_hhmm or exit_hhmm())
        store = ParquetStore(data_root)
        stamp = (now or datetime.now(IST)).isoformat(timespec="seconds")
        counts: dict = {"session": session, "signals": 0, "written": 0, "kept_final": 0, "by_status": {}}
        cache: dict = {}
        for sig in _signals(conn, session):
            counts["signals"] += 1
            old = conn.execute("SELECT status FROM signal_outcomes WHERE signal_id=?", (sig["signal_id"],)).fetchone()
            if old and old["status"] in FINAL:
                counts["kept_final"] += 1
                counts["by_status"][old["status"]] = counts["by_status"].get(old["status"], 0) + 1
                continue
            if sig["symbol"] not in cache:
                cache[sig["symbol"]] = store.read_bars(sig["symbol"], day)
            res = evaluate(sig["side"], float(sig["trigger_close"]), float(sig["invalidation"]),
                           to_ist(datetime.fromisoformat(sig["trigger_ts_close"])), cache[sig["symbol"]], exit_at)
            row = {"signal_id": sig["signal_id"], "session": session, "symbol": sig["symbol"], "side": sig["side"],
                   "computed_at": stamp, **res}
            conn.execute(
                f"INSERT INTO signal_outcomes({','.join(_COLUMNS)}) VALUES ({','.join('?' * len(_COLUMNS))}) "
                "ON CONFLICT(signal_id) DO UPDATE SET " + ",".join(f"{c}=excluded.{c}" for c in _COLUMNS[4:])
                + " WHERE signal_outcomes.status NOT IN ('COMPLETE','INVALID_RISK')",
                tuple(row[c] for c in _COLUMNS))
            counts["written"] += 1
            counts["by_status"][res["status"]] = counts["by_status"].get(res["status"], 0) + 1
        log.info("signal_outcomes_computed", extra={"athena_event": "signal_outcomes_computed", "athena_fields": counts})
        return counts
    finally:
        conn.close()


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m signal_engine.outcomes", description=__doc__.split("\n\n")[0])
    ap.add_argument("--date", help="session YYYY-MM-DD (default: last session with observed signals)")
    ap.add_argument("--db", help="engine.sqlite3 (default <data root>/state/engine.sqlite3)")
    ap.add_argument("--data-root", help="signal engine data root (default: signal_engine.yaml data.root / env)")
    args = ap.parse_args(argv)
    if args.date:
        date.fromisoformat(args.date)
    try:
        if args.data_root:
            root = Path(args.data_root)
        else:
            from .config import load_config
            root = load_config().data_root
        db = Path(args.db) if args.db else root / "state" / "engine.sqlite3"
        res = run(args.date, db, root)
    except StoreUnavailable as exc:
        print(f"signal outcomes: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(res, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
