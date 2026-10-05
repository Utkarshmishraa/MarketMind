"""Archive the session's option-contract minute bars so its ideas can be labelled the same evening (T-252 / WS-C).

The scoreboard labels an entered idea from the contract's 1-minute premium bars in ``data/universe/options_minute``.
No job archived those for the live session's ideas (``minute_history`` covers the underlyings and sector indices), so
on 5 Oct 0 of 67 entered ideas could be labelled. This job reads the session's ideas from the live idea database
(SELECT only), fetches each contract's 1-minute bars for that session from Kite (read-only history endpoint, the
batch limiter, the first 401/403 stops with exit 77) and merges them into the archive.

    python -m replay_lab.tools.fetch_session_options --session 2026-10-06
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from replay_lab.kite_session import KiteSessionInvalid, exit_session_invalid
from replay_lab.tools.fetch_minute_history import fetch, merge_candles
from replay_lab.tools.fetch_universe import IST, RateLimiter

MIA = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parents[1] / "data" / "universe" / "options_minute"
LIVE_DB = MIA / "orchestrator" / "data" / "orchestrator.sqlite3"
MAX_FAILED_SHARE = 0.5


def session_contracts(db: Path, session: date) -> dict[str, dict]:
    """{tradingsymbol: contract} of every idea opened in ``session`` (any family, entered or not); SELECT only."""
    from orchestrator.ideas.store import IdeaStore
    if not Path(db).exists():
        return {}
    found: dict[str, dict] = {}
    for idea in IdeaStore(Path(db), "LIVE").ideas(session=session.isoformat(), limit=100000, events="none"):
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
    summary = {"contracts": len(contracts), "written": 0, "already": 0, "empty": 0, "failed": 0}
    if not contracts:
        return summary
    if settings is None:
        from orchestrator.config import load_settings
        settings = load_settings()
    if not settings.zerodha_api_key or not settings.zerodha_access_token:
        raise SystemExit("Kite credentials are not configured.")
    headers = {"X-Kite-Version": "3",
               "Authorization": f"token {settings.zerodha_api_key}:{settings.zerodha_access_token}"}
    start = datetime.combine(session, datetime.min.time(), IST)
    end = start + timedelta(hours=16)
    limiter = limiter or RateLimiter(2.5)
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=90))
    out.mkdir(parents=True, exist_ok=True)
    async with factory() as client:
        for name in sorted(contracts):
            contract = contracts[name]
            path = out / f"{name}.json"
            if covers(path, session):
                summary["already"] += 1
                continue
            try:
                rows = await fetch(client, settings, headers, limiter, int(contract["instrument_token"]), "minute",
                                   start, end)
            except (httpx.HTTPError, KeyError, ValueError) as exc:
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
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({"symbol": name, "kind": "OPTION", "instrument_token": contract["instrument_token"],
                                       "interval": "minute", "source": "KITE_HISTORICAL",
                                       "from": min(old.get("from") or session.isoformat(), session.isoformat()),
                                       "to": max(old.get("to") or session.isoformat(), session.isoformat()),
                                       "candles": merged}), encoding="utf-8")
            tmp.replace(path)
            summary["written"] += 1
    return summary


def verdict(summary: dict) -> tuple[int, str]:
    present = summary["written"] + summary["already"]
    line = (f"{present} of {summary['contracts']} idea contracts archived ({summary['written']} written, "
            f"{summary['already']} already there, {summary['empty']} empty, {summary['failed']} failed)")
    if summary["contracts"] and not present:
        return 1, f"FAILED: nothing archived; {line}"
    if summary["contracts"] and summary["failed"] / summary["contracts"] > MAX_FAILED_SHARE:
        return 1, f"FAILED: too many downloads failed; {line}"
    return 0, line if summary["contracts"] else "no idea contracts for this session"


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
    from batch_scheduler.result import report
    report(result["written"], result["written"] + result["already"], result["contracts"], detail=message)
    print(message, file=sys.stderr if code else sys.stdout, flush=True)
    sys.exit(code)
