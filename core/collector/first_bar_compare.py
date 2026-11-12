"""T-3071: an index future's first 1-minute bar (the session open, 09:15) as the collector builds it, against Kite's
candle for the same minute. Stored data only: no Kite call, no network, nothing written but the report.

bars.py's T-3000 rule (the first bar opens at the last pre-open tick's price and that tick's quantity stays out of its
volume) was checked against Kite on 218 stocks and the 3 indices; for index futures it is UNVERIFIED because no Kite
future candle was on disk. This tool settles it as soon as one is.

Collector side: the future's recorded ticks (``ticks/symbol=<INDEX>__FUT/date=<day>/part.parquet``) replayed in their
capture order (spool sequence) through the engine's own ``BarBuilder``, as ``service.py`` builds its ``fut_builder``;
plus the stored index bar of that minute, whose ``v`` is the future's volume (T-3002).
Kite side: a candles file in ``reconcile_sample``'s format (``SYMBOL -> [[ts, o, h, l, c, v], ...]`` or one
minute-history file), keyed by the index ("NIFTY 50") or its future ("NIFTY 50::FUT").

    python -m collector.first_bar_compare --store <collector data root> --session YYYY-MM-DD --kite fut.json [--out r.json]

Status: OK (every compared first bar within tolerance), MISMATCH, NO_DATA (no index future has both a replayed first
bar and a Kite candle: a Kite read of the futures' minutes for a recorded session is still needed). Exit 0 = report
made, 1 = ``--fail-on-mismatch`` and a MISMATCH, 2 = unreadable input. REPORT ONLY: nothing is corrected.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence

from shared.contracts.kite_names import INDEX_SPOT_NAMES

from .bars import BarBuilder, session_open_at, to_ist
from .collector import FUT_SUFFIX
from .reconcile_sample import _load, compare_bar_sets
from .store import ParquetStore
from .types import Bar, Tick

NEEDS = ("a Kite 1-minute read of the index futures for a session the collector recorded (off-market, before the "
         "contract expires: Kite cannot read an expired contract)")


def stored_ticks(store: ParquetStore, symbol: str, day: date) -> List[Tick]:
    """The recorded ticks of ``symbol`` on ``day`` in capture order (spool sequence); [] when none are stored."""
    from .store import _pa
    _pa_, pq = _pa()
    path = store.part_path("ticks", symbol, day)
    if not path.exists():
        return []
    t = pq.read_table(path).to_pydict()
    last_trade = t.get("last_trade_time") or [None] * len(t["seq"])
    rows = sorted(range(len(t["seq"])), key=lambda i: t["seq"][i])
    return [Tick(token=int(t["token"][i]), symbol=symbol, ts_exchange=t["ts_exchange"][i], ts_recv=t["ts_recv"][i],
                 ltp=float(t["ltp"][i]), volume_cum=t["volume_cum"][i], ltq=t["ltq"][i], prev_close=t["prev_close"][i],
                 last_trade_time=last_trade[i]) for i in rows]


def replay_first_bar(ticks: Sequence[Tick], symbol: str, day: date) -> Optional[Bar]:
    """The session-open 1-minute bar the engine's builder makes from these ticks (None: no ticks in that minute)."""
    opens = session_open_at(day)
    if opens is None or not ticks:
        return None
    builder = BarBuilder(symbol)
    bars: List[Bar] = []
    for tick in ticks:
        bars.extend(builder.on_tick(tick))
    bars.extend(builder.flush(opens + timedelta(days=1)))
    return next((b for b in bars if to_ist(b.ts_open) == opens), None)


