"""Archive the session's option-contract minute bars so its ideas can be labelled the same evening (T-252 / WS-C).

The scoreboard labels an entered idea from the contract's 1-minute premium bars in ``data/universe/options_minute``.
No job archived those for the live session's ideas (``minute_history`` covers the underlyings and sector indices), so
on 5 Oct 0 of 67 entered ideas could be labelled. This job reads the session's ideas from the live idea database
(SELECT only), fetches each contract's 1-minute bars for that session from Kite (read-only history endpoint, the
batch limiter, the first 401/403 stops with exit 77) and merges them into the archive.

    python -m backtest.tools.fetch_session_options --session 2026-10-06
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from shared.contracts.instrument_dump import INSIGHT_STATE_DIR
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder

import httpx

from backtest.kite_session import KiteSessionInvalid, exit_session_invalid
from backtest.tools.fetch_minute_history import fetch, merge_candles
from backtest.tools.fetch_universe import IST
from ideas.config import trading_db_path

OUT = BACKTEST_DATA_DIR / "universe" / "options_minute"
LIVE_DB = trading_db_path()   # T-3023: the ideas store's one place, from its owner (ideas.config)
MAX_FAILED_SHARE = 0.5
INSIGHT_STATE = INSIGHT_STATE_DIR
AFTER_SESSION = "FETCHED_AFTER_SESSION"   # T-3252: Kite history read after the close, not recorded live
CHAIN_WIDTH = 10   # T-1066: strikes each side of the closing ATM, calls and puts, nearest expiry, every index


def index_chain_contracts(session: date, state: Path = INSIGHT_STATE, width: int = CHAIN_WIDTH,
                          archive: Path | None = None) -> dict[str, dict]:
    """T-1066 (owner 19 Oct: data lost for a month; expired option bars cannot be fetched again): every session also
    records the index option chains, not only the contracts of that day's ideas. Per index: the nearest expiry and the
    closing ATM from that day's chain snapshots, and the listed strikes within ``width`` steps of it from that day's
    Kite instrument list; calls and puts. Read-only; {} when the day's instrument list is missing.
    T-3023: the chain snapshots come from market-data's verified nightly archive of the day (insight_archive runs
    first in the after-close chain; shared.contracts.snapshot_archive, ``archive`` = its folder), never its live
    store; a day not archived as verified raises SnapshotArchiveUnavailable (never read as "no chain").
    T-1453: the list is found plain (the same evening) or compressed (later) and opened by content, not by name."""
    import csv
    from shared.contracts.instrument_dump import day_dump, open_dump
    from shared.contracts.snapshot_archive import day_rows
    listing = day_dump(state, "NFO", session)
    if listing is None:
        return {}
    rows = sorted(((r.get("symbol"), r.get("expiry"), r.get("atm"), r.get("captured_at") or "")
                   for r in day_rows(session.isoformat(), "chain_snapshots", archive)), key=lambda r: r[3])
    last: dict[str, tuple] = {}
    for symbol, expiry, atm, _ in rows:
        if atm and expiry and expiry >= session.isoformat():
            cur = last.get(symbol)
            if cur is None or expiry <= cur[0]:
                last[symbol] = (expiry, float(atm))
    by_key: dict[tuple, list[dict]] = {}
    with open_dump(listing) as handle:
        for row in csv.DictReader(handle):
            if row.get("instrument_type") in ("CE", "PE") and row.get("name") in last and row.get("expiry") == last[row["name"]][0]:
                by_key.setdefault((row["name"], row["instrument_type"]), []).append(row)
    found: dict[str, dict] = {}
    for (name, _kind), listed in by_key.items():
        atm = last[name][1]
        listed.sort(key=lambda r: abs(float(r["strike"]) - atm))
        for row in listed[: 2 * width + 1]:
            found[row["tradingsymbol"]] = {"tradingsymbol": row["tradingsymbol"], "instrument_token": int(row["instrument_token"]),
                                           "strike": float(row["strike"]), "option_type": row["instrument_type"],
                                           "expiry": row["expiry"], "underlying": name, "source": "INDEX_CHAIN"}
    return found


def session_contracts(db: Path, session: date) -> dict[str, dict]:
    """{tradingsymbol: contract} of every idea opened in ``session`` (any family, entered or not); SELECT only."""
    from shared.contracts.idea_store_read import session_ideas   # T-3022: stored rows, not the service's store
    if not Path(db).exists():
        return {}
    found: dict[str, dict] = {}
    for idea in session_ideas(Path(db), session.isoformat()):
        contract = idea.get("contract") or {}
        if contract.get("tradingsymbol") and contract.get("instrument_token"):
            found.setdefault(contract["tradingsymbol"], contract)
    return found


def covers(path: Path, session: date) -> bool:
    """The archive file already holds this session's bars."""
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    prefix = session.isoformat()
    return any(str(row[0]).startswith(prefix) for row in meta.get("candles") or [])


