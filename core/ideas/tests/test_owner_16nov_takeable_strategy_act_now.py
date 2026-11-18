"""Owner 16 Nov 2026 ("a takeable multi-leg Strategy idea goes into Act now"): a Strategy idea posted with the owner's
approval of a certified family (idea.takeable True) is in the Act now band while unseen, labelled Takeable; a not
takeable one stays Watch and is never Act now; an experimental idea (paper-tracked, not certified) is never Act now.

Fails on the old code: strategy_row put every Strategy idea in Watch. SIMULATED alerts (no clock, Kite or orders)."""
from __future__ import annotations

import copy

from ideas import desk_view
from ideas import desk_view_words
from ideas.tests.test_owner_16nov_ideas_by_kind import strategy_alert


def _takeable(alert: dict) -> dict:
    out = copy.deepcopy(alert)
    out["alert_detail"]["idea"]["takeable"] = True
    out["alert_detail"]["idea"]["certification"] = {"state": "TAKEABLE", "words": "Certified and approved by you: takeable"}
    out["alert_detail"]["card"]["status"] = "Certified, takeable"
    return out


def test_a_takeable_strategy_idea_is_act_now_while_unseen():
    row = desk_view.alert_row(_takeable(strategy_alert()), "2026-11-16T05:00:00+00:00")
    assert row["band"] == desk_view_words.ACT and row["takeable"] is True
    assert {"text": "Takeable", "tone": "info"} in row["chips"]
    assert row["certification"] == "Certified and approved by you: takeable"


def test_a_not_takeable_strategy_idea_is_never_act_now():
    row = desk_view.alert_row(strategy_alert(), "2026-11-16T05:00:00+00:00")
    assert row["band"] == desk_view_words.WATCH and row["takeable"] is False
    seen = desk_view.alert_row({**_takeable(strategy_alert()), "acked": True}, "2026-11-16T05:00:00+00:00")
    assert seen["band"] == desk_view_words.INFO


def test_an_experimental_idea_is_never_act_now_even_when_marked_takeable():
    row = desk_view.experimental_row({"producer": "hedges", "key": "k1", "idea_kind": "strategies", "takeable": True,
                                      "label": "Protective put · RELIANCE", "lines": [], "risks": []})
    assert row["band"] == desk_view_words.WATCH and row["experimental"] is True
    assert row["producer"] == "hedges" and row["template"] == "k1" and row["paper"] is None
    sold = desk_view.experimental_row({"producer": "sells", "key": "NIFTY:NIFTY26NOV24000PE", "idea_kind": "index_options",
                                       "paper_state": {"marks": [{"pnl": -120.0}], "closed": {"pnl": 840.0, "reason": "PROFIT_TARGET"}}})
    assert sold["template"] == "NIFTY26NOV24000PE"
    assert sold["paper"] == {"state": "closed", "pnl": 840.0, "reason": "profit target"}


def test_an_act_now_idea_carries_its_decision_facts_and_a_paper_row_is_never_act_now():
    from ideas.tests.test_owner_16nov_ideas_by_kind import option
    item = option("O1", "NIFTY")
    item["risk_1_lot"] = {"text": "Risk 1 lot: ₹2,400 (SIMULATED)"}
    item["payload"]["option_lane"] = {"window_end": "2026-11-16T11:30:00+05:30"}
    row = desk_view.idea_row(item, "items")
    assert row["band"] == desk_view_words.ACT
    assert row["decision"] == {"risk": "Risk 1 lot: ₹2,400 (SIMULATED)", "until": "2026-11-16T11:30:00+05:30"}
    paper = {**option("O2", "NIFTY"), "paper_only": {"label": "Paper", "reason": "Paper: this rule is being measured before it alerts"}}
    assert desk_view.idea_row(paper, "items")["band"] != desk_view_words.ACT
