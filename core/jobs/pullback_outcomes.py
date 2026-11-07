"""After the close (config/batches.yaml pullback_outcomes): what happened after each pullback read, so its record is real
(owner 7 Nov 2026; ai/ intelligence/pullback_store.py builds the record).

For every read not yet complete: did the underlying hold the failure level through the same day and the next two sessions
(shared.contracts.ema_pullback.score), and the leg's price at each of those closes. Candles come through market-data's one
history gateway, one read per instrument per run. Scores every read whatever it said, and those with no AI answer too:
they make the plain base rate. It writes only the outcome; a bad record stays as it is.

Exit 0 when done or when the AI is off (nothing can be stored, tomorrow's run picks the reads up: outcomes are recomputed
from the candles, so a missed day loses nothing).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import date, datetime, time, timedelta
from typing import Any

import httpx

import shared.session
from shared.contracts.aiad_client import client_token
from shared.contracts.ema_pullback import Candle, score
from shared.contracts.market_data_client import historical
from shared.contracts.session_date import IST

TOKEN_FILE_ENV = "SCHEDULER_AIAD_TOKEN_FILE"


def _candle(row: list) -> Candle | None:
    """A history row [time, open, high, low, close, volume, ...] with an aware time; anything else is dropped."""
    try:
        at = datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
        at = at if at.tzinfo else at.replace(tzinfo=IST)
        return Candle(at, float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5] or 0))
    except (TypeError, ValueError, IndexError):
        return None


def by_session(rows: list[list]) -> dict[date, list[Candle]]:
    out: dict[date, list[Candle]] = {}
    for row in rows:
        candle = _candle(row)
        if candle is not None:
            out.setdefault(candle.at.astimezone(IST).date(), []).append(candle)
    return out


def sessions_of(day: date) -> tuple[date, date, date]:
    nxt = shared.session.next_session(day)
    return day, nxt, shared.session.next_session(nxt)


def outcome_of(read: dict[str, Any], under: dict[date, list[Candle]], leg: dict[date, list[Candle]], today: date) -> dict | None:
    """The outcome of one stored read; None when it holds no scoring facts (nothing to measure against)."""
    scoring = (read.get("facts") or {}).get("scoring") or {}
    if scoring.get("failure_level") is None or scoring.get("direction") not in (1, -1):
        return None
    trigger_at = datetime.fromisoformat(str(read["trigger_at"]).replace("Z", "+00:00"))
    sessions = sessions_of(trigger_at.astimezone(IST).date())
    closes = {s: (leg.get(s) or [None])[-1].close if leg.get(s) else None for s in sessions}
    return score({"trigger_at": trigger_at, **scoring}, under, closes, sessions, today)


async def _bars(client: httpx.AsyncClient, token: Any, start: date, end: date, memo: dict) -> dict[date, list[Candle]]:
    """5-minute candles of one instrument over the reads' whole span, once per run. A failed read is empty: unknown."""
    if not token:
        return {}
    key = int(token)
    if key not in memo:
        try:
            rows = await historical(client, key, "5minute", datetime.combine(start, time.min), datetime.combine(end, time(23, 59)))
        except (httpx.HTTPError, ValueError):
            rows = []
        memo[key] = by_session(rows)
    return memo[key]


async def run(session: date, *, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    token = client_token(TOKEN_FILE_ENV)
    if not token:
        return {"status": "AI_OFF", "scored": 0}
    auth = {"Authorization": f"Bearer {token}"}
    before = datetime.combine(session + timedelta(days=1), time.min, IST).isoformat()
    async with httpx.AsyncClient(timeout=30.0, transport=transport) as client:
        try:
            due = await client.get(f"{base}/v1/pullback/due", params={"before": before}, headers=auth)
            due.raise_for_status()
            reads = due.json()["reads"]
        except (httpx.HTTPError, ValueError, KeyError):
            return {"status": "AI_OFF", "scored": 0}
        if not reads:
            return {"status": "OK", "scored": 0}
        days = [datetime.fromisoformat(str(r["trigger_at"]).replace("Z", "+00:00")).astimezone(IST).date() for r in reads]
        start, memo, outcomes = min(days), {}, []
        for read in reads:
            scoring = (read.get("facts") or {}).get("scoring") or {}
            under = await _bars(client, scoring.get("underlying_token"), start, session, memo)
            leg = await _bars(client, scoring.get("instrument_token"), start, session, memo)
            outcome = outcome_of(read, under, leg, session)
            if outcome is not None:
                outcomes.append({"read_id": read["read_id"], "outcome": outcome})
        saved = await client.post(f"{base}/v1/pullback/outcomes", json={"outcomes": outcomes}, headers=auth)
        saved.raise_for_status()
    return {"status": "OK", "scored": len(outcomes), "due": len(reads)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True)
    args = parser.parse_args(argv)
    print(json.dumps(asyncio.run(run(date.fromisoformat(args.session)))), flush=True)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
