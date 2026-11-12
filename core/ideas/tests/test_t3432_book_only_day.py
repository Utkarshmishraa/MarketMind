"""T-3432 (audit after the live 12 Nov mixed gave-back row): Room today / the risk day and the day's loss pattern read
the Trade Tracker's positions body, whose items hold BOTH Kite accounts' legs (the tracked account's labelled). The day
block beside them (closed net, entries) is the main book's alone (T-3391), and the used loss is measured against the
book's Kite margins, so a tracked account's legs must not add to them. Old code: every item counted (two accounts
mixed). Mocked bodies, fixed clock; no Kite."""
from __future__ import annotations

from datetime import datetime

import pytest

from ideas import guardrails
from ideas.clock import IST
from ideas.risk_budget_router import legs_from_tracker
from shared.contracts import kite_session

ROLES = (kite_session.KiteAccount("primary", "Account A", "tracked"),
         kite_session.KiteAccount("second", "Account B (main)", "book"))
TRACKED = {"id": "primary", "label": "Account A", "role": "tracked"}


@pytest.fixture
def roles(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)


def test_room_today_counts_only_the_books_legs(roles):
    body = {"items": [{"position_key": "second|NFO|TCS26NOVFUT|NRML", "risk_inputs": {"leg": "book"}},
                      {"position_key": "NFO|INFY26NOVFUT|NRML", "account": TRACKED, "risk_inputs": {"leg": "tracked"}}]}
    assert legs_from_tracker(body) == ([{"leg": "book"}], None)


def test_the_loss_streak_counts_only_the_books_closes(roles):
    now = datetime(2026, 11, 12, 14, 0, tzinfo=IST)
    close = lambda key, realised, **extra: {"status": "CLOSED", "position_key": key, "realised": realised,   # noqa: E731
                                            "closed_at": "2026-11-12T13:00:00+05:30", **extra}
    body = {"day": {}, "items": [close("second|NFO|TCS26NOVFUT|NRML", 500.0),
                                 close("NFO|INFY26NOVFUT|NRML", -9000.0, account=TRACKED)]}
    day = guardrails._day(body, now, None)
    assert [c[1] for c in day["closes"]] == [500.0]


def test_the_risk_day_names_the_account_it_covers(roles):
    """Committee review 13 Nov 2026 (action 6): the header's 'at stops' total and Room today cover the main book only, so
    the risk day says whose (old code: no scope, the totals read as both accounts)."""
    from ideas.risk_budget_router import day_scope
    assert day_scope() == {"scope": {"id": "second", "letter": "b", "label": "Account B (main)", "role": "book"}}


def test_one_account_needs_no_name(monkeypatch):
    from ideas.risk_budget_router import day_scope
    monkeypatch.setattr(kite_session, "ACCOUNTS", (kite_session.KiteAccount("primary", "Account A", "book"),))
    assert day_scope() == {}


def test_one_account_is_unchanged():
    assert legs_from_tracker({"items": [{"position_key": "NFO|X|NRML", "risk_inputs": {"a": 1}}]}) == ([{"a": 1}], None)
