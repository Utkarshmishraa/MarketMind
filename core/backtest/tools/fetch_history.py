"""Read-only Kite historical candle download into replay_lab/data/history.

Usage (from repository root):
    python -m backtest.tools.fetch_history MARKSANS AZAD APLAPOLLO "NIFTY 50"
    python -m backtest.tools.fetch_history NFO:APLAPOLLO:2026-10-27:2140:PE

Equity/index symbols resolve from the NSE catalogue; NFO:<name>:<expiry>:<strike>:<CE|PE>
resolves one listed option. Market data is fetched through the local Insight service.
``--intervals day 5minute`` fetches only those intervals (default: day, 60/15/5-minute; options day, 15/5-minute);
``--minute-days N`` adds 1-minute candles for N days. Each fetched interval's file is rewritten with the asked window,
asked in whole days (shared.contracts.history_gaps.window), so closed days market-data holds cost no Kite call.

Not for the backtest's own 1-minute store (data/backtest/minute/<SYMBOL>/, what the research tools read): that is
``python -m backtest.core.cli fetch --symbols "NIFTY 50" --only minute --from 2020-01-01`` (resumable, T-2797).
"""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder (core/replay_lab/data)
from zoneinfo import ZoneInfo

import httpx

from shared.contracts.kite_history import HISTORY_MAX_DAYS
from shared.contracts.market_data_client import historical, instruments

IST = ZoneInfo("Asia/Kolkata")
HISTORY_DIR = BACKTEST_DATA_DIR / "history"
# Most calendar days per Kite historical request: the one shared cap (core/config/kite_limits.yaml history_max_days,
# T-1548; UNVALIDATED there: Kite documents no cap).
MAX_DAYS = HISTORY_MAX_DAYS
EQUITY_INTERVALS = {"day": 450, "60minute": 120, "15minute": 60, "5minute": 20}
OPTION_INTERVALS = {"day": 90, "15minute": 45, "5minute": 20}


async def _catalogue(client, exchange: str) -> list[dict]:
    return await instruments(client, exchange)


def _meta(row: dict) -> dict:
    return {"instrument_token": int(row["instrument_token"]), "tradingsymbol": row["tradingsymbol"],
            "name": row["name"], "exchange": row["exchange"], "segment": row["segment"],
            "instrument_type": row["instrument_type"], "expiry": row["expiry"] or None,
            "strike": float(row["strike"] or 0) or None, "lot_size": int(row["lot_size"] or 1),
            "tick_size": float(row["tick_size"] or 0)}


async def resolve(client, specs: list[str]) -> dict[str, dict]:
    found: dict[str, dict] = {}
    equity = [s for s in specs if not s.upper().startswith("NFO:")]
    options = [s for s in specs if s.upper().startswith("NFO:")]
    if equity:
        wanted = {s.upper() for s in equity}
        for row in await _catalogue(client, "NSE"):
            if row["tradingsymbol"].upper() in wanted and row["segment"] in {"NSE", "INDICES"}:
                found[row["tradingsymbol"].upper()] = _meta(row)
    if options:
        rows = await _catalogue(client, "NFO")
        for spec in options:
            _, name, expiry, strike, side = spec.split(":")
            matches = [r for r in rows if r["segment"] == "NFO-OPT" and r["name"].upper() == name.upper()
                       and r["expiry"] == expiry and float(r["strike"]) == float(strike)
                       and r["instrument_type"] == side.upper()]
            if len(matches) == 1:
                found[matches[0]["tradingsymbol"]] = _meta(matches[0])
            else:
                print(f"{spec}: {len(matches)} matching NFO contracts")
    return found


async def fetch_interval(client, token: int, interval: str, days: int, end: datetime) -> list[list]:
    """The ``days`` calendar days up to ``end`` in whole days (shared.contracts.history_gaps.windows: midnight to
    23:59:59 IST, at most the Kite cap per request), the last window cut at ``end``. Owner 16 Nov 2026 (audit 17 Nov):
    windows from ``end`` minus N days ran from and to an arbitrary instant (or 16:00, a bar open), exact windows that
    market-data asked of Kite on every run; whole days are served from the days it already holds."""
    from shared.contracts import history_gaps
    rows: list[list] = []
    last = end.astimezone(IST).date()
    for lo, hi in history_gaps.windows(last - timedelta(days=days - 1), last, MAX_DAYS[interval]):
        rows.extend(await historical(client, token, interval, lo, min(hi, end.astimezone(IST)), oi=True))
        await asyncio.sleep(0.4)  # Kite historical API allows 3 requests per second
    unique = {row[0]: row for row in rows}
    return [unique[key] for key in sorted(unique)]


def wanted_intervals(defaults: dict[str, int], only: list[str] | None, minute_days: int) -> dict[str, int]:
    """{interval: days} one symbol fetches: ``defaults`` plus 1-minute for ``minute_days``, narrowed to ``only``."""
    chosen = {**defaults, **({"minute": minute_days} if minute_days else {})}
    return {k: v for k, v in chosen.items() if not only or k in only}


async def main(specs: list[str], end_date: str | None, minute_days: int = 0,
               intervals: list[str] | None = None) -> None:
    from shared.contracts import history_gaps
    end = (history_gaps.window(datetime.fromisoformat(end_date).date(), datetime.fromisoformat(end_date).date())[1]
           if end_date else datetime.now(timezone.utc))
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=60) as client:
        resolved = await resolve(client, specs)
        equity_wanted = {s.upper() for s in specs if not s.upper().startswith("NFO:")}
        for missing in sorted(equity_wanted - set(resolved)):
            print(f"Not found in Kite NSE catalogue: {missing}")
        for symbol, meta in sorted(resolved.items()):
            defaults = OPTION_INTERVALS if meta["exchange"] == "NFO" else EQUITY_INTERVALS
            for interval, days in wanted_intervals(defaults, intervals, minute_days).items():
                candles = await fetch_interval(client, meta["instrument_token"], interval, days, end)
                path = HISTORY_DIR / f"{symbol.replace(' ', '_')}_{interval}.json"
                path.write_text(json.dumps({"symbol": symbol, "interval": interval, "source": "KITE_HISTORICAL",
                                            "fetched_at": datetime.now(timezone.utc).isoformat(), **meta,
                                            "candles": candles}), encoding="utf-8")
                first = candles[0][0][:10] if candles else "-"
                last = candles[-1][0][:16] if candles else "-"
                print(f"{symbol:<24} {interval:<9} {len(candles):>5} candles  {first} .. {last}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbols", nargs="+")
    parser.add_argument("--end-date", help="Last session date to include (YYYY-MM-DD); default now")
    parser.add_argument("--minute-days", type=int, default=0, help="Also fetch 1-minute candles for this many days")
    parser.add_argument("--intervals", nargs="+", choices=sorted({*EQUITY_INTERVALS, *OPTION_INTERVALS, "minute"}),
                        help="Only these intervals (minute needs --minute-days); default all")
    args = parser.parse_args()
    if args.intervals and "minute" in args.intervals and not args.minute_days:
        parser.error("--intervals minute needs --minute-days")
    asyncio.run(main(args.symbols, args.end_date, args.minute_days, args.intervals))
