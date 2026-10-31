"""Nightly live-versus-historical reconciliation (Data Foundation v1, master prompt 4.4/4.5; DF-5).

    python -m data_quality.reconcile_day --session 2026-10-15

After the close, the engine's own 1-minute bars (built live from Kite ticks, Parquet store) are compared minute by
minute with Kite's historical candles for the same session (the minute-history archive). Nothing is corrected or
replaced: the report says where they differ (price/volume beyond tolerance, minutes the engine never built) and is
written to ``<data>/reconcile/<session>.json``. Exit 0 whenever a report was written; 2 when the inputs are missing.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import date, datetime
from pathlib import Path

from data_quality.validate import parse_kite_ts
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2519: the one list of the data folders

DATA = Path(os.getenv("MIA_BACKTEST_DATA_DIR") or BACKTEST_DATA_DIR)


def kite_bars(history_dir: Path, session: date) -> dict:
    from collector.types import Bar
    out = {}
    for path in sorted(history_dir.glob("*.json")):
        meta = json.loads(path.read_text(encoding="utf-8"))
        symbol = str(meta.get("symbol") or path.stem)
        bars = []
        for row in meta.get("candles") or []:
            try:
                ts = parse_kite_ts(row[0])
            except (ValueError, TypeError, IndexError):
                continue
            if ts.date() == session:
                bars.append(Bar(symbol, "1m", ts, float(row[1]), float(row[2]), float(row[3]), float(row[4]),
                                int(row[5] or 0), "HIST"))
        if bars:
            out[symbol] = bars
    return out


def engine_bars(store_root: Path, symbols, session: date) -> tuple[dict, str | None]:
    try:
        from collector.store import ParquetStore
        store = ParquetStore(store_root)
        return {s: store.read_bars(s, session) for s in symbols}, None
    except Exception as exc:                 # pyarrow missing or store unreadable: say so, never pretend OK
        return {}, f"engine store unavailable: {type(exc).__name__}"


def run(session: date, history_dir: Path, store_root: Path, out_dir: Path) -> dict:
    from collector.reconcile_sample import compare_bar_sets, summary
    kite = kite_bars(history_dir, session)
    engine, problem = engine_bars(store_root, list(kite), session)
    report = ({"status": "UNAVAILABLE", "reason": problem} if problem else
              compare_bar_sets({k: v for k, v in engine.items() if v}, kite,
                               upto=datetime.combine(session, datetime.max.time()).astimezone()))
    report = {"session": session.isoformat(), "kite_symbols": len(kite), **report}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{session.isoformat()}.json").write_text(json.dumps(report, default=str), encoding="utf-8")
    return {"session": session.isoformat(), **(summary(report) if not problem else {"status": "UNAVAILABLE",
                                                                                     "reason": problem})}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--session", required=True, type=date.fromisoformat)
    ap.add_argument("--history-dir", default=str(DATA / "minute_history" / "minute"))
    ap.add_argument("--store-root", default=os.getenv("MIA_SIGNAL_DATA_DIR") or str(DATA / "market_minds"))
    ap.add_argument("--out-dir", default=str(DATA / "reconcile"))
    args = ap.parse_args(argv)
    history = Path(args.history_dir)
    if not history.is_dir():
        print(f"no minute history at {history}")
        return 2
    print(json.dumps(run(args.session, history, Path(args.store_root), Path(args.out_dir))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
