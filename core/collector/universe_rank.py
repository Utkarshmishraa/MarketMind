"""Liquidity-ranked scanner universe (T-306): the top N stocks by average daily turnover from the nightly 1-minute history.

``scanner.universe.mode: fno_all`` (the default) keeps the current list: every stock with nightly history, alphabetical, capped by
``universe.max_symbols``. ``liquidity_top_n`` ranks those same stocks by ``mean over the last lookback_sessions of sum(typical price x
volume of the 1m bars)`` and keeps the first ``top_n`` (``universe.max_symbols`` is not applied in that mode). Ties break by symbol, so the
list is deterministic. Stocks with fewer than ``min_sessions`` sessions of volume are not ranked (the reason is reported).

The ranking only reorders/selects among the stocks that HAVE nightly history files: reaching 400 needs the nightly job to store more
than the F&O list. The list is versioned: ``version`` is a hash of the parameters and the ordered symbols, logged at engine start and
printed by the CLI, so a change of list is visible. Pure functions + a CLI that only reads files.

    python -m collector.universe_rank [--history-dir DIR] [--top-n N] [--config FILE] [--json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Mapping, Optional, Sequence

from .bars import to_ist
from .types import Bar


def session_turnover(bars: Sequence[Bar]) -> dict[date, float]:
    """Per session: sum over the 1m bars of typical price x volume. Sessions without any volume are left out (unknown, not zero)."""
    acc: dict[date, float] = defaultdict(float)
    has_vol: set = set()
    for b in bars:
        v = float(b.v or 0)
        if v > 0:
            d = to_ist(b.ts_open).date()
            acc[d] += (b.h + b.l + b.c) / 3.0 * v
            has_vol.add(d)
    return {d: acc[d] for d in sorted(has_vol)}


def average_turnover(bars: Sequence[Bar], lookback: int, min_sessions: int) -> tuple[Optional[float], int]:
    """(average turnover of the newest ``lookback`` sessions with volume, number of sessions used); None below ``min_sessions``."""
    per = session_turnover(bars)
    days = sorted(per)[-int(lookback):]
    if len(days) < int(min_sessions) or not days:
        return None, len(days)
    return sum(per[d] for d in days) / len(days), len(days)


def rank(stats: Mapping[str, tuple[Optional[float], int]], top_n: int, lookback: int, min_sessions: int) -> dict:
    """``stats``: symbol -> (average turnover or None, sessions used). -> selected (rank order), excluded (+reason), version."""
    ranked = sorted(((sym, t, n) for sym, (t, n) in stats.items() if t is not None), key=lambda r: (-r[1], r[0]))
    selected = [{"rank": i, "symbol": s, "avg_turnover": round(t, 2), "sessions": n} for i, (s, t, n) in enumerate(ranked[: int(top_n)], 1)]
    excluded = [{"symbol": s, "reason": f"only {n} session(s) with volume (< min_sessions {int(min_sessions)})" if n else "no volume history"}
                for s, (t, n) in sorted(stats.items()) if t is None]
    cut = [{"symbol": s, "reason": f"rank {i} beyond top_n {int(top_n)}", "avg_turnover": round(t, 2)}
           for i, (s, t, _n) in enumerate(ranked[int(top_n):], int(top_n) + 1)]
    sig = f"top_n={int(top_n)};lookback={int(lookback)};min={int(min_sessions)};" + ",".join(r["symbol"] for r in selected)
    return {"selected": selected, "excluded": excluded, "cut": cut, "pool": len(stats), "ranked": len(ranked),
            "params": {"top_n": int(top_n), "lookback_sessions": int(lookback), "min_sessions": int(min_sessions)},
            "version": hashlib.sha256(sig.encode("utf-8")).hexdigest()[:12]}


def rank_files(files: Mapping[str, Path], top_n: int, lookback: int, min_sessions: int) -> dict:
    """Read each symbol's nightly history file (read-only) and rank. A file that cannot be read is excluded with the reason."""
    from .warmup import load_minute_history
    stats: dict[str, tuple[Optional[float], int]] = {}
    for sym, path in files.items():
        try:
            bars = load_minute_history(Path(path), date(2100, 1, 1))
            stats[sym] = average_turnover(bars, lookback, min_sessions)
        except Exception:
            stats[sym] = (None, 0)
    return rank(stats, top_n, lookback, min_sessions)


def current_list(stock_symbols: Sequence[str], max_symbols: int, n_indices: int) -> list[str]:
    """What ``universe.stocks: fno_all`` selects today: alphabetical, truncated so indices + stocks <= max_symbols."""
    return sorted(stock_symbols)[: max(0, int(max_symbols) - int(n_indices))]


# --- T-3050: stream-only stocks ---------------------------------------------------------------------------------------
STREAM_DAY_FILE_MAX_AGE_DAYS = 14   # a daily-bar file this old is a delisted or renamed stock, no trading value


