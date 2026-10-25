"""T-1035 slice 1 (owner 18 Oct: a Liquide suggestion taken in Kite): every Kite position is a My-trades row; one that
matches no MarketMind idea or alert is labelled "Your own trade (no MarketMind alert)" and says "no plan set". Before,
it was labelled "Personal" like a buy that does match an idea, and nothing said it had no plan. SIMULATED, no Kite."""
from __future__ import annotations

from orchestrator.ideas import monitor
from orchestrator.tests.test_monitor_links import approve, build, env, make_idea, position  # noqa: F401  (fixture)


def test_unmatched_position_is_your_own_trade_with_no_plan(env):  # noqa: F811
    store, tracker = env
    store.save_ideas([make_idea("seen", "X26OCT105CE", 5)])           # alerted idea, not approved
    approve(store, make_idea("a", "X26OCT100CE", 1), "10:05")
    tracker.items = [position("linked", "X26OCT100CE", "10:20"), position("near", "X26OCT105CE", "10:20"),
                     position("liquide", "Y26OCT50PE", "10:20")]
    rows = {r["position_id"]: r for r in build(store, "10:21")["active"]}
    assert set(rows) == {"linked", "near", "liquide"}
    own = rows["liquide"]
    assert (own["source"], own["source_label"], own["plan_state"], own["plan_words"]) == (
        "PERSONAL", "Your own trade (no MarketMind alert)", "NO_PLAN", "no plan set")
    assert own["source_label"] == monitor.OWN_TRADE_LABEL
    near = rows["near"]   # matches an idea: not "your own trade", but still no plan of its own
    assert near["source_label"] == "Personal" and near["hint"]["idea_ids"] == ["seen"] and near["plan_words"] == "no plan set"
    linked = rows["linked"]
    assert linked["source"] == "MIA_IDEA" and (linked["plan_state"], linked["plan_words"]) == ("IDEA_PLAN", None)
