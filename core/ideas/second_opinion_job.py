"""T-3651: the weekly retrain of the market-data second opinion (ideas/alerts/second_opinion.py keeps the fact log, ai/
fits the model). Listed in the after-close chain (config/batches.yaml second_opinion_retrain); it retrains only when due:

* off-market only: ``shared.session.quiet_since`` (no price can move until the next pre-open; an unverified day fails
  closed: no retrain),
* once a week: after the close of the week's LAST session (the next session, ``shared.session.next_session``, falls in
  another ISO week: a Friday, or a Thursday before a Friday holiday), or when the active model is a week of sessions old
  (a missed week catches up), never twice for one session.

The labelled fact log (FACTS joined with OUTCOME) goes to ai's /v1/second_opinion/train with ``off_market`` stated; ai
keeps every version and activates a ready one. AI off or no token: exit 0 (next week's run trains on more). Local data
only, no Kite, never a rule, a gate or an order.

    python -m ideas.second_opinion_job [--db PATH] [--force-session YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx

import shared.session
from shared.contracts.aiad_client import client_token
from shared.contracts.session_date import IST

TOKEN_FILE_ENV = "SCHEDULER_AIAD_TOKEN_FILE"
CATCH_UP_DAYS = 7          # a model this many calendar days older than the last session is retrained whatever the day
EXIT_CONFIG_ERROR = 2


def retrain_due(now: datetime, trained_through: date | None, schedule=None) -> tuple[bool, str]:
    """(due, reason) at ``now`` for a model trained through the session ``trained_through`` (None: never trained)."""
    sched = schedule or shared.session.load()
    if shared.session.quiet_since(now, sched) is None:
        return False, "the market is open or the day is not verified"
    last = shared.session.session_of(now, sched)
    if last is None:
        return False, "the last session is not verified"
    if trained_through is not None and trained_through >= last:
        return False, f"already trained through {last.isoformat()}"
    nxt = shared.session.next_session(last, schedule=sched)
    if nxt.isocalendar()[:2] != last.isocalendar()[:2]:
        return True, f"{last.isoformat()} is the week's last session"
    if trained_through is None or (last - trained_through).days >= CATCH_UP_DAYS:
        return True, "the active model is over a week old"
    return False, f"{last.isoformat()} is not the week's last session"


def trained_through(summary: dict | None, schedule=None) -> date | None:
    """The session the active model was trained in (from its trained_at), None when there is none."""
    stamp = (summary or {}).get("trained_at")
    if not stamp:
        return None
    try:
        at = datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    return shared.session.session_of(at, schedule)


async def run(db: Path, now: datetime, *, force: bool = False, transport: httpx.AsyncBaseTransport | None = None,
              schedule=None) -> dict[str, Any]:
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    token = client_token(TOKEN_FILE_ENV)
    if not token:
        return {"status": "AI_OFF"}
    auth = {"Authorization": f"Bearer {token}"}
    from ideas.loopback_url import service_client
    async with service_client(120.0, transport=transport) as client:
        try:
            got = await client.get(f"{base}/v1/second_opinion/model", headers=auth)
            got.raise_for_status()
            summary = got.json()
        except (httpx.HTTPError, ValueError):
            return {"status": "AI_OFF"}
        due, reason = retrain_due(now, trained_through(summary, schedule), schedule)
        if not due and not force:
            return {"status": "NOT_DUE", "reason": reason}
        if shared.session.quiet_since(now, schedule) is None:
            return {"status": "NOT_DUE", "reason": "the market is open or the day is not verified"}   # never in session
        from ideas.alerts import second_opinion
        from ideas.ideas.store import IdeaStore
        with IdeaStore(db, "LIVE").connect() as conn:
            examples = second_opinion.training_rows(conn)
        saved = await client.post(f"{base}/v1/second_opinion/train", json={"examples": examples, "off_market": True},
                                  headers=auth)
        saved.raise_for_status()
        body = saved.json()
    return {"status": "TRAINED" if body.get("activated") else "NOT_READY", "reason": reason, "examples": len(examples),
            "version": body.get("version"), "n": body.get("n"), "span": body.get("span"),
            "metrics": body.get("metrics"), "why_not": body.get("reason")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default=None)
    parser.add_argument("--force", action="store_true", help="retrain now if off-market, due or not")
    args = parser.parse_args(argv)
    from ideas import clock
    from ideas.config import trading_db_path
    db = Path(args.db) if args.db else trading_db_path()
    if not db.is_file():
        print(f"CONFIG: database not found: {db}", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    result = asyncio.run(run(db, clock.now(IST), force=args.force))
    print(json.dumps(result, default=str), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
