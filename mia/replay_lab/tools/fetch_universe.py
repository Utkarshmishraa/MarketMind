"""Download replay history for the scan universe (read-only Kite historical API, resumable).

    python -m replay_lab.tools.fetch_universe --intraday-from 2026-09-15 --end-date 2026-10-01
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from orchestrator.config import load_settings
from replay_lab.tools.catalogue import option_underlyings

IST = ZoneInfo("Asia/Kolkata")
DATA = Path(__file__).resolve().parents[1] / "data"
UNIVERSE_DIR = DATA / "universe"


class RateLimiter:
    def __init__(self, per_second: float):
        self.interval, self.next_at = 1 / per_second, 0.0

    async def wait(self) -> None:
        now = time.monotonic()
        if now < self.next_at:
            await asyncio.sleep(self.next_at - now)
        self.next_at = max(now, self.next_at) + self.interval


async def main(intraday_from: str, end_date: str, daily_days: int, minute_from: str | None = None) -> None:
    settings = load_settings()
    headers = {"X-Kite-Version": "3",
               "Authorization": f"token {settings.zerodha_api_key}:{settings.zerodha_access_token}"}
    members = json.loads((DATA / "catalogue" / "nifty_total_market.json").read_text(encoding="utf-8"))["rows"]
    fno = option_underlyings()
    end = datetime.combine(datetime.fromisoformat(end_date).date(), datetime.min.time(), IST) + timedelta(hours=16)
    start_intraday = datetime.combine(datetime.fromisoformat(intraday_from).date(), datetime.min.time(), IST)
    limiter = RateLimiter(2.7)
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.get(f"{settings.zerodha_api_base_url}/instruments/NSE", headers=headers)
        response.raise_for_status()
        tokens = {r["tradingsymbol"]: int(r["instrument_token"]) for r in csv.DictReader(io.StringIO(response.text))
                  if r["segment"] == "NSE"}
        jobs = []
        for member in members:
            symbol = member["symbol"]
            if symbol not in tokens:
                print(f"missing token: {symbol}")
                continue
            jobs.append((symbol, "day", end - timedelta(days=daily_days)))
            jobs.append((symbol, "15minute", start_intraday))
            if symbol in fno:
                jobs.append((symbol, "5minute", end - timedelta(days=8)))
                if minute_from:
                    jobs.append((symbol, "minute",
                                 datetime.combine(datetime.fromisoformat(minute_from).date(), datetime.min.time(), IST)))
        done = failed = 0
        for symbol, interval, start in jobs:
            path = UNIVERSE_DIR / interval / f"{symbol}.json"
            if path.exists():
                continue
            await limiter.wait()
            try:
                result = await client.get(
                    f"{settings.zerodha_api_base_url}/instruments/historical/{tokens[symbol]}/{interval}",
                    headers=headers, params={"from": start.strftime("%Y-%m-%d %H:%M:%S"),
                                             "to": end.strftime("%Y-%m-%d %H:%M:%S")})
                if result.status_code == 429:
                    await asyncio.sleep(2)
                    failed += 1
                    continue
                result.raise_for_status()
                candles = result.json()["data"]["candles"]
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                failed += 1
                print(f"{symbol} {interval}: {type(exc).__name__}")
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"symbol": symbol, "interval": interval, "instrument_token": tokens[symbol],
                                        "source": "KITE_HISTORICAL", "candles": candles}), encoding="utf-8")
            done += 1
            if done % 100 == 0:
                print(f"{done} files written ({failed} failed)", flush=True)
        print(f"complete: {done} written, {failed} failed, {len(jobs)} jobs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    from datetime import date, timedelta
    parser = argparse.ArgumentParser()
    # Defaults follow the calendar (were fixed dates, so a new machine fetched a stale window): the end is the
    # given session or yesterday, intraday bars cover the --intraday-days before it.
    parser.add_argument("--end-date", default=None, help="last session (YYYY-MM-DD); default yesterday")
    parser.add_argument("--intraday-from", default=None, help="first intraday session; default end - --intraday-days")
    parser.add_argument("--intraday-days", type=int, default=21)
    parser.add_argument("--daily-days", type=int, default=450)
    parser.add_argument("--minute-from", help="Also fetch 1-minute candles for F&O stocks from this date")
    args = parser.parse_args()
    end = args.end_date or (date.today() - timedelta(days=1)).isoformat()
    start = args.intraday_from or (date.fromisoformat(end) - timedelta(days=args.intraday_days)).isoformat()
    asyncio.run(main(start, end, args.daily_days, args.minute_from))
