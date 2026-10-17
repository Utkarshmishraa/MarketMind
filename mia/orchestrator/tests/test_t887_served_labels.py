"""T-882 / T-887 (review 17 Oct 2026): no personal risk percent, daily loss budget or capital cap exists any more, so
the labels served by /api/orchestrator/risk-budget, /risk-budget/size, /risk-day and the premarket risk block state
facts only. Guard: no served string uses the removed personal-budget vocabulary."""
from __future__ import annotations

import re
from datetime import datetime

from orchestrator import capital_snapshot, daily_budget, premarket_plan, risk_budget as rb
from orchestrator.tests.test_risk_budget import CFG, _router_client, cap

REMOVED_VOCABULARY = re.compile(
    r"your settings?\b|daily loss budget|your risk percent|your kite capital|proposed sizing|\brisk ?%", re.I)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def _offending(body) -> list[str]:
    return [s for s in _strings(body) if REMOVED_VOCABULARY.search(s)]


def test_module_labels_state_facts_only():
    assert not REMOVED_VOCABULARY.search(rb.LABEL) and "Kite margins" in rb.LABEL
    assert not REMOVED_VOCABULARY.search(daily_budget.LABEL) and "realised result" in daily_budget.LABEL


def test_served_risk_budget_size_and_risk_day_have_no_removed_vocabulary(monkeypatch):
    monkeypatch.setattr(capital_snapshot, "preopen_start", lambda day: datetime(2000, 1, 1).time())
    c = _router_client(monkeypatch, {"opening_balance": 100000.0, "live_balance": 90000.0, "collateral": 0.0,
                                     "fetched_at": "2026-10-08T09:05:00+05:30"})
    try:
        budget = c.get("/api/orchestrator/risk-budget").json()
        size = c.post("/api/orchestrator/risk-budget/size", json={"entry": 100, "stop": 95, "lot_size": 100}).json()
        day = c.get("/api/orchestrator/risk-day").json()
    finally:
        capital_snapshot.reset_memory()
    assert budget["label"] == rb.LABEL and day["label"] == daily_budget.LABEL
    for body in (budget, size, day):
        assert _offending(body) == []


def test_unavailable_paths_and_premarket_block_have_no_removed_vocabulary():
    none = rb.build_budget(CFG, None, "Kite margins unavailable: Athena unreachable")
    sizing = rb.idea_sizing(none, CFG, entry=None, stop=95, lot_size=100)
    day = daily_budget.compute(None, None, None, {}, "Trade Tracker unreachable")
    known = rb.build_budget(CFG, cap(100000.0))
    for body in (none, sizing, day, known, premarket_plan.risk_block(None, known, {}),
                 premarket_plan.risk_block(None, None, {})):
        assert _offending(body) == []
