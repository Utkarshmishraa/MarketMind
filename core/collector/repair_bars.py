"""T-3001: one-off, off-market repair of stored 1-minute bars from Kite history (the 2 Nov 11:03-11:07 bars the stream
drop left partial). Dry run by default.

    python -m collector.repair_bars --day 2026-11-02 --from 11:03 --to 11:07            (dry run: what would change)
    python -m collector.repair_bars --day 2026-11-02 --from 11:03 --to 11:07 --apply    (backup, then rewrite)

Run INSIDE the collector container (its own data volume and market-data's history route), outside 08:15-15:45 IST.
For every symbol stored that day (or ``--symbols``) the window's Kite 1-minute candles are read through market-data
(warmup.fetch_today_minutes, the engine's own history read, its rate limiter; never a login) and compared with the
stored bars by the collector's own rule (bars.reconcile, the config's tolerances): a differing minute is replaced
(source HIST), a missing one added (HIST_BACKFILL); every other minute and every other day is untouched. An index keeps
its stored volume (the index future's) where Kite's index candle has none. --apply copies the day's file to
``<file>.bak-t3001`` first and rewrites it atomically (ParquetStore.replace_bars). Refused for today or a later day
(the collector may still be writing it) and when no symbol's token is known (nothing is guessed).
"""
from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import sys
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Optional, Sequence

from .bars import IST, reconcile, to_ist
from .types import Bar

BACKUP_SUFFIX = ".bak-t3001"
Fetch = Callable[[int, str, datetime, datetime], Awaitable[List[Bar]]]


def window_fixes(stored: Sequence[Bar], hist: Sequence[Bar], start: datetime, end: datetime, tolerance_pct: float,
                 volume_tolerance_pct: float) -> List[Bar]:
    """The bars to write for [start, end] (both minutes included): Kite's candle for each minute that differs or is
    missing; an index (Kite volume 0) keeps the stored volume. Pure."""
    hist = [b for b in hist if start <= to_ist(b.ts_open) <= end]
    rec = reconcile(stored, hist, tolerance_pct, volume_tolerance_pct, upto=end + timedelta(minutes=1))
    by_minute = {to_ist(b.ts_open): b for b in stored}
    out = []
    for b in [*rec.replace, *rec.backfill]:
        old = by_minute.get(to_ist(b.ts_open))
        if old is not None and b.v == 0 and old.v:
            b = Bar(b.symbol, b.tf, b.ts_open, b.o, b.h, b.l, b.c, old.v, b.source, b.n_ticks)
        out.append(b)
    return sorted(out, key=lambda b: to_ist(b.ts_open))


def stored_symbols(store, day: date) -> List[str]:
    """The safe symbol folder names that hold a bars file of ``day``."""
    root = Path(store.root) / "bars_1m"
    return sorted(p.parent.name.split("=", 1)[1] for p in root.glob(f"symbol=*/date={day.isoformat()}"))


async def repair(store, day: date, start: datetime, end: datetime, symbols: Dict[str, tuple], fetch: Fetch, *,
                 tolerance_pct: float, volume_tolerance_pct: float, apply: bool) -> dict:
    """``symbols``: {stored folder name: (symbol, token)}. Returns {"symbols": {name: {...}}, "changed": n, "failed": [...]}."""
    out: dict = {"day": day.isoformat(), "from": start.isoformat(), "to": end.isoformat(), "apply": apply,
                 "symbols": {}, "changed": 0, "failed": []}
    for name, (symbol, token) in sorted(symbols.items()):
        try:
            hist = await fetch(token, symbol, start, end)
        except Exception as exc:   # noqa: BLE001 - one symbol's failed read is reported; the others go on
            out["failed"].append(f"{symbol}: {type(exc).__name__}: {exc}")
            continue
        stored = store.read_bars(symbol, day)
        fixes = window_fixes(stored, hist, start, end, tolerance_pct, volume_tolerance_pct)
        row = {"kite_minutes": len([b for b in hist if start <= to_ist(b.ts_open) <= end]),
               "replace": sorted(to_ist(b.ts_open).strftime("%H:%M") for b in fixes
                                 if b.source == "HIST"),
               "add": sorted(to_ist(b.ts_open).strftime("%H:%M") for b in fixes if b.source == "HIST_BACKFILL")}
        if fixes and apply:
            path = store.part_path("bars_1m", symbol, day)
            backup = path.with_name(path.name + BACKUP_SUFFIX)
            if path.exists() and not backup.exists():
                shutil.copy2(path, backup)
            row["written"] = store.replace_bars(symbol, day, fixes)
        out["symbols"][name] = row
        out["changed"] += len(fixes)
    return out


