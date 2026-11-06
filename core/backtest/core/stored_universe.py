"""T-2756: the liquidity universe of the stock backtest, as of each session's open, and its build from stored daily bars.

``liquidity_runs`` is the one house rule (config/ideas.yaml ``universe.min_price`` and ``universe.min_avg_turnover_cr``):
the stock traded in the previous session, that close is at least ``min_price``, and the mean traded value of its own
last ``TURNOVER_SESSIONS`` traded sessions is at least the floor; day k's members come from days before k only. Two
sources feed it: NSE CM bhavcopy files (backtest.tools.cm_bhavcopy, every security, delisted ones included) and the
daily bars the backtest already holds (``ensure``, for owner-free sessions: backtest.yaml engine.equity.stored_universe).

The stored build cannot see a stock delisted and never fetched, and the bars are the ones Kite serves today (adjusted
for later splits and bonuses, so a price can read below ``min_price`` where the traded price was not; close x volume
stays close to the traded value). So its trades carry STORED_DAILY_SURVIVORS, are counted apart, and never count in a
gate cell or a certification (stats.certifying_rows). It is rebuilt inside the backtest run from its own data; the file
is rewritten only when a membership changes, so a restarted run keeps its checkpoint and a re-adjusted bar changes
nothing when no member changes.
"""
from __future__ import annotations

import gzip
import json
import os
from collections import deque
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Iterable

from backtest.core import STORED_DAILY_SURVIVORS

# the same 20 sessions ideas.ideas.equity.daily_contexts averages turnover over (turnover_cr)
TURNOVER_SESSIONS = 20
SERIES = "EQ"
SOURCE = "Daily bars the backtest already holds (Kite, as served today); stocks delisted and never fetched are not visible"


def liquidity_runs(days_rows: Iterable[list[dict]], min_price: float, min_avg_turnover_cr: float,
                   series: Iterable[str] = (SERIES,), sessions: int = TURNOVER_SESSIONS) -> dict:
    """Membership per session from per-day rows {date, symbol, series, close, value, isin} (any order)."""
    wanted = {s.strip().upper() for s in series}
    by_day: dict[date, list[dict]] = {}
    for rows in days_rows:
        for r in rows:
            if r["series"].upper() in wanted:
                by_day.setdefault(r["date"], []).append(r)
    days = sorted(by_day)
    latest_name: dict[str, str] = {}            # ISIN (or symbol when the file has none) -> symbol on its latest day
    for day in days:
        for r in by_day[day]:
            latest_name[r["isin"] or r["symbol"]] = r["symbol"]
    values: dict[str, deque] = {}
    last: dict[str, tuple[int, float]] = {}     # key -> (day index, close) of its latest traded day
    runs: dict[str, list[list[int]]] = {}
    floor = float(min_avg_turnover_cr) * 1e7
    for k, day in enumerate(days):
        if k:                                   # members at day k's open: state after day k-1, nothing from day k
            for key, (at, close) in last.items():
                window = values[key]
                if at != k - 1 or close < min_price or len(window) < sessions or sum(window) / len(window) < floor:
                    continue
                name = latest_name[key]
                spans = runs.setdefault(name, [])
                if spans and spans[-1][1] == k - 1:
                    spans[-1][1] = k
                elif not spans or spans[-1][1] != k:
                    spans.append([k, k])
        for r in by_day[day]:
            key = r["isin"] or r["symbol"]
            values.setdefault(key, deque(maxlen=sessions)).append(r["value"])
            last[key] = (k, r["close"])
    renamed = {}
    for day in days:
        for r in by_day[day]:
            current = latest_name[r["isin"] or r["symbol"]]
            if r["symbol"] != current:
                renamed[r["symbol"]] = current
    return {"schema": 1,
            "rule": {"min_price": min_price, "min_avg_turnover_cr": min_avg_turnover_cr, "turnover_sessions": sessions,
                     "series": sorted(wanted),
                     "as_of": "session open: previous session's close and the stock's last traded sessions before it"},
            "days": [d.isoformat() for d in days], "runs": dict(sorted(runs.items())), "renamed": renamed}


def settings(config: dict) -> dict:
    return ((config.get("engine") or {}).get("equity") or {}).get("stored_universe") or {}


def build(bars_by_symbol: Iterable[tuple[str, list]], cfg: dict, min_price: float, min_avg_turnover_cr: float) -> dict:
    """The universe of [cfg.from, cfg.until] from (symbol, daily bars). Bars after ``until`` are never read, and earlier
    bars only as the look-back of the 20-session average."""
    first, until = date.fromisoformat(str(cfg["from"])), date.fromisoformat(str(cfg["until"]))
    start = first - timedelta(days=int(cfg.get("lookback_days", 60)))
    per_day: dict[date, list[dict]] = {}
    for symbol, bars in bars_by_symbol:
        for bar in bars:
            if start <= bar.session <= until and bar.volume and bar.volume > 0:
                per_day.setdefault(bar.session, []).append(
                    {"date": bar.session, "symbol": symbol, "series": SERIES, "close": float(bar.close),
                     "value": float(bar.close) * float(bar.volume), "isin": None})
    result = liquidity_runs(per_day.values(), min_price, min_avg_turnover_cr)
    result.pop("renamed", None)   # the stored files carry today's name throughout
    result.update({"basis": STORED_DAILY_SURVIVORS, "source": SOURCE, "from": first.isoformat(), "until": until.isoformat(),
                   "stocks_read": len({r["symbol"] for rows in per_day.values() for r in rows})})
    result["digest"] = digest_of(result)
    return result


def digest_of(result: dict) -> str:
    wanted = {k: result.get(k) for k in ("rule", "days", "runs", "from", "until", "basis")}
    return sha256(json.dumps(wanted, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:20]


def _existing_digest(path: Path) -> str | None:
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return json.load(handle).get("digest")
    except (OSError, ValueError, EOFError):
        return None


def write_if_changed(result: dict, path: Path) -> bool:
    """Atomic; an unchanged universe keeps the file (and its mtime, an input of the run's checkpoint key)."""
    if _existing_digest(path) == result["digest"]:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as handle:
        json.dump(result, handle, separators=(",", ":"))
    tmp.replace(path)
    return True


def ensure(ctx, stocks: list[str], *, only_if_missing: bool = False, progress=None) -> str:
    """Build the configured universe before the run's units start, from the daily bars of ``stocks``. Returns what
    happened, in words. The replay's sessions stay NOT_EVALUATED if the file cannot be written (fails closed), and the
    line says so."""
    cfg = settings(ctx.config)
    root = getattr(ctx.cache, "root", None)
    if not cfg or not cfg.get("file") or root is None:
        return "stored universe: not configured"
    path = Path(root) / str(cfg["file"])
    if only_if_missing and path.is_file():
        return "stored universe: kept"
    universe = ctx.params["universe"]
    result = build(((s, ctx.cache.daily(s)) for s in stocks), cfg, float(universe["min_price"]),
                   float(universe["min_avg_turnover_cr"]))
    try:
        changed = write_if_changed(result, path)
    except OSError as exc:
        line = f"stored universe: NOT written ({type(exc).__name__}); its sessions stay NOT_EVALUATED"
    else:
        line = (f"stored universe: {'rebuilt' if changed else 'unchanged'}, {len(result['runs'])} stocks ever members "
                f"of {result['stocks_read']} read, {result['from']} to {result['until']} ({STORED_DAILY_SURVIVORS})")
    if progress:
        progress(line)
    return line
