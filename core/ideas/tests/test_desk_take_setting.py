"""Owner 12 Nov 2026 (the Desk's "Take this?" summary): an options-lane alert's Desk row carries the regime and scenario
it was judged in (``setting``), from the lane's own audit on the alert; any other idea carries none. Fixed data, no
clock, no Kite, no orders. Fails on the old code: no desk_view_facts.setting and no ``setting`` on the row."""
from __future__ import annotations

from ideas import desk_view_facts
from ideas import desk_view_words


def lane_item(scenario: dict | None, regime: str | None = "bullish_transition", *, in_detail: bool = True) -> dict:
    audit = {"regime": {"state": regime, "rule": "R1"}, "scenario": scenario}
    lane = {"audit": audit, "maturity": (scenario or {}).get("label")}
    pay = {"idea_id": "I1", "kind": "OPTION", "symbol": "NIFTY", "side": "BUY"}
    if in_detail:
        pay["detail"] = {"option_lane": lane}
    else:
        pay["option_lane"] = lane
    return {"event_id": "E1", "payload": pay}


def test_regime_and_experimental_scenario_are_named():
    got = desk_view_facts.setting(lane_item({"name": "Opening range retest", "label": "EXPERIMENTAL"}), desk_view_words.plain)
    assert got == {"regime": "NIFTY bullish transition", "scenario": "Opening range retest", "maturity": "Experimental"}


def test_approved_scenario_has_no_maturity_word_and_a_not_alerted_item_is_read_too():
    got = desk_view_facts.setting(lane_item({"name": "Trend follow", "label": ""}, "uptrend", in_detail=False), desk_view_words.plain)
    assert got == {"regime": "NIFTY uptrend", "scenario": "Trend follow"}


def test_other_ideas_have_no_setting_and_the_row_carries_it_only_for_the_lane():
    plain_idea = {"event_id": "E2", "payload": {"idea_id": "I2", "kind": "EQUITY", "symbol": "TCS", "side": "BUY"}}
    assert desk_view_facts.setting(plain_idea, desk_view_words.plain) is None
    assert "setting" not in desk_view_facts.extras(plain_idea, "stock", False, None, desk_view_words.plain)
    row = desk_view_facts.extras(lane_item({"name": "Trend follow", "label": ""}), "index_option", False, None, desk_view_words.plain)
    assert row["setting"]["regime"] == "NIFTY bullish transition"


def test_mvp_028_the_alert_names_the_strategy_short_config_hash_and_quote_time_it_used():
    """MM-MVP-028 (T-3299): old code served no trace (strategy, config hash, quote time) on the row's setting."""
    item = lane_item({"name": "Opening range retest", "label": "EXPERIMENTAL"})
    audit = item["payload"]["detail"]["option_lane"]["audit"]
    audit.update(strategy_id="OL-BASELINE-REGIME-ROUTER", config_hash="225165d800cb",
                 quote={"quote_at": "2026-11-12T04:12:30+00:00", "bid": 120.0})
    got = desk_view_facts.setting(item, desk_view_words.plain)
    assert got["strategy_id"] == "options lane baseline regime router"
    assert got["config_hash"] == "225165d800cb"
    assert got["quote_at"] == "09:42"
    audit.update(strategy_id="OPTION_LANE", config_hash=None, quote={})
    got = desk_view_facts.setting(item, desk_view_words.plain)
    assert got["strategy_id"] == "option lane" and "config_hash" not in got and "quote_at" not in got
