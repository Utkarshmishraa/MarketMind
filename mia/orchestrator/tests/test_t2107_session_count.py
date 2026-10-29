"""T-2107: the session count over a span (days to expiry) does not walk every calendar day.

Root cause (release gate 28 Oct 2026): option_facts.time_facts counted the sessions to expiry with a day-by-day walk,
one market_schedule.may_be_session call per calendar day, for every option card of every Desk build. A contract
expiring 2099-12-31 (the T-2106 fixture) made that ~27,000 calls per card and the first /monitor?view=desk build
1.1-1.7 s against the 1000 ms budget (test_t1515). market_schedule.sessions_between now counts from the weekday
arithmetic and the closed / special-session lists; the answer is the same as the walk. Dates and lists are SIMULATED
or the repository's own calendar; no Kite, no orders."""
from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta

import market_schedule
from orchestrator import option_guide as og
from market_contracts import option_facts

IST = og.IST


def _walk(start: date, end: date, closed) -> int:
    """The reference: the day-by-day count the counter replaced (may_be_session on every day of the span)."""
    return sum(1 for n in range(1, max(0, (end - start).days) + 1)
               if market_schedule.may_be_session(start + timedelta(days=n), closed))


def test_the_counter_gives_the_walk_answer_on_every_kind_of_span():
    sched = market_schedule.load()
    real_sets = sched.closed_days()
    specials = sorted(sched.special)
    closed_set = {"2026-10-12", "2026-10-17", "2026-11-08", "2027-01-26", "bad", "20261013", "2026-02-01"}
    closed_dict = {2026: ["2026-10-02", "2026-11-08", "2026-12-25", "2027-01-01"], 2027: ["2027-01-26", "nope"]}
    rng = random.Random(2107)
    starts = [date(2026, 10, 5), date(2026, 11, 7), date(2026, 12, 31), date(2026, 1, 30)]
    starts += [date(2025, 1, 1) + timedelta(days=rng.randrange(1500)) for _ in range(40)]
    for start in starts:
        for span in (0, 1, 2, 5, 6, 7, 8, 13, 22, 60, 400, rng.randrange(1, 2000)):
            end = start + timedelta(days=span)
            for closed in (set(), closed_set, closed_dict, real_sets, sched.holidays):
                assert market_schedule.sessions_between(start, end, closed) == _walk(start, end, closed), \
                    (start, end, sorted(closed)[:5] if isinstance(closed, set) else closed)
    assert market_schedule.sessions_between(date(2026, 10, 13), date(2026, 10, 9), set()) == 0   # end before start
    # a served special session on a weekend counts (Muhurat Sun 8 Nov 2026 when the schedule serves it)
    for iso in specials:
        day = date.fromisoformat(iso)
        assert market_schedule.sessions_between(day - timedelta(days=1), day, set()) == 1


def test_days_to_expiry_of_a_far_contract_does_not_ask_the_calendar_per_day(monkeypatch):
    calls = []
    real = market_schedule.may_be_session

    def counted(day, closed=None, schedule=None):
        calls.append(day)
        return real(day, closed, schedule)

    monkeypatch.setattr(market_schedule, "may_be_session", counted)
    cfg = option_facts.load_config()
    now = datetime.combine(date(2026, 10, 5), time(10, 5), IST)
    far = date(2099, 12, 31)
    # a card without an IV (as the Desk fixture's): the days-to-expiry count is the per-card span work. The
    # trading-time theta clock (trading_minutes) still walks session windows day by day when an IV is present.
    facts = option_facts.time_facts(expiry=far, now=now, cfg=cfg, strike=100.0, side="CE", spot=101.0, iv_pct=None,
                          premium=10.0, lot=100.0, one_r=1000.0)
    assert facts["dte_trading"] > 18_000
    assert len(calls) < 50, f"{len(calls)} per-day calendar calls for one card (the walk: one per calendar day)"
    calls.clear()
    assert market_schedule.trading_sessions_to_expiry(date(2026, 10, 5), far) > 18_000
    assert len(calls) < 50, f"{len(calls)} per-day calendar calls for one sessions-to-expiry count"
