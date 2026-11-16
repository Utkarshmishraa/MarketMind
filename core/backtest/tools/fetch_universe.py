"""Download replay history for the scan universe (read-only Kite historical API, resumable).

    python -m backtest.tools.fetch_universe --intraday-from 2026-09-15 --end-date 2026-10-01
"""
from __future__ import annotations

import os
import argparse
import asyncio
import json
import sys
from datetime import date, datetime, time, timedelta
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


def _stored(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def tail_to_ask(interval: str, stored: dict, start: datetime, end_date: str, now: datetime) -> list[date]:
    """The sessions still to ask for one file (owner 16 Nov 2026: fetch once, then append only what changed), oldest
    first: the sessions (shared.session) after the newest stored candle, from ``start`` to ``end_date``, that
    shared.contracts.history_gaps still calls missing (a final session Kite answered empty, recorded in the file's
    ``asked``, is never asked again). Before, a file not reaching ``end_date`` re-downloaded its WHOLE window every
    night (450 days of day candles, 21 days of 15-minute bars), and a stock with no candle on ``end_date`` (suspended)
    was asked again every night (session study 2026-10-05 Finding 4 was the opposite: a file never refreshed)."""
    import shared.session
    from shared.contracts import history_gaps
    candles = stored.get("candles") or []
    first = start.astimezone(IST).date()
    if candles:
        first = max(first, date.fromisoformat(str(candles[-1][0])[:10]) + timedelta(days=1))
    last = date.fromisoformat(end_date)
    days = [first + timedelta(days=k) for k in range((last - first).days + 1)]
    return history_gaps.still_missing(interval, [d for d in days if shared.session.may_be_session(d)], set(),
                                      stored.get("asked") or {}, now)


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
               settings=None, client_factory=None, data_dir: Path | None = None, now: datetime | None = None) -> dict:
    """Download what is missing (``tail_to_ask``): one read per file from its first missing session to ``end_date``, in
    whole days (midnight to 23:59:59 IST: the same candles, and market-data serves days it already holds without a Kite
    call); every answer is recorded per final session in the file's ``asked`` (history_gaps.note_answers). Raises
    KiteSessionInvalid on the first HTTP 401/403 (no further requests). Returns {"written", "failed", "due", "jobs"}."""
    from shared.contracts import history_gaps
    now = now or datetime.now(IST)
    settings = settings
    data = Path(data_dir) if data_dir else DATA
    universe_dir = data / "universe"
    members = json.loads((data / "catalogue" / "nifty_total_market.json").read_text(encoding="utf-8"))["rows"]
    fno = option_underlyings()
    end = datetime.combine(datetime.fromisoformat(end_date).date(), time(23, 59, 59), IST)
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
            stored = _stored(path)
            ask = tail_to_ask(interval, stored, start, end_date, now)
            if not ask:
                continue
            due += 1
            try:
                candles = await historical(client, tokens[symbol], interval, datetime.combine(ask[0], time.min, IST),
                                           end)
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
            # only the empty tail after the newest candle needs a record: earlier days are never asked again
            newest = date.fromisoformat(str(candles[-1][0])[:10]) if candles else None
            asked = {k: v for k, v in (stored.get("asked") or {}).items() if newest is None or k > newest.isoformat()}
            asked.update(history_gaps.note_answers(interval, [d for d in ask if newest is None or d > newest], set(), now))
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({"symbol": symbol, "interval": interval, "instrument_token": tokens[symbol],
                                       "source": "KITE_HISTORICAL", "candles": candles, "asked": asked}),
                           encoding="utf-8")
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