def _minute(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, dtime.fromisoformat(hhmm), tzinfo=IST)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m collector.repair_bars", description=__doc__.split("\n\n")[0])
    ap.add_argument("--day", required=True, help="YYYY-MM-DD, a past session")
    ap.add_argument("--from", dest="start", required=True, help="first minute HH:MM IST")
    ap.add_argument("--to", dest="end", required=True, help="last minute HH:MM IST (included)")
    ap.add_argument("--symbols", help="comma-separated stored symbols (default: every symbol stored that day)")
    ap.add_argument("--apply", action="store_true", help="write the fixes (a backup of each file first)")
    args = ap.parse_args(argv)
    day = date.fromisoformat(args.day)
    if day >= datetime.now(IST).date():
        raise SystemExit("refused: only a past day (the collector may still be writing today's bars)")
    start, end = _minute(day, args.start), _minute(day, args.end)
    if end < start:
        raise SystemExit("refused: --to is before --from")

    import httpx

    from .config import load_config
    from .instruments import IdentityBook
    from .service import INSIGHT_CACHE_ENV, INSIGHT_DATA_BASE_DEFAULT, INSIGHT_DATA_BASE_ENV
    from .store import ParquetStore, safe_symbol
    from .warmup import RateLimiter, fetch_today_minutes

    cfg = load_config()
    store = ParquetStore(cfg.data_root)
    cache = os.environ.get(INSIGHT_CACHE_ENV)
    book = IdentityBook.for_day(Path(cache) if cache else None, day, ("NSE",))
    by_safe = {safe_symbol(i.tradingsymbol): (i.tradingsymbol, i.token) for i in book.by_token.values()}
    wanted = [safe_symbol(s.strip()) for s in args.symbols.split(",")] if args.symbols else stored_symbols(store, day)
    symbols = {n: by_safe[n] for n in wanted if n in by_safe}
    unknown = sorted(set(wanted) - set(symbols))
    if not symbols:
        raise SystemExit(f"refused: no token known for {', '.join(wanted) or 'any symbol'} (instrument list {book.source})")
    base = os.environ.get(INSIGHT_DATA_BASE_ENV, INSIGHT_DATA_BASE_DEFAULT)
    limiter = RateLimiter(cfg.warmup.rest_calls_per_second)

    async def run() -> dict:
        async with httpx.AsyncClient(timeout=15.0) as client:
            async def fetch(token, symbol, a, b):
                return await fetch_today_minutes(client, base, "", token, symbol, a, b + timedelta(minutes=1), limiter)
            return await repair(store, day, start, end, symbols, fetch, tolerance_pct=cfg.reconcile.tolerance_pct,
                                volume_tolerance_pct=cfg.reconcile.volume_tolerance_pct, apply=args.apply)
    result = asyncio.run(run())
    for name, row in result["symbols"].items():
        if row["replace"] or row["add"]:
            print(f"{name}: replace {','.join(row['replace']) or '-'}; add {','.join(row['add']) or '-'}")
    print(f"{'APPLIED' if args.apply else 'DRY RUN (nothing written)'}: {result['changed']} minute(s) in "
          f"{sum(1 for r in result['symbols'].values() if r['replace'] or r['add'])} of {len(result['symbols'])} symbols; "
          f"failed {len(result['failed'])}; no token {len(unknown)}")
    for line in result["failed"] + [f"no token: {n}" for n in unknown]:
        print(f"  {line}")
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
