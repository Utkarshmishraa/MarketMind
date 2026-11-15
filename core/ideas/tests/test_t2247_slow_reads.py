"""T-2247 (live 29 Oct: session outcomes 765 KB / p95 3 s; idea review p50 2.3 s all in the service).

Session outcomes: each row's journal `cards` were 64 % of the body and no page reads them; the built report is also kept
per store version. Idea review: the history window was the 20 days before now (the review only reads bars from the
entry on) and the same idea was reviewed again on every call. SIMULATED fixtures only (no Kite, no orders)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from ideas import session_outcomes as so
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.lifecycle import Idea
from ideas.tests.test_t236_session_outcomes import ACT, CONTRACT, DAY, STOP, T1, make
from ideas.tests.test_t566_inbox_diet import client  # noqa: F401  (fixture)

# What the Desk, Day review and Evening recap read from a row (desk-day.js, desk-review.js, desk-model.js)
READER_FIELDS = ("idea_id", "symbol", "tradingsymbol", "outcome", "entry", "stop", "targets", "r_multiple",
                 "net_rupees_1_lot", "gross_rupees_1_lot", "gates", "provenance", "triggered_at")


def fat_cards(n=40):
    return [{"event_id": f"e{i}", "status": "HELD", "at_queue": {"risk_checks": [{"name": "c", "value": "x" * 200}] * 6}}
            for i in range(n)]


OPENED, CLOSED = date(2026, 10, 21), date(2026, 10, 23)


def closed_idea(store, day: date, closed_on: date | None = None):
    """Opened on ``day`` (the session the store lists it under), closed on ``closed_on`` (default the same day)."""
    closed_on = closed_on or day
    when = lambda hm: datetime.combine(day, datetime.strptime(hm, "%H:%M").time(), IST)   # noqa: E731
    idea = Idea(idea_id="REV", kind="OPTION", symbol="X", side="BUY", family="STAGED_BREAKOUT", horizon="OPTION",
                entry=5.1, entry_at=when("10:00"), stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["t"], opened_session=day,
                contract=dict(CONTRACT), status="CLOSED")
    idea.emit("ACTIVATED", when("10:20"), 5.1, stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["t"])
    idea.emit("STOP_HIT", datetime.combine(closed_on, datetime.strptime("10:40", "%H:%M").time(), IST), 4.2, targets_hit=0, return_pct=-17.6)
    store.save_ideas([idea])
    return idea


def test_review_asks_history_from_the_entry_not_20_days_and_not_twice(client):  # noqa: F811
    c, store = client
    closed_idea(store, OPENED, CLOSED)
    asked = []

    async def history(token, interval, start, end, *a, **k):
        asked.append((start, end))
        return [Bar(ts=start + timedelta(minutes=5 * i), open=5, high=5.2, low=4.1, close=5, volume=1) for i in range(3)]
    c.app.state.ideas_service._history = history
    first = c.get("/api/ideas/list/REV/review")
    again = c.get("/api/ideas/list/REV/review")
    assert first.status_code == again.status_code == 200, first.text
    assert first.json() == again.json() and first.json()["idea_id"] == "REV"
    assert len(asked) == 1, "the same idea in the same bar is reviewed from memory"
    start, end = asked[0]
    entry = datetime.combine(OPENED, datetime.strptime("10:00", "%H:%M").time(), IST)
    assert entry - timedelta(minutes=5) <= start <= entry, "old code asked for the 20 days before now"
    assert "bars;dur=" in first.headers["Server-Timing"]


def test_review_of_an_idea_closed_on_an_earlier_day_is_final(client):  # noqa: F811
    c, store = client
    closed_idea(store, OPENED)
    asked = []

    async def history(token, interval, start, end, *a, **k):
        asked.append(1)
        return []
    c.app.state.ideas_service._history = history
    for _ in range(3):
        assert c.get("/api/ideas/list/REV/review").status_code == 200
    assert len(asked) == 1
