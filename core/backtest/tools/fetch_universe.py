"""Download replay history for the scan universe (read-only Kite historical API, resumable).

    python -m backtest.tools.fetch_universe --intraday-from 2026-09-15 --end-date 2026-10-01
"""
from __future__ import annotations

import os
import argparse
import asyncio
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder (core/replay_lab/data)

import httpx

from shared.contracts.market_data_client import historical, instruments
from shared.contracts.session_date import ist_today
from backtest.kite_session import KiteSessionInvalid, exit_session_invalid, raise_if_session_invalid
from backtest.tools.catalogue import option_underlyings

from shared.session import IST   # T-2838: the one IST constant
DATA = BACKTEST_DATA_DIR
UNIVERSE_DIR = DATA / "universe"


def merge_candles(path: Path, fresh: list) -> list:
    """T-1066 (owner 19 Oct: "we are losing stored data"): the nightly fetch used to REPLACE the file with Kite's window
    (15-minute 21 days, 5-minute 8 days), so older bars vanished. Stored bars are kept; a bar Kite serves again for the
    same timestamp replaces the stored one (Kite's latest word); the result is sorted by time."""
    stored = []
    if path.is_file():
        try:
            stored = json.loads(path.read_text(encoding="utf-8")).get("candles") or []
        except (OSError, ValueError):
            stored = []
    by_ts = {str(c[0]): c for c in stored}
    by_ts.update({str(c[0]): c for c in fresh or []})
    return [by_ts[k] for k in sorted(by_ts)]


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
    settings = settings
    data = Path(data_dir) if data_dir else DATA
    universe_dir = data / "universe"
    members = json.loads((data / "catalogue" / "nifty_total_market.json").read_text(encoding="utf-8"))["rows"]
    fno = option_underlyings()
    end = datetime.combine(datetime.fromisoformat(end_date).date(), datetime.min.time(), IST) + timedelta(hours=16)
    start_intraday = datetime.combine(datetime.fromisoformat(intraday_from).date(), datetime.min.time(), IST)
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=60))
    async with factory() as client:
        catalogue = await instruments(client, "NSE")
        tokens = {r["tradingsymbol"]: int(r["instrument_token"]) for r in catalogue if r["segment"] == "NSE"}
        from backtest.tools.renames import file_token, fold_renamed_files
        current = {t: s for s, t in tokens.items()}
        old_tokens = {f.stem: file_token(f) for f in universe_dir.glob("*/*.json")}
        for interval_dir in sorted(universe_dir.glob("*")):          # T-1444: history follows the token on a rename
            fold_renamed_files(interval_dir, current)
        jobs = []
        seen = set()
        for member in members:
            symbol = member["symbol"]
            if symbol not in tokens and old_tokens.get(symbol) in current:
                symbol = current[old_tokens[symbol]]      # listed under its old name: same token, new name
            if symbol in seen:
                continue
            seen.add(symbol)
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
            try:
                candles = await historical(client, tokens[symbol], interval, start, end)
            except httpx.HTTPStatusError as exc:
                raise_if_session_invalid(exc.response)
                failed += 1
                print(f"{symbol} {interval}: HTTPStatusError")
                continue
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                failed += 1
                print(f"{symbol} {interval}: {type(exc).__name__}")
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            candles = merge_candles(path, candles)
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
    end = args.end_date or (ist_today() - timedelta(days=1)).isoformat()   # F4: yesterday in IST
    start = args.intraday_from or (date.fromisoformat(end) - timedelta(days=args.intraday_days)).isoformat()
    try:
        summary = asyncio.run(main(start, end, args.daily_days, args.minute_from))
    except KiteSessionInvalid as exc:
        exit_session_invalid(exc)
    code, verdict = outcome(summary)
    from shared.contracts.batch_result import report
    report(summary["written"], summary["written"] + summary["jobs"] - summary["due"], summary["jobs"], detail=verdict)
    print(verdict, file=sys.stderr if code else sys.stdout, flush=True)
    sys.exit(code)
