"""Synthetic fixtures: immediately preceding verified session, never an older fallback."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from shared.contracts.bar import Bar
from shared.session import IST
from ideas.ideas.service import IdeasService


def service(last=date(2026, 10, 12), holidays=(), unverified=()):
    bars = []
    day = date(2026, 9, 1)
    while day <= last:
        if day.weekday() < 5 and day not in holidays:
            bars.append(Bar(datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST),
                            100, 110, 90, 105, 1000))
        day += timedelta(days=1)
    obj = IdeasService.__new__(IdeasService)
    obj.store = SimpleNamespace(daily_bars=lambda symbol: bars)
    obj.sessions = SimpleNamespace(
        calendar_verified=lambda day: day not in unverified,
        is_market_open_today=lambda day: day.weekday() < 5 and day not in holidays)
    obj._prev = {}
    return obj, bars


@pytest.mark.parametrize('today,last,holidays', [
    (date(2026, 10, 13), date(2026, 10, 12), ()),
    (date(2026, 10, 12), date(2026, 10, 9), ()),
    (date(2026, 10, 13), date(2026, 10, 9), (date(2026, 10, 12),)),
])
def test_exact_previous_session(today, last, holidays):
    obj, _ = service(last, holidays)
    assert obj._load_prev('NIFTY 50', today).session == last


def test_missing_previous_session_never_falls_back():
    obj, _ = service(date(2026, 10, 9))
    assert obj._load_prev('NIFTY 50', date(2026, 10, 13)) is None


def test_unverified_calendar_never_guesses():
    obj, _ = service(unverified=(date(2026, 10, 12),))
    assert obj._load_prev('NIFTY 50', date(2026, 10, 13)) is None


def test_insufficient_atr_history_is_unusable():
    obj, bars = service()
    del bars[:-3]
    assert obj._load_prev('NIFTY 50', date(2026, 10, 13)) is None


@pytest.mark.asyncio
async def test_missing_cache_recovers_after_backfill():
    today = date(2026, 10, 13)
    obj, bars = service(date(2026, 10, 9))
    await obj._warm_prev(['NIFTY 50'], today)
    assert obj._prev_context('NIFTY 50', today) is None
    bars.append(Bar(datetime(2026, 10, 12, 9, 15, tzinfo=IST), 100, 110, 90, 105, 1000))
    await obj._warm_prev(['NIFTY 50'], today)
    assert obj._prev_context('NIFTY 50', today).session == date(2026, 10, 12)
