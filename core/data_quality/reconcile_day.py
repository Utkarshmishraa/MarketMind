"""Nightly live-versus-historical reconciliation (Data Foundation v1, master prompt 4.4/4.5; DF-5).

    python -m data_quality.reconcile_day --session 2026-10-15

After the close, the engine's own 1-minute bars (built live from Kite ticks, Parquet store) are compared minute by
minute with Kite's historical candles for the same session (the minute-history archive). Nothing is corrected or
replaced: the report says where they differ (price/volume beyond tolerance, minutes the engine never built) and is
written to ``<data>/reconcile/<session>.json``. Exit 0 whenever a report was written; 2 when the inputs are missing.

T-3186: the archive also holds indices the engine was never asked for (19 sector indices), which made every report say
MISMATCH with 6,840 "missing" minutes. They are listed as ``not_asked`` and left out. The same run writes the capture check
``<data>/reconcile/capture-<session>.json``: per class (indices, stocks, stream-only stocks, options) what was expected
against what was stored, on the session's own minutes (shared.session, special sessions too). A minute is LOST only when Kite
has it and we do not; a minute neither has is thin trading, stated apart. Verdict LOSS (an index or stock), PARTIAL (a
stream-only stock missing: the socket's ceiling may have left it out, no record says) or COMPLETE. Option contracts come and go
with their leases and no lease log exists, so they are counted and never judged. LOSS is one critical alert
(ideas.alerts.ops_facts); nothing here restarts or changes anything.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import shared.session
from data_quality.validate import parse_kite_ts
from shared.contracts import evening_stream_list
from shared.contracts.minute_universe import NON_FNO_KIND, SECTOR_INDICES, fno_underlyings
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2519: the one list of the data folders

DATA = Path(os.getenv("MIA_BACKTEST_DATA_DIR") or BACKTEST_DATA_DIR)


def kite_bars(history_dir: Path, session: date) -> dict:
    """The archive's bars of the session. T-3187's STOCK_NONCAS files (stocks the engine did not carry when they were filled from
    Kite) are history, not something the engine was asked for: they never count as missing from it. The stream-only check goes by
    the evening list and the store."""
    from collector.types import Bar
    out = {}
    for path in sorted(history_dir.glob("*.json")):
        meta = json.loads(path.read_text(encoding="utf-8"))
        if meta.get("kind") == NON_FNO_KIND:
            continue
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


OPTION = re.compile(r"\d(CE|PE)$")
STREAM_MISSED_SOURCE = "HIST_BACKFILL"   # collector.bars: a minute the live series lacked, filled from Kite history


def session_grid(session: date, segment: str, schedule=None) -> set[str]:
    """The session's own bar minutes as "HH:MM" (shared.session: 360 to 15:14 for stocks and indices, 385 to 15:39 for F&O,
    a special session's own windows). Empty when the calendar has no such session."""
    sched = schedule or shared.session.load()
    minutes: set[str] = set()
    for start, end in sched.continuous_windows(session, segment, any_day=True) or []:
        at, stop = datetime.combine(session, start), datetime.combine(session, end)
        while at < stop:
            minutes.add(at.strftime("%H:%M"))
            at += timedelta(minutes=1)
    return minutes


def _minutes(bars) -> set[str]:
    return {b.ts_open.strftime("%H:%M") for b in bars}


def asked_indices() -> set[str]:
    """The indices the engine builds bars for (config/signal_engine.yaml universe.indices), in the store's spelling."""
    from collector.config import load_config
    from collector.store import safe_symbol
    return {safe_symbol(name) for name in load_config().universe.indices}


def expected_stocks_of(session: date) -> set[str]:
    """The F&O stocks the stream carries on ``session`` (the one universe), or empty when the catalogue cannot be read: the
    check then knows only the archive's names and says so by their count."""
    try:
        return set(fno_underlyings(day=session))
    except (OSError, ValueError, KeyError):
        return set()


def insight_cache_dir() -> Path | None:
    """The cached Kite instrument masters (market-data's INSIGHT_DATA_CACHE, mounted read-only in jobs), or None."""
    from collector.service import INSIGHT_CACHE_ENV
    env = os.getenv(INSIGHT_CACHE_ENV)
    return Path(env) if env else None


def split_equities(universe: set[str], insight_cache: Path | None) -> tuple[set[str], list[str]]:
    """T-3347: (the F&O underlyings expected as stocks, those with no NSE equity row). An index root Kite lists among the
    F&O names (NIFTYFPI, spot index "NIFTY FPI 150") is never streamed as a stock and Kite holds no stock minutes for it,
    so it was 'missing the whole day' every session. The one rule is the collector's (collector.without_nse_equity); an
    unreadable master drops nothing."""
    from collector.collector import without_nse_equity
    dropped = without_nse_equity(universe, insight_cache)
    return set(universe) - dropped, sorted(dropped)


