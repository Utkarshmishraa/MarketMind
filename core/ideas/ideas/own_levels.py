"""T-1491 (owner decision 6 Nov 2026): an idea of an earlier session whose re-derivation disagrees with what is stored
keeps to its own stored levels. Every slow pass re-simulates past sessions under today's rules; on a disagreement the
store keeps the stored idea (IdeaStore.save_ideas) and used to drop whatever the pass derived, so 16 ideas conflicted on
every pass and never got their target, stop or time exit.

``advance`` walks the bars closed since the idea's last stored event, from its stored stop, targets and exit state,
through the one lifecycle (ideas/lifecycle.py step_option / step_equity / close_session_equity / expiry_exit), with the
session walk of simulate_options / simulate_equity. No exit rule lives here. It opens nothing: no positional follow-up
and no conversion, because a live pass never creates past ideas (T-365). State is rebuilt from the store on every call,
so a bar is decided the same way however many passes see it, and only an event that is saved moves the starting point.
Not a fingerprinted backtest input: nothing in gate_store.IMPLEMENTATION_FILES imports it.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import shared.session

from shared.contracts.daily_context import DailyContext
from ideas.ideas.lifecycle import (Idea, IdeaEvent, close_session_equity, expiry_exit, holds_overnight, intraday_square_off, step_equity,
                                   step_option)
from ideas.ideas.options import same_day_exit_due
from shared.session import IST
from shared.contracts.bar import Bar
from shared.contracts.kite_names import index_root
from ideas.ideas.simulate import _square_off_bar, by_session, fo_close_at, prior_context, session_close_at

CASH_SHORT = "INTRADAY"   # cash_short.HORIZON: a stock SELL, not offered since T-871, closed and never carried


def advance(idea: Idea, bars: list[Bar], minutes: int, now: datetime, params: dict,
            contexts: tuple[DailyContext, ...] | list[DailyContext] = (),
            underlying: list[Bar] | None = None) -> list[IdeaEvent]:
    """The new events of a stored ACTIVE ``idea`` (``idea_from_stored``), appended to it, from ``bars`` (its option
    premium or its stock, closed bars of ``minutes``) that closed after its last stored event and by ``now``.
    ``contexts``: the stock's daily contexts (equity); ``underlying``: the underlying's bars of the same length
    (option: the invalidation exit reads them when present). [] when nothing happened or a day of the walk is unknown
    to the session schedule (fail closed: nothing is ended on a guess)."""
    if idea.status != "ACTIVE" or not idea.events:
        return []
    known = len(idea.events)
    after, step = idea.events[-1].at, timedelta(minutes=minutes)
    fresh = by_session([b for b in bars if after < b.ts + step <= now])
    if idea.kind == "OPTION":
        _advance_option(idea, fresh, minutes, params, by_session(underlying or []))
    else:
        _advance_equity(idea, fresh, minutes, now, params, contexts)
    return idea.events[known:]


def _advance_option(idea: Idea, fresh: dict[date, list[Bar]], minutes: int, params: dict,
                    underlying: dict[date, list[Bar]]) -> None:
    """simulate_options.advance on stored levels: every bar through step_option; in the expiry week the idea exits at
    that F&O close (T-1610), or at its last bar before that close once a later session shows it had no closing bar."""
    expiry = date.fromisoformat(idea.contract["expiry"])
    unclosed: Bar | None = None
    for day in sorted(fresh):
        if unclosed is not None:
            expiry_exit(idea, unclosed, minutes)
            return
        series = fresh[day]
        # T-3164: the expiry-week exit guards a stock option's delivery margin; an index option settles in cash, so a plan held to
        # the next open keeps its one night (the contract chosen has at least options.min_sessions_to_expiry left); T-3165: the same for a plan
        # held for sessions (its monthly expires after its exit)
        index_hold = holds_overnight(idea.exit_state) and index_root(idea.symbol) is not None
        close = (fo_close_at(day, expiry, idea.contract.get("underlying") or idea.symbol)
                 if same_day_exit_due(day, expiry) and not index_hold else None)
        spot = {b.ts: b for b in underlying.get(day) or []}
        for bar in series:
            if idea.status != "ACTIVE":
                return
            if close is not None and bar.ts + timedelta(minutes=minutes) > close:
                break
            step_option(idea, bar, minutes, params, spot.get(bar.ts))
        if idea.status != "ACTIVE":
            return
        if close is None:
            continue
        final = _square_off_bar(series, minutes, close)
        if final is not None:
            expiry_exit(idea, final, minutes)
            return
        before = [b for b in series if b.ts + timedelta(minutes=minutes) <= close]
        unclosed = before[-1] if before else None


def _advance_equity(idea: Idea, fresh: dict[date, list[Bar]], minutes: int, now: datetime, params: dict,
                    contexts) -> None:
    """simulate_equity on stored levels: every bar through step_equity, then the session close counts towards the time
    limit (close_session_equity). A closed session waits for its daily bar (the close price), as simulate_equity does."""
    after = idea.events[-1].at
    day, last = after.astimezone(IST).date(), now.astimezone(IST).date()
    schedule = shared.session.load()
    try:
        held = _closes_since(idea, day, schedule)
    except ValueError:
        return
    if held is None:
        return
    idea.sessions_held = held   # the payload's count is as of its last save, not of its last event
    daily = {c.session: c for c in contexts}
    while idea.status == "ACTIVE" and day <= last:
        trading = schedule.is_trading_day(day)
        if trading is None:
            return
        if trading:
            bars, prev = fresh.get(day) or [], prior_context(contexts, day)
            if prev is None:
                return
            if idea.horizon == CASH_SHORT:
                if bars and day > idea.opened_session:   # never carried: flagged, closed at this session's first price
                    intraday_square_off(idea, bars[0].open, bars[0].ts, carried=True)
                    return
            else:
                for bar in bars:
                    if idea.status != "ACTIVE":
                        return
                    step_equity(idea, bar, minutes, prev, params, can_convert=False)
                if idea.status != "ACTIVE":
                    return
            try:
                close = session_close_at(day)
            except ValueError:
                return
            if now < close:
                return
            if close > after:   # a close at or before the last event is already behind the idea
                ctx = daily.get(day)
                if ctx is None:
                    return
                close_session_equity(idea, ctx, close, params, can_convert=False)
        day += timedelta(days=1)


def _closes_since(idea: Idea, until: date, schedule: shared.session.Schedule) -> int | None:
    """The session closes the idea's current leg has been through before ``until``, for its time limit. A leg opened
    at a session's close starts from the next one (simulate_equity). None when a day is unknown to the schedule."""
    start = next((e.at for e in reversed(idea.events) if e.type == "CONVERTED"), idea.entry_at)
    count, day = 0, start.astimezone(IST).date()
    while day < until:
        trading = schedule.is_trading_day(day)
        if trading is None:
            return None
        if trading and session_close_at(day) > start:
            count += 1
        day += timedelta(days=1)
    return count