def day_file_turnover(path: Path, lookback: int, min_price: float, min_turnover_cr: float,
                      oldest: date) -> tuple[Optional[str], Optional[float], int]:
    """(symbol, average daily turnover in Rs crore over the newest ``lookback`` daily bars, daily bars held) of one
    ``universe/day`` file; turnover None when the stock fails the price or turnover floor or its last bar is older than
    ``oldest``. Raises on an unreadable file (the caller leaves that stock out)."""
    body = json.loads(Path(path).read_text(encoding="utf-8"))
    candles = body["candles"]
    if not candles:
        return body.get("symbol"), None, 0
    last = candles[-int(lookback):]
    close = float(last[-1][4])
    turnover = sum(float(c[4]) * float(c[5]) for c in last) / len(last) / 1e7
    fresh = str(last[-1][0])[:10] >= oldest.isoformat()
    ok = fresh and close >= min_price and turnover >= min_turnover_cr
    return body.get("symbol"), (turnover if ok else None), len(candles)


def stream_stock_ranking(day_dir: Path, listed: Mapping[str, int], skip: set, ucfg, today: date) -> dict:
    """The stream-only stocks in turnover order: stocks with daily bars and a token in today's instrument master, not
    already on the stream (``skip``), above the same floors as ideas' universe (a test keeps the two equal). Ties by
    symbol. ``selected`` holds at most ``max_stocks``; a file that cannot be read is left out and counted."""
    stats: dict[str, tuple[Optional[float], int]] = {}
    unreadable = 0
    oldest = date.fromordinal(today.toordinal() - STREAM_DAY_FILE_MAX_AGE_DAYS)
    for path in sorted(Path(day_dir).glob("*.json")):
        try:
            symbol, turnover, held = day_file_turnover(path, ucfg.lookback_sessions, ucfg.min_price,
                                                       ucfg.min_avg_turnover_cr, oldest)
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            unreadable += 1
            continue
        if symbol and symbol in listed and symbol not in skip:
            stats[symbol] = (turnover if held >= ucfg.min_sessions else None, held)
    return {**rank(stats, ucfg.max_stocks, ucfg.lookback_sessions, ucfg.min_sessions), "unreadable": unreadable}


# --- CLI -----------------------------------------------------------------------------------------------------------------------
def _stock_files(history_dir: Path) -> tuple[dict[str, Path], int]:
    from .collector import _history_header
    files: dict[str, Path] = {}
    indices = 0
    for f in sorted(history_dir.glob("*.json")):
        h = _history_header(f)
        if not h:
            continue
        if h["kind"] == "STOCK":
            files[h["symbol"]] = f
        elif h["kind"] == "INDEX":
            indices += 1
    return files, indices


def main(argv: Optional[Sequence[str]] = None) -> int:
    import shared.data_dirs

    from .config import load_config
    ap = argparse.ArgumentParser(description="Print the proposed liquidity-ranked scanner universe and why (read-only; changes nothing).")
    ap.add_argument("--history-dir", help="nightly minute history (default: replay_lab/data/minute_history/minute)")
    ap.add_argument("--config", help="signal_engine.yaml")
    ap.add_argument("--top-n", type=int, help="override scanner.universe.top_n for this proposal only")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    u = cfg.scanner.universe
    replay = shared.data_dirs.BACKTEST_DATA_DIR
    hist = Path(args.history_dir) if args.history_dir else replay / "minute_history" / "minute"
    if not hist.is_dir():
        print(f"no history directory: {hist}", file=sys.stderr)
        return 2
    files, n_idx = _stock_files(hist)
    res = rank_files(files, args.top_n or u.top_n, u.lookback_sessions, u.min_sessions)
    cur = set(current_list(list(files), cfg.universe.max_symbols, min(n_idx, len(cfg.universe.indices))))
    new = {r["symbol"] for r in res["selected"]}
    res["current_mode"] = u.mode
    res["current_list_size"] = len(cur)
    res["added_vs_current"] = sorted(new - cur)
    res["removed_vs_current"] = sorted(cur - new)
    if args.json:
        print(json.dumps(res, indent=2, sort_keys=True))
        return 0
    p = res["params"]
    print(f"Proposed scanner universe (UNPROVEN, nothing applied). Configured mode: {u.mode}. Version {res['version']}")
    print(f"Ranking: average daily turnover (typical price x volume of the 1m bars) over the newest {p['lookback_sessions']} sessions; "
          f"min {p['min_sessions']} sessions; top {p['top_n']}; ties by symbol.")
    print(f"Pool: {res['pool']} stocks with nightly history, {res['ranked']} rankable, {len(res['selected'])} selected, "
          f"{len(res['excluded'])} excluded, {len(res['cut'])} beyond top_n.")
    print(f"Versus the current list ({res['current_list_size']} stocks): +{len(res['added_vs_current'])} added, "
          f"-{len(res['removed_vs_current'])} removed.")
    if res["ranked"] < p["top_n"]:
        print(f"NOTE: only {res['ranked']} stocks have history; reaching top_n {p['top_n']} needs the nightly history job to store more stocks.")
    print("\nrank  symbol            avg turnover (INR)  sessions")
    for r in res["selected"]:
        print(f"{r['rank']:>4}  {r['symbol']:<16} {r['avg_turnover']:>18,.0f}  {r['sessions']:>8}")
    if res["excluded"]:
        print("\nExcluded (not rankable):")
        for r in res["excluded"]:
            print(f"  {r['symbol']}: {r['reason']}")
    if res["removed_vs_current"]:
        print("\nIn the current list but not proposed: " + ", ".join(res["removed_vs_current"]))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
