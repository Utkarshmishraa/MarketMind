"""Read-only Kite historical candle download into replay_lab/data/history.

Usage (from repository root):
    python -m replay_lab.tools.fetch_history MARKSANS AZAD APLAPOLLO "NIFTY 50"
    python -m replay_lab.tools.fetch_history NFO:APLAPOLLO:2026-10-27:2140:PE

Equity/index symbols resolve from the NSE catalogue; NFO:<name>:<expiry>:<strike>:<CE|PE>
resolves one listed option. Credentials come from orchestrator.config.load_settings()
and are never printed.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from orchestrator.config import load_settings

IST = ZoneInfo("Asia/Kolkata")
HISTORY_DIR = Path(__file__).resolve().parents[1] / "data" / "history"
# Kite historical API: maximum calendar days per request for each interval.
MAX_DAYS = {"day": 1900, "60minute": 390, "15minute": 190, "5minute": 95, "minute": 55}
EQUITY_INTERVALS = {"day": 450, "60minute": 120, "15minute": 60, "5minute": 20}
OPTION_INTERVALS = {"day": 90, "15minute": 45, "5minute": 20}


def _headers(settings) -> dict[str, str]:
    return {"X-Kite-Version": "3",
            "Authorization": f"token {settings.zerodha_api_key}:{settings.zerodha_access_token}"}


async def _catalogue(client, settings, exchange: str) -> list[dict]:
    response = await client.get(f"{settings.zerodha_api_base_url}/instruments/{exchange}", headers=_headers(settings))
    response.raise_for_status()
    return list(csv.DictReader(io.StringIO(response.text)))


def _meta(row: dict) -> dict:
    return {"instrument_token": int(row["instrument_token"]), "tradingsymbol": row["tradingsymbol"],
            "name": row["name"], "exchange": row["exchange"], "segment": row["segment"],
            "instrument_type": row["instrument_type"], "expiry": row["expiry"] or None,
            "strike": float(row["strike"] or 0) or None, "lot_size": int(row["lot_size"] or 1),
            "tick_size": float(row["tick_size"] or 0)}


async def resolve(client, settings, specs: list[str]) -> dict[str, dict]:
    found: dict[str, dict] = {}
    equity = [s for s in specs if not s.upper().startswith("NFO:")]
    options = [s for s in specs if s.upper().startswith("NFO:")]
    if equity:
        wanted = {s.upper() for s in equity}
        for row in await _catalogue(client, settings, "NSE"):
            if row["tradingsymbol"].upper() in wanted and row["segment"] in {"NSE", "INDICES"}:
                found[row["tradingsymbol"].upper()] = _meta(row)
    if options:
        rows = await _catalogue(client, settings, "NFO")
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


async def fetch_interval(client, settings, token: int, interval: str, days: int, end: datetime) -> list[list]:
    rows: list[list] = []
    cursor = end - timedelta(days=days)
    while cursor < end:
        chunk_end = min(cursor + timedelta(days=MAX_DAYS[interval]), end)
        response = await client.get(
            f"{settings.zerodha_api_base_url}/instruments/historical/{token}/{interval}",
            headers=_headers(settings),
            params={"from": cursor.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"),
                    "to": chunk_end.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"), "oi": "1"})
        response.raise_for_status()
        rows.extend(response.json()["data"]["candles"])
        cursor = chunk_end + timedelta(seconds=1)
        await asyncio.sleep(0.4)  # Kite historical API allows 3 requests per second
    unique = {row[0]: row for row in rows}
    return [unique[key] for key in sorted(unique)]


async def main(specs: list[str], end_date: str | None, minute_days: int = 0) -> None:
    if minute_days:
        EQUITY_INTERVALS["minute"] = OPTION_INTERVALS["minute"] = minute_days
    settings = load_settings()
    if not settings.zerodha_api_key or not settings.zerodha_access_token:
        raise SystemExit("Kite credentials are not configured (ZERODHA_API_KEY / ZERODHA_ACCESS_TOKEN).")
    end = (datetime.combine(datetime.fromisoformat(end_date).date(), datetime.min.time(), IST) + timedelta(hours=16)
           if end_date else datetime.now(timezone.utc))
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=60) as client:
        resolved = await resolve(client, settings, specs)
        equity_wanted = {s.upper() for s in specs if not s.upper().startswith("NFO:")}
        for missing in sorted(equity_wanted - set(resolved)):
            print(f"Not found in Kite NSE catalogue: {missing}")
        for symbol, meta in sorted(resolved.items()):
            intervals = OPTION_INTERVALS if meta["exchange"] == "NFO" else EQUITY_INTERVALS
            for interval, days in intervals.items():
                candles = await fetch_interval(client, settings, meta["instrument_token"], interval, days, end)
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
    args = parser.parse_args()
    asyncio.run(main(args.symbols, args.end_date, args.minute_days))
