"""T-1586: one status word per idea (Skip by default / Paper / Eligible) with its three facts. DISPLAY ONLY.

Fails on the old code: no card carried a status word, the expected rupees per lot, the bad-fill loss at the stop or
the win rate against break-even. Synthetic verdicts, sizing and ideas only (SIMULATED); nothing reaches Kite.
"""
from datetime import datetime

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import idea_status as s
from orchestrator.ideas.series import IST
from orchestrator.tests.test_backtest_gate import daily, gate_root, good_cell, idea, live_store  # noqa: F401
from orchestrator.tests.test_backtest_gate_enforce import set_mode
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t1357_negative_expectancy_hold import by_key, cells, negative_store, scenario  # noqa: F401

CELL = {"verdict": "HOLD", "code": "LOW_T1_RATE", "reason": "T1 rate 0.56 < 0.6", "layer": "MODELLED|5minute",
        "expectancy": -350.0, "ci_low": -420.0, "ci_high": -280.0, "n": 29000, "t1_rate": 0.56, "break_even_t1_rate": 0.65}
SIZING = {"loss_per_lot_at_stop": 2300.0, "loss_per_lot_all_in": 2475.0, "slippage_per_lot": 175.0}


def test_skip_is_the_default_and_every_non_eligible_word_has_a_reason():
    assert s.status_of(None) == (s.SKIP, "no backtest verdict on this card")
    assert s.status_of({"verdict": "N/A"})[0] == s.SKIP
    status, reason = s.status_of(CELL)
    assert status == s.SKIP and reason.startswith("loses ₹350 per lot after costs in the backtest: T1 rate")
    assert s.status_of({"verdict": "HOLD", "code": "NO_CELL"}) == (s.SKIP, "no expectancy after costs: NO_CELL")
    paper = s.status_of({**CELL, "expectancy": 40.0, "reason": "modelled evidence only"})
    assert paper == (s.PAPER, "edge not proven yet: modelled evidence only")
    assert s.status_of({**CELL, "verdict": "ELIGIBLE", "expectancy": 120.0}) == (s.ELIGIBLE, None)


def test_the_three_facts_say_their_basis_and_never_invent_a_figure():
    block = s.idea_status(CELL, SIZING, 2.0)
    lines = {line["k"]: line["v"] for line in block["lines"]}
    assert block["word"] == "Skip" and lines["Status"].startswith("Skip: loses ₹350 per lot")
    assert lines["Expected after costs"] == "−₹350 per lot (range −₹420 to −₹280; 29,000 past trades, modelled)"
    assert lines["At the stop"] == ("you lose ₹2,475 for 1 lot (costs and slippage in); with a bad fill ₹2,650 "
                                    "(slippage x2, UNCALIBRATED)")
    assert lines["Wins vs break-even"] == "break-even needs 65% wins; this cell wins 56%"
    empty = {line["k"]: line["v"] for line in s.idea_status(None, None, None)["lines"]}
    assert empty["Expected after costs"].startswith("unknown") and empty["At the stop"].startswith("unknown")
    assert empty["Wins vs break-even"].startswith("unknown")
    no_slip = s.stop_fact({"loss_per_lot_at_stop": 2300.0}, 2.0)
    assert no_slip == "you lose ₹2,300 for 1 lot (before costs); with a bad fill: unknown (no slippage figure)"


def test_the_bad_fill_stress_is_the_gates_own():
    assert s.stress() == 2.0   # backtest.yaml gate_cache.cost_stress_multiplier, the stressed-expectancy stress


def test_a_served_card_carries_its_status_and_nothing_else_changes(tmp_path, cells, monkeypatch):   # noqa: F811
    from orchestrator.tests.test_t1775_essential_unavailable import essentials_verified
    essentials_verified(monkeypatch)
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 1, 10, 55, tzinfo=IST))
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    held = by_key(store.save_ideas(scenario()))["neg1:NEW_IDEA"]
    with TestClient(create_app(make_settings(tmp_path / "live.sqlite3", insight=False))) as client:
        item = client.get(f"/api/orchestrator/inbox/{held['event_id']}", params={"fresh": "true"}).json()["item"]
        desk = client.get("/api/orchestrator/monitor", params={"view": "desk"}).json()
        default = client.get("/api/orchestrator/monitor").json()
    # T-566 budget: a Desk list row carries the word and its reason only; the three facts are on the detail read above,
    # and the default /monitor body carries none (old code: the full block on every card of every list read)
    rows = {r["event_id"]: r for lane in ("items", "blocked", "held") for r in desk["queue"].get(lane) or []}
    assert rows[held["event_id"]]["idea_status"] == {"status": s.SKIP, "word": "Skip",
                                                     "reason": item["idea_status"]["reason"]}
    assert not any("idea_status" in r for lane in ("items", "blocked", "held") for r in default["queue"].get(lane) or [])
    block = item["idea_status"]
    assert block["status"] == s.SKIP and block["reason"].startswith("loses ₹211 per lot after costs")
    lines = {line["k"]: line["v"] for line in block["lines"]}
    assert "406 past trades" in lines["Expected after costs"]
    assert lines["Wins vs break-even"] == "break-even needs 71% wins; this cell wins 59%"
    assert item["approval"]["state"] == "OVERRIDE"   # display only: the held card's approval path is unchanged