async def main(session: date, db: Path = LIVE_DB, *, settings=None, client_factory=None, out: Path | None = None,
               limiter=None) -> dict:
    """Returns {"contracts", "written", "already", "empty", "failed"}. Raises KiteSessionInvalid on the first 401/403."""
    out = Path(out) if out else OUT
    contracts = session_contracts(db, session)
    from shared.contracts.snapshot_archive import SnapshotArchiveUnavailable
    try:
        chain, chain_unavailable = index_chain_contracts(session), None
    except SnapshotArchiveUnavailable as exc:
        chain, chain_unavailable = {}, str(exc)
    for name, contract in chain.items():
        contracts.setdefault(name, contract)
    summary = {"contracts": len(contracts), "index_chain": len(chain), "written": 0, "already": 0, "empty": 0, "failed": 0}
    if chain_unavailable:
        summary["index_chain_unavailable"] = chain_unavailable
    if not contracts:
        return summary
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=90))
    async with factory() as client:
        await archive_contracts(client, [(name, contracts[name], out, "OPTION") for name in sorted(contracts)], session,
                                summary, settings=settings, limiter=limiter)
    return summary


async def archive_contracts(client, jobs: list[tuple[str, dict, Path, str]], session: date, summary: dict, *,
                            settings=None, limiter=None, capture: str = AFTER_SESSION,
                            label: str = "session options") -> None:
    """Fetch and merge one session's 1-minute bars per (name, contract, folder, kind) into ``<folder>/<name>.json``;
    counts written / already / empty / failed in ``summary``. Shared with the traded-contracts job (T-1454).
    Raises KiteSessionInvalid on the first 401/403. A rate-limited ``label: contract n of N`` line goes to the jobs log
    (``shared.observability.progress``)."""
    from shared.observability.progress import Progress
    progress = Progress(label, len(jobs), unit="contract")
    progress.start(f"session {session.isoformat()}")
    start = datetime.combine(session, datetime.min.time(), IST)
    end = start + timedelta(hours=16)
    for n, (name, contract, folder, kind) in enumerate(jobs, 1):
        try:
            path = folder / f"{name}.json"
            if covers(path, session):
                summary["already"] += 1
                continue
            try:
                rows = await fetch(client, settings, None, limiter, int(contract["instrument_token"]), "minute",
                                   start, end)
            except KiteSessionInvalid:
                raise
            except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
                summary["failed"] += 1
                print(f"{name}: {type(exc).__name__}", flush=True)
                continue
            if not rows:
                summary["empty"] += 1
                continue
            old = {}
            if path.exists():
                try:
                    old = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    old = {}
            merged = merge_candles(old.get("candles") or [], rows)
            folder.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({"symbol": name, "kind": kind, "instrument_token": contract["instrument_token"],
                                       "interval": "minute", "source": "KITE_HISTORICAL", "capture": capture,
                                       "from": min(old.get("from") or session.isoformat(), session.isoformat()),
                                       "to": max(old.get("to") or session.isoformat(), session.isoformat()),
                                       "candles": merged}), encoding="utf-8")
            tmp.replace(path)
            summary["written"] += 1
        finally:
            progress.step(n, name, [f"{summary['written']} written, {summary['already']} already there, "
                                    f"{summary['failed']} failed"])
    progress.finish(f"{summary['written']} written, {summary['failed']} failed")


def verdict(summary: dict) -> tuple[int, str]:
    present = summary["written"] + summary["already"]
    line = (f"{present} of {summary['contracts']} contracts archived ({summary.get('index_chain', 0)} from the index "
            f"chains; {summary['written']} written, {summary['already']} already there, {summary['empty']} empty, "
            f"{summary['failed']} failed)")
    # T-1066: no contract at all on a trading day means the index chains could not be read: a FAILURE, never the
    # quiet "SUCCESS" that hid a month of missing option bars (17 Sep - 14 Oct)
    if not summary["contracts"]:
        return 1, "FAILED: no contracts to record (no idea contracts and no index option chain for this session)"
    if summary.get("index_chain_unavailable"):
        # T-3023: the day's chain archive did not verify: the index chains are unknown, never "none that day"
        return 1, f"FAILED: index option chains UNAVAILABLE ({summary['index_chain_unavailable']}); {line}"
    if summary["contracts"] and not present:
        return 1, f"FAILED: nothing archived; {line}"
    if summary["contracts"] and summary["failed"] / summary["contracts"] > MAX_FAILED_SHARE:
        return 1, f"FAILED: too many downloads failed; {line}"
    return 0, line


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, help="trading session (YYYY-MM-DD)")
    parser.add_argument("--ideas-db", default=str(LIVE_DB))
    args = parser.parse_args()
    try:
        result = asyncio.run(main(date.fromisoformat(args.session), Path(args.ideas_db)))
    except KiteSessionInvalid as exc:
        exit_session_invalid(exc)
    code, message = verdict(result)
    from shared.contracts.batch_result import report
    report(result["written"], result["written"] + result["already"], result["contracts"], detail=message)
    print(message, file=sys.stderr if code else sys.stdout, flush=True)
    sys.exit(code)
