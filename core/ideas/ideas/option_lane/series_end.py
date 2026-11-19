"""T-4042: the time a lane series is read as of: its own segment's continuous close, from the session owner.

Live 18 Nov 2026, 15:17-15:45 IST: 'Option lane bars unreadable ... BarsLate' about 100 times per 5 minutes and 'index
expansion bars unreadable'. A stock's and an index's minutes end at their own segment's continuous close (shared.session
segments CM_CAS and INDEX: 15:15 in the CAS era, then the closing auction; the index is frozen from then), while F&O
trades on. Read as of the session clock, every such series asked Kite's history on each 1-minute close for a candle that
cannot exist; the live engine holds none after 15:15, so those reads all took the history limiter and most missed the
lane's budget. Read as of its segment's close, a series already held asks for nothing, and no candle of the closing
auction (a frozen index value another reader cached) reaches a rule.

An option contract (F&O), a token of no known segment and a day the schedule cannot answer keep the session clock.
"""
from __future__ import annotations

from datetime import datetime

import shared.session
from ideas.clock import IST

STOCKS, INDEX = "CM_CAS", "INDEX"


def segments(stock_tokens: dict) -> dict[int, str]:
    """{token: session segment} of the lane's underlyings: the catalogue's stocks (every F&O stock is a closing-auction
    stock, CM_CAS) and every index spot (INDEX)."""
    from ideas.ideas.index_targets import index_token_names
    return {**{int(t): STOCKS for t in stock_tokens.values()}, **{int(t): INDEX for t in index_token_names()}}


def as_of(known: dict[int, str], token: int, now: datetime, schedule=None) -> datetime:
    """``now``, or the continuous close of the token's segment on ``now``'s day once that has passed."""
    segment = known.get(int(token))
    if segment is None:
        return now
    sched = schedule or shared.session.load()
    day = now.astimezone(IST).date()
    end = sched.at(day, sched.close_time(day, segment))
    return end if end is not None and now > end else now
