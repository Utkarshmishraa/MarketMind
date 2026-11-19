"""T-4134: the recorded scheme-of-arrangement (demerger) ex-dates of cash stocks, the committed
``config/stock_scheme_days.json`` (each day cites the exchange circular it was read from).

A split or bonus reaches the stored bars adjusted: Kite re-adjusts past candles on the ex-date and the night fetch
refetches the whole span (T-2798, ``data.READJUST_BASIS``). A demerger did not: HEG (HEGAM from 22 Sep 2026) closed
728.25 on 4 Sep 2026 and opened 260 on its ex-date 7 Sep 2026 in the store, so a position held over that weekend was
stopped at -12.6 R on a step that was the graphite business leaving the share, and every indicator read a 64 % fall.

From a recorded ex-date on the share is the company after the scheme, so the series the backtest reads starts at the
stock's latest recorded ex-date (``Cache._checked``): no indicator and no position crosses it, and no adjustment factor
is assumed. The bars before it are counted in ``Cache.refused`` (the coverage report prints them), never dropped
silently. Code reading only: no Kite, no network.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

RECORD = Path(__file__).resolve().parents[2] / "config" / "stock_scheme_days.json"


@lru_cache(maxsize=4)
def load(path: str | None = None) -> dict:
    """The committed record ({} when absent: no stock has a recorded day)."""
    p = Path(path) if path else RECORD
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def series_start(symbol: str, record: dict | None = None) -> str | None:
    """The ISO session from which ``symbol``'s stored bars are the company after its latest recorded scheme, or None
    (no recorded day). Pure."""
    record = load() if record is None else record
    days = [str(r["day"]) for r in (record.get("days") or {}).get(symbol, []) if r.get("day")]
    return max(days) if days else None
