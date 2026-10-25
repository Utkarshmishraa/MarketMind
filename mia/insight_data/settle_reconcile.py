"""Do Kite's 1-minute bars change after the settle? (T-1774, review MM-08) - report only.

    python -m insight_data.settle_reconcile --session YYYY-MM-DD

market_schedule.BAR_SETTLE_SECONDS (UNCALIBRATED) says a bar read that long after its end is final: market-data holds
it in ``history_days.sqlite3`` and never asks Kite for it again. This job checks that bound with data already on disk:
the minute bars market-data held for a session are compared with the Kite historical read made later the same evening
(the minute-history archive, ``replay_lab.tools.fetch_minute_history``). It makes NO Kite call, writes nothing but its
report and never changes a held bar.

A held bar's capture age is ``fetched_at`` of its day piece minus the bar's end. The piece keeps its newest fetch time,
so for an older bar that age is an upper bound; bars under BAR_SETTLE_SECONDS were still re-checked by market-data and
are reported apart. Report: ``<out>/settle-<session>.json`` - bars compared, bars held as final, revised bars (price
or volume differs) with the largest change, and up to MAX_EXAMPLES examples. Exit 0 when a report was written, 2 when
an input is missing (the report then says which, status UNAVAILABLE).
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path

import market_schedule
from insight_data.history_days import IST, bar_open

MIA = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("MIA_BACKTEST_DATA_DIR") or MIA / "replay_lab" / "data")
MAX_EXAMPLES = 20        # revised bars listed in the report (the counts cover all of them)
ONE_MINUTE = timedelta(minutes=1)


def held_bars(db: Path, session: date) -> dict[str, dict[datetime, tuple[list, float]]]:
    """token -> bar open -> (Kite candle row, capture age upper bound in s) of the session's held minute pieces.
    Read only (``mode=ro``): this job never writes market-data's store."""
    out: dict[str, dict[datetime, tuple[list, float]]] = {}
    conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=30)
    try:
        rows = conn.execute("SELECT token, fetched_at, candles FROM history_days WHERE interval = 'minute' AND oi = 0 "
                            "AND day = ?", (session.isoformat(),)).fetchall()
    finally:
        conn.close()
    for token, fetched_at, blob in rows:
        fetched = datetime.fromtimestamp(float(fetched_at), IST).replace(tzinfo=None)
        bars = out.setdefault(str(token), {})
        for row in json.loads(zlib.decompress(blob)):
            opened = bar_open(row[0])
            bars[opened] = (row, (fetched - (opened + ONE_MINUTE)).total_seconds())
    return out


def archived_bars(history_dir: Path, session: date) -> dict[str, dict[datetime, list]]:
    """token -> bar open -> Kite candle row of the session in the minute-history archive (one JSON file per symbol)."""
    out: dict[str, dict[datetime, list]] = {}
    for path in sorted(history_dir.glob("*.json")):
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        token = body.get("instrument_token")
        if token is None:
            continue
        for row in body.get("candles") or []:
            try:
                opened = bar_open(row[0])
            except (ValueError, TypeError, IndexError):
                continue
            if opened.date() == session:
                out.setdefault(str(token), {})[opened] = row
    return out


def compare(held: dict, archived: dict, settle_s: float = market_schedule.BAR_SETTLE_SECONDS) -> dict:
    """The report body from held and archived bars. Pure."""
    compared = final = 0
    revised: list[dict] = []
    for token, bars in held.items():
        later = archived.get(token) or {}
        for opened, (row, age) in bars.items():
            other = later.get(opened)
            if other is None:
                continue
            compared += 1
            is_final = age >= settle_s
            final += is_final
            moves = {name: round(float(other[i]) - float(row[i]), 4) for i, name in ((1, "open"), (2, "high"),
                     (3, "low"), (4, "close")) if float(other[i]) != float(row[i])}
            volume = int(other[5] or 0) - int(row[5] or 0)
            if moves or volume:
                revised.append({"token": token, "bar": opened.isoformat(), "capture_age_s_max": round(age, 1),
                                "held_as_final": is_final, "price_change": moves, "volume_change": volume})
    after = [r for r in revised if r["held_as_final"]]
    return {"bars_compared": compared, "bars_held_as_final": final, "revised": len(revised),
            "revised_after_settle": len(after), "revised_price_after_settle": sum(1 for r in after if r["price_change"]),
            "largest_price_change": max((abs(v) for r in after for v in r["price_change"].values()), default=0.0),
            "settle_seconds": settle_s, "examples": sorted(revised, key=lambda r: not r["held_as_final"])[:MAX_EXAMPLES]}


def run(session: date, cache_dir: Path, history_dir: Path, out_dir: Path) -> tuple[int, dict]:
    db = cache_dir / "history_days.sqlite3"
    missing = [str(p) for p in (db, history_dir) if not p.exists()]
    if missing:
        report = {"status": "UNAVAILABLE", "reason": f"input missing: {', '.join(missing)}"}
        code = 2
    else:
        held, archived = held_bars(db, session), archived_bars(history_dir, session)
        body = compare(held, archived)
        status = "OK" if body["bars_compared"] else "UNAVAILABLE"
        report = {"status": status, **body, **({} if body["bars_compared"] else
                  {"reason": "no bar of this session is both held by market-data and in the archive"})}
        code = 0
    report = {"session": session.isoformat(), "source": "market-data history_days vs minute-history archive (Kite)",
              "label": "REPORT ONLY: nothing is corrected", **report}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"settle-{session.isoformat()}.json").write_text(json.dumps(report, default=str), encoding="utf-8")
    return code, report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--session", type=date.fromisoformat, required=True)
    ap.add_argument("--cache-dir", default=os.getenv("INSIGHT_DATA_CACHE") or str(MIA / "insight_data" / ".cache"))
    ap.add_argument("--history-dir", default=str(Path(os.getenv("MIA_MINUTE_HISTORY_DIR") or DATA / "minute_history")
                                                 / "minute"))
    ap.add_argument("--out-dir", default=str(DATA / "reconcile"))
    args = ap.parse_args(argv)
    session = args.session
    code, report = run(session, Path(args.cache_dir), Path(args.history_dir), Path(args.out_dir))
    print(json.dumps({k: v for k, v in report.items() if k != "examples"}))
    return code


if __name__ == "__main__":
    sys.exit(main())