def split_kite(kite: dict, indices: set[str]) -> tuple[dict, list[str]]:
    """(the archive's symbols the engine was asked for, the sector indices it never was: the archive's own list,
    shared.contracts.minute_universe.SECTOR_INDICES, less universe.indices)."""
    from collector.store import safe_symbol
    sector = {safe_symbol(name) for name in SECTOR_INDICES}
    asked, not_asked = {}, []
    for symbol, bars in kite.items():
        safe = safe_symbol(symbol)
        if safe in sector and safe not in indices:
            not_asked.append(symbol)
        else:
            asked[symbol] = bars
    return asked, sorted(not_asked)


def _judged(symbols: list[str], kite: dict, read, grid: set[str]) -> dict:
    """One class against Kite: symbols absent, minutes lost (Kite has them, we do not), minutes neither holds."""
    absent, lost, thin = [], {}, 0
    stored = 0
    hit: dict[str, int] = {}
    filled: dict[str, int] = {}
    for symbol in symbols:
        bars_held = read(symbol)
        held = _minutes(bars_held)
        if not held:
            absent.append(symbol)
            continue
        stored += 1
        for minute in _minutes(b for b in bars_held if STREAM_MISSED_SOURCE in str(b.source)):
            filled[minute] = filled.get(minute, 0) + 1
        theirs = _minutes(kite.get(symbol) or [])
        gone = sorted((grid - held) & theirs)
        if gone:
            lost[symbol] = gone
            for minute in gone:
                hit[minute] = hit.get(minute, 0) + 1
        thin += len((grid - held) - theirs)
    return {"expected": len(symbols), "stored": stored, "absent": sorted(absent), "minutes_each": len(grid),
            "lost_minutes": sum(len(v) for v in lost.values()), "lost": dict(sorted(lost.items())),
            "symbols_with_loss": len(lost), "minutes_neither_holds": thin,
            # a stream outage hits most names at once; a lone name's hole is that name's
            "outage_minutes": sorted(m for m, n in hit.items() if 2 * n >= max(1, stored)),
            # the minutes the stream never built for most names and a later Kite read filled in (the collector's re-warm
            # after a late login, or a reconnect gap's refill): those names are whole in the store, so they are no
            # "loss", but the stream-only stocks (which that fill never reaches) missed the same minutes
            "stream_missed_minutes": sorted(m for m, n in filled.items() if 2 * n >= max(1, stored))}


def _day_text(session: date) -> str:
    return f"{session:%a} {session.day} {session:%b}"


