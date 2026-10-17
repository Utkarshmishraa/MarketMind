"""T-977: GET /api/orchestrator/quote-tape/book?session=&symbol=&at= : the recorded best bid / ask of one contract at a
moment, and how much it traded that session, from the quote tape (quote_tape files, read only).

Who reads it: the Trade Tracker, to put each of the owner's own order placements next to the book at that moment (the
Tracker never opens the Orchestrator's files: no cross-database coupling). Market data only; nothing here writes,
alerts, approves or orders. The tape carries no depth quantities, so the size at the best bid / ask is unknown."""
from __future__ import annotations

import asyncio
import logging
from datetime import date as Date, datetime, timezone

from fastapi import APIRouter, HTTPException, Query

from orchestrator import session_outcomes

_log = logging.getLogger(__name__)
# The tape keeps one line per new Kite quote (about every 30 s per contract while it is polled). A quote older than this
# at the asked moment is returned but marked stale (operational spacing, not a market rule).
STALE_GAP_S = 120
_END_OF_TIME = datetime(2999, 1, 1, tzinfo=timezone.utc)   # "the session's last recorded quote" (one session folder)


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _leg(body: dict | None) -> dict:
    return (body or {}).get("leg") or {}


def book_at(tape, symbol: str, at: datetime) -> dict:
    """The latest recorded quote of ``symbol`` at or before ``at`` and the session's last recorded day volume."""
    quote = tape.quote_at(symbol, at, relabel=False)
    last = tape.quote_at(symbol, _END_OF_TIME, relabel=False)
    if quote is None:
        return {"status": "NO_QUOTE", "reason": "no recorded quote of this contract at or before that moment",
                "quote": None, "day": _day(last)}
    recorded = datetime.fromisoformat(quote["replay"]["recorded_at"])
    gap = round((at - recorded).total_seconds(), 1)
    leg = _leg(quote)
    return {"status": "OK" if gap <= STALE_GAP_S else "STALE", "reason": None if gap <= STALE_GAP_S else
            f"the latest recorded quote is {gap:.0f} s before that moment (more than {STALE_GAP_S} s)",
            "quote": {"bid": _num(leg.get("bidprice")), "ask": _num(leg.get("askPrice")), "ltp": _num(leg.get("lastPrice")),
                      "volume": _num(leg.get("totalTradedVolume")), "oi": _num(leg.get("openInterest")),
                      "recorded_at": recorded.isoformat(), "gap_s": gap, "source": quote.get("source")},
            "day": _day(last)}


def _day(last: dict | None) -> dict | None:
    if last is None:
        return None
    return {"volume": _num(_leg(last).get("totalTradedVolume")), "oi": _num(_leg(last).get("openInterest")),
            "last_recorded_at": last["replay"]["recorded_at"],
            "basis": "day volume (units) on the session's last recorded quote of this contract"}


def build_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/orchestrator/quote-tape/book")
    async def quote_tape_book(session: Date = Query(), symbol: str = Query(min_length=1, max_length=60),
                              at: datetime = Query()):
        if at.tzinfo is None:
            raise HTTPException(422, "'at' needs a time zone offset")

        def read() -> dict:
            tape, basis = session_outcomes.session_tape(session)
            if tape is None:
                return {"status": "UNAVAILABLE", "reason": basis.get("reason"), "quote": None, "day": None}
            return book_at(tape, symbol, at)
        try:
            body = await asyncio.to_thread(read)
        except Exception as exc:   # an unreadable tape is reported, never guessed
            _log.warning("quote_tape_book_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Quote tape unavailable; check Operations.") from exc
        return {"session": session.isoformat(), "symbol": symbol, "at": at.isoformat(),
                "depth": "not recorded (the tape keeps the best bid / ask only)", **body}

    return router
