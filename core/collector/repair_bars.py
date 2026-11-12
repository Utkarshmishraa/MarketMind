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

T-3190 (after a stream drop, off-market, no Kite call): ``--source archive`` reads Kite's candles already on disk in the
minute archive (``<backtest data>/minute_history/minute/<SYMBOL>.json``, written by the nightly archive read and the
after-close capture recovery, source KITE_HISTORICAL) instead of asking market-data; ``--from-capture`` takes the symbols
and each one's window from the day's capture check (``<backtest data>/reconcile/capture-<day>.json``, the ``lost``
minutes of its indices and stocks). A symbol the archive does not hold is reported as failed, never guessed. The raw
capture, the archive and the capture file are only read; each bars file is backed up before any rewrite.

    python -m collector.repair_bars --day 2026-11-02 --from-capture --source archive             (dry run)
    python -m collector.repair_bars --day 2026-11-02 --from-capture --source archive --apply
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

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


def archive_path(data: Path, symbol: str) -> Path:
    """The minute archive's file of ``symbol`` (fetch_minute_history's naming: spaces and slashes become ``_``)."""
    return Path(data) / "minute_history" / "minute" / f"{symbol.replace(' ', '_').replace('/', '_')}.json"


def archive_fetch(data: Path, day: date) -> Fetch:
    """T-3190: a Fetch over Kite's 1-minute candles of ``day`` already in the minute archive (no Kite call, no network).
    A symbol whose file is missing or unreadable raises, so ``repair`` reports it as failed and leaves its bars alone."""
    from .warmup import _candles_to_bars

    async def fetch(token, symbol, start, end):
        stored = json.loads(archive_path(data, symbol).read_text(encoding="utf-8"))
        bars = _candles_to_bars(symbol, stored.get("candles") or [], "HIST")
        return [b for b in bars if to_ist(b.ts_open).date() == day]
    return fetch


def capture_windows(capture: dict) -> Dict[str, Tuple[str, str]]:
    """T-3190: {symbol: (first lost minute, last lost minute)} of the capture check's indices and stocks (HH:MM IST). Inside
    that window only the minutes that differ from Kite or are missing are ever written (``window_fixes``)."""
    out: Dict[str, Tuple[str, str]] = {}
    for cls in ("indices", "stocks"):
        for symbol, minutes in ((capture.get(cls) or {}).get("lost") or {}).items():
            minutes = sorted(str(m)[:5] for m in minutes or [])
            if minutes:
                out[symbol] = (minutes[0], minutes[-1])
    return out


def merge_results(parts: List[dict]) -> dict:
    """One result of several window runs (``repair`` outputs) of one day."""
    out: dict = {"symbols": {}, "changed": 0, "failed": []}
    for part in parts:
        out["symbols"].update(part["symbols"])
        out["changed"] += part["changed"]
        out["failed"] += part["failed"]
    return out


def _windows(args, day: date, data: Path) -> Optional[Dict[str, Tuple[str, str]]]:
    """None for the one --from/--to window; with --from-capture the capture check's {symbol: window} of ``day``."""
    if not args.from_capture:
        if not args.start or not args.end:
            raise SystemExit("refused: give --from and --to, or --from-capture")
        if _minute(day, args.end) < _minute(day, args.start):
            raise SystemExit("refused: --to is before --from")
        return None
    if args.start or args.end or args.symbols:
        raise SystemExit("refused: --from-capture takes its symbols and windows from the capture check only")
    path = Path(data) / "reconcile" / f"capture-{day.isoformat()}.json"
    try:
        return capture_windows(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"refused: the capture check of {day} is not readable ({path}: {type(exc).__name__})")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m collector.repair_bars", description=__doc__.split("\n\n")[0])
    ap.add_argument("--day", required=True, help="YYYY-MM-DD, a past session")
    ap.add_argument("--from", dest="start", help="first minute HH:MM IST")
    ap.add_argument("--to", dest="end", help="last minute HH:MM IST (included)")
    ap.add_argument("--symbols", help="comma-separated stored symbols (default: every symbol stored that day)")
    ap.add_argument("--from-capture", action="store_true",
                    help="T-3190: the symbols and windows the day's capture check found lost (instead of --from/--to)")
    ap.add_argument("--source", choices=("kite", "archive"), default="kite",
                    help="kite: market-data's history route (default); archive: the minute archive on disk, no Kite call")
    ap.add_argument("--apply", action="store_true", help="write the fixes (a backup of each file first)")
    args = ap.parse_args(argv)
    day = date.fromisoformat(args.day)
    if day >= datetime.now(IST).date():
        raise SystemExit("refused: only a past day (the collector may still be writing today's bars)")

    import httpx

    import shared.data_dirs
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
    data = Path(shared.data_dirs.BACKTEST_DATA_DIR)
    windows = _windows(args, day, data)
    if windows is None:
        wanted = [safe_symbol(s.strip()) for s in args.symbols.split(",")] if args.symbols else stored_symbols(store, day)
        groups = {(args.start, args.end): {n: by_safe[n] for n in wanted if n in by_safe}}
    else:
        if not windows:
            print(f"nothing to repair: the capture check of {day} lists no lost minute")
            return 0
        wanted, groups = [], {}
        for name, window in windows.items():
            safe = safe_symbol(name)
            wanted.append(safe)
            if safe in by_safe or args.source == "archive":   # the archive is read by name: no token needed
                groups.setdefault(window, {})[safe] = by_safe.get(safe, (name, None))
    unknown = sorted(set(wanted) - {n for names in groups.values() for n in names})
    if not any(groups.values()):
        raise SystemExit(f"refused: no token known for {', '.join(wanted) or 'any symbol'} (instrument list {book.source})")
    base = os.environ.get(INSIGHT_DATA_BASE_ENV, INSIGHT_DATA_BASE_DEFAULT)
    limiter = RateLimiter(cfg.warmup.rest_calls_per_second)

    async def windows_with(fetch) -> dict:
        return merge_results([await repair(store, day, _minute(day, a), _minute(day, b), symbols, fetch,
                                           tolerance_pct=cfg.reconcile.tolerance_pct,
                                           volume_tolerance_pct=cfg.reconcile.volume_tolerance_pct, apply=args.apply)
                              for (a, b), symbols in sorted(groups.items())])

    async def run() -> dict:
        if args.source == "archive":
            return await windows_with(archive_fetch(data, day))
        async with httpx.AsyncClient(timeout=15.0) as client:
            async def fetch(token, symbol, a, b):
                return await fetch_today_minutes(client, base, "", token, symbol, a, b + timedelta(minutes=1), limiter)
            return await windows_with(fetch)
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
