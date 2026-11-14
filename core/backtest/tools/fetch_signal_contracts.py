"""Fetch, after the close, the 1-minute bars of every option contract the session's signals and ideas named (T-3252).

A replay prices a signal from the contract's recorded 1-minute premium. ``session_options`` archives the contracts of
the session's ideas (paper trials included: they are ideas in the live store) and the index chains, but a contract
named only by an engine signal (a blocked one: NO_PREMIUM, STALE_PREMIUM, LEVELS, a DataGap) was never leased or read
live, so its premium was nowhere: 110 of 166 My strategy signals of the 6 Nov replay were blocked for it. Kite serves
1-minute candles for unexpired contracts, so this job, in the after-close chain once the day's signals are final,
collects every option tradingsymbol the session's engine signals (any status; the router's own reader,
``ideas.signal_router.session_signal_contracts``) and ideas (the idea store's reader) named, skips those already
stored for the day, and fetches the day's 1-minute bars from Kite (read-only historical through the shared market-data
client and its limiter; the first 401/403 stops with exit 77) into ``data/universe/options_minute`` - where the
backtest and the replay's RecordedBars read - labelled ``capture: FETCHED_AFTER_SESSION`` (not recorded live).
Instrument tokens come from the idea's contract or the day's NFO instrument list. No order API, no Kite login.

    python -m backtest.tools.fetch_signal_contracts --session 2026-11-06
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import logging
import sys
from datetime import date
from pathlib import Path

import httpx

from backtest.kite_session import KiteSessionInvalid, exit_session_invalid
from backtest.tools import fetch_session_options

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

OUT = fetch_session_options.OUT
LIVE_DB = fetch_session_options.LIVE_DB
INSIGHT_STATE = fetch_session_options.INSIGHT_STATE
MAX_FAILED_SHARE = fetch_session_options.MAX_FAILED_SHARE
CAPTURE = fetch_session_options.AFTER_SESSION


def named_contracts(db: Path, session: date) -> dict[str, dict]:
    """{tradingsymbol: contract or {}} every engine signal (any status) and idea of ``session`` named; SELECT only."""
    from ideas.ideas.store import IdeaStore
    from ideas.signal_router import session_signal_contracts
    if not Path(db).exists():
        return {}
    store = IdeaStore(Path(db), "LIVE")
    found: dict[str, dict] = {name: {} for name in session_signal_contracts(store, session.isoformat())}
    for idea in store.ideas(session=session.isoformat(), limit=100000, events="none"):
        contract = idea.get("contract") or {}
        name = contract.get("tradingsymbol")
        if name and (not found.get(name)) and str(name).endswith(("CE", "PE")):
            found[name] = contract
    for name in lane_contracts(store, session):
        found.setdefault(name, {})
    return found


def lane_contracts(store, session: date) -> list[str]:
    """T-3291: every contract the options alert lane picked this session, whatever it decided (alerted, refused by a
    check or the qualification, retried, missed): option_lane_log, SELECT only. An alert is also an idea; the others
    are named nowhere else, so a replay of the day found no bars for them."""
    with store.connect() as conn:
        rows = conn.execute("SELECT DISTINCT tradingsymbol FROM option_lane_log WHERE mode=? AND session=? AND"
                            " tradingsymbol IS NOT NULL", (store.mode, session.isoformat())).fetchall()
    return sorted(str(r[0]) for r in rows if str(r[0]).endswith(("CE", "PE")))


def instrument_rows(session: date, names: set[str], state: Path = INSIGHT_STATE) -> dict[str, dict]:
    """{tradingsymbol: {"instrument_token", "expiry"}} from the day's NFO instrument list (read-only); {} when there is none."""
    from shared.contracts.instrument_dump import day_dump, open_dump
    listing = day_dump(state, "NFO", session) if names else None
    if listing is None:
        return {}
    rows: dict[str, dict] = {}
    with open_dump(listing) as handle:
        for row in csv.DictReader(handle):
            if row.get("tradingsymbol") in names:
                rows[row["tradingsymbol"]] = {"instrument_token": row.get("instrument_token"), "expiry": row.get("expiry")}
    return rows


def instrument_tokens(session: date, names: set[str], state: Path = INSIGHT_STATE) -> dict[str, int]:
    """{tradingsymbol: instrument_token} from the day's NFO instrument list (read-only); {} when there is none."""
    return {n: int(r["instrument_token"]) for n, r in instrument_rows(session, names, state).items() if r.get("instrument_token")}


