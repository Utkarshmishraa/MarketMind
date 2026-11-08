"""T-363 (audit W3-S S-001..S-011): outbound idea messages carry the evidence status and no imperative or best-case wording.
SIMULATED ideas only (an index option idea's WATCHLIST, IDEA and ACTIVATED events)."""
from datetime import date, datetime

from ideas.ideas.lifecycle import Idea
from ideas.ideas.messages import FOOTER, render
from ideas.ideas.series import IST

DAY = date(2026, 10, 1)
CONTRACT = {"tradingsymbol": "X26OCT105CE", "instrument_token": 1100105, "underlying": "X", "expiry": "2026-10-27",
            "strike": 105.0, "option_type": "CE", "lot_size": 100, "exchange": "NFO", "label": "X OCT 105 CE",
            "strike_display": "105", "expiry_display": "27 Oct 2026"}

FORBIDDEN = ("Enter the trade now", "TRADE ACTIVATED", "Trade activated", "Potential returns", "New Options idea", "ADD TO WATCHLIST",
             "Suggested: book", "Hold the remaining", "Hold your position", "Cancel any pending order", "if the setup confirms")


def _at(hh: int, mm: int) -> datetime:
    return datetime(DAY.year, DAY.month, DAY.day, hh, mm, tzinfo=IST)


def texts():
    levels = dict(stop=4.2, targets=[6.0, 6.5, 7.2])
    idea = Idea(idea_id="t363", kind="OPTION", symbol="X", side="BUY", family="STAGED_BREAKOUT", horizon="OPTION",
                entry=5.1, entry_at=_at(10, 6), stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["SIMULATED"],
                opened_session=DAY, contract=dict(CONTRACT), status="ACTIVE")
    idea.emit("WATCHLIST", _at(10, 0), 5.0, level=100.0, spot=101.0)
    idea.emit("IDEA", _at(10, 6), 5.1, condition="above", reasons=["above previous-day high 100.00"], **levels)
    idea.emit("ACTIVATED", _at(10, 20), 5.1, **levels)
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
    from ideas.ideas.messages import level
    assert level("NIFTY", 22700) == "22,700" and level("BANKNIFTY", 51234.5) == "51,234.50"
    assert level("RELIANCE", 2900) == "₹2,900"
