"""Download replay history for the scan universe (read-only Kite historical API, resumable).

    python -m replay_lab.tools.fetch_universe --intraday-from 2026-09-15 --end-date 2026-10-01
"""
from __future__ import annotations

import os
import argparse
import asyncio
import csv
import io
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from orchestrator.config import load_settings
from replay_lab.kite_session import KiteSessionInvalid, exit_session_invalid, raise_if_session_invalid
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
        import kite_limiter     # T-374: shared per-key historical budget across processes
        await kite_limiter.acquire("historical")


def is_current(path: Path, end_date: str) -> bool:
    """A stored file counts as done only when its last candle reaches ``end_date`` (YYYY-MM-DD). The old
    ``path.exists()`` check never refreshed a file after its first download, so the nightly job wrote nothing
    and reported SUCCESS on stale bars (session study 2026-10-05, Finding 4)."""
    try:
        candles = json.loads(path.read_text(encoding="utf-8")).get("candles") or []
    except (OSError, ValueError, AttributeError):
        return False
    return bool(candles) and str(candles[-1][0])[:10] >= end_date


# A run fails when it wrote nothing although something was due, or when more than this share of the due
# downloads failed. Resumable: the retry fetches only what is still missing or stale.
# Share of due downloads that may fail before the job exits 1 (env REPLAY_UNIVERSE_MAX_FAILED_SHARE, default 0.2).
MAX_FAILED_SHARE = float(os.environ.get("REPLAY_UNIVERSE_MAX_FAILED_SHARE", "0.2"))


def outcome(summary: dict) -> tuple[int, str]:
    """(exit code, one-line verdict) for a run summary {"written", "failed", "due", "jobs"}."""
    written, failed, due = summary["written"], summary["failed"], summary["due"]
    line = f"complete: {written} written, {failed} failed, {due} due, {summary['jobs']} jobs"
    if failed and not written:
        return 1, f"FAILED: nothing written ({failed} of {due} due downloads failed); {line}"
    if due and failed / due > MAX_FAILED_SHARE:
        return 1, f"FAILED: {failed} of {due} due downloads failed; {line}"
    return 0, line


async def main(intraday_from: str, end_date: str, daily_days: int, minute_from: str | None = None, *,
               settings=None, client_factory=None, data_dir: Path | None = None) -> dict:
    """Download what is missing or stale. Raises KiteSessionInvalid on the first HTTP 401/403 (no further
    requests). Returns {"written", "failed", "due", "jobs"}."""
    settings = settings or load_settings()
    data = Path(data_dir) if data_dir else DATA
    universe_dir = data / "universe"
    headers = {"X-Kite-Version": "3",
               "Authorization": f"token {settings.zerodha_api_key}:{settings.zerodha_access_token}"}
    members = json.loads((data / "catalogue" / "nifty_total_market.json").read_text(encoding="utf-8"))["rows"]
    fno = option_underlyings()
    end = datetime.combine(datetime.fromisoformat(end_date).date(), datetime.min.time(), IST) + timedelta(hours=16)
    start_intraday = datetime.combine(datetime.fromisoformat(intraday_from).date(), datetime.min.time(), IST)
    limiter = RateLimiter(2.7)
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=60))
    async with factory() as client:
        response = await client.get(f"{settings.zerodha_api_base_url}/instruments/NSE", headers=headers)
        raise_if_session_invalid(response)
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
        done = failed = due = 0
        for symbol, interval, start in jobs:
            path = universe_dir / interval / f"{symbol}.json"
            if is_current(path, end_date):
                continue
            due += 1
            await limiter.wait()
            try:
                result = await client.get(
                    f"{settings.zerodha_api_base_url}/instruments/historical/{tokens[symbol]}/{interval}",
                    headers=headers, params={"from": start.strftime("%Y-%m-%d %H:%M:%S"),
                                             "to": end.strftime("%Y-%m-%d %H:%M:%S")})
                raise_if_session_invalid(result)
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
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({"symbol": symbol, "interval": interval, "instrument_token": tokens[symbol],
                                       "source": "KITE_HISTORICAL", "candles": candles}), encoding="utf-8")
            tmp.replace(path)
            done += 1
            if done % 100 == 0:
                print(f"{done} files written ({failed} failed)", flush=True)
    return {"written": done, "failed": failed, "due": due, "jobs": len(jobs)}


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
    try:
        summary = asyncio.run(main(start, end, args.daily_days, args.minute_from))
    except KiteSessionInvalid as exc:
        exit_session_invalid(exc)
    code, verdict = outcome(summary)
    from batch_scheduler.result import report
    report(summary["written"], summary["written"] + summary["jobs"] - summary["due"], summary["jobs"], detail=verdict)
    print(verdict, file=sys.stderr if code else sys.stdout, flush=True)
    sys.exit(code)