def _expiry(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def select(session: date, named: dict[str, dict], out: Path, tokens: dict[str, int],
           expiries: dict[str, date | None] | None = None, today: date | None = None) -> tuple[list[tuple], dict]:
    """-> (the (name, contract) pairs to fetch, counts): exactly the named contracts not yet stored for the day.
    8 Nov 2026: a contract that expired before ``today`` is counted ``expired`` and never asked for: Kite serves
    historical candles only for unexpired contracts, so a catch-up run of an old session (19 Oct: BIOCON26OCT345PE,
    HTTPStatusError x3, job FAILED) can never fetch it and it is not a failure."""
    todo, counts = [], {"contracts": len(named), "already": 0, "no_token": 0, "expired": 0}
    for name in sorted(named):
        if fetch_session_options.covers(Path(out) / f"{name}.json", session):
            counts["already"] += 1
            continue
        expiry = _expiry((named[name] or {}).get("expiry")) or (expiries or {}).get(name)
        if today is not None and expiry is not None and expiry < today:
            counts["expired"] += 1
            continue
        contract = dict(named[name])
        token = contract.get("instrument_token") or tokens.get(name)
        if not token:
            counts["no_token"] += 1
            continue
        contract.update(tradingsymbol=name, instrument_token=int(token))
        todo.append((name, contract))
    return todo, counts


async def main(session: date, db: Path = LIVE_DB, *, settings=None, client_factory=None, out: Path | None = None,
               state: Path = INSIGHT_STATE, limiter=None, today: date | None = None) -> dict:
    """Returns {"contracts", "already", "no_token", "written", "empty", "failed"}. Raises KiteSessionInvalid."""
    out = Path(out) if out else OUT
    from ideas import clock as clk
    named = named_contracts(db, session)
    listed = instrument_rows(session, set(named), state)
    tokens = {n: int(r["instrument_token"]) for n, r in listed.items() if r.get("instrument_token")}
    expiries = {n: _expiry(r.get("expiry")) for n, r in listed.items()}
    todo, counts = select(session, named, out, tokens, expiries, today or clk.today())
    summary = {**counts, "written": 0, "empty": 0, "failed": 0}
    if todo:
        tally = {"written": 0, "already": 0, "empty": 0, "failed": 0}
        factory = client_factory or (lambda: httpx.AsyncClient(timeout=90))
        async with factory() as client:
            await fetch_session_options.archive_contracts(client, [(n, c, out, "OPTION") for n, c in todo], session,
                                                          tally, settings=settings, limiter=limiter, capture=CAPTURE,
                                                          label="signal contracts")
        summary.update(written=tally["written"], empty=tally["empty"], failed=tally["failed"])
        summary["already"] += tally["already"]
    summary["missing"] = missing(session, named, out, expiries, today or clk.today())
    return summary


def missing(session: date, named: dict[str, dict], out: Path, expiries: dict[str, date | None], today: date) -> list[str]:
    """T-3291 coverage check: the named contracts whose bars for ``session`` are still not stored and that Kite can
    still serve (not expired before ``today``; an expired one is counted apart, never asked)."""
    left = []
    for name in sorted(named):
        expiry = _expiry((named[name] or {}).get("expiry")) or expiries.get(name)
        if expiry is not None and expiry < today:
            continue
        if not fetch_session_options.covers(Path(out) / f"{name}.json", session):
            left.append(name)
    return left


def warn_missing(session: date, names: list[str], what: str) -> None:
    """ONE System warning (shared.observability: a WARNING line reaches Operations) naming the contracts still missing."""
    if names:
        _log.warning("option_capture_missing session=%s source=%s count=%d contracts=%s", session.isoformat(), what,
                     len(names), ",".join(names[:40]) + (" ..." if len(names) > 40 else ""))


def verdict(summary: dict) -> tuple[int, str]:
    present = summary["written"] + summary["already"]
    line = (f"{present} of {summary['contracts']} signal and idea contracts stored ({summary['written']} fetched after "
            f"the session, {summary['already']} already there, {summary['empty']} empty, {summary['failed']} failed, "
            f"{summary['no_token']} not in the day's instrument list, {summary.get('expired', 0)} expired before today: Kite has no history"
            f"; {len(summary.get('missing') or [])} still missing)")
    if not summary["contracts"]:
        return 0, "no option contract named by a signal or idea this session"
    asked = summary["written"] + summary["empty"] + summary["failed"]
    if asked and summary["failed"] / asked > MAX_FAILED_SHARE:
        return 1, f"FAILED: too many downloads failed; {line}"
    return 0, line


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--session", required=True, help="trading session (YYYY-MM-DD)")
    parser.add_argument("--ideas-db", default=str(LIVE_DB))
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(main(date.fromisoformat(args.session), Path(args.ideas_db)))
    except KiteSessionInvalid as exc:
        exit_session_invalid(exc)
    code, message = verdict(result)
    warn_missing(date.fromisoformat(args.session), result.get("missing") or [], "signal_contracts")
    from shared.contracts.batch_result import report
    report(result["written"], result["written"] + result["already"], result["contracts"], detail=message)
    print(message, file=sys.stderr if code else sys.stdout, flush=True)
    return code


if __name__ == "__main__":
    sys.exit(run())
