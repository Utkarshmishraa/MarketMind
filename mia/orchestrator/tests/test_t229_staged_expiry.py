"""T-229 RC5: a live pass never stamps IDEA_EXPIRED for a cut-off that has not arrived; full sessions still expire."""
from __future__ import annotations

from orchestrator.ideas.staged import simulate_staged, staged_defaults
from orchestrator.tests.test_staged_alerts import CONTRACTS, PREV, at, minute_bars

UNTRADED = {"09:15": 4.0, "09:50": 5.0, "10:05": 4.6}   # IDEA posted, entry never trades


def run(end: str, now=None):
    spot = minute_bars({"09:15": 99.0, "09:41": 100.6}, end=end)
    premium = minute_bars(UNTRADED, end=end)
    return simulate_staged("X", PREV, spot, CONTRACTS, lambda c: premium if c.strike == 105 else [], staged_defaults(),
                           now=now)


def test_live_pass_at_1130_with_an_unfilled_entry_emits_no_expiry():
    ideas = run("11:29", now=at("11:30"))
    assert [e.type for e in ideas[0].events] == ["WATCHLIST", "IDEA"]
    assert ideas[0].status == "PENDING"


def test_full_session_still_expires_at_the_cutoff():
    ideas = run("15:29")
    assert [e.type for e in ideas[0].events] == ["WATCHLIST", "IDEA", "IDEA_EXPIRED"]
    assert ideas[0].events[-1].at == at("15:00") and ideas[0].status == "EXPIRED"


def test_live_pass_after_the_cutoff_expires_even_if_bars_lag():
    ideas = run("14:40", now=at("15:02"))
    assert ideas[0].events[-1].type == "IDEA_EXPIRED" and ideas[0].events[-1].at == at("15:00")


def test_the_pending_idea_keeps_the_same_event_ids_when_it_later_expires():
    early = run("11:29", now=at("11:30"))[0]
    late = run("15:29")[0]
    assert [e.event_id for e in late.events[:2]] == [e.event_id for e in early.events]
