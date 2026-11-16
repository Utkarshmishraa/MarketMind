"""Archive the 1-minute bars of every contract the owner traded in a session (T-1454).

``minute_history`` archives the F&O underlyings and sector indices and ``session_options`` the contracts of core's
ideas plus the index option chains, so a contract the owner traded outside those (a stock option off the chain window,
a future, a cash stock) was never archived, and expired option bars cannot be fetched again later. This job asks the
Trade Tracker's read API (never its database file) which contracts were traded that session: the closed legs of the
day (``GET /api/trades/personal/closed?from=D&to=D``) and the still-open positions opened on or before it
(``GET /api/trades/personal/positions?status=all``). It fetches each one's 1-minute bars from Kite (read-only
history endpoint through the Insight gateway, first 401/403 stops with exit 77) and merges them into the same
archive folders (options and futures: ``data/universe/options_minute``; stocks: ``data/minute_history/minute``), which
``kite_archive`` then copies into the day's archive. A contract already archived for the session is skipped.
Read-only on the tracker; no order API.

    python -m backtest.tools.fetch_traded_contracts --session 2026-10-23
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date, datetime
from pathlib import Path

import httpx

from shared.contracts.session_date import IST
from backtest.kite_session import KiteSessionInvalid, exit_session_invalid
from backtest.tools import fetch_minute_history, fetch_session_options
from shared.contracts import trades_client   # T-2838: the one trades URL rule

OPTIONS_OUT = fetch_session_options.OUT                      # options and futures, one file per tradingsymbol
STOCKS_OUT = fetch_minute_history.OUT / "minute"             # cash stocks, the minute_history layout
MAX_FAILED_SHARE = fetch_session_options.MAX_FAILED_SHARE
TRACKER_TIMEOUT_S = 30.0     # the closed-legs read builds each leg's fills and costs


def _ist_day(stamp) -> str | None:
    if not stamp:
        return None
    try:
        parsed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (parsed.astimezone(IST) if parsed.tzinfo else parsed).date().isoformat()


def traded_contracts(session: date, trades: dict | None, positions: dict | None) -> dict[str, dict]:
    """{tradingsymbol: contract} traded in ``session``: its closed legs (the trades body is already filtered to that
    day) plus positions closed that day or still open and opened on or before it."""
    day = session.isoformat()
    found: dict[str, dict] = {}

    def add(item: dict) -> None:
        name = item.get("tradingsymbol")
        if not name:
            return
        known = found.get(name)
        if known is None or (known.get("instrument_token") is None and item.get("instrument_token") is not None):
            found[name] = {"tradingsymbol": name, "instrument_token": item.get("instrument_token"),
                           "kind": item.get("kind"), "exchange": item.get("exchange"), "source": "OWNER_TRADE"}

    for item in (trades or {}).get("items") or []:
        if isinstance(item, dict):
            add(item)
    for item in (positions or {}).get("items") or []:
        if not isinstance(item, dict):
            continue
        status, opened = item.get("status"), _ist_day(item.get("opened_at") or item.get("first_seen"))
        closed = _ist_day(item.get("closed_at"))
        # code review 23 Oct #7: a position open during the session and closed LATER (a carried leg, or a catch-up /
        # --force-session run for an earlier day) was held that day too: its expiring bars are archived as well
        if status == "CLOSED" and closed is not None and (opened or day) <= day <= closed:
            add(item)
        elif status == "OPEN" and (opened or day) <= day:
            add(item)
    return found


async def read_tracker(tracker_url: str | None, session: date, client_factory=None) -> tuple[dict | None, dict | None,
                                                                                            str | None]:
    """(trades body, positions body, reason) from the Trade Tracker's HTTP read API (GET only); reason is set when
    either read failed, and then both bodies are None (an unknown day is never read as a day without trades)."""
    if not tracker_url or not str(tracker_url).startswith(("http://", "https://")):
        return None, None, "Trade Tracker URL not configured"
    base = str(tracker_url).rstrip("/")
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=TRACKER_TIMEOUT_S))
    try:
        async with factory() as client:
            day = session.isoformat()
            trades = await client.get(f"{base}/api/trades/personal/closed", params={"from": day, "to": day})
            trades.raise_for_status()
            positions = await client.get(f"{base}/api/trades/personal/positions", params={"status": "all"})
            positions.raise_for_status()
            bodies = trades.json(), positions.json()
    except (httpx.HTTPError, ValueError) as exc:
        return None, None, f"Trade Tracker read failed ({type(exc).__name__})"
    if not all(isinstance(b, dict) and isinstance(b.get("items"), list) for b in bodies):
        return None, None, "unexpected Trade Tracker response"
    return bodies[0], bodies[1], None


def _place(contract: dict) -> tuple[str, Path, str]:
    """(file name, folder, kind) in the archive layout the other evening jobs use."""
    name = contract["tradingsymbol"]
    if contract.get("kind") in ("OPTION", "FUTURE"):
        return name, OPTIONS_OUT, contract["kind"]
    return name.replace(" ", "_"), STOCKS_OUT, "STOCK"


async def main(session: date, tracker_url: str | None = None, *, settings=None, client_factory=None,
               reader=read_tracker, limiter=None) -> dict:
    """Returns {"contracts", "written", "already", "empty", "failed", "tracker_error"}."""
    trades, positions, why = await reader(tracker_url, session)
    summary = {"contracts": 0, "written": 0, "already": 0, "empty": 0, "failed": 0, "tracker_error": why}
    if why:
        return summary
    contracts = traded_contracts(session, trades, positions)
    summary["contracts"] = len(contracts)
    if not contracts:
        return summary
    jobs = []
    for name in sorted(contracts):
        file_name, folder, kind = _place(contracts[name])
        jobs.append((file_name, contracts[name], folder, kind))
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=90))
    async with factory() as client:
        await fetch_session_options.archive_contracts(client, jobs, session, summary, settings=settings, label="traded contracts",
                                                      limiter=limiter)
    return summary


def verdict(summary: dict) -> tuple[int, str]:
    if summary.get("tracker_error"):
        # an unknown day is never a quiet success: the scheduler retries it (T-930 back-off)
        return 1, f"FAILED: the Trade Tracker could not be read ({summary['tracker_error']})"
    present = summary["written"] + summary["already"]
    line = (f"{present} of {summary['contracts']} traded contracts archived ({summary['written']} written, "
            f"{summary['already']} already there, {summary['empty']} empty, {summary['failed']} failed)")
    if not summary["contracts"]:
        return 0, "no contracts traded this session"
    if not present:
        return 1, f"FAILED: nothing archived; {line}"
    if summary["failed"] / summary["contracts"] > MAX_FAILED_SHARE:
        return 1, f"FAILED: too many downloads failed; {line}"
    return 0, line


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--session", required=True, help="trading session (YYYY-MM-DD)")
    parser.add_argument("--tracker-url", default=None, help=f"Trade Tracker (default {trades_client.URL_ENV} or {trades_client.DEFAULT_URL})")
    args = parser.parse_args(argv)
    url = args.tracker_url or trades_client.base_url() or None
    try:
        result = asyncio.run(main(date.fromisoformat(args.session), url))
    except KiteSessionInvalid as exc:
        exit_session_invalid(exc)
    code, message = verdict(result)
    from shared.contracts.batch_result import report
    report(result["written"], result["written"] + result["already"],
           None if result.get("tracker_error") else result["contracts"], detail=message)
    print(message, file=sys.stderr if code else sys.stdout, flush=True)
    return code


if __name__ == "__main__":
    sys.exit(run())