def compare_first_bars(store: ParquetStore, day: date, kite: Mapping[str, Sequence[Bar]], *, tolerance_pct: float,
                       volume_tolerance_pct: float, indices: Sequence[str] = tuple(INDEX_SPOT_NAMES.values())) -> dict:
    """Per index with a recorded future: the replayed first bar, the stored index bar's volume and Kite's candle."""
    opens = session_open_at(day)
    kite_open = {sym[:-len(FUT_SUFFIX)] if sym.endswith(FUT_SUFFIX) else sym:
                 [b for b in bars if opens is not None and to_ist(b.ts_open) == opens] for sym, bars in kite.items()}
    rows: List[dict] = []
    engine: Dict[str, List[Bar]] = {}
    hist: Dict[str, List[Bar]] = {}
    for index in indices:
        fut = index + FUT_SUFFIX
        ticks = stored_ticks(store, fut, day)
        first = replay_first_bar(ticks, fut, day)
        stored = next((b for b in store.read_bars(index, day) if opens is not None and to_ist(b.ts_open) == opens), None)
        candle = (kite_open.get(index) or [None])[0]
        if not ticks and candle is None:
            continue
        row = {"index": index, "ticks": len(ticks),
               "collector": None if first is None else [first.o, first.h, first.l, first.c, first.v],
               "stored_index_bar_volume": None if stored is None else stored.v,
               "kite": None if candle is None else [candle.o, candle.h, candle.l, candle.c, candle.v]}
        if first is None:
            row["state"] = "NO_TICKS"
        elif candle is None:
            row["state"] = "NO_KITE_CANDLE"
        else:
            engine[index], hist[index] = [first], [candle]
            row["stored_volume_matches_kite"] = None if stored is None else stored.v == candle.v
        rows.append(row)
    body = compare_bar_sets(engine, hist, tolerance_pct=tolerance_pct, volume_tolerance_pct=volume_tolerance_pct)
    by_index = {r["symbol"]: r for r in body["per_symbol"]}
    for row in rows:
        if row["index"] in by_index:
            got = by_index[row["index"]]
            row["state"] = "MATCH" if got["matched"] else "MISMATCH"
            row["differs_in"] = got["mismatches"][0]["reason"] if got["mismatches"] else ""
    status = body["status"]
    report = {"session": day.isoformat(), "minute": opens.strftime("%H:%M") if opens else None, "status": status,
              "tolerance_pct": tolerance_pct, "volume_tolerance_pct": volume_tolerance_pct, "indices": rows,
              "label": "REPORT ONLY: stored data, no Kite call, nothing corrected"}
    if status == "NO_DATA":
        report["needs"] = NEEDS
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Index-future 09:15 bars: collector replay vs Kite candles (offline).")
    ap.add_argument("--store", required=True, help="the collector's data root (holds ticks/ and bars_1m/)")
    ap.add_argument("--session", required=True, type=date.fromisoformat)
    ap.add_argument("--kite", required=True, help="Kite's candles for the futures (SYMBOL -> candles JSON)")
    ap.add_argument("--tolerance-pct", type=float, help="price tolerance (default: reconcile.tolerance_pct)")
    ap.add_argument("--volume-tolerance-pct", type=float, help="volume tolerance (default: reconcile.volume_tolerance_pct)")
    ap.add_argument("--config", help="signal_engine.yaml for the default tolerances")
    ap.add_argument("--out", help="write the JSON report here")
    ap.add_argument("--fail-on-mismatch", action="store_true")
    args = ap.parse_args(argv)
    try:
        tol, vtol = args.tolerance_pct, args.volume_tolerance_pct
        if tol is None or vtol is None:
            from .config import load_config
            rc = load_config(args.config).reconcile
            tol = rc.tolerance_pct if tol is None else tol
            vtol = rc.volume_tolerance_pct if vtol is None else vtol
        report = compare_first_bars(ParquetStore(Path(args.store)), args.session, _load(Path(args.kite), "HIST"),
                                    tolerance_pct=float(tol), volume_tolerance_pct=float(vtol))
    except Exception as exc:
        print(f"cannot compare: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2, sort_keys=True, default=str)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)
    return 1 if args.fail_on_mismatch and report["status"] == "MISMATCH" else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
