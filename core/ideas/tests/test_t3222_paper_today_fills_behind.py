"""T-3222 (paper-today p95 1.76 s in session): every GET /api/ideas/paper-today after an idea closed waited for a
whole-session outcomes build (up to 2,000 ideas, their events, the stop tape): on a new closed idea, then on every read
for two tape windows while its exit fill was young. Now only the session's first resolution waits; later ones run behind
the read, one at a time, and the read answers the fills resolved so far. Counted builds on fixed data and a fixed clock,
no timing. Every idea and fill is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

from datetime import datetime

import pytest

from ideas import clock as clk
from ideas import session_outcomes
from ideas.ideas import paper_today
from ideas.ideas.router import paper_today_view as view
from ideas.ideas.series import IST

SESSION = "2026-11-06"
NOW = datetime(2026, 11, 6, 13, 0, tzinfo=IST)


def closed(idea_id: str) -> dict:
    return {"idea_id": idea_id, "status": "CLOSED"}


def row(idea_id: str, exit_at: str) -> dict:
    return {"idea_id": idea_id, "entry_fill": {"price": 50.0}, "exit_fill": {"price": 60.0}, "exit_at": exit_at}


@pytest.fixture
def builds(monkeypatch):
    monkeypatch.setattr(view, "_FILLS_HELD", {})
    monkeypatch.setattr(clk, "now", lambda *a, **k: NOW)
    monkeypatch.setattr(paper_today, "state_of", lambda item: paper_today.CLOSED if item["status"] == "CLOSED" else "OPEN")
    state = {"rows": [], "calls": 0, "behind": []}

    def build(store, session, costs_cfg, limit=500):
        state["calls"] += 1
        return {"items": list(state["rows"])}
    monkeypatch.setattr(session_outcomes, "build", build)

    # a build started behind the read runs when the test says so
    monkeypatch.setattr(view, "_start_behind", lambda *args: state["behind"].append(
        lambda: view._resolve_fills(*args, behind=True)))
    return state


def test_a_later_close_is_resolved_behind_the_read_not_on_it(builds):
    builds["rows"] = [row("a", "2026-11-06T11:00:00+05:30")]
    first = view._closed_fills(None, [closed("a")], SESSION, None)
    assert builds["calls"] == 1 and set(first) == {"a"} and not builds["behind"]   # the first resolution waits

    builds["rows"] = [row("a", "2026-11-06T11:00:00+05:30"), row("b", "2026-11-06T12:00:00+05:30")]
    second = view._closed_fills(None, [closed("a"), closed("b")], SESSION, None)
    assert set(second) == {"a"} and builds["calls"] == 1          # old code: this read ran the whole build itself
    third = view._closed_fills(None, [closed("a"), closed("b")], SESSION, None)
    assert set(third) == {"a"} and len(builds["behind"]) == 1     # one build behind the reads at a time
    builds["behind"][0]()
    assert builds["calls"] == 2
    assert set(view._closed_fills(None, [closed("a"), closed("b")], SESSION, None)) == {"a", "b"}
    assert builds["calls"] == 2 and len(builds["behind"]) == 1    # settled fills are kept: no further build


def test_a_failed_first_resolution_is_asked_again_on_the_next_read(builds, monkeypatch):
    def broken(*a, **k):
        builds["calls"] += 1
        raise OSError("tape unreadable")
    monkeypatch.setattr(session_outcomes, "build", broken)
    assert view._closed_fills(None, [closed("a")], SESSION, None) == {}
    assert view._closed_fills(None, [closed("a")], SESSION, None) == {}
    assert builds["calls"] == 2
