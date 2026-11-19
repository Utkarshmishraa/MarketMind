"""T-302: back-fill the engine's Hive Parquet store from the nightly 1-minute history files.

``python -m collector.backfill [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--symbols A B] [--dry-run]``

* Source: ``replay_lab/data/minute_history/minute/<SYMBOL>.json`` (what ``backtest.tools.fetch_minute_history``
  writes; read through ``warmup.load_minute_history``). Nothing in the source is modified.
* Target: ``<root>/bars_1m/symbol=X/date=Y/part.parquet`` (``store.ParquetStore``), the same layout the live collector
  writes, so DuckDB reads backfill and live partitions together.
* LIVE WINS: a partition that already has ``part.parquet`` is never touched. A back-filled partition is recognised by the
  sidecar ``_source.json`` (``{"source": "BACKFILL", ...}``) next to it; a part file WITHOUT the sidecar is live-recorded.
  The sidecar is written BEFORE the part file, so a crash in between leaves "sidecar, no part" which the next run
  completes (resumable); a part file is only ever created atomically (tmp + fsync + replace) by ``ParquetStore``.
* Idempotent: a second run over the same range changes nothing. Bars are tagged ``HIST_BACKFILL`` in the part file.
* Read-only helper ``view_bars`` / ``view_sessions`` answer from an in-memory DuckDB view over BOTH kinds of partition.
No Kite call, no credentials, no order APIs.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

from .bars import IST, to_ist
from .config import CORE_ROOT
from .store import PART_NAME, ParquetStore, StoreUnavailable, duckdb_views, safe_symbol
from .types import Bar
from .warmup import load_minute_history
from .telemetry import emitter

log = logging.getLogger("collector.backfill")
SIDECAR = "_source.json"
BACKFILL_SOURCE = "BACKFILL"
BAR_SOURCE = "HIST_BACKFILL"
FAR_FUTURE = date(2100, 1, 1)


_emit = emitter(log)


def sidecar_path(store: ParquetStore, symbol: str, day: date) -> Path:
    return store.part_path("bars_1m", symbol, day).with_name(SIDECAR)


def partition_source(store: ParquetStore, symbol: str, day: date) -> Optional[str]:
    """``None`` (no part file), ``"BACKFILL"`` (part file + sidecar) or ``"LIVE"`` (part file without sidecar)."""
    part = store.part_path("bars_1m", symbol, day)
    if not part.exists():
        return None
    side = sidecar_path(store, symbol, day)
    if side.exists():
        try:
            return str(json.loads(side.read_text(encoding="utf-8")).get("source") or BACKFILL_SOURCE)
        except (OSError, ValueError):
            return BACKFILL_SOURCE
    return "LIVE"


def _write_sidecar(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp-{os.getpid()}")
    try:
        tmp.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@dataclass
class BackfillResult:
    written: int = 0
    skipped_live: int = 0
    skipped_backfilled: int = 0
    files: int = 0
    symbols: int = 0
    bars: int = 0
    errors: List[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def backfill_symbol(store: ParquetStore, symbol: str, bars: Sequence[Bar], start: Optional[date] = None,
                    end: Optional[date] = None, source_file: str = "", dry_run: bool = False,
                    result: Optional[BackfillResult] = None) -> BackfillResult:
    res = result or BackfillResult()
    by_day: Dict[date, List[Bar]] = defaultdict(list)
    for b in bars:
        d = to_ist(b.ts_open).date()
        if (start and d < start) or (end and d > end):
            continue
        by_day[d].append(b)
    for day in sorted(by_day):
        src = partition_source(store, symbol, day)
        if src == "LIVE":
            res.skipped_live += 1                      # live wins: never overwritten
            continue
        if src is not None:                            # already back-filled: idempotent no-op
            res.skipped_backfilled += 1
            continue
        tagged = [Bar(symbol, "1m", b.ts_open, b.o, b.h, b.l, b.c, b.v, BAR_SOURCE, 0) for b in by_day[day]]
        if dry_run:
            res.written += 1
            res.bars += len(tagged)
            continue
        _write_sidecar(sidecar_path(store, symbol, day),
                       {"source": BACKFILL_SOURCE, "origin": source_file, "rows": len(tagged),
                        "written_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        store.write_bars(symbol, day, tagged)
        res.written += 1
        res.bars += len(tagged)
    return res


def backfill(store_root: Path, minute_dir: Path, start: Optional[date] = None, end: Optional[date] = None,
             symbols: Optional[Iterable[str]] = None, dry_run: bool = False) -> BackfillResult:
    store = ParquetStore(store_root)
    want = {s.upper().replace(" ", "_") for s in symbols} if symbols else None
    res = BackfillResult()
    for f in sorted(Path(minute_dir).glob("*.json")):
        if want is not None and f.stem.upper() not in want:
            continue
        bars = load_minute_history(f, FAR_FUTURE)
        if not bars:
            res.errors.append(f.stem)
            continue
        res.files += 1
        res.symbols += 1
        backfill_symbol(store, bars[0].symbol, bars, start, end, f.name, dry_run, res)
    _emit("backfill_done", dry_run=dry_run, **{k: v for k, v in res.as_dict().items() if k != "errors"},
          errors=len(res.errors))
    return res


# --- DuckDB read-only view over backfill + live partitions ------------------------------------------------------------
def view_sessions(store_root: Path, symbol: str, upto: Optional[date] = None) -> List[date]:
    con = duckdb_views(Path(store_root), symbol)
    try:
        q = "SELECT DISTINCT date FROM bars_1m WHERE symbol = ?" + (" AND date < ?" if upto else "") + " ORDER BY 1"
        rows = con.execute(q, [safe_symbol(symbol)] + ([upto] if upto else [])).fetchall()
        return [r[0] for r in rows]
    finally:
        con.close()


def view_bars(store_root: Path, symbol: str, upto: Optional[date] = None, max_sessions: Optional[int] = None,
              start: Optional[date] = None) -> List[Bar]:
    """1m bars of ``symbol`` from BOTH backfill and live partitions (they share one Hive layout), strictly before
    ``upto``, newest ``max_sessions`` sessions only; oldest first. An empty/absent store returns ``[]``."""
    root = Path(store_root)
    if not (root / "bars_1m").is_dir():
        return []
    con = duckdb_views(root, symbol)      # this symbol's own partitions only (not every file of every symbol)
    try:
        where, args = ["symbol = ?"], [safe_symbol(symbol)]
        if upto:
            where.append("date < ?")
            args.append(upto)
        if start:
            where.append("date >= ?")
            args.append(start)
        if max_sessions:
            where.append(f"date IN (SELECT DISTINCT date FROM bars_1m WHERE {' AND '.join(where)} "
                         f"ORDER BY date DESC LIMIT {int(max_sessions)})")
            # Invariant: the subquery repeats the earlier WHERE clauses (the f-string is built before the append), so
            # the statement holds exactly twice the earlier placeholders: outer clauses + the same ones inside IN (...).
            args = args + args
        rows = con.execute("SELECT ts_open, o, h, l, c, v, source, n_ticks FROM bars_1m WHERE " + " AND ".join(where)
                           + " ORDER BY ts_open", args).fetchall()
    finally:
        con.close()
    return [Bar(symbol, "1m", to_ist(r[0]), r[1], r[2], r[3], r[4], int(r[5]), r[6], int(r[7] or 0)) for r in rows]


# --- CLI --------------------------------------------------------------------------------------------------------------
def default_minute_dir() -> Path:
    from .replay_report import find_data_dir            # same resolution as the replay report (env/default dirs)
    return find_data_dir(None)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Back-fill the signal-engine Parquet store from the nightly 1m history")
    ap.add_argument("--from", dest="start", type=date.fromisoformat, help="first session (inclusive)")
    ap.add_argument("--to", dest="end", type=date.fromisoformat, help="last session (inclusive)")
    ap.add_argument("--symbols", nargs="*", help="restrict to these symbols (file stems)")
    ap.add_argument("--data-dir", help="minute-history directory (default: as the replay report)")
    ap.add_argument("--root", help="store root (default: signal_engine.yaml data.root)")
    ap.add_argument("--dry-run", action="store_true", help="count what would be written; write nothing")
    args = ap.parse_args(argv)
    if args.root:
        root = Path(args.root)
    else:
        from .config import load_config
        root = load_config().data_root
    minute_dir = Path(args.data_dir) if args.data_dir else default_minute_dir()
    try:
        res = backfill(root, minute_dir, args.start, args.end, args.symbols, args.dry_run)
    except StoreUnavailable as exc:
        print(f"store unavailable: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"root": str(root), "source": str(minute_dir), "dry_run": args.dry_run, **res.as_dict()}, indent=2))
    return 0 if not res.errors else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