def capture_check(session: date, kite: dict, store_root: Path, data_dir: Path, *, schedule=None,
                  indices: set[str] | None = None, expected_stocks: set[str] | None = None,
                  insight_cache: Path | None = None) -> dict:
    """The day's capture, per class, in plain words. ``kite``: the archive's bars of the symbols the engine was asked for."""
    from collector.store import ParquetStore, safe_symbol
    store = ParquetStore(store_root)
    indices = asked_indices() if indices is None else indices
    stored = sorted(p.parent.name.removeprefix("symbol=") for p in Path(store_root, "bars_1m").glob(f"symbol=*/date={session}"))
    bars = {}

    def read(symbol: str):
        key = safe_symbol(symbol)
        if key not in bars:
            bars[key] = store.read_bars(symbol, session)
        return bars[key]

    grid = session_grid(session, "CM_CAS", schedule)
    by_safe = {safe_symbol(s): v for s, v in kite.items()}
    index_rows = _judged(sorted(indices), by_safe, read, session_grid(session, "INDEX", schedule) or grid)
    universe = expected_stocks_of(session) if expected_stocks is None else expected_stocks
    universe, not_equity = split_equities(universe, insight_cache_dir() if insight_cache is None else insight_cache)
    stocks = sorted({s for s in kite if safe_symbol(s) not in indices} | set(universe))
    stock_rows = _judged(stocks, kite, read, grid)
    stock_rows["not_equity"] = [s for s in not_equity if s not in set(stocks)]
    if stock_rows["not_equity"]:
        stock_rows["not_equity_why"] = "F&O names with no NSE equity (an index root): never streamed as a stock, not judged"
    listed, why = evening_stream_list.names_for(data_dir, session)
    listed = [s for s in listed if s not in set(stocks)]
    outage = set(stock_rows["outage_minutes"]) | set(stock_rows["stream_missed_minutes"])
    stream = {"expected": len(listed), "stored": sum(1 for s in listed if read(s)),
              "absent": sorted(s for s in listed if not read(s)), "list": why or "the evening list for this session",
              # a stream-only stock trades thinly, so a hole is only judged in the minutes the whole stream lost
              "in_outage": sorted(s for s in listed if read(s) and outage - _minutes(read(s)))}
    known = {safe_symbol(s) for s in stocks} | indices
    # T-3050: what the stream really stored beyond the F&O stocks, also when the list is stale or the turnover fallback chose
    stream["stored_any"] = sum(1 for s in stored if not OPTION.search(s) and s not in known)
    contracts = [s for s in stored if OPTION.search(s)]
    counts = sorted(len(read(s)) for s in contracts)
    options = {"contracts": len(contracts), "median_minutes": counts[len(counts) // 2] if counts else 0,
               "minutes_each": len(session_grid(session, "FO", schedule)),
               "note": "each contract is held only while it is leased; no lease log exists, so this is a count, not a check"}
    lost_symbols = len(index_rows["absent"]) + len(stock_rows["absent"]) + index_rows["symbols_with_loss"] + stock_rows["symbols_with_loss"]
    lost_minutes = index_rows["lost_minutes"] + stock_rows["lost_minutes"]
    if not kite:
        verdict = "UNVERIFIED"
        plain = f"{_day_text(session)}: capture not checked, Kite's minute archive holds nothing for the day"
    elif lost_symbols:
        verdict = "LOSS"
        parts = [f"{len(r['absent'])} {name} not stored" for name, r in (("indices", index_rows), ("stocks", stock_rows)) if r["absent"]]
        if lost_minutes:
            parts.append(f"{lost_minutes} minutes lost across {index_rows['symbols_with_loss'] + stock_rows['symbols_with_loss']} names")
        plain = f"Data lost on {_day_text(session)}: {', '.join(parts)}. Kite holds them, we do not. Nothing was restarted."
    elif stream["absent"]:
        verdict = "PARTIAL"
        plain = (f"{_day_text(session)}: {len(stream['absent'])} of {stream['expected']} stream-only stocks not stored; "
                 "indices and F&O stocks complete")
    else:
        verdict = "COMPLETE"
        plain = (f"{_day_text(session)}: {index_rows['stored']} indices and {stock_rows['stored']} stocks complete, "
                 f"{stream['stored_any']} stream-only stocks stored ({stream['expected']} on the list), "
                 f"{options['contracts']} option contracts")
    return {"schema": "mm.capture_check.v1", "session": session.isoformat(), "verdict": verdict, "plain": plain,
            "indices": index_rows, "stocks": stock_rows, "stream_only": stream, "options": options}


def write_sla(session: date, store_root: Path, out_dir: Path, *, schedule=None) -> Path | None:
    """T-3737 D-6: the per-root measurement (data_quality.root_sla) beside the capture check, from the stored bars only. A
    failure is said in one line and never hides the capture result; None then."""
    from collector.store import ParquetStore
    from data_quality import root_sla
    if not Path(store_root, "bars_1m").is_dir():
        print(f"no bar store at {store_root}: per-root data-quality row not written", flush=True)
        return None
    try:
        return root_sla.write(root_sla.build(session, ParquetStore(store_root), schedule=schedule), out_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"per-root data-quality row not written: {type(exc).__name__}", flush=True)
        return None


def run(session: date, history_dir: Path, store_root: Path, out_dir: Path, *, data_dir: Path | None = None,
        indices: set[str] | None = None, schedule=None, expected_stocks: set[str] | None = None,
        insight_cache: Path | None = None) -> dict:
    from collector.reconcile_sample import compare_bar_sets, summary
    all_kite = kite_bars(history_dir, session)
    asked_names = asked_indices() if indices is None else indices
    kite, not_asked = split_kite(all_kite, asked_names)
    engine, problem = engine_bars(store_root, list(kite), session)
    report = ({"status": "UNAVAILABLE", "reason": problem} if problem else
              compare_bar_sets({k: v for k, v in engine.items() if v}, kite,
                               upto=datetime.combine(session, datetime.max.time()).astimezone()))
    report = {"session": session.isoformat(), "kite_symbols": len(kite), "not_asked": not_asked, **report}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{session.isoformat()}.json").write_text(json.dumps(report, default=str), encoding="utf-8")
    if not problem:
        capture = capture_check(session, kite, store_root, Path(data_dir or DATA), schedule=schedule, indices=asked_names,
                                expected_stocks=expected_stocks, insight_cache=insight_cache)
        (out_dir / f"capture-{session.isoformat()}.json").write_text(json.dumps(capture), encoding="utf-8")
        print(capture["plain"], flush=True)
        write_sla(session, store_root, out_dir, schedule=schedule)
    return {"session": session.isoformat(), **(summary(report) if not problem else {"status": "UNAVAILABLE",
                                                                                     "reason": problem})}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--session", required=True, type=date.fromisoformat)
    ap.add_argument("--history-dir", default=str(DATA / "minute_history" / "minute"))
    ap.add_argument("--store-root", default=os.getenv("MIA_SIGNAL_DATA_DIR") or str(DATA / "market_minds"))
    ap.add_argument("--out-dir", default=str(DATA / "reconcile"))
    ap.add_argument("--sla-only", action="store_true",
                    help="T-3737: write only the per-root data-quality row (sla-<session>.json) from the stored bars")
    args = ap.parse_args(argv)
    if args.sla_only:
        path = write_sla(args.session, Path(args.store_root), Path(args.out_dir))
        print(path or "no row written")
        return 0 if path else 2
    history = Path(args.history_dir)
    if not history.is_dir():
        print(f"no minute history at {history}")
        return 2
    print(json.dumps(run(args.session, history, Path(args.store_root), Path(args.out_dir))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
