"""G6 #7 (time-awareness audit, owner 24 Oct 2026): the capital-snapshot worker asks Kite for margins only on a
trading day from its pre-open. The old loop called /user/margins every 60 s from IST midnight (~540 calls a night,
every calendar day) and stored a bogus "first read" row on Saturdays and holidays."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from orchestrator import capital_snapshot as cs
from orchestrator import risk_budget_router as rbr

IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture(autouse=True)
def memory():
    cs.bind(None)
    cs.reset_memory()
    yield
    cs.reset_memory()


def _calls(monkeypatch, start: datetime, hours: float) -> int:
    """Margins calls one simulated worker makes from ``start`` for ``hours`` (the server always answers)."""
    calls = []

    async def margins(cfg):
        calls.append(1)
        return {"opening_balance": 300000.0, "live_balance": 290000.0, "collateral": 0.0, "fetched_at": None}, None
    monkeypatch.setattr(rbr, "fetch_margins", margins)
    monkeypatch.setattr(rbr.risk_config, "load_config", lambda path=None: {})
    now, end = start, start + timedelta(hours=hours)
    while now < end:
        done = asyncio.run(rbr.snapshot_once(now))
        now += timedelta(seconds=rbr.snapshot_wait(now, done))
    return len(calls)


def test_a_weekday_night_makes_one_margins_call_at_the_preopen(monkeypatch):
    # Thu 22 Oct 00:00 -> 10:00 IST: before 541 calls (one a minute 00:00-09:00, then the stored one), now one, at 09:00
    assert _calls(monkeypatch, datetime(2026, 10, 22, 0, 0, tzinfo=IST), 10) == 1
    assert cs._get("2026-10-22")["first_read_at"] == "2026-10-22T09:00:00+05:30"


def test_a_weekend_makes_no_margins_call_and_stores_no_row(monkeypatch):
    # Sat 24 Oct 00:00 -> Sun 25 Oct 24:00: before ~1,080 calls and a Saturday row, now none
    assert _calls(monkeypatch, datetime(2026, 10, 24, 0, 0, tzinfo=IST), 48) == 0
    assert cs._get("2026-10-24") is None and cs._get("2026-10-25") is None


def test_the_wait_reaches_the_preopen_exactly():
    assert rbr.snapshot_wait(datetime(2026, 10, 22, 8, 58, tzinfo=IST), False) == 120.0
    assert rbr.snapshot_wait(datetime(2026, 10, 22, 9, 1, tzinfo=IST), False) == rbr.SNAPSHOT_RETRY_S
    assert rbr.snapshot_wait(datetime(2026, 10, 24, 9, 1, tzinfo=IST), False) == rbr.SNAPSHOT_IDLE_S
