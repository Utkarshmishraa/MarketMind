"""Review 8 Oct 2026: S4 (idea evidence after a trail: both stops, the trail's new stop, return_pct, realised legs,
price basis), S5/S6 wording (replay labelled; no false "nothing is traded"), S8 (provider label from the model path)."""
from __future__ import annotations

import json

from orchestrator.aiad_text import provider
from orchestrator.explain import idea_evidence

IDEA = {"idea_id": "opt-1", "symbol": "SIMULATED", "kind": "OPTION", "side": "BUY", "status": "CLOSED",
        "entry": 15.2, "stop": 16.5, "targets": [17.7], "targets_hit": 1, "exit_state": {"initial_stop": 13.1},
        "realised_legs": [{"horizon": "OPTION", "entry": 15.2, "exit": 17.7, "return_pct": 16.45, "extra": "x"}],
        "events": [{"type": "STOP_TRAILED", "at": "2026-10-08T11:05:00+05:30", "price": 18.9,
                    "detail": {"new_stop": 16.5, "previous_stop": 15.2, "return_pct": 24.34}},
                   {"type": "TARGET_1_HIT", "at": "2026-10-08T10:40:00+05:30", "price": 17.7,
                    "detail": {"return_pct": 16.45}}]}


def test_idea_evidence_after_a_trail_names_both_stops_and_the_new_stop_not_the_close():
    ev = idea_evidence(IDEA, {"mode": "LIVE"})
    idea = ev["idea"]
    assert idea["initial_stop"] == 13.1 and idea["current_stop"] == 16.5 and "stop" not in idea
    assert idea["price_basis"].startswith("option premium")
    assert idea["realised_legs"] == [{"horizon": "OPTION", "entry": 15.2, "exit": 17.7, "return_pct": 16.45}]
    trail, target = idea["events"]
    assert trail["new_stop"] == 16.5 and trail["bar_close"] == 18.9 and "price" not in trail
    assert trail["return_pct"] == 24.34 and target["return_pct"] == 16.45
    assert target["price_meaning"] == "target level reached"
    assert idea["data_mode"].startswith("LIVE") and "nothing is traded" not in json.dumps(ev)
    assert "Trade Tracker" in ev["note"]


def test_replay_idea_evidence_is_labelled():
    assert idea_evidence(IDEA, {"mode": "REPLAY"})["idea"]["data_mode"].startswith("REPLAY")
    assert idea_evidence({**IDEA, "provenance": "REPLAYED_INTO_LIVE"}, {"mode": "LIVE"})["idea"]["data_mode"].startswith("REPLAY")


def test_provider_label_comes_from_the_model_path_not_a_constant():
    cloud = provider({"model_path": [{"model_id": "qwen3:14b", "location": "local"},
                                     {"model_id": "claude-cli", "location": "cloud"}]})
    assert cloud["location"] == "cloud" and cloud["model"] == "claude-cli" and "cloud" in cloud["label"]
    assert "local" not in cloud["label"]
    local = provider({"model_path": [{"model_id": "qwen3:14b", "location": "local"}]})
    assert local["label"] == "qwen3:14b via AIAD (local model)"
    assert provider({})["location"] == "unknown"
