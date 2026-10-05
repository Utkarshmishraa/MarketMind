"""Read-only Kite 1-minute (and daily) history for the F&O stock universe and NSE sector indices.

Feeds the sector-input test on past sessions (docs/PROJECT_TRACKER.md). Resumable: one file per symbol,
skipped when it already covers the requested range. Credentials come from orchestrator.config and are
never printed.

    python -m replay_lab.tools.fetch_minute_history --from 2026-07-01 --to 2026-10-01
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from orchestrator.config import load_settings
from replay_lab.kite_session import KiteSessionInvalid, exit_session_invalid, raise_if_session_invalid
from replay_lab.tools.catalogue import option_underlyings
from replay_lab.tools.fetch_universe import IST, RateLimiter

OUT = Path(__file__).resolve().parents[1] / "data" / "minute_history"
CHUNK_DAYS = 55  # Kite serves at most 60 days of 1-minute candles per request
SECTOR_INDICES = ["NIFTY 50", "NIFTY BANK", "NIFTY AUTO", "NIFTY FIN SERVICE", "NIFTY FMCG", "NIFTY IT",
                  "NIFTY MEDIA", "NIFTY METAL", "NIFTY PHARMA", "NIFTY PSU BANK", "NIFTY PVT BANK", "NIFTY REALTY",
                  "NIFTY ENERGY", "NIFTY INFRA", "NIFTY COMMODITIES", "NIFTY CONSUMPTION", "NIFTY HEALTHCARE",
                  "NIFTY OIL AND GAS", "NIFTY CONSR DURBL", "NIFTY CHEMICALS", "NIFTY CAPITAL MKT", "NIFTY IND DEFENCE"]


async def fetch(client, settings, headers, limiter, token: int, interval: str, start: datetime, end: datetime) -> list:
    rows, cursor = [], start
    step = timedelta(days=CHUNK_DAYS if interval == "minute" else 1900)
    while cursor < end:
        chunk_end = min(cursor + step, end)
        for attempt in range(3):
            await limiter.wait()
            response = await client.get(f"{settings.zerodha_api_base_url}/instruments/historical/{token}/{interval}",
                                        headers=headers, params={"from": cursor.strftime("%Y-%m-%d %H:%M:%S"),
                                                                 "to": chunk_end.strftime("%Y-%m-%d %H:%M:%S")})
            raise_if_session_invalid(response)  # first 401/403 stops the whole run (no per-symbol retries)
            if response.status_code != 429:
                break
            await asyncio.sleep(2 * (attempt + 1))
        response.raise_for_status()
        rows.extend(response.json()["data"]["candles"])
        cursor = chunk_end + timedelta(seconds=1)
    unique = {row[0]: row for row in rows}
    return [unique[key] for key in sorted(unique)]


def merge_candles(existing: list, fresh: list) -> list:
    """Union by candle timestamp; a re-fetched candle replaces the stored one. Sorted by time."""
    merged = {row[0]: row for row in existing}
    merged.update({row[0]: row for row in fresh})
    return [merged[key] for key in sorted(merged)]


async def main(first: date, last: date, daily_days: int, *, settings=None, client_factory=None,
               out: Path | None = None) -> dict:
    """Raises KiteSessionInvalid on the first HTTP 401/403. Returns {"written", "skipped", "failed", "symbols"}."""
    settings = settings or load_settings()
    out = Path(out) if out else OUT
    if not settings.zerodha_api_key or not settings.zerodha_access_token:
        raise SystemExit("Kite credentials are not configured.")
    headers = {"X-Kite-Version": "3", "Authorization": f"token {settings.zerodha_api_key}:{settings.zerodha_access_token}"}
    start = datetime.combine(first, datetime.min.time(), IST)
    end = datetime.combine(last, datetime.min.time(), IST) + timedelta(hours=16)
    limiter = RateLimiter(2.5)
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=90))
    async with factory() as client:
        response = await client.get(f"{settings.zerodha_api_base_url}/instruments/NSE", headers=headers)
        raise_if_session_invalid(response)
        response.raise_for_status()
        rows = list(csv.DictReader(io.StringIO(response.text)))
        stocks = {r["tradingsymbol"]: int(r["instrument_token"]) for r in rows if r["segment"] == "NSE"}
        indices = {r["tradingsymbol"]: int(r["instrument_token"]) for r in rows if r["segment"] == "INDICES"}
        jobs = [(s, stocks[s], "STOCK") for s in sorted(option_underlyings()) if s in stocks]
        jobs += [(s, indices[s], "INDEX") for s in SECTOR_INDICES if s in indices]
        missing = [s for s in SECTOR_INDICES if s not in indices]
        if missing:
            print("indices not in the Kite catalogue:", ", ".join(missing))
        done = failed = skipped = 0
        for symbol, token, kind in jobs:
            path = out / "minute" / f"{symbol.replace(' ', '_')}.json"
            if path.exists():
                meta = json.loads(path.read_text(encoding="utf-8"))
                if meta.get("from") <= first.isoformat() and meta.get("to") >= last.isoformat():
                    skipped += 1
                    continue
            try:
                minute = await fetch(client, settings, headers, limiter, token, "minute", start, end)
                daily = (await fetch(client, settings, headers, limiter, token, "day", end - timedelta(days=daily_days), end)
                         if kind == "INDEX" else None)
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                failed += 1
                print(f"{symbol}: {type(exc).__name__}", flush=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            # Merge with what is already archived: fetching one new day must never shrink a longer history.
            span_from, span_to = first.isoformat(), last.isoformat()
            if path.exists():
                old = json.loads(path.read_text(encoding="utf-8"))
                minute = merge_candles(old.get("candles") or [], minute)
                span_from = min(span_from, old.get("from") or span_from)
                span_to = max(span_to, old.get("to") or span_to)
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({"symbol": symbol, "kind": kind, "instrument_token": token, "interval": "minute",
                                       "from": span_from, "to": span_to, "source": "KITE_HISTORICAL",
                                       "candles": minute}), encoding="utf-8")
            tmp.replace(path)
            if daily is not None:
                day_path = out / "day" / f"{symbol.replace(' ', '_')}.json"
                day_path.parent.mkdir(parents=True, exist_ok=True)
                if day_path.exists():
                    daily = merge_candles(json.loads(day_path.read_text(encoding="utf-8")).get("candles") or [], daily)
                day_path.write_text(json.dumps({"symbol": symbol, "kind": kind, "instrument_token": token,
                                                "interval": "day", "source": "KITE_HISTORICAL", "candles": daily}),
                                    encoding="utf-8")
            done += 1
            if done % 25 == 0:
                print(f"{done} written, {skipped} already complete, {failed} failed", flush=True)
        print(f"complete: {done} written, {skipped} already complete, {failed} failed, {len(jobs)} symbols")
    return {"written": done, "skipped": skipped, "failed": failed, "symbols": len(jobs)}


def exit_code(summary: dict) -> int:
    """1 when symbols were due but none was written (it used to exit 0 = SUCCESS with nothing archived)."""
    return 1 if summary["failed"] and not summary["written"] else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="first", required=True, help="first session (YYYY-MM-DD)")
    parser.add_argument("--to", dest="last", required=True, help="last session (YYYY-MM-DD)")
    parser.add_argument("--daily-days", type=int, default=500, help="daily history for indices")
    args = parser.parse_args()
    try:
        result = asyncio.run(main(date.fromisoformat(args.first), date.fromisoformat(args.last), args.daily_days))
    except KiteSessionInvalid as exc:
        exit_session_invalid(exc)
    from batch_scheduler.result import report
    report(result["written"], result["written"] + result["skipped"], result["symbols"],
           detail=f"{result['written']} written, {result['skipped']} already complete, {result['failed']} failed "
                  f"of {result['symbols']} symbols")
    code = exit_code(result)
    if code:
        print(f"FAILED: nothing written ({result['failed']} of {result['symbols']} symbols failed)", file=sys.stderr)
    sys.exit(code)
