"""T-363 (audit W3-S S-001..S-011): outbound idea messages carry the evidence status and no imperative or best-case wording.
SIMULATED ideas only (the staged scenario of test_staged_alerts)."""
from orchestrator.ideas.messages import FOOTER, render
from orchestrator.tests.test_staged_alerts import scenario

FORBIDDEN = ("Enter the trade now", "TRADE ACTIVATED", "Trade activated", "Potential returns", "New Options idea", "ADD TO WATCHLIST",
             "Suggested: book", "Hold the remaining", "Hold your position", "Cancel any pending order", "if the setup confirms")


def texts():
    idea = scenario({"09:15": 4.0, "09:50": 5.0, "10:05": 4.6, "10:10": 4.62, "10:20": 5.6, "11:00": 7.5})[0]
    return {e.type: render(idea, e) for e in idea.events}, idea


def test_no_imperative_or_promotional_wording_in_any_staged_message():
    by_type, _ = texts()
    assert {"WATCHLIST", "IDEA", "ACTIVATED"} <= set(by_type)
    for kind, text in by_type.items():
        for word in FORBIDDEN:
            assert word.lower() not in text.lower(), (kind, word)
        assert "Education, not advice" in text and "UNPROVEN" in text and "no orders placed" in text


def test_activation_says_entry_level_reached_for_a_paper_idea_not_a_trade():
    by_type, _ = texts()
    text = by_type["ACTIVATED"]
    assert "ENTRY LEVEL REACHED (paper idea, not your trade)" in text and "Your decision" in text and "check the live quote" in text


def test_the_return_line_shows_both_sides_never_the_best_case_alone():
    by_type, _ = texts()
    text = by_type["IDEA"]
    assert "If Target 1 / last target is reached:" in text and "if the stop is hit:" in text and "Hit rates are not established" in text
    assert "RULE-MATCH (unproven)" in text and "If you buy:" in text


def test_footer_states_the_evidence_status():
    assert "UNPROVEN" in FOOTER and "sign after costs" in FOOTER and "SEBI FY25: 91%" in FOOTER and "Education, not advice" in FOOTER


def test_t456_index_levels_in_points_stock_prices_in_rupees():
    from orchestrator.ideas.messages import level
    assert level("NIFTY", 22700) == "22,700" and level("BANKNIFTY", 51234.5) == "51,234.50"
    assert level("RELIANCE", 2900) == "₹2,900"
