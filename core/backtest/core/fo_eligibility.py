"""T-4128: historical F&O eligibility of the stock backtest, from the NSE F&O bhavcopy store (``fo_eod``).

A stock is eligible on a session when the bhavcopy of that day lists stock futures (FUTSTK) on it. The store holds every
contract back to 2016, names since removed included, so the universe of each session is that day's own set, never
today's list (the survivor-only universe the 20 Nov 2026 backtest quant study found). The days are the store's loaded
files (``fo_files``): a loaded day lists exactly its members, a day without a file is not defined (NOT_EVALUATED).
Old names map to the name the daily bars carry today through the F&O list's ``renames`` (each from an NSE circular).

The universe is built once before the run's units start (``ensure``) into one catalogue file in the same runs format
as the liquidity universes (``data.LiquidityUniverse``), read by every worker; it is rebuilt only when the store
changes. Trades it decides carry ``universe_basis`` FO_EOD_FUTURES.
"""
from __future__ import annotations

import gzip
import json
from datetime import date
from pathlib import Path
from typing import Iterable

from backtest.core.data import LiquidityUniverse, _universe_file, fo_monthly_list
from backtest.core.stored_universe import digest_of, write_if_changed

FO_EOD_FUTURES = "FO_EOD_FUTURES"
SOURCE = "NSE F&O bhavcopy (fo_eod store): a stock is eligible on a day its stock futures (FUTSTK) are listed"
UNIVERSE = "fo_history"   # backtest.yaml engine.equity.universe value that selects this universe


class FoEligibility(LiquidityUniverse):
    """Runs of loaded-file day indexes per stock. Unlike a liquidity rule it needs no earlier session: day 0 counts."""

    def defined(self, day: date) -> bool:
        if (self.first is not None and day < self.first) or (self.until is not None and day > self.until):
            return False
        return day in self.index


def settings(config: dict) -> dict:
    return ((config.get("engine") or {}).get("equity") or {}).get("fo_eligibility") or {}


def selected(config: dict) -> bool:
    return ((config.get("engine") or {}).get("equity") or {}).get("universe") == UNIVERSE


def build(days: Iterable[str], pairs: Iterable[tuple[str, str]], renames: dict[str, str] | None = None,
          store_stamp: list | None = None) -> dict:
    """The universe payload from the loaded ``days`` and the (trade_date, symbol) pairs that had stock futures."""
    renames = renames or {}
    day_list = sorted({str(d) for d in days})
    index = {d: i for i, d in enumerate(day_list)}
    held: dict[str, set[int]] = {}
    for day, symbol in pairs:
        k = index.get(str(day))
        if k is not None:
            name = str(symbol).strip().upper()
            held.setdefault(renames.get(name, name), set()).add(k)
    runs: dict[str, list[list[int]]] = {}
    for symbol, ks in held.items():
        spans: list[list[int]] = []
        for k in sorted(ks):
            if spans and spans[-1][1] == k - 1:
                spans[-1][1] = k
            else:
                spans.append([k, k])
        runs[symbol] = spans
    result = {"schema": 1, "basis": FO_EOD_FUTURES, "source": SOURCE,
              "rule": {"instrument": "FUTSTK", "as_of": "the day's own bhavcopy: contracts listed before that open"},
              "days": day_list, "runs": dict(sorted(runs.items())),
              "from": day_list[0] if day_list else None, "until": day_list[-1] if day_list else None,
              "renamed": dict(sorted(renames.items()))}
    result["digest"] = digest_of(result)
    if store_stamp is not None:
        result["store"] = list(store_stamp)
    return result


def read_store(path: Path) -> tuple[list[str], list[tuple[str, str]]]:
    """(loaded days, (trade_date, symbol) pairs with stock futures) of the fo_eod store, read query-only."""
    from shared.observability.sqlite_pool import pooled_connection
    with pooled_connection(path, busy_ms=5000, foreign_keys=False) as conn:
        conn.execute("PRAGMA query_only = ON")
        days = [r[0] for r in conn.execute("SELECT trade_date FROM fo_files")]
        if not days:   # a store loaded without the files table still says which days it holds
            days = [r[0] for r in conn.execute("SELECT DISTINCT trade_date FROM fo_eod")]
        pairs = [(r[0], r[1]) for r in conn.execute(
            "SELECT DISTINCT trade_date, symbol FROM fo_eod WHERE instrument = 'FUTSTK'")]
    return days, pairs


def _stamp(path: Path) -> list | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return [st.st_size, st.st_mtime_ns]


def _existing_store(path: Path) -> list | None:
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return json.load(handle).get("store")
    except (OSError, ValueError, EOFError):
        return None


def universe(root: Path, config: dict) -> FoEligibility | None:
    """The built universe file (engine.equity.fo_eligibility.file); None when not built (its sessions NOT_EVALUATED)."""
    return _universe_file(root, settings(config).get("file"), FoEligibility)


def ensure(ctx, *, progress=None) -> str:
    """Build the universe file from the store before the run's units start. Returns what happened, in words. Without
    a store or a writable file the sessions stay NOT_EVALUATED (fails closed), and the line says so."""
    cfg = settings(ctx.config)
    root = getattr(ctx.cache, "root", None)
    if not cfg.get("file") or root is None:
        return "F&O eligibility: not configured"
    root = Path(root)
    store = root / str(cfg.get("store", "fo_eod/fo_eod.sqlite3"))
    out = root / str(cfg["file"])
    stamp = _stamp(store)
    if stamp is None:
        line = f"F&O eligibility: no fo_eod store at {store}; its sessions stay NOT_EVALUATED"
    elif _existing_store(out) == stamp:
        line = "F&O eligibility: kept (store unchanged)"
    else:
        monthly = ((getattr(ctx, "model", None) or {}).get("fo_membership") or {}).get("monthly_list") or {}
        fo_list = fo_monthly_list(monthly) if monthly else None
        days, pairs = read_store(store)
        result = build(days, pairs, fo_list.renamed if fo_list is not None else None, stamp)
        try:
            write_if_changed(result, out)
        except OSError as exc:
            line = f"F&O eligibility: NOT written ({type(exc).__name__}); its sessions stay NOT_EVALUATED"
        else:
            line = (f"F&O eligibility: built, {len(result['runs'])} stocks with stock futures on "
                    f"{len(result['days'])} days, {result['from']} to {result['until']} ({FO_EOD_FUTURES})")
    if progress:
        progress(line)
    return line


def tested_names(elig: FoEligibility, since: date) -> list[str]:
    """Every stock eligible on at least one loaded day from ``since`` (the tested span)."""
    k0 = next((i for i, d in enumerate(elig.days) if d >= since), None)
    if k0 is None:
        return []
    return sorted(s for s, spans in elig.runs.items() if any(b >= k0 for _a, b in spans))
